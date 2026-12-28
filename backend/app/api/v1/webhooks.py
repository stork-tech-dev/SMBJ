"""
Webhooks de servicios externos (`/api/v1/webhooks`). Sin sesión de usuario:
los autentica un secreto en el header `X-Webhook-Token`, comparado en tiempo
constante. En un header y no en la URL: las URLs quedan en los logs del
servidor, del proxy y de la plataforma, y quien los lea tendría el secreto.
Fuera de la documentación (`include_in_schema=False`).
"""

import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.comunes import MensajeResponse
from app.services import giftcard_mail
from config import settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"], include_in_schema=False)


@router.post("/email", response_model=MensajeResponse)
async def email(
    request: Request,
    x_webhook_token: str = Header(default=""),
    db: Session = Depends(get_db),
):
    """
    Entregas y rebotes de Postmark (Delivery / Bounce / SpamComplaint). Con
    el token mal (o sin configurar) responde 404, como si no existiera.
    Un evento válido siempre recibe 200, aunque no se encuentre su envío:
    reintentarlo no lo va a encontrar.
    """
    esperado = settings.EMAIL_WEBHOOK_TOKEN or ""
    if not esperado or not hmac.compare_digest(x_webhook_token.encode(), esperado.encode()):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    try:
        evento = await request.json()
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "JSON inválido") from exc
    if not isinstance(evento, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Evento inválido")
    procesado = giftcard_mail.procesar_webhook(db, evento)
    db.commit()
    return MensajeResponse(mensaje="procesado" if procesado else "ignorado")
