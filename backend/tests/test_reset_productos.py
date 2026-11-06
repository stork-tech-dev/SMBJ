"""
Tests del script que vuelve una base de prueba a la primera carga.

El borrado corre dentro de la transacción del fixture `db`, que se revierte al
terminar cada test: no afecta al resto de la suite.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models.cliente import Cliente
from app.models.promocion import Promocion, PromocionAlcance, TipoAlcance, TipoPromocion
from app.services import productos as servicio_productos
from scripts import reset_productos as script

# Una venta real, con catálogo, stock, turno y pagos.
from tests.test_cambios import (  # noqa: F401
    LIBRE,
    autor,
    catalogo,
    con_stock,
    config,
    crear_variante,
    dispositivo,
    local,
    venta,
)


def _contar(db, tabla: str) -> int:
    return db.execute(text(f"SELECT count(*) FROM {tabla}")).scalar_one()


def test_toda_tabla_de_la_base_esta_clasificada(db):
    """Una tabla nueva obliga a decidir si este script la borra o la conserva."""
    assert script.tablas_sin_clasificar(db) == []
    assert not set(script.TABLAS_A_VACIAR) & set(script.TABLAS_A_CONSERVAR)


def test_borra_lo_operativo_y_conserva_el_resto(db, autor, venta):
    cliente = Cliente(nombre="Ana", apellido="Prueba", email="ana@prueba.com")
    db.add(cliente)
    db.flush()
    db.execute(
        text(
            "INSERT INTO puntos_cliente (cliente_id, venta_id, tipo, cantidad, usuario_id, timestamp) "
            "VALUES (:c, :v, 'acumulacion', 10, :u, now())"
        ),
        {"c": cliente.id, "v": venta.id, "u": autor.id},
    )
    assert _contar(db, "ventas") == 1 and _contar(db, "productos") > 0

    conservadas = ("clientes", "proveedores", "usuarios", "categorias", "puntos_de_venta", "dispositivos")
    antes = {tabla: _contar(db, tabla) for tabla in conservadas}

    filas = script.vaciar(db)

    assert filas["ventas"] == 1 and filas["puntos_cliente"] == 1
    for tabla in script.TABLAS_A_VACIAR:
        if tabla != "auditoria":
            assert _contar(db, tabla) == 0, tabla
    assert {tabla: _contar(db, tabla) for tabla in conservadas} == antes


def test_el_siguiente_producto_arranca_como_en_la_primera_carga(db, autor, venta, catalogo):
    categoria, proveedor = catalogo
    script.vaciar(db)

    producto = servicio_productos.crear_producto(
        db, autor, categoria_id=categoria.id, proveedor_id=proveedor.id,
        precio_usd=Decimal("10"), descripcion="Primer producto",
    )

    assert producto.sku == "AAA0"
    assert producto.id == 1


def test_la_auditoria_queda_con_el_registro_de_la_limpieza(db, venta):
    script.vaciar(db)

    filas = db.execute(text("SELECT id, accion, usuario_id FROM auditoria")).all()
    assert [tuple(f) for f in filas] == [(1, "sistema.reset_productos", None)]


@pytest.mark.parametrize(
    "sentencia",
    ["UPDATE auditoria SET accion = 'x'", "DELETE FROM auditoria", "TRUNCATE auditoria"],
)
def test_la_auditoria_sigue_protegida_despues_del_borrado(db, venta, sentencia):
    script.vaciar(db)

    with pytest.raises(DBAPIError, match="solo inserción"):
        with db.begin_nested():
            db.execute(text(sentencia))


def test_borra_el_alcance_por_producto_y_conserva_el_de_categoria(db, venta):
    promocion = Promocion(nombre="Prueba de alcance", tipo=TipoPromocion.DOS_X_UNO)
    db.add(promocion)
    db.flush()
    db.add_all([
        PromocionAlcance(promocion_id=promocion.id, tipo_alcance=TipoAlcance.PRODUCTO, referencia_id=1),
        PromocionAlcance(promocion_id=promocion.id, tipo_alcance=TipoAlcance.CATEGORIA, referencia_id=1),
    ])
    db.flush()

    script.vaciar(db)

    tipos = db.execute(text("SELECT tipo_alcance::text FROM promocion_alcance")).scalars().all()
    assert tipos == ["categoria"]
    assert _contar(db, "promociones") == 1


@pytest.mark.parametrize(
    "railway,app_env,rechazado",
    [
        ("production", "production", True),
        ("Production", "development", True),
        ("testing", "production", False),
        (None, "production", True),
        (None, "development", False),
        (None, None, False),
    ],
)
def test_rechaza_produccion(railway, app_env, rechazado):
    assert (script.motivo_de_rechazo(railway, app_env) is not None) is rechazado


def test_borrar_archivos_solo_toca_los_indicados(tmp_path):
    (tmp_path / "a.jpg").write_text("x")
    (tmp_path / "otro.jpg").write_text("x")

    borrados, inexistentes, errores = script.borrar_archivos(["a.jpg", "falta.jpg"], tmp_path)

    assert (borrados, inexistentes, errores) == (1, 1, [])
    assert not (tmp_path / "a.jpg").exists()
    assert (tmp_path / "otro.jpg").exists()


class _NoDebeLlamarse:
    """Reemplaza a `vaciar` en los tests de `main`: falla si se llega a borrar."""

    def __call__(self, *_):
        raise AssertionError("no tenía que borrar nada")


@pytest.fixture
def main_seguro(monkeypatch, engine_test):
    """`main` contra la base de tests, con `vaciar` bloqueado."""
    monkeypatch.setattr(script.settings, "DATABASE_URL_OVERRIDE", str(engine_test.url.render_as_string(hide_password=False)))
    monkeypatch.setattr(script.settings, "APP_ENV", "development")
    monkeypatch.delenv("RAILWAY_ENVIRONMENT_NAME", raising=False)
    monkeypatch.setattr(script, "vaciar", _NoDebeLlamarse())
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: True, raising=False)
    return script.main


def test_sin_ejecutar_no_borra(main_seguro, capsys):
    assert main_seguro([]) == 0
    assert "No se borró nada" in capsys.readouterr().out


def test_una_confirmacion_incorrecta_no_borra(main_seguro, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _: "BORRAR otra_base")

    assert main_seguro(["--ejecutar"]) == 1
    assert "no coincide" in capsys.readouterr().out


def test_en_produccion_no_llega_a_pedir_confirmacion(main_seguro, monkeypatch, capsys):
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")
    monkeypatch.setattr("builtins.input", _NoDebeLlamarse())

    assert main_seguro(["--ejecutar"]) == 1
    assert "Rechazado" in capsys.readouterr().out


def test_sin_terminal_no_borra(main_seguro, monkeypatch, capsys):
    monkeypatch.setattr(script.sys.stdin, "isatty", lambda: False, raising=False)

    assert main_seguro(["--ejecutar"]) == 1
    assert "terminal interactiva" in capsys.readouterr().out
