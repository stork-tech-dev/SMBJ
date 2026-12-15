"""
Gift cards virtuales propias (sesión 12): venta, regalo de la empresa,
credenciales, canje y administración.

Dos reglas atraviesan todo el archivo:

- **La vendedora nunca ve el código ni la clave.** Se generan al activar la
  gift card y viajan solo en el PDF que va al mail. Ninguna respuesta, ni la
  auditoría, los lleva: del código, como mucho los últimos 4 caracteres.
- **Un solo uso, aunque dos locales la usen a la vez.** Lo garantiza el
  UPDATE condicional de `marcar_usada`, no una lectura previa.

El mail con el PDF sale DESPUÉS del commit (`giftcard_mail.enviar`): si se
mandara antes y la transacción fallara, la clienta tendría una gift card
que no existe.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core import giftcards as gc_core
from app.core.auditoria import registrar_auditoria
from app.core.device_scope import DeviceScope
from app.core.permisos import ROL_CUENTA_MAESTRA, Modulo, Recurso, resolver_permiso
from app.core.utils import ahora, ahora_db, enmascarar_email
from app.models.auditoria import Auditoria
from app.models.cambio import Cambio
from app.models.dispositivo import Dispositivo
from app.models.gift_card import (
    ESTADO_VENCIDA,
    EstadoEnvioMail,
    EstadoGiftCard,
    GiftCard,
    GiftCardClaveFallida,
    GiftCardCredencial,
    GiftCardEnvio,
    MotivoEnvioMail,
    OrigenGiftCard,
)
from app.models.usuario import Usuario
from app.models.venta import EstadoVenta, TipoVenta, Venta
from app.services import configuracion as servicio_configuracion
from app.services import descuentos as servicio_descuentos
from app.services import ventas as servicio_ventas
from app.services.auth import hash_password, verificar_password
from app.services.roles import NoEncontrado, ReglaDeNegocio
from app.services.turnos import turno_para_operar

ENTIDAD = "gift_cards"

# Límite de intentos de clave (decisión 6): la gift card nunca se traba,
# pero un mismo usuario que pone 5 claves mal en 10 minutos espera 30 segundos.
MAX_CLAVES_FALLIDAS = 5
VENTANA_CLAVES = timedelta(minutes=10)
ESPERA_CLAVES = timedelta(seconds=30)

# Reintentos ante un código repetido (32⁸ combinaciones: no debería pasar nunca).
_INTENTOS_CODIGO = 10


class SinPermiso(Exception):
    """403: la acción es de otro rol."""


class ClaveIncorrecta(Exception):
    """403: la clave no coincide. El intento ya quedó registrado (falta el commit)."""


class DemasiadosIntentos(Exception):
    """429: demasiadas claves mal puestas seguidas."""


NoConfigurada = gc_core.ClaveNoConfigurada


# ============================================================================
# VALIDACIONES COMUNES
# ============================================================================


def es_cuenta_maestra(usuario: Usuario) -> bool:
    return usuario.rol is not None and usuario.rol.nombre == ROL_CUENTA_MAESTRA


def puede_administrar(db: Session, usuario: Usuario) -> bool:
    return resolver_permiso(
        db, usuario.id, Modulo.VENTAS, "editar", Recurso.GIFTCARD_ADMINISTRAR
    )


def _exigir_administrar(db: Session, usuario: Usuario) -> None:
    if not puede_administrar(db, usuario):
        raise SinPermiso(
            "Solo la Supervisora o la Cuenta Maestra pueden administrar gift cards."
        )


def _exigir_configurada() -> None:
    if not gc_core.configurada():
        gc_core._fernet()  # lanza ClaveNoConfigurada con el mensaje


def validar_monto(db: Session, monto) -> Decimal:
    """Entero mayor a cero, dentro de los límites de la configuración."""
    try:
        valor = Decimal(str(monto))
    except Exception as exc:  # noqa: BLE001
        raise ReglaDeNegocio("El monto tiene que ser un número entero") from exc
    if valor != valor.to_integral_value() or valor <= 0:
        raise ReglaDeNegocio("El monto tiene que ser un número entero mayor a cero")
    config = servicio_configuracion.config_gift_cards(db)
    minimo, maximo = config["giftcard_monto_minimo"], config["giftcard_monto_maximo"]
    if minimo is not None and valor < minimo:
        raise ReglaDeNegocio(f"El monto mínimo de una gift card es ${minimo:,}".replace(",", "."))
    if maximo is not None and valor > maximo:
        raise ReglaDeNegocio(f"El monto máximo de una gift card es ${maximo:,}".replace(",", "."))
    return valor


def normalizar_mail(mail: str) -> str:
    try:
        return validate_email((mail or "").strip(), check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        raise ReglaDeNegocio("El mail no es válido: revisalo") from exc


def _resumen(gc: GiftCard) -> dict:
    """Lo que va a la auditoría: nunca código ni clave, el mail enmascarado."""
    return {
        "origen": gc.origen.value,
        "valor": str(gc.valor),
        "precio_final": str(gc.precio_final),
        "mail": enmascarar_email(gc.mail_comprador),
        "estado": gc.estado.value,
        "fecha_vencimiento": gc.fecha_vencimiento.isoformat() if gc.fecha_vencimiento else None,
    }


def _auditar(db, autor_id, accion, gc, ip_origen, **extra):
    registrar_auditoria(
        db, usuario_id=autor_id, accion=f"gift_card.{accion}", entidad=ENTIDAD,
        entidad_id=gc.id, estado_nuevo={**_resumen(gc), **extra}, ip_origen=ip_origen,
    )


def obtener(db: Session, gift_card_id: int) -> GiftCard:
    gc = db.get(GiftCard, gift_card_id)
    if gc is None:
        raise NoEncontrado("Gift card inexistente")
    return gc


def _exigir_alcance(scope: DeviceScope | None, gc: GiftCard) -> None:
    """Un vendedor ve las de su local; las de regalo (sin local), nadie restringido."""
    if scope is None or not scope.restringido:
        return
    if gc.punto_de_venta_id is None:
        raise NoEncontrado("Gift card inexistente")
    scope.exigir(gc.punto_de_venta_id)


# ============================================================================
# VENTA
# ============================================================================


def iniciar_venta_gift_card(
    db: Session,
    autor: Usuario,
    dispositivo: Dispositivo,
    scope: DeviceScope,
    monto,
    mail: str,
    ip_origen: str | None = None,
) -> Venta:
    """
    Abre una venta de gift card: una venta propia, sin productos, con una
    sola gift card `pendiente`. Si la vendedora ya tiene una venta en curso
    en el local (de productos o de gift card), primero tiene que terminarla.
    """
    _exigir_configurada()
    punto_de_venta_id = dispositivo.punto_de_venta_id
    if punto_de_venta_id is None:
        raise ReglaDeNegocio(
            "Este dispositivo no tiene un local asignado: no se puede vender desde acá"
        )
    scope.exigir(punto_de_venta_id)
    turno_para_operar(punto_de_venta_id, db)
    if servicio_ventas.venta_en_curso(db, autor.id, punto_de_venta_id) is not None:
        raise ReglaDeNegocio(servicio_ventas.VENTA_SIN_CONCLUIR)

    valor = validar_monto(db, monto)
    mail = normalizar_mail(mail)
    momento = ahora_db()
    venta = Venta(
        numero=servicio_ventas._siguiente_numero(db),
        tipo=TipoVenta.GIFT_CARD,
        punto_de_venta_id=punto_de_venta_id,
        usuario_id=autor.id,
        dispositivo_id=dispositivo.id,
        estado=EstadoVenta.EN_CURSO,
        subtotal=Decimal("0"),
        descuento_total=Decimal("0"),
        recargo_total=Decimal("0"),
        total=Decimal("0"),
        puntos_acumulados=0,
        created_at=momento,
        updated_at=momento,
    )
    db.add(venta)
    db.flush()
    gc = GiftCard(
        origen=OrigenGiftCard.VENTA,
        venta_id=venta.id,
        punto_de_venta_id=punto_de_venta_id,
        usuario_id=autor.id,
        valor=valor,
        precio_final=valor,
        mail_comprador=mail,
        estado=EstadoGiftCard.PENDIENTE,
        created_at=momento,
        updated_at=momento,
    )
    db.add(gc)
    db.flush()
    db.refresh(venta)
    servicio_ventas._recalcular(db, venta)
    _auditar(db, autor.id, "venta_iniciada", gc, ip_origen, venta=venta.numero)
    return venta


def _gift_card_de(venta: Venta) -> GiftCard:
    if not venta.es_gift_card or venta.gift_card is None:
        raise ReglaDeNegocio(f"La venta {venta.numero} no es de una gift card")
    return venta.gift_card


def editar_venta_gift_card(
    db: Session, autor: Usuario, venta: Venta, monto, mail: str, ip_origen: str | None = None
) -> Venta:
    """Corrige monto y mail mientras la venta está en curso."""
    servicio_ventas._exigir_en_curso(venta)
    gc = _gift_card_de(venta)
    gc.valor = validar_monto(db, monto)
    gc.mail_comprador = normalizar_mail(mail)
    gc.updated_at = ahora_db()
    db.flush()
    servicio_ventas._recalcular(db, venta)
    _auditar(db, autor.id, "venta_editada", gc, ip_origen, venta=venta.numero)
    return venta


def aplicar_descuento_gift_card(
    db: Session,
    autor: Usuario,
    venta: Venta,
    motivo_id: int | None,
    porcentaje: Decimal | None = None,
    ip_origen: str | None = None,
) -> Venta:
    """
    Descuento con motivo sobre la gift card, con las mismas reglas que un
    ítem (lista de porcentajes, tope, redondeo hacia abajo). Baja lo
    cobrado, no el valor. `motivo_id=None` lo saca.
    """
    servicio_ventas._exigir_en_curso(venta)
    gc = _gift_card_de(venta)
    if motivo_id is None:
        gc.motivo_descuento_id = None
        gc.descuento = Decimal("0")
        gc.porcentaje_modificado = False
        db.flush()
        servicio_ventas._recalcular(db, venta)
        return venta
    if gc.en_promocion:
        raise ReglaDeNegocio(
            "La gift card ya está en una promoción: no puede llevar promoción y descuento a la vez"
        )
    motivo = servicio_descuentos.obtener_motivo(db, motivo_id)
    elegido, modificado = servicio_descuentos.resolver_porcentaje(db, motivo, porcentaje, autor)
    servicio_descuentos.validar_tope(db, Decimal("0"), elegido)
    gc.motivo_descuento_id = motivo.id
    gc.descuento = elegido
    gc.porcentaje_modificado = modificado
    db.flush()
    db.refresh(gc)
    servicio_ventas._recalcular(db, venta)
    registrar_auditoria(
        db, usuario_id=autor.id, accion="venta.descuento", entidad=ENTIDAD, entidad_id=gc.id,
        estado_nuevo={
            "venta": venta.numero, "motivo": motivo.nombre, "porcentaje": str(elegido),
            "porcentaje_modificado": modificado, "precio_final": str(gc.precio_final),
        },
        ip_origen=ip_origen,
    )
    return venta


def _activar(db: Session, gc: GiftCard) -> None:
    hoy = ahora().date()
    meses = servicio_configuracion.config_gift_cards(db)["giftcard_meses_vencimiento"]
    gc.estado = EstadoGiftCard.ACTIVA
    gc.fecha_emision = hoy
    gc.fecha_vencimiento = gc_core.calcular_vencimiento(hoy, meses)
    gc.tyc_version = gc_core.TYC_VERSION
    gc.updated_at = ahora_db()
    db.flush()


def activar_por_venta(
    db: Session, autor: Usuario, venta: Venta, ip_origen: str | None = None
) -> GiftCardEnvio:
    """
    Parte de `ventas.confirmar_venta` (misma transacción): la gift card pasa
    a activa, nace su credencial y queda el envío pendiente.
    """
    _exigir_configurada()
    gc = _gift_card_de(venta)
    _activar(db, gc)
    credencial, _ = crear_credencial(db, gc, gc.mail_comprador)
    envio = crear_envio(db, gc, credencial, MotivoEnvioMail.VENTA, usuario_id=None)
    _auditar(db, autor.id, "activada", gc, ip_origen, venta=venta.numero)
    return envio


def envio_pendiente_de_venta(db: Session, venta: Venta) -> GiftCardEnvio | None:
    """El envío que dejó la confirmación, para dispararlo después del commit."""
    if not venta.es_gift_card or venta.gift_card is None:
        return None
    return db.execute(
        select(GiftCardEnvio)
        .where(GiftCardEnvio.gift_card_id == venta.gift_card.id,
               GiftCardEnvio.estado == EstadoEnvioMail.PENDIENTE)
        .order_by(GiftCardEnvio.id.desc())
    ).scalars().first()


# ============================================================================
# CORTESÍA (regalo de la empresa)
# ============================================================================


def emitir_cortesia(
    db: Session, autor: Usuario, monto, mail: str, motivo: str, ip_origen: str | None = None
) -> tuple[GiftCard, GiftCardEnvio]:
    """
    Gift card de regalo: la emite la Cuenta Maestra, sin venta, sin cobro,
    sin turno y sin local. No suma puntos y no entra al arqueo. Nace activa.
    """
    if not es_cuenta_maestra(autor):
        raise SinPermiso("Solo la Cuenta Maestra puede emitir gift cards de regalo.")
    _exigir_configurada()
    valor = validar_monto(db, monto)
    mail = normalizar_mail(mail)
    motivo = (motivo or "").strip()
    if len(motivo) < 3:
        raise ReglaDeNegocio("Escribí el motivo del regalo (al menos 3 caracteres)")

    momento = ahora_db()
    hoy = ahora().date()
    gc = GiftCard(
        origen=OrigenGiftCard.CORTESIA,
        usuario_id=autor.id,
        motivo_emision=motivo,
        valor=valor,
        precio_final=Decimal("0"),
        mail_comprador=mail,
        estado=EstadoGiftCard.ACTIVA,
        fecha_emision=hoy,
        fecha_vencimiento=gc_core.calcular_vencimiento(
            hoy, servicio_configuracion.config_gift_cards(db)["giftcard_meses_vencimiento"]
        ),
        tyc_version=gc_core.TYC_VERSION,
        created_at=momento,
        updated_at=momento,
    )
    db.add(gc)
    db.flush()
    credencial, _ = crear_credencial(db, gc, mail)
    envio = crear_envio(db, gc, credencial, MotivoEnvioMail.CORTESIA, usuario_id=autor.id)
    _auditar(db, autor.id, "cortesia_emitida", gc, ip_origen, motivo=motivo)
    return gc, envio


# ============================================================================
# CREDENCIALES Y ENVÍOS
# ============================================================================


def crear_credencial(db: Session, gc: GiftCard, mail: str) -> tuple[GiftCardCredencial, str]:
    """
    Código y clave nuevos. Devuelve la clave en claro solo para quien la
    necesite en el momento; lo persistido es el hash y la versión cifrada.
    """
    for _ in range(_INTENTOS_CODIGO):
        codigo = gc_core.generar_codigo()
        ocupado = db.execute(
            select(GiftCardCredencial.id).where(GiftCardCredencial.codigo == codigo)
        ).first()
        if ocupado is None:
            break
    else:  # pragma: no cover - 32⁸ combinaciones
        raise ReglaDeNegocio("No se pudo generar un código de gift card libre: reintentá")

    clave = gc_core.generar_clave()
    credencial = GiftCardCredencial(
        gift_card_id=gc.id,
        codigo=codigo,
        clave_hash=hash_password(clave),
        clave_cifrada=gc_core.cifrar_clave(clave),
        vigente=True,
        mail_destino=mail,
        created_at=ahora_db(),
    )
    db.add(credencial)
    db.flush()
    return credencial, clave


def _dar_de_baja_credencial(db: Session, gc: GiftCard, motivo: str) -> None:
    for credencial in gc.credenciales:
        if credencial.vigente:
            credencial.vigente = False
            credencial.motivo_baja = motivo
            credencial.fecha_baja = ahora_db()
    db.flush()


def crear_envio(
    db: Session,
    gc: GiftCard,
    credencial: GiftCardCredencial,
    motivo: MotivoEnvioMail,
    usuario_id: int | None,
) -> GiftCardEnvio:
    momento = ahora_db()
    envio = GiftCardEnvio(
        gift_card_id=gc.id,
        credencial_id=credencial.id,
        motivo=motivo,
        mail_destino=credencial.mail_destino,
        estado=EstadoEnvioMail.PENDIENTE,
        intentos=0,
        usuario_id=usuario_id,
        created_at=momento,
        actualizado_en=momento,
    )
    db.add(envio)
    db.flush()
    return envio


# ============================================================================
# ESCÁNER Y CANJE
# ============================================================================


def _credencial_por_codigo(db: Session, codigo: str) -> GiftCardCredencial | None:
    return db.execute(
        select(GiftCardCredencial)
        .options(joinedload(GiftCardCredencial.gift_card))
        .where(GiftCardCredencial.codigo == codigo)
    ).scalar_one_or_none()


def _letra_de_la_lectura(db: Session, texto: str) -> tuple[dict, str]:
    """La lectura interpretada (con el empate producto / gift card resuelto)."""
    lectura = gc_core.interpretar_lectura(texto)
    if lectura.get("tambien_producto") and _credencial_por_codigo(db, lectura["codigo"]) is None:
        lectura = {"tipo": "producto"}
    return lectura, servicio_configuracion.letra_empresa(db)


def interpretar(db: Session, texto: str) -> dict:
    """
    Qué leyó el escáner, para el paso del canje. No informa el estado de la
    gift card: para eso hace falta la clave.
    """
    lectura, letra = _letra_de_la_lectura(db, texto)
    tipo = lectura["tipo"]
    if tipo == "gift_card":
        if lectura["letra"] not in (None, letra):
            otra = gc_core.marca(lectura["letra"]).nombre
            return {"tipo": tipo, "valido": False,
                    "mensaje": f"Esta gift card es de {otra}: no se puede usar acá."}
        if _credencial_por_codigo(db, lectura["codigo"]) is None:
            return {"tipo": "desconocido", "valido": False, "mensaje": "Código no reconocido."}
        return {"tipo": tipo, "valido": True, "mensaje": None, "codigo": lectura["codigo"]}
    mensajes = {
        "url": "Esto no es una gift card.",
        "producto": "Esto es la etiqueta de un producto, no una gift card.",
    }
    return {"tipo": tipo, "valido": False, "mensaje": mensajes.get(tipo, "Código no reconocido.")}


def _controlar_intentos(db: Session, usuario_id: int) -> None:
    desde = ahora_db() - VENTANA_CLAVES
    ultimos = db.execute(
        select(GiftCardClaveFallida.timestamp)
        .where(GiftCardClaveFallida.usuario_id == usuario_id,
               GiftCardClaveFallida.timestamp >= desde)
        .order_by(GiftCardClaveFallida.timestamp.desc())
    ).scalars().all()
    if len(ultimos) >= MAX_CLAVES_FALLIDAS and ahora_db() - ultimos[0] < ESPERA_CLAVES:
        raise DemasiadosIntentos("Demasiados intentos: esperá 30 segundos.")


def validar_para_canje(
    db: Session,
    autor: Usuario,
    punto_de_venta_id: int,
    dispositivo_id: int | None,
    codigo_texto: str,
    clave: str,
    ip_origen: str | None = None,
) -> GiftCard:
    """
    Código + clave → la gift card lista para canjear. En este orden: el
    código, el límite de intentos, la clave y recién después el estado (sin
    la clave correcta no se informa nada de la gift card).

    Con la clave mal registra el intento y lanza `ClaveIncorrecta`: quien
    llama tiene que confirmar la transacción igual, porque el intento es lo
    que cuenta el límite. La gift card no se traba.
    """
    lectura, letra = _letra_de_la_lectura(db, codigo_texto)
    if lectura["tipo"] != "gift_card":
        raise NoEncontrado("Código no reconocido.")
    if lectura["letra"] not in (None, letra):
        otra = gc_core.marca(lectura["letra"]).nombre
        raise ReglaDeNegocio(f"Esta gift card es de {otra}: no se puede usar acá.")
    credencial = _credencial_por_codigo(db, lectura["codigo"])
    if credencial is None:
        raise NoEncontrado("Código no reconocido.")
    gc = credencial.gift_card
    if not credencial.vigente and credencial.motivo_baja == "correccion_mail":
        raise ReglaDeNegocio("Este PDF fue reemplazado por uno nuevo y ya no sirve.")

    _controlar_intentos(db, autor.id)

    if not verificar_password(gc_core.normalizar_clave(clave), credencial.clave_hash):
        db.add(GiftCardClaveFallida(
            gift_card_id=gc.id, credencial_id=credencial.id, usuario_id=autor.id,
            punto_de_venta_id=punto_de_venta_id, dispositivo_id=dispositivo_id,
            timestamp=ahora_db(),
        ))
        db.flush()
        registrar_auditoria(
            db, usuario_id=autor.id, accion="gift_card.clave_incorrecta", entidad=ENTIDAD,
            entidad_id=gc.id,
            estado_nuevo={"codigo": gc_core.ultimos(credencial.codigo),
                          "punto_de_venta_id": punto_de_venta_id},
            ip_origen=ip_origen,
        )
        raise ClaveIncorrecta("La clave no es correcta.")

    _controlar_estado_para_canje(gc)
    return gc


def _controlar_estado_para_canje(gc: GiftCard) -> None:
    if gc.estado == EstadoGiftCard.USADA:
        raise ReglaDeNegocio(f"Esta gift card ya se usó el {gc.fecha_uso:%d/%m/%Y}.")
    if gc.estado == EstadoGiftCard.ANULADA:
        raise ReglaDeNegocio("Esta gift card fue anulada.")
    if gc.estado != EstadoGiftCard.ACTIVA:
        raise ReglaDeNegocio("Esta gift card todavía no está activa.")
    if gc.vencida:
        raise ReglaDeNegocio(f"Esta gift card venció el {gc.fecha_vencimiento:%d/%m/%Y}.")


def marcar_usada(
    db: Session, gc: GiftCard, cambio: Cambio, autor: Usuario, ip_origen: str | None = None
) -> None:
    """
    UPDATE condicional atómico: si dos locales la confirman a la vez, la
    fila la toma uno solo; el otro ve 0 filas y su cambio entero se revierte.
    """
    momento = ahora_db()
    filas = db.execute(
        update(GiftCard)
        .where(
            GiftCard.id == gc.id,
            GiftCard.estado == EstadoGiftCard.ACTIVA,
            GiftCard.fecha_vencimiento >= ahora().date(),
            select(GiftCardCredencial.id)
            .where(GiftCardCredencial.gift_card_id == gc.id, GiftCardCredencial.vigente)
            .exists(),
        )
        .values(
            estado=EstadoGiftCard.USADA,
            cambio_uso_id=cambio.id,
            fecha_uso=momento,
            usuario_uso_id=autor.id,
            punto_de_venta_uso_id=cambio.punto_de_venta_id,
            updated_at=momento,
        )
        .execution_options(synchronize_session=False)
    ).rowcount
    if filas != 1:
        raise ReglaDeNegocio(
            "Esta gift card ya no está disponible: se usó, se anuló o venció recién."
        )
    db.refresh(gc)
    _auditar(db, autor.id, "usada", gc, ip_origen, cambio_id=cambio.id)


# ============================================================================
# ADMINISTRACIÓN
# ============================================================================


def controlar_anulacion_de_venta(db: Session, autor: Usuario, venta: Venta) -> None:
    """Parte de `ventas.anular_venta` para una venta de gift card."""
    if not puede_administrar(db, autor):
        raise SinPermiso("Solo la Supervisora o la Cuenta Maestra pueden anular una gift card.")
    gc = _gift_card_de(venta)
    if gc.estado == EstadoGiftCard.USADA:
        raise ReglaDeNegocio("Una gift card usada no se puede anular.")


def dar_de_baja(
    db: Session, autor: Usuario, gc: GiftCard, motivo: str | None, ip_origen: str | None = None
) -> None:
    """La gift card queda anulada y su PDF deja de servir en el acto."""
    gc.estado = EstadoGiftCard.ANULADA
    gc.fecha_anulacion = ahora_db()
    gc.usuario_anulacion_id = autor.id
    gc.motivo_anulacion = motivo
    gc.updated_at = ahora_db()
    _dar_de_baja_credencial(db, gc, "anulacion")
    _auditar(db, autor.id, "anulada", gc, ip_origen, motivo=motivo)


def anular(
    db: Session, autor: Usuario, gc: GiftCard, motivo: str | None, ip_origen: str | None = None
) -> GiftCard:
    """
    Una vendida se anula anulando su venta (revierte puntos y cobro); una de
    regalo, solo la Cuenta Maestra.
    """
    _exigir_administrar(db, autor)
    if gc.origen == OrigenGiftCard.VENTA:
        servicio_ventas.anular_venta(db, autor, gc.venta, motivo, ip_origen)
        return gc
    if not es_cuenta_maestra(autor):
        raise SinPermiso("Solo la Cuenta Maestra puede anular una gift card de regalo.")
    if gc.estado == EstadoGiftCard.USADA:
        raise ReglaDeNegocio("Una gift card usada no se puede anular.")
    if gc.estado == EstadoGiftCard.ANULADA:
        raise ReglaDeNegocio("Esta gift card ya está anulada.")
    dar_de_baja(db, autor, gc, motivo, ip_origen)
    return gc


def _exigir_activa(gc: GiftCard) -> None:
    if gc.estado != EstadoGiftCard.ACTIVA or gc.vencida:
        raise ReglaDeNegocio("Solo se puede hacer con una gift card activa y sin vencer.")


def corregir_mail(
    db: Session, autor: Usuario, gc: GiftCard, mail_nuevo: str, ip_origen: str | None = None
) -> GiftCardEnvio:
    """
    Mail mal cargado: credencial nueva (código y clave nuevos) al mail
    correcto; la anterior deja de servir. Mismo valor y mismo vencimiento.
    """
    _exigir_administrar(db, autor)
    _exigir_activa(gc)
    _exigir_configurada()
    mail_nuevo = normalizar_mail(mail_nuevo)
    if mail_nuevo == gc.mail_comprador:
        raise ReglaDeNegocio("Es el mismo mail que ya tiene la gift card")
    anterior = gc.mail_comprador
    _dar_de_baja_credencial(db, gc, "correccion_mail")
    credencial, _ = crear_credencial(db, gc, mail_nuevo)
    gc.mail_comprador = mail_nuevo
    gc.updated_at = ahora_db()
    envio = crear_envio(db, gc, credencial, MotivoEnvioMail.CORRECCION_MAIL, usuario_id=autor.id)
    registrar_auditoria(
        db, usuario_id=autor.id, accion="gift_card.mail_corregido", entidad=ENTIDAD,
        entidad_id=gc.id, estado_anterior={"mail": anterior},
        estado_nuevo={"mail": mail_nuevo}, ip_origen=ip_origen,
    )
    return envio


def reenviar(
    db: Session, autor: Usuario, gc: GiftCard, ip_origen: str | None = None
) -> GiftCardEnvio:
    """El mismo PDF (misma credencial) al mismo mail."""
    _exigir_administrar(db, autor)
    _exigir_activa(gc)
    credencial = gc.credencial_vigente
    if credencial is None:  # pragma: no cover - una activa siempre tiene una
        raise ReglaDeNegocio("La gift card no tiene un PDF vigente")
    envio = crear_envio(db, gc, credencial, MotivoEnvioMail.REENVIO, usuario_id=autor.id)
    _auditar(db, autor.id, "reenviada", gc, ip_origen)
    return envio


# ============================================================================
# LISTADOS
# ============================================================================


def estado_efectivo_sql(hoy: date):
    """El estado que se muestra, calculado en SQL (vencida no se persiste)."""
    from sqlalchemy import cast, String

    return case(
        (and_(GiftCard.estado == EstadoGiftCard.ACTIVA, GiftCard.fecha_vencimiento < hoy),
         ESTADO_VENCIDA),
        else_=cast(GiftCard.estado, String),
    )


def listar(
    db: Session,
    scope: DeviceScope,
    *,
    origen: OrigenGiftCard | None = None,
    estado: str | None = None,
    punto_de_venta_id: int | None = None,
    usuario_id: int | None = None,
    mail: str | None = None,
    mail_exacto: bool = False,
    desde: date | None = None,
    hasta: date | None = None,
    pagina: int = 1,
    tamano: int = 10,
) -> tuple[list[GiftCard], int]:
    """
    Vendidas y de regalo, más nuevas primero. Un vendedor ve solo las de su
    local; las de regalo (sin local) solo quien ve todos los locales. La
    fecha filtra por emisión (o por alta, si todavía está pendiente).

    `mail_exacto`: para quien ve los mails enmascarados, el filtro busca el
    mail completo y no una parte, así no sirve para adivinar mails ajenos
    letra por letra.
    """
    if scope.restringido and scope.sin_asignacion:
        return [], 0
    consulta = select(GiftCard).options(
        joinedload(GiftCard.punto_de_venta),
        joinedload(GiftCard.usuario),
        joinedload(GiftCard.venta),
        selectinload(GiftCard.envios),
        selectinload(GiftCard.credenciales),
    )
    if scope.restringido:
        consulta = consulta.where(GiftCard.punto_de_venta_id == scope.punto_de_venta_id)
    elif punto_de_venta_id is not None:
        consulta = consulta.where(GiftCard.punto_de_venta_id == punto_de_venta_id)
    if origen is not None:
        consulta = consulta.where(GiftCard.origen == origen)
    if estado:
        consulta = consulta.where(estado_efectivo_sql(ahora().date()) == estado)
    if usuario_id is not None:
        consulta = consulta.where(GiftCard.usuario_id == usuario_id)
    if mail and mail_exacto:
        consulta = consulta.where(GiftCard.mail_comprador == mail.strip().lower())
    elif mail:
        consulta = consulta.where(GiftCard.mail_comprador.ilike(f"%{mail.strip().lower()}%"))
    fecha = func.coalesce(GiftCard.fecha_emision, func.date(GiftCard.created_at))
    if desde is not None:
        consulta = consulta.where(fecha >= desde)
    if hasta is not None:
        consulta = consulta.where(fecha <= hasta)

    total = db.execute(select(func.count()).select_from(consulta.subquery())).scalar_one()
    filas = db.execute(
        consulta.order_by(GiftCard.created_at.desc(), GiftCard.id.desc())
        .offset((pagina - 1) * tamano).limit(tamano)
    ).unique().scalars().all()
    return list(filas), total


def detalle(db: Session, gift_card_id: int, scope: DeviceScope | None) -> GiftCard:
    gc = obtener(db, gift_card_id)
    _exigir_alcance(scope, gc)
    return gc


def historial(db: Session, gc: GiftCard) -> list[tuple[Auditoria, str | None]]:
    """La auditoría de la gift card, con el nombre de quien hizo cada cosa."""
    return [tuple(f) for f in db.execute(
        select(Auditoria, Usuario.nombre)
        .outerjoin(Usuario, Usuario.id == Auditoria.usuario_id)
        .where(Auditoria.entidad == ENTIDAD, Auditoria.entidad_id == gc.id)
        .order_by(Auditoria.timestamp, Auditoria.id)
    ).all()]
