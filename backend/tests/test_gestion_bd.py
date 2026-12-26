"""
Tests de "Gestión de la base de datos" (Ajustes).

  1. Solo la Cuenta Maestra la ve y la usa.
  2. Pide una segunda clave que sale del entorno; sin ella, la sección está
     deshabilitada.
  3. Cada intento de acceso queda auditado y los fallidos repetidos bloquean.
  4. Las importaciones exigen el permiso vigente y del mismo usuario.
"""

from io import BytesIO

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.core.permisos import ROL_CUENTA_MAESTRA, ROL_DUENO
from app.models.auditoria import Auditoria
from app.models.categoria import Categoria
from app.models.proveedor import (
    EstadoProveedor,
    OrigenCambioDolar,
    Proveedor,
    ProveedorDolarHistorial,
)
from app.services import gestion_bd as servicio
from config import settings

CLAVE = "clave-de-prueba"
API = "/api/v1/gestion-bd"


@pytest.fixture
def clave_configurada(monkeypatch):
    monkeypatch.setattr(settings, "CLAVE_GESTION_BD", CLAVE)


@pytest.fixture
def maestra(crear_usuario, db):
    usuario = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    db.commit()
    return usuario


def _login(client, usuario):
    r = client.post("/api/v1/auth/login", json={"username": usuario, "password": "Test1234!"})
    assert r.status_code == 200, r.text


def _xlsx(
    filas=(("Proveedor", "Dólar\n($ por USD)"), ("ATLAS", 1400)),
    hojas_antes=(),
    hoja_datos="Proveedores",
) -> bytes:
    wb = Workbook()
    hoja = wb.active
    for nombre in hojas_antes:
        hoja.title = nombre
        hoja.append(["documentación"])
        hoja = wb.create_sheet()
    hoja.title = hoja_datos
    for fila in filas:
        hoja.append(list(fila))
    salida = BytesIO()
    wb.save(salida)
    return salida.getvalue()


def _subir(client, tipo="proveedores", contenido=None, nombre="datos.xlsx", headers=None):
    return client.post(
        f"{API}/importar/{tipo}",
        files={"archivo": (nombre, contenido if contenido is not None else _xlsx())},
        headers=headers or {},
    )


def _auditorias(db, accion):
    return db.execute(select(Auditoria).where(Auditoria.accion == accion)).scalars().all()


# ── Quién la ve ─────────────────────────────────────────────────────────────


def test_solo_la_cuenta_maestra(client, db, maestra, crear_usuario, clave_configurada):
    crear_usuario("dueno1", ROL_DUENO)
    db.commit()

    _login(client, "dueno1")
    assert client.get(f"{API}/acceso").status_code == 403
    assert client.post(f"{API}/acceso", json={"clave": CLAVE}).status_code == 403
    assert _subir(client).status_code == 403
    assert client.get("/ajustes/base-de-datos", follow_redirects=False).status_code == 303

    _login(client, "admin")
    assert 'href="/ajustes/base-de-datos"' in client.get("/ajustes").text
    assert "gestionBaseDatos()" in client.get("/ajustes/base-de-datos").text


def test_sin_clave_en_el_entorno_queda_deshabilitada(client, maestra, monkeypatch):
    monkeypatch.setattr(settings, "CLAVE_GESTION_BD", None)
    _login(client, "admin")

    assert client.get(f"{API}/acceso").json()["configurada"] is False
    assert client.post(f"{API}/acceso", json={"clave": "lo-que-sea"}).status_code == 503
    assert _subir(client).status_code == 503


# ── La segunda clave ────────────────────────────────────────────────────────


def test_clave_incorrecta_se_audita_y_no_habilita(client, db, maestra, clave_configurada):
    _login(client, "admin")

    r = client.post(f"{API}/acceso", json={"clave": "otra"})
    assert r.status_code == 401
    assert settings.GESTION_BD_COOKIE_NAME not in r.cookies
    assert len(_auditorias(db, servicio.ACCION_ACCESO_FALLIDO)) == 1
    assert client.get(f"{API}/acceso").json()["habilitado"] is False


def test_los_fallidos_repetidos_bloquean_aun_con_la_clave_buena(
    client, maestra, clave_configurada
):
    _login(client, "admin")
    for _ in range(servicio.MAX_FALLIDOS):
        assert client.post(f"{API}/acceso", json={"clave": "otra"}).status_code == 401

    assert client.post(f"{API}/acceso", json={"clave": CLAVE}).status_code == 429


