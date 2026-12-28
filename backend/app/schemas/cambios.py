"""
Schemas del módulo de cambios de producto.

Todos los tipos de cambio comparten la misma estructura de request/response
pero tienen reglas de valuación distintas — eso vive en services/cambios.py.
"""

from datetime import date, datetime
from typing import Literal
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.models.cambio import EstadoCambio, TipoCambio


# ────────────────────────────────────────────────────────────────────────────
# Requests
# ────────────────────────────────────────────────────────────────────────────


class IniciarCambioRequest(BaseModel):
    tipo: TipoCambio
    # Los tickets que trae el cliente: uno o más códigos de cambio, cuyo
    # valor devuelto se suma. Obligatorio para comun/gift_card (`promocion`
    # ya no se crea: lo comprado en promo se cambia como común);
    # vacío para falla.
    codigos_cambio: list[str] = Field(default_factory=list)
    # Solo para falla
    autorizador_id: int | None = None
    # Local donde se hace el cambio (puede diferir del local de compra)
    # Lo decide el servidor desde el dispositivo de local (si viene otro,
    # 403); desde el escritorio, obligatorio. Ver `local_de_la_operacion`.
    punto_de_venta_id: int | None = None
    # Canjes de gift card (sin ticket ni ítems devueltos):
    # - gift_card_virtual: el código leído o tipeado y la clave.
    # - gift_card_fisica: nada (el valor sale de la configuración).
    # - gift_card_plataforma: la plataforma y el monto consumido.
    codigo_gift_card: str | None = Field(default=None, max_length=100)
    clave: str | None = Field(default=None, max_length=20)
    plataforma_id: int | None = None
    monto_consumido: Decimal | None = Field(default=None, gt=0)


class ItemDevueltoRequest(BaseModel):
    variante_id: int
    # La unidad de qué ticket: el ítem de la venta, el retiro de mercadería
    # o lo que se llevó en un cambio anterior (ticket de un cambio). Sin
    # ninguno, el servicio la busca en los tickets del cambio.
    venta_item_id: int | None = None
    retiro_mercaderia_id: int | None = None
    cambio_item_nuevo_id: int | None = None


class AgregarOrigenRequest(BaseModel):
    """Otro ticket para el mismo cambio."""

    codigo_cambio: str = Field(min_length=1, max_length=8)


class ItemNuevoRequest(BaseModel):
    variante_id: int


class ConfirmarCambioRequest(BaseModel):
    # Solo si diferencia > 0
    medio_pago_diferencia_id: int | None = None
    plan_cuotas_diferencia_id: int | None = None
    notas: str | None = None


class BuscarVentaCambioRequest(BaseModel):
    fecha_desde: str  # ISO date YYYY-MM-DD
    fecha_hasta: str
    sku: str | None = None
    descripcion: str | None = None


# ────────────────────────────────────────────────────────────────────────────
# Responses
# ────────────────────────────────────────────────────────────────────────────


class ItemDevueltoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    variante_id: int
    variante_descripcion: str
    # El código de la etiqueta, con dígito verificador ("AAA01").
    variante_sku: str
    precio_reconocido: Decimal
    # Si es lo que el cliente se llevó en un cambio anterior (cadena).
    cambio_item_nuevo_id: int | None = None
    en_promocion: bool
    tipo_promo: str | None
    material_id: int | None
    material_nombre: str | None
    foto_url: str | None


class ItemNuevoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    variante_id: int
    variante_descripcion: str
    # El código de la etiqueta, con dígito verificador ("AAA01").
    variante_sku: str
    precio_actual: Decimal
    material_id: int | None
    material_nombre: str | None
    foto_url: str | None
    # Solo al agregarlo: "sin stock en este local". No bloquea.
    aviso: str | None = None


class StockEnCambioResponse(BaseModel):
    """Stock de una variante en el local del cambio."""

    variante_id: int
    stock: int
    stock_infinito: bool


class ProductoParaCambioResponse(BaseModel):
    """
    Un resultado de la búsqueda de productos del cambio, como la consulta de
    stock: descripción completa (producto + variante), foto, precio y stock
    en el local del cambio.
    """

    variante_id: int
    codigo: str
    descripcion: str
    foto_url: str | None
    precio: Decimal
    stock: int
    stock_infinito: bool


