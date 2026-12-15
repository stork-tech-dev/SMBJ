"""
Gift cards virtuales: código, clave, marca y lectura del escáner.

Funciones puras (salvo `marca_actual`, que lee la letra de la empresa): se
prueban solas, sin base.

- **Código**: 8 caracteres al azar (`secrets`) sobre letras y dígitos sin
  los que se confunden (0/O, 1/I): 32⁸ ≈ 1,1 × 10¹². Se imprime con el
  prefijo de la marca y en grupos de 4: "GCS 4TR8 2MWA".
- **Clave**: 6 dígitos. Se guarda con bcrypt (para validar) y cifrada con
  Fernet (solo para regenerar el mismo PDF al reenviar).
- **DataMatrix**: contiene `GC1:{letra}:{codigo}`. Las etiquetas de producto
  también son DataMatrix, pero su contenido es `codigo_completo + verificador`
  (letras y dígitos): nunca lleva `:`, así que no hay forma de confundirlas.
"""

import calendar
import re
import secrets
from dataclasses import dataclass
from datetime import date

from app.core import codigos

ALFABETO_CODIGO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LARGO_CODIGO = 8
LARGO_CLAVE = 6
VERSION_PAYLOAD = "GC1"
TYC_VERSION = "2026-12"


class ClaveNoConfigurada(RuntimeError):
    """Falta GIFTCARD_CLAVE_KEY: no se pueden emitir gift cards."""


@dataclass(frozen=True)
class Marca:
    letra: str
    nombre: str
    prefijo: str
    url_sucursales: str
    titulo: str
    pasos: tuple[str, str, str]
    plantilla: str


MARCAS: dict[str, Marca] = {
    "S": Marca(
        letra="S",
        nombre="Soleil Bijouterie",
        prefijo="GCS",
        url_sucursales="https://soleilbijouterie.com/sucursales",
        titulo="UN REGALO ESPECIAL",
        pasos=(
            "Acercate a un local Soleil con este PDF.",
            "Escaneamos el código.",
            "Decinos la clave y elegí tu regalo.",
        ),
        plantilla="reports/giftcard_S.html",
    ),
    "M": Marca(
        letra="M",
        nombre="Mallorca Joyas",
        prefijo="GCM",
        url_sucursales="https://mallorca.com.ar/sucursales",
        titulo="Un regalo para vos",
        pasos=(
            "Mostrá este PDF en el local.",
            "Escaneamos el código.",
            "Decinos la clave y elegí tu regalo.",
        ),
        plantilla="reports/giftcard_M.html",
    ),
}

_LETRA_DE_PREFIJO = {m.prefijo: m.letra for m in MARCAS.values()}


def marca(letra: str) -> Marca:
    return MARCAS[(letra or "S").upper()]


def marca_actual(db) -> Marca:
    from app.services import configuracion

    return marca(configuracion.letra_empresa(db))


# ============================================================================
# VENCIMIENTO
# ============================================================================


def calcular_vencimiento(fecha_emision: date, meses: int) -> date:
    """
    El mismo día `meses` meses después. Si ese día no existe en el mes de
    destino (una emitida el 29/02, o el 31 hacia un mes de 30), vence el
    último día de ese mes.

    25/11/2026 + 12 → 25/11/2027; 29/02/2028 + 12 → 28/02/2029;
    31/01/2027 + 1 → 28/02/2027.
    """
    if meses < 1:
        raise ValueError("El plazo de vencimiento es de al menos un mes")
    indice = fecha_emision.month - 1 + meses
    anio, mes = fecha_emision.year + indice // 12, indice % 12 + 1
    ultimo = calendar.monthrange(anio, mes)[1]
    return date(anio, mes, min(fecha_emision.day, ultimo))


# ============================================================================
# CÓDIGO
# ============================================================================


def generar_codigo() -> str:
    """8 caracteres al azar. La unicidad la controla quien lo guarda."""
    return "".join(secrets.choice(ALFABETO_CODIGO) for _ in range(LARGO_CODIGO))