def test_clave_correcta_habilita_y_se_audita(client, db, maestra, clave_configurada):
    _login(client, "admin")

    r = client.post(f"{API}/acceso", json={"clave": CLAVE})
    assert r.status_code == 200
    assert r.json()["token"]
    assert len(_auditorias(db, servicio.ACCION_ACCESO)) == 1

    estado = client.get(f"{API}/acceso").json()
    assert estado["habilitado"] is True and estado["expira_en"]

    assert client.delete(f"{API}/acceso").status_code == 204
    assert client.get(f"{API}/acceso").json()["habilitado"] is False


# ── Importaciones ───────────────────────────────────────────────────────────


def test_importar_exige_el_permiso(client, maestra, clave_configurada):
    _login(client, "admin")
    assert _subir(client).status_code == 403


def test_el_permiso_es_del_usuario_que_lo_pidio(
    client, db, maestra, crear_usuario, clave_configurada
):
    crear_usuario("admin2", ROL_CUENTA_MAESTRA)
    db.commit()
    _login(client, "admin")
    token = client.post(f"{API}/acceso", json={"clave": CLAVE}).json()["token"]
    client.cookies.clear()

    _login(client, "admin2")
    assert _subir(client, headers={"X-Gestion-BD-Token": token}).status_code == 403


def test_solo_acepta_xlsx_validos(client, maestra, clave_configurada):
    _login(client, "admin")
    client.post(f"{API}/acceso", json={"clave": CLAVE})

    assert _subir(client, nombre="viejo.xls").status_code == 422
    assert _subir(client, contenido=b"no es un excel").status_code == 409
    assert _subir(client, tipo="clientes").status_code == 422


# ── Importar proveedores ────────────────────────────────────────────────────


@pytest.fixture
def con_permiso(client, maestra, clave_configurada):
    _login(client, "admin")
    assert client.post(f"{API}/acceso", json={"clave": CLAVE}).status_code == 200
    return maestra


def _proveedores(db):
    return {p.nombre: p for p in db.execute(select(Proveedor)).scalars()}


def test_crea_los_proveedores_con_su_dolar(client, db, con_permiso):
    archivo = _xlsx([("Proveedor", "Dólar"), ("ATLAS ACERO", 1400), ("  AGAIN ", 1100.5), ("ZACKY", "1500")])

    r = _subir(client, contenido=archivo)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "creados": 3, "actualizados": 0, "sin_cambios": 0, "inactivos": [], "omitidos": [], "errores": [],
    }

    provs = _proveedores(db)
    assert {n: str(p.dolar_actual) for n, p in provs.items()} == {
        "ATLAS ACERO": "1400.00", "AGAIN": "1100.50", "ZACKY": "1500.00",
    }
    assert all(p.estado == EstadoProveedor.ACTIVO for p in provs.values())
    historial = db.execute(select(ProveedorDolarHistorial)).scalars().all()
    assert len(historial) == 3
    assert len(_auditorias(db, "proveedor.crear")) == 3
    assert len(_auditorias(db, "gestion_bd.importar_proveedores")) == 1


def test_un_existente_no_se_duplica_y_actualiza_su_dolar(client, db, con_permiso):
    from app.services.proveedores import crear_proveedor

    crear_proveedor(db, con_permiso, "Atlás  acero", 1300)
    crear_proveedor(db, con_permiso, "Again", 1100)
    db.commit()

    r = _subir(client, contenido=_xlsx([("ATLAS ACERO", 1400), ("AGAIN", 1100), ("NUEVO", 900)]))
    assert r.json()["creados"] == 1
    assert r.json()["actualizados"] == 1
    assert r.json()["sin_cambios"] == 1

    provs = _proveedores(db)
    assert len(provs) == 3
    assert provs["Atlás acero"].dolar_actual == 1400
    ultimo = db.execute(
        select(ProveedorDolarHistorial)
        .where(ProveedorDolarHistorial.proveedor_id == provs["Atlás acero"].id)
        .order_by(ProveedorDolarHistorial.id.desc())
    ).scalars().first()
    assert ultimo.origen == OrigenCambioDolar.IMPORTACION_EXCEL

    # Volver a subir el mismo archivo no cambia nada.
    r = _subir(client, contenido=_xlsx([("ATLAS ACERO", 1400), ("AGAIN", 1100), ("NUEVO", 900)]))
    assert r.json() | {"inactivos": [], "errores": []} == {
        "creados": 0, "actualizados": 0, "sin_cambios": 3, "inactivos": [], "omitidos": [], "errores": [],
    }


def test_con_un_error_no_se_importa_nada(client, db, con_permiso):
    archivo = _xlsx([
        ("Proveedor", "Dólar"),
        ("BUENO", 1400),
        ("TEXTO", "mil"),
        ("CERO", 0),
        (None, 1500),
        ("bueno", 1300),
    ])

    r = _subir(client, contenido=archivo)
    assert r.status_code == 200
    errores = {e["fila"]: e["error"] for e in r.json()["errores"]}
    assert set(errores) == {3, 4, 5, 6}
    assert "repetido" in errores[6]
    assert _proveedores(db) == {}