class OrigenCambioResponse(BaseModel):
    """Un ticket del cambio: una venta, un retiro de mercadería o un cambio anterior."""

    tipo: Literal["venta", "retiro", "cambio"]
    venta_id: int | None
    retiro_mercaderia_id: int | None
    cambio_previo_id: int | None = None
    codigo: str | None


class AnularCambioRequest(BaseModel):
    motivo: str | None = None


class CambioResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tipo: TipoCambio
    estado: EstadoCambio
    # Los tickets que trajo el cliente (vacío en un cambio por falla).
    origenes: list[OrigenCambioResponse] = []
    punto_de_venta_id: int
    punto_de_venta_nombre: str
    usuario_id: int
    usuario_nombre: str
    autorizador_id: int | None
    autorizador_nombre: str | None
    diferencia: Decimal
    medio_pago_diferencia_id: int | None
    medio_pago_diferencia_nombre: str | None
    plan_cuotas_diferencia_id: int | None
    contador_cambios_previos: int
    codigo_cambio_nuevo: str | None
    notas: str | None
    # Canjes: lo que reconoce la gift card, hasta cuándo valía (virtual) y la
    # plataforma (plataforma). Nunca el código ni la clave.
    valor_gift_card: Decimal | None = None
    gift_card_vencimiento: date | None = None
    plataforma_id: int | None = None
    plataforma_nombre: str | None = None
    items_devueltos: list[ItemDevueltoResponse]
    items_nuevos: list[ItemNuevoResponse]
    created_at: datetime
    updated_at: datetime


class DiferenciaResponse(BaseModel):
    """Resultado del cálculo de diferencia antes de confirmar."""
    diferencia: Decimal
    total_devuelto: Decimal
    total_nuevo: Decimal
    a_favor_cliente: bool  # diferencia < 0
    # Unidades que se cambian por el mismo producto (otra variante o el
    # mismo código): no pagan aumento.
    unidades_mismo_producto: int = 0
    # Canjes: lo que reconoce la gift card (incluido en total_devuelto) y lo
    # que sobra y se pierde si la clienta se lleva menos.
    valor_gift_card: Decimal | None = None
    sobrante: Decimal = Decimal("0")
    mensaje: str | None  # aviso de plazo vencido o cambios previos


class VentaParaCambioResponse(BaseModel):
    """Resumen de una venta válida para hacer un cambio."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: str
    fecha: datetime
    total: Decimal
    codigo_cambio: str
    dias_desde_venta: int
    plazo_vencido: bool  # más de 30 días
    items: list[dict]


# ── Productos del ticket (primera pantalla del cambio en el celular) ─────────


class TicketItem(BaseModel):
    """Un producto del ticket del código de cambio."""

    # Uno de los tres según el origen del ticket: el ítem de la venta, el
    # retiro de mercadería o la unidad que se llevó en el cambio anterior.
    venta_item_id: int | None
    retiro_mercaderia_id: int | None = None
    cambio_item_nuevo_id: int | None = None
    variante_id: int
    descripcion: str
    codigo: str
    foto_url: str | None
    precio: Decimal
    # False si esa unidad ya se devolvió en otro cambio no cancelado.
    disponible: bool


class ProductoHistorial(BaseModel):
    variante_id: int
    descripcion: str
    # El código de la etiqueta, con dígito verificador.
    codigo: str
    foto_url: str | None


class CambioHistorial(BaseModel):
    """Un cambio anterior de los productos del ticket."""

    cambio_id: int
    fecha: datetime
    punto_de_venta: str | None
    # El ticket que dio ese cambio: lo que se llevó se vuelve a cambiar con
    # este código, no con el del ticket original. Vacío si no dio ninguno.
    codigo_cambio_nuevo: str | None = None
    devueltos: list[ProductoHistorial]
    nuevos: list[ProductoHistorial]


class TicketCambioResponse(BaseModel):
    origen: Literal["venta", "retiro", "cambio"]
    items: list[TicketItem]
    # Para el popup informativo al ingresar el código (no bloquea):
    # desde cuándo corre el plazo (la venta, el retiro o el cambio que emitió
    # el ticket), cuántos días pasaron y el plazo habitual de Ajustes.
    fecha: datetime
    dias: int
    plazo: int
    fuera_de_plazo: bool
    # Cambios anteriores de estos productos, del más viejo al más nuevo: la
    # cadena hacia atrás y los otros cambios que ya usaron este ticket.
    # Vacío si es la primera vez.
    historial: list[CambioHistorial] = []
