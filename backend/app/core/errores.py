"""
Errores de la API en castellano, para cualquier cliente.

FastAPI y Starlette responden por defecto en inglés y, en un 422, con una
LISTA en `detail` ("Input should be greater than 0", "Field required"). Las
pantallas que hacían `new Error(err.detail || …)` mostraban "[object Object]".
Acá se traduce todo a un texto en `detail` (siempre un string) y, aparte, la
lista de errores por campo en `errores`.

Los manejadores se registran en `main.py` con `registrar_manejadores(app)` y
solo cambian las rutas de la API: las páginas HTML siguen con el manejo de
siempre.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from config import settings

log = logging.getLogger(__name__)

MENSAJE_ERROR_INESPERADO = (
    "Ocurrió un error inesperado en el servidor. Probá de nuevo; si sigue "
    "pasando, avisá a soporte."
)

# Los `detail` que pone Starlette por defecto (en inglés), por código.
_DETALLES_POR_DEFECTO = {
    404: ("Not Found", "No existe esa dirección de la API"),
    405: ("Method Not Allowed", "Esa operación no está permitida acá"),
}


def _clave(loc) -> str:
    """El nombre técnico del campo: el último tramo de `loc` que no es un índice."""
    for parte in reversed(list(loc or [])):
        if isinstance(parte, str) and parte not in ("body", "query", "path", "header", "cookie"):
            return parte
    return ""


def _mensaje(error: dict) -> str:
    """El problema de un campo, en castellano, según el `type` de Pydantic."""
    tipo = error.get("type", "")
    ctx = error.get("ctx") or {}
    if tipo == "missing":
        return "es obligatorio"
    if tipo in ("greater_than", "greater_than_equal", "less_than", "less_than_equal"):
        texto = {
            "greater_than": "mayor a", "greater_than_equal": "mayor o igual a",
            "less_than": "menor a", "less_than_equal": "menor o igual a",
        }[tipo]
        limite = next(iter(ctx.values()), "")
        return f"tiene que ser {texto} {limite}".strip()
    if tipo == "string_too_short":
        n = ctx.get("min_length", 1)
        return "no puede quedar vacío" if n == 1 else f"tiene que tener al menos {n} caracteres"
    if tipo == "string_too_long":
        return f"tiene que tener como mucho {ctx.get('max_length')} caracteres"
    if tipo == "too_short":
        return f"tiene que tener al menos {ctx.get('min_length')} elementos"
    if tipo == "too_long":
        return f"tiene que tener como mucho {ctx.get('max_length')} elementos"
    if tipo in ("int_parsing", "int_type", "int_from_float"):
        return "tiene que ser un número entero"
    if tipo in ("decimal_parsing", "decimal_type", "float_parsing", "float_type",
                "decimal_max_places", "decimal_max_digits", "decimal_whole_digits"):
        if tipo == "decimal_max_places":
            return f"no puede tener más de {ctx.get('decimal_places')} decimales"
        return "tiene que ser un número"
    if tipo in ("bool_parsing", "bool_type"):
        return "tiene que ser sí o no"
    if tipo.startswith("date") or tipo.startswith("datetime") or tipo.startswith("time"):
        return "tiene que ser una fecha válida"
    if tipo in ("literal_error", "enum"):
        return "no es una opción válida"
    if tipo == "string_pattern_mismatch":
        return "no tiene el formato esperado"
    if tipo in ("string_type", "list_type", "dict_type", "model_type", "model_attributes_type"):
        return "no tiene el tipo de dato esperado"
    if tipo == "value_error":
        # El texto del validador propio (ya en castellano), sin el prefijo.
        return str(error.get("msg", "")).removeprefix("Value error, ") or "no es válido"
    return "no es válido"


def traducir_validacion(errores: list[dict]) -> list[dict]:
    """
    Cada error de Pydantic como `{clave, campo, mensaje}` en castellano:
    `clave` es el nombre técnico (para marcar el campo en el formulario) y
    `campo` el legible ("valor nuevo").
    """
    traducidos = []
    for error in errores:
        if error.get("type") == "json_invalid":
            traducidos.append({"clave": "", "campo": "", "mensaje": "Los datos enviados no son válidos"})
            continue
        clave = _clave(error.get("loc"))
        traducidos.append({
            "clave": clave, "campo": clave.replace("_", " "), "mensaje": _mensaje(error),
        })
    return traducidos


def mensaje_validacion(errores: list[dict]) -> str:
    """Un solo texto: "El campo 'cantidad' tiene que ser mayor a 0"; varios, con "; "."""
    partes = [
        f"El campo '{e['campo']}' {e['mensaje']}" if e["campo"] else e["mensaje"]
        for e in errores
    ]
    return "; ".join(partes) or "Los datos enviados no son válidos"


def _es_api(request: Request) -> bool:
    return request.url.path.startswith(settings.API_V1_PREFIX)


def registrar_manejadores(app: FastAPI) -> None:
    """Los tres manejadores de la API: validación, HTTP por defecto y 500."""

    @app.exception_handler(RequestValidationError)
    async def _validacion(request: Request, exc: RequestValidationError):
        if not _es_api(request):
            return await request_validation_exception_handler(request, exc)
        errores = traducir_validacion(exc.errors())
        return JSONResponse(
            status_code=422,
            content={"detail": mensaje_validacion(errores), "errores": errores},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        if _es_api(request):
            ingles, castellano = _DETALLES_POR_DEFECTO.get(exc.status_code, (None, None))
            if ingles is not None and exc.detail == ingles:
                exc = StarletteHTTPException(exc.status_code, detail=castellano, headers=exc.headers)
        return await http_exception_handler(request, exc)

    @app.exception_handler(Exception)
    async def _inesperado(request: Request, exc: Exception):
        # El detalle va al log; la respuesta no muestra nada interno.
        log.exception("Error inesperado en %s %s", request.method, request.url.path)
        if _es_api(request):
            return JSONResponse(status_code=500, content={"detail": MENSAJE_ERROR_INESPERADO})
        return PlainTextResponse(MENSAJE_ERROR_INESPERADO, status_code=500)