def test_toma_la_hoja_proveedores_y_lee_sin_encabezado(client, db, con_permiso):
    archivo = _xlsx([("ATLAS", 1400)], hojas_antes=["Cómo se lee"])

    assert _subir(client, contenido=archivo).json()["creados"] == 1
    assert set(_proveedores(db)) == {"ATLAS"}


def test_un_inactivo_actualiza_el_dolar_y_sigue_inactivo(client, db, con_permiso):
    from app.services.proveedores import crear_proveedor

    prov = crear_proveedor(db, con_permiso, "VIEJO", 1000)
    prov.estado = EstadoProveedor.DESACTIVADO
    db.commit()

    r = _subir(client, contenido=_xlsx([("VIEJO", 1200)]))
    assert r.json()["actualizados"] == 1
    assert r.json()["inactivos"] == ["VIEJO"]
    db.refresh(prov)
    assert prov.dolar_actual == 1200 and prov.estado == EstadoProveedor.DESACTIVADO


# ── Importar categorías ─────────────────────────────────────────────────────

ENCABEZADO_CATEGORIAS = ("Nivel 1", "Nivel 2", "Nivel 3", "Nivel 4", "Nivel 5", "Niveles", "Código")


def _categorias_xlsx(*filas, encabezado=True):
    datos = ([ENCABEZADO_CATEGORIAS] if encabezado else []) + list(filas)
    return _xlsx(datos, hoja_datos="Una fila por última rama")


def _rama(*nombres, codigo):
    return tuple(nombres) + (None,) * (5 - len(nombres)) + (len(nombres), codigo)


ARBOL = (
    _rama("Aros", "Plata 925", "Circón", "Redondo", codigo="01.01.01.01"),
    _rama("Aros", "Plata 925", "Circón", "Corazón", codigo="01.01.01.02"),
    _rama("Aros", "Plata 925", "Argollas", codigo="01.01.02"),
    _rama("Aros", "Acero", codigo="01.02"),
    _rama("Complementos", codigo="02"),
)


def _arbol(db):
    """{ruta 'A › B': (nivel, orden)} de todas las categorías."""
    todas = {c.id: c for c in db.execute(select(Categoria)).scalars()}

    def ruta(c):
        return (ruta(todas[c.parent_id]) + " › " if c.parent_id else "") + c.nombre

    return {ruta(c): (c.nivel, c.orden) for c in todas.values()}


def test_crea_el_arbol_sin_duplicar_los_niveles_compartidos(client, db, con_permiso):
    r = _subir(client, "categorias", _categorias_xlsx(*ARBOL))
    assert r.status_code == 200, r.text
    assert r.json()["creados"] == 8 and r.json()["errores"] == []

    assert _arbol(db) == {
        "Aros": (1, 1),
        "Aros › Plata 925": (2, 1),
        "Aros › Plata 925 › Circón": (3, 1),
        "Aros › Plata 925 › Circón › Redondo": (4, 1),
        "Aros › Plata 925 › Circón › Corazón": (4, 2),
        "Aros › Plata 925 › Argollas": (3, 2),
        "Aros › Acero": (2, 2),
        "Complementos": (1, 2),
    }
    assert len(_auditorias(db, "categoria.crear")) == 8
    assert len(_auditorias(db, "gestion_bd.importar_categorias")) == 1


def test_resubir_no_duplica_y_corrige_el_orden(client, db, con_permiso):
    _subir(client, "categorias", _categorias_xlsx(*ARBOL))

    r = _subir(client, "categorias", _categorias_xlsx(*ARBOL))
    assert r.json()["creados"] == 0 and r.json()["actualizados"] == 0
    assert r.json()["sin_cambios"] == 8

    reordenado = list(ARBOL)
    reordenado[4] = _rama("Complementos", codigo="05")
    r = _subir(client, "categorias", _categorias_xlsx(*reordenado))
    assert r.json()["actualizados"] == 1
    assert _arbol(db)["Complementos"] == (1, 5)


def test_reutiliza_una_categoria_existente(client, db, con_permiso):
    from app.services.categorias import crear_categoria

    crear_categoria(db, con_permiso, "aros", orden=1)
    db.commit()

    r = _subir(client, "categorias", _categorias_xlsx(_rama("Aros", "Acero", codigo="01.01")))
    assert r.json() | {"errores": []} == {
        "creados": 1, "actualizados": 0, "sin_cambios": 1, "inactivos": [], "omitidos": [], "errores": [],
    }
    assert set(_arbol(db)) == {"aros", "aros › Acero"}


