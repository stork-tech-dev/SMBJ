"""
El mail con la gift card en PDF: envío, reintentos, entregas y rebotes.

El envío corre FUERA del request que lo origina: el endpoint confirma la
transacción y después agenda `enviar(envio_id)` (BackgroundTasks). Por eso
`enviar` abre su propia sesión de base. Si el proveedor falla, el envío queda
en `error` y lo levanta la tarea periódica de reintentos (`reintentar`), que
corre cada 5 minutos desde el `lifespan` de la aplicación. Al quinto error
avisa con una notificación `mail_error`.

Con Postmark, las entregas y los rebotes llegan por webhook
(`procesar_webhook`). Un rebote notifica a quien puede corregir el mail.
"""

import asyncio
import logging
from datetime import timedelta
from typing import Callable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import giftcards as gc_core
from app.core.auditoria import registrar_auditoria
from app.core.database import SessionLocal
from app.core.email import Adjunto, ErrorDeEnvio, enviar_transaccional
from app.core.permisos import ROL_CUENTA_MAESTRA, ROL_SUPERVISOR
from app.core.templates import pesos_enteros, templates
from app.core.utils import ahora_db, enmascarar_email
from app.models.gift_card import EstadoEnvioMail, GiftCard, GiftCardEnvio
from app.models.rol import Rol
from app.models.turno import Notificacion, TipoNotificacion
from app.models.usuario import Usuario
from app.reports.giftcard_pdf import generar_pdf_giftcard
from app.services import configuracion as servicio_configuracion

logger = logging.getLogger(__name__)

MAX_INTENTOS = 5
ESPERA_REINTENTO = timedelta(minutes=2)
INTERVALO_REINTENTOS_SEGUNDOS = 300


def url_detalle(gc: GiftCard) -> str:
    return f"/gift-cards?id={gc.id}"


# ============================================================================
# ENVÍO
# ============================================================================


def _armar(db: Session, envio: GiftCardEnvio) -> tuple[str, str, str, list[Adjunto], str]:
    gc, credencial = envio.gift_card, envio.credencial
    marca = gc_core.marca(servicio_configuracion.letra_empresa(db))
    pdf = generar_pdf_giftcard(
        marca.letra, gc, credencial, gc_core.descifrar_clave(credencial.clave_cifrada)
    )
    html = templates.get_template("emails/giftcard.html").render(marca=marca, gc=gc)
    texto = (
        f"Te enviamos una gift card de {marca.nombre} por {pesos_enteros(gc.valor)}, "
        f"válida hasta el {gc.fecha_vencimiento:%d/%m/%Y}.\n\n"
        "Adjuntamos tu gift card en PDF. Guardá la clave: sin ella no se puede usar.\n\n"
        f"Nuestros locales: {marca.url_sucursales}\n"
    )
    adjunto = Adjunto(f"giftcard-{marca.prefijo}-{gc_core.ultimos(credencial.codigo)}.pdf", pdf)
    return f"Tu gift card de {marca.nombre}", html, texto, [adjunto], marca.nombre


def enviar_en(db: Session, envio_id: int) -> GiftCardEnvio | None:
    """
    Manda un envío con la sesión dada y deja el resultado (sin commit). Un
    envío ya enviado, entregado o rebotado no se vuelve a mandar.
    """
    envio = db.get(GiftCardEnvio, envio_id)
    if envio is None or envio.estado not in (EstadoEnvioMail.PENDIENTE, EstadoEnvioMail.ERROR):
        return envio
    envio.intentos += 1
    envio.actualizado_en = ahora_db()
    try:
        asunto, html, texto, adjuntos, nombre = _armar(db, envio)
        envio.proveedor_message_id = enviar_transaccional(
            envio.mail_destino, asunto, html, texto, adjuntos, nombre
        )
    except (ErrorDeEnvio, gc_core.ClaveNoConfigurada) as exc:
        envio.estado = EstadoEnvioMail.ERROR
        envio.ultimo_error = str(exc)[:1000]
        logger.warning("No se pudo enviar la gift card (envío %s): %s", envio.id, exc)
        if envio.intentos >= MAX_INTENTOS:
            _notificar(
                db, envio.gift_card, TipoNotificacion.MAIL_ERROR,
                f"No se pudo enviar el mail de una gift card — {enmascarar_email(envio.mail_destino)}",
                "Después de varios intentos el mail no salió. Revisá el mail o reenviá el PDF.",
            )
    else:
        envio.estado = EstadoEnvioMail.ENVIADO
        envio.enviado_en = ahora_db()
        envio.ultimo_error = None
    db.flush()
    return envio


def enviar(envio_id: int, session_factory: Callable[[], Session] | None = None) -> None:
    """Para BackgroundTasks: sesión propia, commit propio, nunca lanza."""
    db = (session_factory or SessionLocal)()
    try:
        enviar_en(db, envio_id)
        db.commit()
    except Exception:  # noqa: BLE001 - un error acá no tiene a quién devolverse
        db.rollback()
        logger.exception("Error inesperado enviando la gift card (envío %s)", envio_id)
    finally:
        db.close()


