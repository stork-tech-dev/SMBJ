"""
Endpoints de gift cards virtuales (`/api/v1/gift-cards`) y su configuración
(`/api/v1/configuracion/gift-cards`).

La venta va por `/ventas/gift-card` y el canje por `/cambios` (tipo
`gift_card_virtual`). Acá: el escáner, la emisión de regalo, el listado y la
administración. Ninguna respuesta lleva la clave, ni el código completo.
"""

from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.core import giftcards as gc_core
from app.core.database import get_db
from app.core.device_deps import get_active_device
from app.core.device_scope import DeviceScope, get_device_scope
from app.core.permisos import Modulo, Recurso, requiere_cuenta_maestra, requiere_permiso
from app.core.utils import enmascarar_email, ip_de_request
from app.models.gift_card import GiftCard, OrigenGiftCard
from app.schemas.comunes import MensajeResponse, RespuestaPaginada
from app.schemas.gift_cards import (
    AnularGiftCardRequest,
    ConfigGiftCards,
    CortesiaRequest,
    EnvioResponse,
    GiftCardDetalle,
    GiftCardResumen,
    HistorialItem,
    InterpretarRequest,
    InterpretarResponse,
    MailNuevoRequest,
)
from app.services import configuracion as servicio_configuracion
from app.services import gift_cards as servicio
from app.services import giftcard_mail
from app.services.roles import NoEncontrado, ReglaDeNegocio

router = APIRouter(prefix="/gift-cards", tags=["gift-cards"])
config_router = APIRouter(prefix="/configuracion/gift-cards", tags=["configuracion"])

ESTADOS = ("pendiente", "activa", "usada", "vencida", "anulada")


def _http(exc: Exception) -> HTTPException:
    """Errores del service → HTTP. Se usa también en el canje (cambios)."""
    if isinstance(exc, NoEncontrado):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    if isinstance(exc, (servicio.SinPermiso, servicio.ClaveIncorrecta)):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(exc))
    if isinstance(exc, servicio.DemasiadosIntentos):
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc))
    if isinstance(exc, servicio.NoConfigurada):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


ERRORES = (
    NoEncontrado, ReglaDeNegocio, servicio.SinPermiso, servicio.ClaveIncorrecta,
    servicio.DemasiadosIntentos, servicio.NoConfigurada,
)


def resumen(gc: GiftCard, administra: bool) -> dict:
    vigente = gc.credencial_vigente
    ultimo = gc.ultimo_envio
    return {
        "id": gc.id,
        "origen": gc.origen.value,
        "venta_id": gc.venta_id,
        "venta_numero": gc.venta.numero if gc.venta else None,
        "punto_de_venta_id": gc.punto_de_venta_id,
        "punto_de_venta": gc.punto_de_venta.nombre if gc.punto_de_venta else None,
        "usuario_id": gc.usuario_id,
        "usuario": gc.usuario.nombre,
        "motivo_emision": gc.motivo_emision,
        "valor": gc.valor,
        "precio_final": gc.precio_final,
        "mail": gc.mail_comprador if administra else enmascarar_email(gc.mail_comprador),
        "estado": gc.estado_efectivo,
        "fecha_emision": gc.fecha_emision,
        "fecha_vencimiento": gc.fecha_vencimiento,
        "fecha_uso": gc.fecha_uso,
        "punto_de_venta_uso": gc.punto_de_venta_uso.nombre if gc.punto_de_venta_uso else None,
        "fecha_anulacion": gc.fecha_anulacion,
        "motivo_anulacion": gc.motivo_anulacion,
        "ultimo_envio": ultimo.estado.value if ultimo else None,
        "codigo_ultimos": gc_core.ultimos(vigente.codigo) if administra and vigente else None,
        "created_at": gc.created_at,
    }