def test_categorias_con_un_error_no_importa_nada(client, db, con_permiso):
    archivo = _categorias_xlsx(
        _rama("Aros", "Acero", codigo="01.01"),                       # 2 ok
        ("Aros", None, None, None, None, 6, "01"),                    # 3 F fuera de rango
        ("Aros", None, "Hueco", None, None, 3, "01.02.01"),           # 4 hueco
        _rama("Aros", "Plata", codigo="01.02.03"),                    # 5 pares de más
        _rama("Aros", "Oro", codigo="02.03"),                         # 6 Aros con otro código
        _rama("Anillos", "Oro", codigo="01.01"),                      # 7 código de otra rama
        _rama("Aros", "Acero", codigo="01.01"),                       # 8 repetida
    )
    r = _subir(client, "categorias", archivo)
    assert r.status_code == 200
    errores = {e["fila"]: e["error"] for e in r.json()["errores"]}
    assert set(errores) == {3, 4, 5, 6, 7, 8}
    assert "repetida" in errores[8]
    assert _arbol(db) == {}


# ============================================================================
# PRODUCTOS (migración del sistema viejo)
# ============================================================================

ENCABEZADO_PRODUCTOS = (
    "Código", "Descripción del producto", "SKU proveedor", "Proveedor",
    "Nivel 1", "Nivel 2", "Nivel 3", "Nivel 4", "Nivel 5", "Precio USD", "Stock inicial",
)


def _productos_xlsx(*filas):
    return _xlsx(filas=(ENCABEZADO_PRODUCTOS, *filas), hoja_datos="Productos")


def _prod(codigo, descripcion="Aro plata", proveedor="atlas", rama=("Aros", "Plata 925"),
          precio=10, stock=3, sku_prov="AT-1"):
    niveles = tuple(rama) + (None,) * (5 - len(rama))
    return (codigo, descripcion, sku_prov, proveedor, *niveles, precio, stock)


@pytest.fixture
def base_productos(db, con_permiso, crear_punto_de_venta):
    """Un proveedor con dólar 1000, la rama Aros › Plata 925, un CD y un local."""
    from decimal import Decimal

    from app.models.punto_de_venta import TipoPuntoVenta
    from app.services.categorias import crear_categoria
    from app.services.proveedores import crear_proveedor

    proveedor = crear_proveedor(db, con_permiso, nombre="ATLAS", dolar_actual=Decimal("1000"))
    aros = crear_categoria(db, con_permiso, "Aros", orden=1)
    plata = crear_categoria(db, con_permiso, "Plata 925", parent_id=aros.id, orden=1)
    # Otra hoja de la misma rama: un producto va siempre en la última categoría.
    crear_categoria(db, con_permiso, "Oro 18k", parent_id=aros.id, orden=2)
    cd = crear_punto_de_venta("CD", "CD Central", tipo=TipoPuntoVenta.CD)
    crear_punto_de_venta("LOC", "Local")
    db.commit()
    return {"proveedor": proveedor, "categoria": plata, "cd": cd}


def con_permiso_usuario(db):
    from app.models.usuario import Usuario

    return db.execute(select(Usuario).where(Usuario.username == "admin")).scalar_one()


def _producto(db, sku):
    from app.models.producto import Producto

    db.expire_all()
    return db.execute(select(Producto).where(Producto.sku == sku)).unique().scalar_one_or_none()


def _stock(db, producto, punto_id):
    from app.models.stock import Stock

    base = next(v for v in producto.variantes if v.es_base)
    return db.execute(
        select(Stock.cantidad).where(Stock.variante_id == base.id, Stock.punto_de_venta_id == punto_id)
    ).scalar_one()


def test_migra_el_producto_con_su_codigo(client, db, base_productos):
    from decimal import Decimal

    from app.core.codigos import digito_verificador
    from app.services.productos import calcular_precio_venta

    r = _subir(client, "productos", _productos_xlsx(_prod(31, "ARO PLATEADO", precio=27.85, stock=4)))
    assert r.status_code == 200, r.text
    assert r.json() | {"errores": []} == {
        "creados": 1, "actualizados": 0, "sin_cambios": 0, "inactivos": [], "omitidos": [], "errores": [],
    }

    p = _producto(db, "00031")
    assert p.descripcion == "ARO PLATEADO"
    assert p.sku_proveedor == "AT-1"
    assert p.proveedor_id == base_productos["proveedor"].id
    assert p.categoria_id == base_productos["categoria"].id
    assert p.precio_usd == Decimal("27.85")
    # El mismo cálculo que el formulario de alta.
    assert p.precio_venta == calcular_precio_venta(db, Decimal("27.85"), Decimal("1000"))
    assert p.codigo_etiqueta == "00031" + digito_verificador("00031")
    assert _stock(db, p, base_productos["cd"].id) == 4
    assert len(_auditorias(db, "producto.crear")) == 1
    assert len(_auditorias(db, "gestion_bd.importar_productos")) == 1