def pendientes_de_reintento(db: Session) -> list[int]:
    limite = ahora_db() - ESPERA_REINTENTO
    return list(db.execute(
        select(GiftCardEnvio.id)
        .where(
            GiftCardEnvio.estado.in_((EstadoEnvioMail.PENDIENTE, EstadoEnvioMail.ERROR)),
            GiftCardEnvio.intentos < MAX_INTENTOS,
            GiftCardEnvio.actualizado_en <= limite,
        )
        .order_by(GiftCardEnvio.id)
    ).scalars().all())


def reintentar(session_factory: Callable[[], Session] | None = None) -> int:
    """Reintenta los envíos trabados. Devuelve cuántos intentó."""
    db = (session_factory or SessionLocal)()
    try:
        ids = pendientes_de_reintento(db)
    finally:
        db.close()
    for envio_id in ids:
        enviar(envio_id, session_factory)
    return len(ids)


async def tarea_de_reintentos() -> None:
    """Loop del `lifespan`: cada 5 minutos, en un hilo para no frenar el servidor."""
    while True:
        await asyncio.sleep(INTERVALO_REINTENTOS_SEGUNDOS)
        try:
            await asyncio.to_thread(reintentar)
        except Exception:  # noqa: BLE001
            logger.exception("Falló la tarea de reintentos de mails de gift cards")


# ============================================================================
# NOTIFICACIONES Y WEBHOOK
# ============================================================================


def _destinatarios(db: Session, gc: GiftCard) -> list[int]:
    """
    Una vendida: la vendedora que la vendió, las Supervisoras y la Cuenta
    Maestra. Una de regalo: solo la Cuenta Maestra.
    """
    roles = (ROL_CUENTA_MAESTRA,) if gc.es_cortesia else (ROL_CUENTA_MAESTRA, ROL_SUPERVISOR)
    ids = set(db.execute(
        select(Usuario.id).join(Rol, Rol.id == Usuario.rol_id)
        .where(Rol.nombre.in_(roles), Usuario.activo.is_(True))
    ).scalars())
    if not gc.es_cortesia:
        ids.add(gc.usuario_id)
    return sorted(ids)


def _notificar(db: Session, gc: GiftCard, tipo: TipoNotificacion, titulo: str, intro: str) -> None:
    lugar = "Regalo de la empresa" if gc.es_cortesia else (
        gc.punto_de_venta.nombre if gc.punto_de_venta else "")
    cuerpo = (
        f"{intro}\n{lugar} · emitida el {gc.fecha_emision:%d/%m/%Y} · "
        f"{pesos_enteros(gc.valor)}\n"
        "Pedile a la clienta el mail correcto: lo corrige la Supervisora o la Cuenta Maestra."
    )
    momento = ahora_db()
    for usuario_id in _destinatarios(db, gc):
        db.add(Notificacion(
            usuario_id=usuario_id, tipo=tipo, titulo=titulo, cuerpo=cuerpo, leida=False,
            metadata_={"gift_card_id": gc.id, "url": url_detalle(gc)}, created_at=momento,
        ))
    db.flush()


EVENTOS_ENTREGA = {"Delivery"}
EVENTOS_REBOTE = {"Bounce", "SpamComplaint"}


def procesar_webhook(db: Session, evento: dict) -> bool:
    """
    Un evento de Postmark. Devuelve False si no corresponde a ningún envío
    (se loguea y se responde 200 igual: reintentarlo no lo va a encontrar).
    """
    tipo = evento.get("RecordType")
    message_id = evento.get("MessageID")
    if tipo not in EVENTOS_ENTREGA | EVENTOS_REBOTE or not message_id:
        return False
    envio = db.execute(
        select(GiftCardEnvio).where(GiftCardEnvio.proveedor_message_id == str(message_id))
    ).scalars().first()
    if envio is None:
        logger.info("Webhook de mail sin envío conocido: %s %s", tipo, message_id)
        return False

    envio.actualizado_en = ahora_db()
    if tipo in EVENTOS_ENTREGA:
        if envio.estado != EstadoEnvioMail.REBOTADO:
            envio.estado = EstadoEnvioMail.ENTREGADO
        db.flush()
        return True

    envio.estado = EstadoEnvioMail.REBOTADO
    envio.ultimo_error = (evento.get("Description") or evento.get("Details") or tipo)[:1000]
    gc = envio.gift_card
    _notificar(
        db, gc, TipoNotificacion.MAIL_REBOTADO,
        f"Mail de gift card rebotado — {enmascarar_email(envio.mail_destino)}",
        "El mail con la gift card no llegó.",
    )
    registrar_auditoria(
        db, usuario_id=None, accion="gift_card.mail_rebotado", entidad="gift_cards",
        entidad_id=gc.id,
        estado_nuevo={"mail": enmascarar_email(envio.mail_destino), "evento": tipo},
    )
    return True
