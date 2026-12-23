"""
Endpoints de remitos.

Los tres pasos del flujo tienen permisos distintos y no es casual: arma y
despacha el que tiene la mercadería (Distribución), confirma el que la
recibe (el local). Que sean el mismo permiso permitiría cerrar el circuito
sin que nadie del otro lado cuente nada.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.device_scope import DeviceScope, get_device_scope
from app.core.permisos import Modulo, Recurso, requiere_permiso
from app.core.utils import ip_de_request
from app.schemas.comunes import RespuestaPaginada
from app.schemas.remitos import (
    RemitoCerrar,
    RemitoRevisar,
    RemitoConfirmar,
    RemitoCrear,
    RemitoResponse,
    RemitoResumen,
)
from app.services import remitos as servicio
from app.services.roles import NoEncontrado, ReglaDeNegocio

router = APIRouter(prefix="/remitos", tags=["remitos"])


def _404(exc):
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


def _409(exc):
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


def _403(exc):
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))


def _resumen(remito) -> RemitoResumen:
    r = RemitoResumen.model_validate(remito)
    r.usuario_envio_nombre = remito.usuario_envio.nombre if remito.usuario_envio else None
    r.usuario_recepcion_nombre = remito.usuario_recepcion.nombre if remito.usuario_recepcion else None
    r.usuario_cierre_nombre = remito.usuario_cierre.nombre if remito.usuario_cierre else None
    _completar_revision(r, remito)
    return r


def _completar_revision(r, remito) -> None:
    """Si está "a revisar" y, si ya se revisó, quién lo hizo."""
    r.a_revisar = remito.estado.value == "con_diferencia" and remito.fecha_revision is None
    r.usuario_revision_nombre = (
        remito.usuario_revision.nombre if remito.usuario_revision else None
    )


def _response(remito) -> RemitoResponse:
    r = RemitoResponse.model_validate(remito)
    r.usuario_envio_nombre = remito.usuario_envio.nombre if remito.usuario_envio else None
    r.usuario_recepcion_nombre = remito.usuario_recepcion.nombre if remito.usuario_recepcion else None
    r.usuario_cierre_nombre = remito.usuario_cierre.nombre if remito.usuario_cierre else None
    _completar_revision(r, remito)
    return r


def _exigir_visible(remito, scope: DeviceScope) -> None:
    """
    Un remito es visible desde sus dos puntas.

    Se controla acá y no en el service porque es una regla de LECTURA: el
    listado ya filtra, pero el detalle se pide por id y sin esto un vendedor
    podría leer el remito de otro local cambiando el número en la URL.
    """
    if scope.permite(remito.punto_venta_origen_id):
        return
    if scope.permite(remito.punto_venta_destino_id):
        return
    scope.exigir(remito.punto_venta_destino_id)


@router.get("", response_model=RespuestaPaginada[RemitoResumen], summary="Listado")
def listar(
    estado: str | None = Query(
        default=None, pattern="^(pendiente|en_camino|confirmado|con_diferencia|cancelado|rechazado|a_revisar)$"
    ),
    punto_venta_origen_id: int | None = Query(default=None),
    punto_venta_destino_id: int | None = Query(default=None),
    desde: datetime | None = Query(default=None),
    hasta: datetime | None = Query(default=None),
    pagina: int = Query(default=1, ge=1),
    tamano: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.STOCK, "ver", movil=True)),
):
    """Filtros del Principio 5, todos resueltos en el backend."""
    filas, total = servicio.listar_remitos(
        db,
        scope,
        estado=estado,
        punto_venta_origen_id=punto_venta_origen_id,
        punto_venta_destino_id=punto_venta_destino_id,
        desde=desde,
        hasta=hasta,
        pagina=pagina,
        tamano=tamano,
    )
    return RespuestaPaginada[RemitoResumen](
        total=total, pagina=pagina, tamano=tamano,
        resultados=[_resumen(r) for r in filas],
    )


@router.post(
    "",
    response_model=RemitoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Armar un envío",
)
def crear(
    datos: RemitoCrear,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.STOCK, "crear", movil=True)),
):
    """
    Crea el remito en `pendiente` y descuenta el stock del origen en el acto.
    """
    try:
        remito = servicio.crear_remito(
            db,
            autor,
            scope,
            punto_venta_origen_id=datos.punto_venta_origen_id,
            punto_venta_destino_id=datos.punto_venta_destino_id,
            items=[i.model_dump() for i in datos.items],
            notas=datos.notas,
            ip_origen=ip_de_request(request),
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    return _response(servicio.obtener_remito(db, remito.id))


@router.get("/{remito_id}", response_model=RemitoResponse, summary="Detalle con ítems")
def detalle(
    remito_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.STOCK, "ver", movil=True)),
):
    try:
        remito = servicio.obtener_remito(db, remito_id)
    except NoEncontrado as exc:
        raise _404(exc) from exc

    _exigir_visible(remito, scope)
    return _response(remito)


@router.patch(
    "/{remito_id}/despachar",
    response_model=RemitoResponse,
    summary="Confirmar el despacho y generar el PDF",
)
def despachar(
    remito_id: int,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.STOCK, "crear", movil=True)),
):
    """
    No mueve stock: ya se descontó al armar el envío. Lo que agrega es el PDF
    que viaja con la mercadería.
    """
    try:
        servicio.despachar(db, autor, scope, remito_id, ip_origen=ip_de_request(request))
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    return _response(servicio.obtener_remito(db, remito_id))


@router.patch(
    "/{remito_id}/confirmar",
    response_model=RemitoResponse,
    summary="Confirmar la recepción",
)
def confirmar(
    remito_id: int,
    datos: RemitoConfirmar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(
        requiere_permiso(Modulo.STOCK, "editar", Recurso.STOCK_REMITO_RECEPCION, movil=True)
    ),
):
    """
    El local cuenta lo que llegó y el stock entra a destino.

    Pide el número del remito —el impreso en el papel que viaja con la
    carga—: si no coincide, 403. Es la prueba de que la mercadería está ahí.
    """
    try:
        servicio.confirmar_recepcion(
            db,
            autor,
            scope,
            remito_id,
            numero_confirmacion=datos.numero_confirmacion,
            recibidos={i.variante_id: i.cantidad_recibida for i in datos.items},
            notas=datos.notas,
            ip_origen=ip_de_request(request),
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except servicio.CodigoIncorrecto as exc:
        raise _403(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    return _response(servicio.obtener_remito(db, remito_id))


@router.patch(
    "/{remito_id}/cancelar",
    response_model=RemitoResponse,
    summary="Cancelar un envío que todavía no se recibió",
)
def cancelar(
    remito_id: int,
    datos: RemitoCerrar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.STOCK, "crear", movil=True)),
):
    """
    Lo cancela el ORIGEN (el que lo armó), pendiente o en camino: el stock
    vuelve al origen y queda quién, cuándo y por qué.
    """
    return _cerrar(db, remito_id, lambda: servicio.cancelar(
        db, autor, scope, remito_id, motivo=datos.motivo, ip_origen=ip_de_request(request)
    ))


@router.patch(
    "/{remito_id}/rechazar",
    response_model=RemitoResponse,
    summary="El depósito rechaza el envío de un local",
)
def rechazar(
    remito_id: int,
    datos: RemitoCerrar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(
        requiere_permiso(Modulo.STOCK, "editar", Recurso.STOCK_REMITO_RECEPCION, movil=True)
    ),
):
    """
    Lo rechaza el DESTINO (el depósito), solo si ya se despachó: el stock
    vuelve al local y queda quién, cuándo y por qué.
    """
    return _cerrar(db, remito_id, lambda: servicio.rechazar(
        db, autor, scope, remito_id, motivo=datos.motivo, ip_origen=ip_de_request(request)
    ))


@router.patch(
    "/{remito_id}/revisar",
    response_model=RemitoResponse,
    summary="Marcar revisado un remito recibido con diferencia",
)
def revisar(
    remito_id: int,
    datos: RemitoRevisar,
    request: Request,
    db: Session = Depends(get_db),
    autor=Depends(requiere_permiso(Modulo.STOCK, "editar", Recurso.STOCK_REMITO_REVISAR)),
):
    """
    El stock central deja la nota de qué pasó con la diferencia, y el remito
    deja de figurar "a revisar". No mueve stock.
    """
    return _cerrar(db, remito_id, lambda: servicio.revisar_diferencia(
        db, autor, remito_id, nota=datos.nota, ip_origen=ip_de_request(request)
    ))


def _cerrar(db: Session, remito_id: int, accion) -> RemitoResponse:
    try:
        accion()
    except NoEncontrado as exc:
        db.rollback()
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc
    db.commit()
    return _response(servicio.obtener_remito(db, remito_id))


@router.get(
    "/{remito_id}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
    summary="Descargar o reimprimir el PDF",
)
def pdf(
    remito_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.STOCK, "ver", movil=True)),
):
    """
    El PDF del remito, armado en el momento con los datos de la base (ver
    `reports/remito_pdf.py`): sirve igual para un remito de hace meses o de
    antes del último deploy, sin depender de un archivo en el disco.

    Respeta el permiso y el aislamiento por dispositivo: un remito de otro
    local no se descarga.
    """
    try:
        remito = servicio.obtener_remito(db, remito_id)
    except NoEncontrado as exc:
        raise _404(exc) from exc

    _exigir_visible(remito, scope)

    if not remito.pdf_url:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"El remito {remito.numero} todavía no se despachó: no tiene PDF",
        )

    from app.reports.remito_pdf import pdf_del_remito

    return Response(
        content=pdf_del_remito(db, remito),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{remito.numero}.pdf"'},
    )