def test_el_alta_manual_posterior_sigue_con_la_secuencia(client, db, base_productos):
    from app.core.codigos import es_sku_migrado
    from app.services.productos import crear_producto

    _subir(client, "productos", _productos_xlsx(_prod(31)))
    nuevo = crear_producto(
        db, con_permiso_usuario(db), base_productos["categoria"].id,
        base_productos["proveedor"].id, 5, "Aro nuevo",
    )
    assert not es_sku_migrado(nuevo.sku)
    assert nuevo.sku[0].isalpha()


def test_las_descripciones_repetidas_llevan_el_codigo(client, db, base_productos):
    r = _subir(client, "productos", _productos_xlsx(
        _prod(31, "Aro perla"), _prod(48, "ARO PERLA"), _prod(50, "Aro perla", rama=("Aros", "Oro 18k")),
    ))
    assert r.json()["creados"] == 3, r.text
    assert _producto(db, "00031").descripcion == "Aro perla"
    assert _producto(db, "00048").descripcion == "ARO PERLA (48)"
    # Otra categoría: no es duplicado.
    assert _producto(db, "00050").descripcion == "Aro perla"

    r = _subir(client, "productos", _productos_xlsx(
        _prod(31, "Aro perla"), _prod(48, "ARO PERLA"), _prod(50, "Aro perla", rama=("Aros", "Oro 18k")),
    ))
    assert r.json()["sin_cambios"] == 3 and r.json()["actualizados"] == 0


def test_resubir_actualiza_sin_sumar_stock(client, db, base_productos):
    from decimal import Decimal

    _subir(client, "productos", _productos_xlsx(_prod(31, stock=4), _prod(32, "Aro oro", stock=2)))

    r = _subir(client, "productos", _productos_xlsx(
        _prod(31, "Aro plata lisa", precio=12.5, rama=("Aros", "Oro 18k"), sku_prov=None, stock=99),
        _prod(32, "Aro oro", stock=2),
    ))
    assert r.json() | {"errores": []} == {
        "creados": 0, "actualizados": 1, "sin_cambios": 1, "inactivos": [], "omitidos": [], "errores": [],
    }
    p = _producto(db, "00031")
    assert p.descripcion == "Aro plata lisa"
    assert p.precio_usd == Decimal("12.50")
    assert p.sku_proveedor is None
    assert p.categoria.nombre == "Oro 18k"
    assert _stock(db, p, base_productos["cd"].id) == 4


def test_productos_con_un_error_no_importa_nada(client, db, base_productos):
    from app.services.proveedores import crear_proveedor
    from decimal import Decimal

    baja = crear_proveedor(db, con_permiso_usuario(db), nombre="VIEJO", dolar_actual=Decimal("900"))
    baja.estado = EstadoProveedor.DESACTIVADO
    db.commit()

    r = _subir(client, "productos", _productos_xlsx(
        _prod(31),                                           # 2 ok
        _prod(32, precio=0),                                 # 3 precio 0
        _prod(33, proveedor="NADIE"),                        # 4 proveedor inexistente
        _prod(34, rama=("Aros", "Oro")),                     # 5 rama inexistente
        _prod(35, rama=("Aros", None, "Liso")),              # 6 hueco
        _prod(31, "Otro"),                                   # 7 código repetido
        _prod(36, stock=-1),                                 # 8 stock negativo
        _prod(37, proveedor="viejo"),                        # 9 proveedor dado de baja
        _prod(0),                                            # 10 código fuera de rango
        _prod(38, precio=1.234),                             # 11 más de 2 decimales
    ))
    assert r.status_code == 200
    errores = {e["fila"]: e["error"] for e in r.json()["errores"]}
    assert set(errores) == set(range(3, 12))
    assert "repetido" in errores[7]
    assert _producto(db, "00031") is None


def test_resubir_con_otro_proveedor_es_error(client, db, base_productos):
    from app.services.proveedores import crear_proveedor
    from decimal import Decimal

    _subir(client, "productos", _productos_xlsx(_prod(31)))
    crear_proveedor(db, con_permiso_usuario(db), nombre="OTRO", dolar_actual=Decimal("900"))
    db.commit()

    r = _subir(client, "productos", _productos_xlsx(_prod(31, proveedor="otro")))
    assert r.json()["errores"][0]["fila"] == 2
    assert "no se cambia" in r.json()["errores"][0]["error"]


# ============================================================================
# FOTOS DE PRODUCTOS
# ============================================================================

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def _jpg(n: int) -> bytes:
    """Un JPG distinto para cada n (el hash del contenido cambia)."""
    return JPG + n.to_bytes(4, "big")


