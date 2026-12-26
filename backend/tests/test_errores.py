"""
Errores de la API en castellano y con `detail` siempre como texto.

Antes un 422 traía una LISTA en inglés en `detail` ("Input should be
greater than 0"), y las pantallas mostraban "[object Object]".
"""

import pathlib
import re

import pytest

from app.core.errores import mensaje_validacion, traducir_validacion
from app.core.permisos import ROL_CUENTA_MAESTRA


@pytest.fixture
def sesion(client, db, crear_usuario):
    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})
    return client


def test_un_422_trae_el_detalle_en_castellano_y_como_texto(sesion):
    resp = sesion.post("/api/v1/proveedores", json={"nombre": "X", "dolar_actual": "abc"})
    assert resp.status_code == 422
    datos = resp.json()
    assert datos["detail"] == "El campo 'dolar actual' tiene que ser un número"
    assert datos["errores"] == [
        {"clave": "dolar_actual", "campo": "dolar actual", "mensaje": "tiene que ser un número"}
    ]


def test_un_campo_obligatorio_que_falta(sesion):
    resp = sesion.post("/api/v1/proveedores", json={"dolar_actual": "1000"})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "El campo 'nombre' es obligatorio"


def test_mayor_a_cero(sesion):
    resp = sesion.post("/api/v1/compras/1/items", json={
        "variante_id": 1, "cantidad": 0, "precio_usd": "10",
    })
    assert resp.status_code == 422
    assert resp.json()["detail"] == "El campo 'cantidad' tiene que ser mayor a 0"


def test_una_direccion_de_la_api_que_no_existe(sesion):
    resp = sesion.get("/api/v1/no-existe")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "No existe esa dirección de la API"


def test_un_404_propio_no_se_toca(sesion):
    resp = sesion.get("/api/v1/proveedores/999999")
    assert resp.status_code == 404
    assert resp.json()["detail"] != "No existe esa dirección de la API"


def test_traducir_cubre_los_tipos_comunes():
    errores = traducir_validacion([
        {"type": "string_too_long", "loc": ("body", "nombre"), "ctx": {"max_length": 150}},
        {"type": "string_too_short", "loc": ("body", "nombre"), "ctx": {"min_length": 1}},
        {"type": "int_parsing", "loc": ("query", "pagina")},
        {"type": "literal_error", "loc": ("body", "modalidad")},
        {"type": "date_from_datetime_parsing", "loc": ("body", "fecha")},
        {"type": "bool_parsing", "loc": ("body", "activo")},
        {"type": "value_error", "loc": ("body", "dni"), "msg": "Value error, El DNI no sirve"},
        {"type": "json_invalid", "loc": ("body", 3)},
        {"type": "algo_raro", "loc": ("body", "x")},
    ])
    assert [e["mensaje"] for e in errores] == [
        "tiene que tener como mucho 150 caracteres",
        "no puede quedar vacío",
        "tiene que ser un número entero",
        "no es una opción válida",
        "tiene que ser una fecha válida",
        "tiene que ser sí o no",
        "El DNI no sirve",
        "Los datos enviados no son válidos",
        "no es válido",
    ]
    assert "; " in mensaje_validacion(errores)


def test_ningun_js_arma_el_error_con_detail_suelto():
    """`err.detail || '…'` mostraba "[object Object]": todo pasa por mensajeDeError."""
    raiz = pathlib.Path(__file__).resolve().parents[1] / "app"
    patron = re.compile(r"\.detail \|\|")
    culpables = [
        str(p.relative_to(raiz))
        for p in list((raiz / "static" / "js").glob("*.js")) + list((raiz / "templates").rglob("*.html"))
        if patron.search(p.read_text(encoding="utf-8"))
    ]
    assert culpables == []


def test_app_js_traduce_el_corte_de_conexion(client):
    js = client.get("/static/js/app.js").text
    assert "window.MENSAJE_SIN_CONEXION" in js
    assert "window.mensajeDeError" in js
    assert "fetchOriginal" in js


# ── Importes en los textos del servidor ──────────────────────────────────────


def test_pesos_texto_con_formato_argentino():
    from app.core.utils import pesos_texto

    assert pesos_texto(127000) == "$127.000"
    assert pesos_texto("127000.50") == "$127.000,50"
    assert pesos_texto(1500, con_signo=True) == "+$1.500"
    assert pesos_texto(-1500, con_signo=True) == "−$1.500"
    assert pesos_texto(-1500) == "−$1.500"
    assert pesos_texto(0, con_signo=True) == "$0"