def _detalle(db: Session, gc: GiftCard, administra: bool) -> GiftCardDetalle:
    return GiftCardDetalle(
        **resumen(gc, administra),
        cambio_uso_id=gc.cambio_uso_id,
        envios=[
            EnvioResponse(
                id=e.id, motivo=e.motivo.value,
                mail=e.mail_destino if administra else enmascarar_email(e.mail_destino),
                estado=e.estado.value, intentos=e.intentos,
                # El error del proveedor puede traer el mail completo.
                ultimo_error=e.ultimo_error if administra else None,
                created_at=e.created_at, enviado_en=e.enviado_en,
            )
            for e in gc.envios
        ],
        historial=[
            HistorialItem(timestamp=a.timestamp, accion=a.accion, usuario=nombre)
            for a, nombre in servicio.historial(db, gc)
        ],
    )


# ============================================================================
# ESCÁNER Y EMISIÓN
# ============================================================================


@router.post("/interpretar", response_model=InterpretarResponse, summary="¿Qué se escaneó?")
def interpretar(
    datos: InterpretarRequest,
    db: Session = Depends(get_db),
    _dispositivo=Depends(get_active_device),
    _=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Distingue gift card, QR de sucursales, etiqueta de producto y gift card
    de la otra empresa. No informa el estado: para eso hace falta la clave.
    """
    resultado = servicio.interpretar(db, datos.lectura)
    return InterpretarResponse(
        tipo=resultado["tipo"], valido=resultado["valido"], mensaje=resultado["mensaje"]
    )


@router.post(
    "/cortesia",
    response_model=GiftCardDetalle,
    status_code=status.HTTP_201_CREATED,
    summary="Emitir una gift card de regalo",
)
def emitir_cortesia(
    datos: CortesiaRequest,
    request: Request,
    tareas: BackgroundTasks,
    db: Session = Depends(get_db),
    autor=Depends(requiere_cuenta_maestra),
):
    """
    Regalo de la empresa: sin venta, sin cobro, sin arqueo y sin puntos. Se
    manda ya al mail indicado.
    """
    try:
        gc, envio = servicio.emitir_cortesia(
            db, autor, datos.monto, datos.mail, datos.motivo, ip_origen=ip_de_request(request)
        )
    except ERRORES as exc:
        db.rollback()
        raise _http(exc) from exc
    db.commit()
    tareas.add_task(giftcard_mail.enviar, envio.id)
    db.refresh(gc)
    return _detalle(db, gc, administra=True)


# ============================================================================
# LISTADO Y DETALLE
# ============================================================================


@router.get("", response_model=RespuestaPaginada[GiftCardResumen], summary="Listado")
def listar(
    origen: OrigenGiftCard | None = Query(default=None),
    estado: str | None = Query(default=None, pattern=f"^({'|'.join(ESTADOS)})$"),
    punto_de_venta_id: int | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    mail: str | None = Query(default=None, max_length=255),
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    pagina: int = Query(default=1, ge=1),
    tamano: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    usuario=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    """
    Vendidas y de regalo. El mail va enmascarado salvo para quien administra
    gift cards (y solo ellos ven los últimos 4 del código).
    """
    administra = servicio.puede_administrar(db, usuario)
    filas, total = servicio.listar(
        db, scope, origen=origen, estado=estado, punto_de_venta_id=punto_de_venta_id,
        usuario_id=usuario_id, mail=mail, mail_exacto=not administra,
        desde=desde, hasta=hasta, pagina=pagina, tamano=tamano,
    )
    return RespuestaPaginada[GiftCardResumen](
        total=total, pagina=pagina, tamano=tamano,
        resultados=[GiftCardResumen(**resumen(gc, administra)) for gc in filas],
    )


@router.get("/{gift_card_id}", response_model=GiftCardDetalle, summary="Detalle")
def detalle(
    gift_card_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    usuario=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    try:
        gc = servicio.detalle(db, gift_card_id, scope)
    except NoEncontrado as exc:
        raise _http(exc) from exc
    return _detalle(db, gc, servicio.puede_administrar(db, usuario))


# ============================================================================
# ADMINISTRACIÓN
# ============================================================================

_ADMINISTRAR = requiere_permiso(Modulo.VENTAS, "editar", Recurso.GIFTCARD_ADMINISTRAR)


@router.post(
    "/{gift_card_id}/reenviar",
    response_model=MensajeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Reenviar el mismo PDF",
)
def reenviar(
    gift_card_id: int,
    request: Request,
    tareas: BackgroundTasks,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(_ADMINISTRAR),
):
    try:
        gc = servicio.detalle(db, gift_card_id, scope)
        envio = servicio.reenviar(db, autor, gc, ip_origen=ip_de_request(request))
    except ERRORES as exc:
        db.rollback()
        raise _http(exc) from exc
    db.commit()
    tareas.add_task(giftcard_mail.enviar, envio.id)
    return MensajeResponse(mensaje=f"Se reenvía el PDF a {enmascarar_email(gc.mail_comprador)}")


@router.patch(
    "/{gift_card_id}/mail",
    response_model=MensajeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Corregir el mail (PDF nuevo)",
)
def corregir_mail(
    gift_card_id: int,
    datos: MailNuevoRequest,
    request: Request,
    tareas: BackgroundTasks,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(_ADMINISTRAR),
):
    """Código y clave nuevos al mail correcto: el PDF anterior deja de servir."""
    try:
        gc = servicio.detalle(db, gift_card_id, scope)
        envio = servicio.corregir_mail(db, autor, gc, datos.mail_nuevo, ip_origen=ip_de_request(request))
    except ERRORES as exc:
        db.rollback()
        raise _http(exc) from exc
    db.commit()
    tareas.add_task(giftcard_mail.enviar, envio.id)
    return MensajeResponse(mensaje=f"Se envía un PDF nuevo a {enmascarar_email(gc.mail_comprador)}")


@router.patch("/{gift_card_id}/anular", response_model=GiftCardDetalle, summary="Anular")
def anular(
    gift_card_id: int,
    datos: AnularGiftCardRequest,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(_ADMINISTRAR),
):
    """
    Una vendida anula su venta (revierte puntos); una de regalo, solo la
    Cuenta Maestra. El PDF deja de servir en el acto.
    """
    try:
        gc = servicio.detalle(db, gift_card_id, scope)
        servicio.anular(db, autor, gc, datos.motivo, ip_origen=ip_de_request(request))
    except ERRORES as exc:
        db.rollback()
        raise _http(exc) from exc
    db.commit()
    db.refresh(gc)
    return _detalle(db, gc, administra=True)


# ============================================================================
# CONFIGURACIÓN
# ============================================================================


def _config(db: Session) -> ConfigGiftCards:
    c = servicio_configuracion.config_gift_cards(db)
    return ConfigGiftCards(
        meses_vencimiento=c["giftcard_meses_vencimiento"],
        monto_minimo=c["giftcard_monto_minimo"],
        monto_maximo=c["giftcard_monto_maximo"],
        fisica_habilitada=c["giftcard_fisica_habilitada"],
        fisica_valor=c["giftcard_fisica_valor"],
        plataforma_habilitada=c["giftcard_plataforma_habilitada"],
    )


@config_router.get("", response_model=ConfigGiftCards, summary="Configuración de gift cards")
def ver_config(
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.CONFIGURACION, "ver")),
):
    return _config(db)


@config_router.put("", response_model=ConfigGiftCards, summary="Guardar la configuración")
def guardar_config(
    datos: ConfigGiftCards,
    request: Request,
    db: Session = Depends(get_db),
    autor=Depends(requiere_cuenta_maestra),
):
    """Cambiar el plazo afecta solo a las gift cards que se emitan después."""
    try:
        servicio_configuracion.actualizar_config_gift_cards(
            db, autor.id,
            {
                "giftcard_meses_vencimiento": datos.meses_vencimiento,
                "giftcard_monto_minimo": datos.monto_minimo,
                "giftcard_monto_maximo": datos.monto_maximo,
                "giftcard_fisica_habilitada": datos.fisica_habilitada,
                "giftcard_fisica_valor": datos.fisica_valor,
                "giftcard_plataforma_habilitada": datos.plataforma_habilitada,
            },
            ip_origen=ip_de_request(request),
        )
    except (NoEncontrado, ReglaDeNegocio) as exc:
        db.rollback()
        raise _http(exc) from exc
    db.commit()
    return _config(db)