@pytest.fixture
def directorio_fotos(tmp_path, monkeypatch):
    """Las fotos van a un directorio descartable, nunca al real."""
    from app.services import producto_fotos

    destino = tmp_path / "productos"
    destino.mkdir()
    monkeypatch.setattr(producto_fotos, "_DIRECTORIO", destino)
    return destino


@pytest.fixture
def con_productos(client, db, base_productos, directorio_fotos):
    """Los productos 00031 y 00032, migrados con la importación."""
    r = _subir(client, "productos", _productos_xlsx(_prod(31, "ARO UNO"), _prod(32, "ARO DOS")))
    assert r.status_code == 200 and not r.json()["errores"], r.text
    return base_productos


def _subir_fotos(client, *archivos):
    return client.post(
        f"{API}/fotos",
        files=[("archivos", (nombre, contenido, "image/jpeg")) for nombre, contenido in archivos],
    )


@pytest.mark.parametrize("nombre,sku", [
    ("00031.jpg", "00031"),
    ("00031.JPG", "00031"),
    ("000031.jpeg", "00031"),
    ("31.png", "00031"),
    ("carpeta/00031.webp", "00031"),
    ("-00007.jpg", None),
    ("100004.jpg", None),
    ("00000.jpg", None),
    ("abc.jpg", None),
    ("00031", None),
    ("00031.txt", None),
    ("０００３１.jpg", None),  # dígitos de ancho completo
])
def test_sku_de_archivo(nombre, sku):
    assert servicio.sku_de_archivo(nombre) == sku


def test_analizar_separa_las_que_tienen_producto(client, con_productos):
    r = client.post(f"{API}/fotos/analizar",
                    json={"nombres": ["00031.jpg", "00032.jpg", "00099.jpg", "-00007.jpg", "notas.txt"]})
    assert r.status_code == 200, r.text
    assert r.json() == {
        "asociables": [{"nombre": "00031.jpg", "sku": "00031"}, {"nombre": "00032.jpg", "sku": "00032"}],
        "sin_producto": 1,
        "nombre_invalido": 2,
    }


def test_importar_asocia_y_la_primera_queda_principal(client, db, con_productos):
    r = _subir_fotos(client, ("00031.jpg", _jpg(1)), ("00099.jpg", _jpg(2)))
    assert r.status_code == 200, r.text
    assert r.json() == {"asociadas": 1, "ya_estaban": 0, "con_5_fotos": 0, "sin_producto": 1, "errores": []}

    (foto,) = _producto(db, "00031").fotos
    assert foto.es_principal
    assert foto.url.startswith("/static/productos/00031_i") and foto.url.endswith(".jpg")
    assert len(_auditorias(db, servicio.ACCION_IMPORTAR_FOTOS)) == 1


def test_volver_a_importar_no_duplica_y_otra_imagen_se_agrega(client, db, con_productos):
    assert _subir_fotos(client, ("00031.jpg", _jpg(1))).json()["asociadas"] == 1
    assert _subir_fotos(client, ("00031.jpg", _jpg(1))).json()["ya_estaban"] == 1

    r = _subir_fotos(client, ("00031.jpg", _jpg(2))).json()
    assert r["asociadas"] == 1
    fotos = _producto(db, "00031").fotos
    assert len(fotos) == 2 and sum(f.es_principal for f in fotos) == 1


def test_con_5_fotos_se_saltea(client, db, con_productos):
    _subir_fotos(client, *[("00031.jpg", _jpg(n)) for n in range(5)])
    r = _subir_fotos(client, ("00031.jpg", _jpg(9))).json()
    assert r["con_5_fotos"] == 1 and r["asociadas"] == 0
    assert len(_producto(db, "00031").fotos) == 5


def test_un_archivo_con_error_no_corta_la_tanda(client, db, con_productos, directorio_fotos):
    r = _subir_fotos(client, ("00031.jpg", b"esto no es una imagen"), ("00032.jpg", _jpg(1))).json()
    assert r["asociadas"] == 1
    assert r["errores"] == [{"archivo": "00031.jpg",
                             "error": "El archivo no es una imagen válida (se aceptan JPG, PNG, GIF y WebP)"}]
    assert _producto(db, "00031").fotos == []
    assert len(list(directorio_fotos.iterdir())) == 1


def test_fotos_exigen_el_permiso(client, maestra, clave_configurada):
    _login(client, "admin")
    assert client.post(f"{API}/fotos/analizar", json={"nombres": ["00031.jpg"]}).status_code == 403
    assert _subir_fotos(client, ("00031.jpg", JPG)).status_code == 403