def formatear_codigo(prefijo: str, codigo: str) -> str:
    """'GCS', '4TR82MWA' → 'GCS 4TR8 2MWA' (lo que se imprime)."""
    return f"{prefijo} {codigo[:4]} {codigo[4:]}"


def ultimos(codigo: str, n: int = 4) -> str:
    """Lo único del código que muestran la auditoría y los listados."""
    return (codigo or "")[-n:]


_CODIGO = re.compile(rf"[{ALFABETO_CODIGO}]{{{LARGO_CODIGO}}}")


def normalizar_codigo_tipeado(texto: str) -> tuple[str | None, str] | None:
    """
    Código tipeado a mano, con o sin prefijo, espacios o guiones:
    'gcs 4tr8-2mwa' → ('S', '4TR82MWA'); '4TR82MWA' → (None, '4TR82MWA').
    None si no tiene forma de código de gift card.
    """
    limpio = re.sub(r"[\s\-]", "", texto or "").upper()
    letra = None
    if limpio[:3] in _LETRA_DE_PREFIJO:
        letra, limpio = _LETRA_DE_PREFIJO[limpio[:3]], limpio[3:]
    if not _CODIGO.fullmatch(limpio):
        return None
    return letra, limpio


def payload(letra: str, codigo: str) -> str:
    """Contenido del DataMatrix: 'GC1:S:4TR82MWA'."""
    return f"{VERSION_PAYLOAD}:{letra}:{codigo}"


def interpretar_lectura(texto: str) -> dict:
    """
    Qué es lo que leyó el escáner o tipeó la vendedora. En este orden (el
    primero que coincide gana; la gift card siempre antes que el producto):

    1. empieza con `GC1:` → gift card (o desconocido si el resto no cierra);
    2. una URL → el QR de sucursales del PDF;
    3. un código de gift card tipeado (con prefijo, o 8 caracteres del alfabeto);
    4. un código de producto válido (módulo 11);
    5. desconocido.

    Un código de 8 caracteres sin prefijo puede ser también una etiqueta de
    producto válida: se marca `tambien_producto` y lo desempata el service
    buscando la credencial.
    """
    texto = (texto or "").strip()
    if texto.upper().startswith(f"{VERSION_PAYLOAD}:"):
        partes = texto.split(":")
        if (
            len(partes) == 3
            and partes[1].upper() in MARCAS
            and _CODIGO.fullmatch(partes[2].upper())
        ):
            return {"tipo": "gift_card", "letra": partes[1].upper(), "codigo": partes[2].upper()}
        return {"tipo": "desconocido"}
    if re.match(r"https?://", texto, re.IGNORECASE):
        return {"tipo": "url"}
    tipeado = normalizar_codigo_tipeado(texto)
    if tipeado is not None:
        letra, codigo = tipeado
        resultado = {"tipo": "gift_card", "letra": letra, "codigo": codigo}
        if letra is None and codigos.codigo_es_valido(codigo):
            resultado["tambien_producto"] = True
        return resultado
    if codigos.codigo_es_valido(texto):
        return {"tipo": "producto"}
    return {"tipo": "desconocido"}


# ============================================================================
# CLAVE
# ============================================================================


def generar_clave() -> str:
    return f"{secrets.randbelow(10**LARGO_CLAVE):0{LARGO_CLAVE}d}"


def formatear_clave(clave: str) -> str:
    """'482917' → '482 917'."""
    return f"{clave[:3]} {clave[3:]}"


def normalizar_clave(texto: str) -> str:
    return re.sub(r"\D", "", texto or "")


def _fernet():
    from cryptography.fernet import Fernet

    from config import settings

    if not settings.GIFTCARD_CLAVE_KEY:
        raise ClaveNoConfigurada(
            "Las gift cards no están configuradas en el servidor (falta GIFTCARD_CLAVE_KEY)"
        )
    return Fernet(settings.GIFTCARD_CLAVE_KEY.encode())


def configurada() -> bool:
    from config import settings

    return bool(settings.GIFTCARD_CLAVE_KEY)


def cifrar_clave(clave: str) -> str:
    return _fernet().encrypt(clave.encode()).decode()


def descifrar_clave(cifrada: str) -> str:
    return _fernet().decrypt(cifrada.encode()).decode()
