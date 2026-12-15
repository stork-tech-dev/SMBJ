"""
Endpoints de Reportes de Gift Cards (`/api/v1/reportes/gift-cards/{slug}`).

Piden REPORTES ver. Filtran por rango (`fecha_desde`/`fecha_hasta`, del
inicio del mes a hoy por defecto; "sin usar" no lleva rango: es a hoy), local,
vendedora, estado y origen donde aplica. Cada uno tiene su `/exportar`.
"""

from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.filtros import rango_de_fechas
from app.core.permisos import Modulo, requiere_permiso
from app.reports import reportes_gift_cards_excel as excel
from app.reports.tabla_excel import respuesta_xlsx
from app.schemas import reportes_gift_cards as esquemas
from app.services import gift_cards as servicio_gc
from app.services import reportes_gift_cards as servicio
from app.services import stock as servicio_stock

router = APIRouter(prefix="/reportes/gift-cards", tags=["reportes-gift-cards"])

_ESTADOS = "^(" + "|".join(servicio.ESTADOS) + ")$"
_ORIGENES = "^(venta|cortesia)$"
_PERMISO = requiere_permiso(Modulo.REPORTES, "ver")


def _opciones(db: Session) -> dict:
    return {
        "opciones_locales": servicio_stock.opciones_locales(db),
        "opciones_usuarios": [{"id": u.id, "nombre": u.nombre} for u in servicio.opciones_usuarios(db)],
    }


def _movimientos(db, rango, punto_de_venta_id, usuario_id, estado, origen):
    return servicio.movimientos(db, *rango, punto_de_venta_id, usuario_id, estado, origen)


@router.get("/movimientos", response_model=esquemas.ReporteEmitidas, summary="Gift cards emitidas")
def movimientos(
    rango: tuple[date, date] = Depends(rango_de_fechas),
    punto_de_venta_id: int | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    estado: str | None = Query(default=None, pattern=_ESTADOS),
    origen: str | None = Query(default=None, pattern=_ORIGENES),
    db: Session = Depends(get_db),
    _=Depends(_PERMISO),
):
    """Vendidas y de regalo, con valor, cobrado y estado; subtotales por estado y origen."""
    return {**_movimientos(db, rango, punto_de_venta_id, usuario_id, estado, origen), **_opciones(db)}


@router.get("/movimientos/exportar", response_class=Response, summary="Exportar: emitidas")
def movimientos_exportar(
    rango: tuple[date, date] = Depends(rango_de_fechas),
    punto_de_venta_id: int | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    estado: str | None = Query(default=None, pattern=_ESTADOS),
    origen: str | None = Query(default=None, pattern=_ORIGENES),
    db: Session = Depends(get_db),
    _=Depends(_PERMISO),
):
    datos = _movimientos(db, rango, punto_de_venta_id, usuario_id, estado, origen)
    return respuesta_xlsx(excel.xls_movimientos(datos), "gift-cards-emitidas")


@router.get("/pendientes", response_model=esquemas.ReportePendientes, summary="Gift cards sin usar")
def pendientes(
    punto_de_venta_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(_PERMISO),
):
    """Activas y sin vencer a hoy: lo que todavía se debe, por mes de vencimiento."""
    return {**servicio.pendientes(db, punto_de_venta_id), **_opciones(db)}


@router.get("/pendientes/exportar", response_class=Response, summary="Exportar: sin usar")
def pendientes_exportar(
    punto_de_venta_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(_PERMISO),
):
    return respuesta_xlsx(excel.xls_pendientes(servicio.pendientes(db, punto_de_venta_id)),
                          "gift-cards-sin-usar")


@router.get("/claves-fallidas", response_model=esquemas.ReporteClavesFallidas,
            summary="Claves mal puestas")
def claves_fallidas(
    rango: tuple[date, date] = Depends(rango_de_fechas),
    punto_de_venta_id: int | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(_PERMISO),
):
    return {**servicio.claves_fallidas(db, *rango, punto_de_venta_id, usuario_id), **_opciones(db)}


@router.get("/claves-fallidas/exportar", response_class=Response, summary="Exportar: claves")
def claves_fallidas_exportar(
    rango: tuple[date, date] = Depends(rango_de_fechas),
    punto_de_venta_id: int | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(_PERMISO),
):
    datos = servicio.claves_fallidas(db, *rango, punto_de_venta_id, usuario_id)
    return respuesta_xlsx(excel.xls_claves_fallidas(datos), "gift-cards-claves-mal-puestas")


@router.get("/mails-repetidos", response_model=esquemas.ReporteMailsRepetidos,
            summary="Mails repetidos")
def mails_repetidos(
    rango: tuple[date, date] = Depends(rango_de_fechas),
    db: Session = Depends(get_db),
    usuario=Depends(_PERMISO),
):
    """El mail va enmascarado salvo para quien administra gift cards."""
    enmascarar = not servicio_gc.puede_administrar(db, usuario)
    return {**servicio.mails_repetidos(db, *rango, enmascarar), **_opciones(db)}


@router.get("/mails-repetidos/exportar", response_class=Response, summary="Exportar: mails")
def mails_repetidos_exportar(
    rango: tuple[date, date] = Depends(rango_de_fechas),
    db: Session = Depends(get_db),
    usuario=Depends(_PERMISO),
):
    enmascarar = not servicio_gc.puede_administrar(db, usuario)
    return respuesta_xlsx(excel.xls_mails_repetidos(servicio.mails_repetidos(db, *rango, enmascarar)),
                          "gift-cards-mails-repetidos")