def test_fotos_solo_la_cuenta_maestra(client, db, crear_usuario, clave_configurada):
    crear_usuario("dueno", ROL_DUENO)
    db.commit()
    _login(client, "dueno")
    assert client.post(f"{API}/fotos/analizar", json={"nombres": []}).status_code == 403


def test_analizar_una_carpeta_grande(db, con_productos, monkeypatch):
    """Más nombres que un bloque: la consulta se parte y no se pierde ninguno."""
    monkeypatch.setattr(servicio, "_BLOQUE_SKUS", 2)
    nombres = [f"{n:05d}.jpg" for n in range(1, 101)]
    r = servicio.analizar_fotos(db, nombres)
    assert [a["sku"] for a in r["asociables"]] == ["00031", "00032"]
    assert r["sin_producto"] == 98


def test_la_pantalla_pide_una_carpeta(client, maestra):
    _login(client, "admin")
    html = client.get("/ajustes/base-de-datos").text
    assert "Importar fotos de productos" in html and "webkitdirectory" in html


# ============================================================================
# ACTUALIZAR STOCK
# ============================================================================

ENCABEZADO_STOCK = ("Producto / Pto. de Vta.", "Proveedor", "Código", "Descripción", "CD", "LOC", "TOTAL")


def _stock_xlsx(*filas, encabezado=ENCABEZADO_STOCK):
    return _xlsx(filas=(encabezado, *filas), hoja_datos="Productos por Pto. de Vta.")


def _fila_stock(codigo, cd, loc):
    return ("AROS", "ATLAS", codigo, "ARO", cd, loc, None if cd is None or loc is None else cd + loc)


@pytest.fixture
def con_stock(client, db, base_productos):
    """00031 y 00032 migrados, con 3 unidades cada uno en el CD y 0 en el local."""
    r = _subir(client, "productos", _productos_xlsx(_prod(31, "ARO UNO"), _prod(32, "ARO DOS")))
    assert r.status_code == 200 and not r.json()["errores"], r.text
    from app.models.punto_de_venta import PuntoDeVenta

    loc = db.execute(select(PuntoDeVenta).where(PuntoDeVenta.codigo == "LOC")).scalar_one()
    return {**base_productos, "loc": loc}


def _cantidades(db, sku, con_stock):
    producto = _producto(db, sku)
    return _stock(db, producto, con_stock["cd"].id), _stock(db, producto, con_stock["loc"].id)


def test_stock_pisa_la_cantidad_de_cada_punto_de_venta(client, db, con_stock):
    from app.models.stock import MovimientoStock, TipoMovimiento

    r = _subir(client, "stock", _stock_xlsx(_fila_stock(31, 0, 5), _fila_stock(32, 7, 2)))
    assert r.status_code == 200, r.text
    datos = r.json()
    assert datos["errores"] == [] and datos["omitidos"] == []
    assert datos["actualizados"] == 2 and datos["sin_cambios"] == 0

    assert _cantidades(db, "00031", con_stock) == (0, 5)
    assert _cantidades(db, "00032", con_stock) == (7, 2)

    # Cada diferencia es un ajuste: el CD de 00031 bajó 3 (sale del origen),
    # el local subió 5 (entra al destino).
    base = next(v for v in _producto(db, "00031").variantes if v.es_base)
    movs = db.execute(
        select(MovimientoStock).where(
            MovimientoStock.variante_id == base.id,
            MovimientoStock.tipo == TipoMovimiento.AJUSTE_AUDITORIA,
        )
    ).scalars().all()
    resta = next(m for m in movs if m.punto_venta_origen_id == con_stock["cd"].id)
    suma = next(m for m in movs if m.punto_venta_destino_id == con_stock["loc"].id)
    assert (resta.cantidad, suma.cantidad) == (3, 5)
    assert "había 3, queda 0" in resta.notas
    assert len(_auditorias(db, "gestion_bd.importar_stock")) == 1


def test_stock_resubir_da_sin_cambios(client, db, con_stock):
    contenido = _stock_xlsx(_fila_stock(31, 1, 1), _fila_stock(32, 3, 0))
    assert _subir(client, "stock", contenido).json()["actualizados"] == 2 - 1  # 00032 ya estaba así
    datos = _subir(client, "stock", contenido).json()
    assert (datos["actualizados"], datos["sin_cambios"]) == (0, 2)


