"""
Endpoints de "Gestión de la base de datos" (`/api/v1/gestion-bd`).

Exclusivos de la Cuenta Maestra y, además, detrás de una segunda clave
(`CLAVE_GESTION_BD`). Al ingresarla se obtiene un permiso de corta duración
que va en una cookie HttpOnly (navegador) y en la respuesta (clientes de
API, que lo mandan en el header `X-Gestion-BD-Token`).
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permisos import requiere_cuenta_maestra
from app.core.utils import ip_de_request
from app.schemas.gestion_bd import (
    AccesoEstado,
    AccesoOtorgado,
    AccesoSolicitud,
    AnalisisFotos,
    AnalisisFotosSolicitud,
    ResultadoFotos,
    ResultadoImportacion,
)
from app.services import gestion_bd as servicio
from app.services.producto_fotos import TAMANO_MAXIMO as TAMANO_MAXIMO_FOTO
from app.services.roles import ReglaDeNegocio
from config import settings

router = APIRouter(prefix="/gestion-bd", tags=["gestion-bd"])

HEADER_TOKEN = "X-Gestion-BD-Token"
TAMANO_MAXIMO = 10 * 1024 * 1024  # 10 MB
# Imágenes por pedido: el navegador las manda en tandas más chicas.
MAX_FOTOS_POR_TANDA = 50


def _token_de(request: Request) -> str | None:
    # El header primero, como en `get_current_user`: si un cliente lo manda
    # explícito, esa es la credencial que quiere usar.
    return request.headers.get(HEADER_TOKEN) or request.cookies.get(
        settings.GESTION_BD_COOKIE_NAME
    )


def _vencimiento(payload: dict) -> datetime:
    return datetime.fromtimestamp(payload["exp"], tz=settings.TZ)


def requiere_gestion_bd(request: Request, usuario=Depends(requiere_cuenta_maestra)):
    """Cuenta Maestra con el permiso de la segunda clave vigente."""
    if not servicio.configurada():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "La gestión de la base de datos no está configurada en el servidor",
        )
    if servicio.permiso_vigente(_token_de(request), usuario.id) is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Ingresá la clave de gestión de la base de datos"
        )
    return usuario


@router.get("/acceso", response_model=AccesoEstado, summary="Estado del permiso")
def estado(request: Request, usuario=Depends(requiere_cuenta_maestra)):
    payload = servicio.permiso_vigente(_token_de(request), usuario.id)
    return AccesoEstado(
        configurada=servicio.configurada(),
        habilitado=payload is not None and servicio.configurada(),
        expira_en=_vencimiento(payload) if payload else None,
    )


@router.post("/acceso", response_model=AccesoOtorgado, summary="Ingresar la segunda clave")
def ingresar(
    datos: AccesoSolicitud,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_cuenta_maestra),
):
    """
    Audita el intento (`gestion_bd.acceso` o `gestion_bd.acceso_fallido`).
    Con 5 fallidos en 15 minutos responde 429 hasta que vayan venciendo.
    """
    try:
        token = servicio.verificar_clave(db, usuario.id, datos.clave, ip_de_request(request))
    except servicio.NoConfigurada as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except servicio.Bloqueado as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc
    except servicio.ClaveIncorrecta as exc:
        # La auditoría del fallo se confirma igual: es lo que cuenta el bloqueo.
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc

    db.commit()
    response.set_cookie(
        settings.GESTION_BD_COOKIE_NAME,
        token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="strict",
        max_age=settings.GESTION_BD_MINUTOS * 60,
        path="/",
    )
    return AccesoOtorgado(
        token=token, expira_en=_vencimiento(servicio.permiso_vigente(token, usuario.id))
    )


@router.delete("/acceso", status_code=status.HTTP_204_NO_CONTENT, summary="Salir")
def salir(response: Response, _=Depends(requiere_cuenta_maestra)):
    """Borra la cookie del permiso. Un token copiado vale hasta que vence."""
    response.delete_cookie(settings.GESTION_BD_COOKIE_NAME, path="/")


@router.post(
    "/importar/{tipo}", response_model=ResultadoImportacion, summary="Importar desde Excel"
)
async def importar(
    tipo: Literal["proveedores", "categorias", "productos", "stock"],
    request: Request,
    archivo: UploadFile = File(..., description="Archivo .xlsx"),
    db: Session = Depends(get_db),
    usuario=Depends(requiere_gestion_bd),
):
    """
    Todo-o-nada: si alguna fila tiene error no se aplica nada y se devuelve
    la lista de errores con status 200 (es un resultado esperado de la
    validación, como en la importación del dólar).

    - proveedores: columna A nombre, B dólar. Crea los nuevos y actualiza el
      dólar de los existentes (mismo nombre sin mayúsculas ni tildes).
    - categorias: A–E niveles, F cantidad de niveles, G código de orden.
      Crea las ramas que faltan y reutiliza (y reordena) las existentes.
    - productos: A código del sistema viejo (se conserva con ceros a 5:
      31 → 00031), B descripción, C SKU proveedor, D proveedor, E–I rama de
      la categoría, J precio USD, K stock inicial (al CD). Si el código ya
      existe actualiza descripción, SKU proveedor, categoría y precio, sin
      tocar el stock.
    - stock: C código del producto y desde la E un punto de venta por
      columna, con su código en la fila 1 (STC, MPO…). Pisa el stock de
      cada producto en cada uno de esos puntos de venta con un ajuste por la
      diferencia. Saltea, y los informa en `omitidos`, las columnas de
      puntos de venta que no existen, los códigos sin producto, los de stock
      infinito y los productos con variantes.

    La importación corre en un hilo aparte: la de productos puede tardar
    minutos y, hecha acá adentro, frenaría el resto del servidor.
    """
    if not (archivo.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "El archivo tiene que ser .xlsx. Si es un .xls, abrilo en Excel y guardalo como .xlsx",
        )
    contenido = await archivo.read(TAMANO_MAXIMO + 1)
    if len(contenido) > TAMANO_MAXIMO:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "El archivo supera los 10 MB")

    try:
        resultado = await run_in_threadpool(
            servicio.importar, db, usuario, tipo, contenido, ip_de_request(request)
        )
    except ReglaDeNegocio as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    if resultado["errores"]:
        db.rollback()
    else:
        db.commit()
    return resultado


@router.post("/fotos/analizar", response_model=AnalisisFotos, summary="Fotos: cuáles tienen producto")
def analizar_fotos(
    datos: AnalisisFotosSolicitud,
    db: Session = Depends(get_db),
    _usuario=Depends(requiere_gestion_bd),
):
    """
    Recibe solo los nombres de los archivos de la carpeta y devuelve cuáles
    corresponden a un producto (`00031.jpg` → producto `00031`). Así se suben
    únicamente esas.
    """
    return servicio.analizar_fotos(db, datos.nombres)


@router.post("/fotos", response_model=ResultadoFotos, summary="Fotos: importar una tanda")
async def importar_fotos(
    request: Request,
    archivos: list[UploadFile] = File(..., description="Imágenes nombradas con el código del producto"),
    db: Session = Depends(get_db),
    usuario=Depends(requiere_gestion_bd),
):
    """
    Agrega cada imagen como otra foto de su producto (máximo 5). Los
    archivos sin producto se cuentan y se saltean; un archivo con error no
    corta la tanda. La misma imagen importada dos veces no se duplica.
    """
    if len(archivos) > MAX_FOTOS_POR_TANDA:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"Se aceptan hasta {MAX_FOTOS_POR_TANDA} imágenes por pedido",
        )
    # Se lee un byte de más: el service rechaza la que se pasa del máximo
    # sin que haga falta leerla entera.
    leidos = [(a.filename or "", await a.read(TAMANO_MAXIMO_FOTO + 1)) for a in archivos]
    resultado = await run_in_threadpool(
        servicio.importar_fotos, db, usuario, leidos, ip_de_request(request)
    )
    db.commit()
    return resultado
