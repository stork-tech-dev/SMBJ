"""
Envío de emails.

- `enviar_email`: texto plano por SMTP (recuperación de contraseña).
- `enviar_transaccional`: HTML con adjuntos (gift cards), por Postmark —que
  informa entregas y rebotes por webhook— o por SMTP (solo desarrollo: no
  avisa rebotes).

Si el proveedor no está configurado (caso normal en desarrollo), el mensaje
se escribe en el log en lugar de enviarse: los flujos se pueden probar
enteros sin servidor de correo.
"""

import base64
import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from config import settings

logger = logging.getLogger(__name__)


def smtp_configurado() -> bool:
    """True si hay servidor SMTP definido en el entorno."""
    return bool(settings.SMTP_HOST)


def enviar_email(destinatario: str, asunto: str, cuerpo: str) -> bool:
    """
    Envía un email de texto plano.

    Returns:
        True si se envió, False si solo se registró en el log.
    """
    if not smtp_configurado():
        logger.warning(
            "SMTP no configurado. Email NO enviado:\n"
            "  Para: %s\n  Asunto: %s\n  Cuerpo:\n%s",
            destinatario,
            asunto,
            cuerpo,
        )
        return False

    mensaje = EmailMessage()
    mensaje["From"] = settings.SMTP_FROM
    mensaje["To"] = destinatario
    mensaje["Subject"] = asunto
    mensaje.set_content(cuerpo)

    assert settings.SMTP_HOST, "SMTP_HOST no está configurado"
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as servidor:
        if settings.SMTP_TLS:
            servidor.starttls()
        if settings.SMTP_USER:
            servidor.login(settings.SMTP_USER, settings.SMTP_PASSWORD or "")
        servidor.send_message(mensaje)

    logger.info("Email enviado a %s: %s", destinatario, asunto)
    return True


def enviar_reset_password(destinatario: str, nombre: str, token: str) -> bool:
    """Email de recuperación de contraseña con el link de reseteo."""
    url = f"{settings.APP_URL}/reset-password?token={token}"
    cuerpo = (
        f"Hola {nombre}:\n\n"
        f"Recibimos un pedido para restablecer tu contraseña de {settings.APP_NAME}.\n\n"
        f"Entrá a este link para definir una nueva (vence en 30 minutos):\n{url}\n\n"
        "Si no pediste esto, ignorá el mensaje: tu contraseña sigue igual.\n"
    )
    return enviar_email(destinatario, f"{settings.APP_NAME} — Restablecer contraseña", cuerpo)


# ============================================================================
# TRANSACCIONALES (gift cards)
# ============================================================================

POSTMARK_URL = "https://api.postmarkapp.com/email"


@dataclass(frozen=True)
class Adjunto:
    nombre: str
    contenido: bytes
    tipo: str = "application/pdf"


class ErrorDeEnvio(RuntimeError):
    """El proveedor rechazó el mail o no respondió."""


def proveedor_transaccional() -> str:
    """'postmark', 'smtp' o 'log' (nada configurado: solo se registra)."""
    if settings.EMAIL_PROVEEDOR == "postmark" and settings.POSTMARK_SERVER_TOKEN:
        return "postmark"
    if settings.EMAIL_PROVEEDOR == "smtp" and smtp_configurado():
        return "smtp"
    return "log"


def enviar_transaccional(
    destinatario: str,
    asunto: str,
    html: str,
    texto: str,
    adjuntos: list[Adjunto],
    nombre_remitente: str,
    remitente: str | None = None,
) -> str | None:
    """
    Manda un mail HTML con adjuntos. Devuelve el id que le dio el proveedor
    (con Postmark, el que después llega en el webhook), o None si solo se
    registró en el log. Lanza `ErrorDeEnvio` si el proveedor lo rechaza.
    """
    remitente = remitente or settings.GIFTCARD_MAIL_FROM
    proveedor = proveedor_transaccional()

    if proveedor == "postmark":
        import httpx

        try:
            respuesta = httpx.post(
                POSTMARK_URL,
                headers={
                    "Accept": "application/json",
                    "X-Postmark-Server-Token": settings.POSTMARK_SERVER_TOKEN or "",
                },
                json={
                    "From": formataddr((nombre_remitente, remitente)),
                    "To": destinatario,
                    "Subject": asunto,
                    "HtmlBody": html,
                    "TextBody": texto,
                    "MessageStream": "outbound",
                    "Attachments": [
                        {
                            "Name": a.nombre,
                            "Content": base64.b64encode(a.contenido).decode(),
                            "ContentType": a.tipo,
                        }
                        for a in adjuntos
                    ],
                },
                timeout=20,
            )
        except httpx.HTTPError as exc:
            raise ErrorDeEnvio(f"Postmark no respondió: {exc}") from exc
        if respuesta.status_code != 200:
            raise ErrorDeEnvio(f"Postmark rechazó el mail ({respuesta.status_code}): {respuesta.text[:300]}")
        return respuesta.json().get("MessageID")

    if proveedor == "smtp":
        mensaje = EmailMessage()
        mensaje["From"] = formataddr((nombre_remitente, remitente))
        mensaje["To"] = destinatario
        mensaje["Subject"] = asunto
        mensaje["Message-ID"] = make_msgid()
        mensaje.set_content(texto)
        mensaje.add_alternative(html, subtype="html")
        for a in adjuntos:
            principal, secundario = a.tipo.split("/", 1)
            mensaje.add_attachment(a.contenido, maintype=principal, subtype=secundario, filename=a.nombre)
        try:
            assert settings.SMTP_HOST
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as servidor:
                if settings.SMTP_TLS:
                    servidor.starttls()
                if settings.SMTP_USER:
                    servidor.login(settings.SMTP_USER, settings.SMTP_PASSWORD or "")
                servidor.send_message(mensaje)
        except (OSError, smtplib.SMTPException) as exc:
            raise ErrorDeEnvio(f"El servidor SMTP rechazó el mail: {exc}") from exc
        return mensaje["Message-ID"].strip("<>")[:100]

    logger.warning(
        "Proveedor de mail no configurado. Email NO enviado:\n  Para: %s\n  Asunto: %s\n"
        "  Adjuntos: %s\n%s",
        destinatario, asunto, ", ".join(f"{a.nombre} ({len(a.contenido)} bytes)" for a in adjuntos),
        texto,
    )
    return None