def test_stock_saltea_los_que_no_se_pueden_cargar(client, db, con_stock):
    from app.services.productos import agregar_variante

    _producto(db, "00032").stock_infinito = True
    db.commit()
    r = _subir(client, "productos", _productos_xlsx(_prod(33, "ARO TRES", stock=0)))
    assert not r.json()["errores"], r.text
    agregar_variante(db, con_permiso_usuario(db), _producto(db, "00033").id, "R", "Rojo")
    db.commit()

    r = _subir(client, "stock", _stock_xlsx(
        _fila_stock(31, 4, 4), _fila_stock(32, 9, 9), _fila_stock(33, 1, 1), _fila_stock(99, 1, 1),
    ))
    datos = r.json()
    assert datos["errores"] == []
    assert datos["omitidos"] == [
        "00032: es de stock infinito",
        "00033: tiene variantes, el stock se carga en cada una",
        "00099: no existe en el sistema",
    ]
    assert datos["actualizados"] == 1
    assert _cantidades(db, "00031", con_stock) == (4, 4)


def test_stock_los_puntos_que_no_estan_en_el_archivo_no_se_tocan(client, db, con_stock):
    encabezado = ("Producto", "Proveedor", "Código", "Descripción", "LOC", "TOTAL")
    r = _subir(client, "stock", _stock_xlsx(("AROS", "ATLAS", 31, "ARO", 8, 8), encabezado=encabezado))
    assert r.json()["actualizados"] == 1
    assert _cantidades(db, "00031", con_stock) == (3, 8)


@pytest.mark.parametrize("fila,encabezado,error", [
    (("AROS", "ATLAS", 31, "ARO", 1, 1), ("P", "Pr", "Código", "D", "XYZ", "QQ"),
     "Ninguna columna es un punto de venta del sistema"),
    (("AROS", "ATLAS", 31, "ARO", 1, None), ENCABEZADO_STOCK, "Falta la cantidad de LOC"),
    (("AROS", "ATLAS", 31, "ARO", 1, "dos"), ENCABEZADO_STOCK,
     "La cantidad de LOC tiene que ser un número entero: dos"),
    (("AROS", "ATLAS", "abc", "ARO", 1, 1), ENCABEZADO_STOCK,
     "El código del sistema viejo tiene que ser un número de 1 a 99999"),
])
def test_stock_con_un_error_no_cambia_nada(client, db, con_stock, fila, encabezado, error):
    r = _subir(client, "stock", _stock_xlsx(_fila_stock(32, 0, 9), fila, encabezado=encabezado))
    datos = r.json()
    assert error in [e["error"] for e in datos["errores"]]
    assert _cantidades(db, "00032", con_stock) == (3, 0)
    assert _auditorias(db, "gestion_bd.importar_stock") == []


def test_stock_ignora_las_columnas_de_puntos_que_no_existen(client, db, con_stock):
    encabezado = ("P", "Pr", "Código", "D", "CD", "XYZ", "LOC", "TOTAL")
    r = _subir(client, "stock", _stock_xlsx(
        ("AROS", "ATLAS", 31, "ARO", 6, None, 2, 8), encabezado=encabezado,
    ))
    datos = r.json()
    assert datos["errores"] == []
    assert datos["omitidos"] == ["Columna XYZ: no es un punto de venta del sistema, no se importó"]
    assert datos["actualizados"] == 1
    assert _cantidades(db, "00031", con_stock) == (6, 2)


def test_stock_codigo_repetido_es_error(client, db, con_stock):
    datos = _subir(client, "stock", _stock_xlsx(_fila_stock(31, 1, 1), _fila_stock(31, 2, 2))).json()
    assert datos["errores"] == [{"fila": 3, "error": "El producto 00031 está repetido (fila 2)"}]


def test_stock_exige_el_permiso(client, maestra, clave_configurada):
    _login(client, "admin")
    assert _subir(client, "stock", _stock_xlsx(_fila_stock(31, 1, 1))).status_code == 403


# ── La última categoría, también en el Excel ────────────────────────────────


def test_un_producto_del_excel_no_va_en_una_categoria_intermedia(client, db, base_productos):
    r = _subir(client, "productos", _productos_xlsx(_prod(31), _prod(32, "Aro oro", rama=("Aros",))))
    datos = r.json()
    assert datos["creados"] == 0
    assert datos["errores"] == [
        {"fila": 3, "error": "La categoría 'Aros' no es la última: elegí una subcategoría"}
    ]
    assert _producto(db, "00031") is None


def test_el_excel_no_crea_subcategorias_debajo_de_una_categoria_con_productos(
    client, db, base_productos
):
    _subir(client, "productos", _productos_xlsx(_prod(31)))
    r = _subir(client, "categorias", _categorias_xlsx(
        _rama("Aros", codigo="01"),
        _rama("Aros", "Plata 925", codigo="01.01"),
        _rama("Aros", "Plata 925", "Circón", codigo="01.01.01"),
    ))
    errores = r.json()["errores"]
    assert any(
        "'Aros › Plata 925' tiene 1 producto: pasalos a otra categoría" in e["error"] for e in errores
    ), errores
