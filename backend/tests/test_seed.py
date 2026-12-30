"""
El seed de una instalación nueva (`migrations/seed.sql`).

En una base nueva las migraciones corren ANTES que el seed: las que ajustan
permisos de roles (0027, 0033, 0058, 0063, 0069...) no encuentran roles y no
hacen nada. Lo que dejan tiene que estar también en el seed; si no, una
instalación desde cero arranca con permisos distintos a los de una base que
pasó por todas las migraciones. Estos tests corren el seed sobre la base de
tests (dentro de la transacción del test) y controlan esas reglas.
"""

from pathlib import Path

import pytest
from sqlalchemy import text

from app.core.permisos import ACCIONES, MODULO_DE_RECURSO, Recurso

SEED = Path(__file__).parent.parent / "migrations" / "seed.sql"


@pytest.fixture
def permisos(db):
    """{(rol, módulo, recurso|None): {acción: bool}} después de correr el seed (dos veces)."""
    conexion = db.connection()
    for _ in range(2):  # idempotente: la segunda vuelta no cambia nada
        conexion.exec_driver_sql(SEED.read_text())
    filas = db.execute(text(
        "SELECT r.nombre, p.modulo, p.recurso, p.puede_ver, p.puede_crear, p.puede_editar, "
        "p.puede_eliminar FROM rol_permisos p JOIN roles r ON r.id = p.rol_id"
    )).all()
    return {
        (rol, modulo, recurso): dict(zip(ACCIONES, acciones))
        for rol, modulo, recurso, *acciones in filas
    }


def _puede(permisos, rol, recurso: Recurso, accion: str) -> bool:
    fila = permisos.get((rol, MODULO_DE_RECURSO[recurso].value, recurso.value))
    return bool(fila and fila[accion])


def test_cada_recurso_del_seed_existe_y_cuelga_de_su_modulo(permisos):
    """Un recurso que ningún endpoint exige, o en otro módulo, es una casilla que no hace nada."""
    validos = {r.value: MODULO_DE_RECURSO[r].value for r in Recurso}
    for _rol, modulo, recurso in permisos:
        if recurso is None:
            continue
        assert recurso in validos, f"{recurso} no es un Recurso"
        assert modulo == validos[recurso], f"{recurso} cuelga de {modulo}, no de {validos[recurso]}"


def test_la_cuenta_maestra_tiene_todos_los_recursos(permisos):
    from app.core.permisos import ACCIONES_DE_RECURSO

    for recurso in Recurso:
        for accion in ACCIONES_DE_RECURSO[recurso]:
            assert _puede(permisos, "cuenta_maestra", recurso, accion), recurso


@pytest.mark.parametrize("rol, recurso, accion", [
    # 0069: administrar gift cards, a quien tiene Ventas editar.
    ("supervisor", Recurso.GIFTCARD_ADMINISTRAR, "editar"),
    ("dueno", Recurso.GIFTCARD_ADMINISTRAR, "editar"),
    # 0058: aprobar una auditoría es del Dueño y de Distribución.
    ("dueno", Recurso.STOCK_AUDITORIA_APROBAR, "editar"),
    ("distribucion", Recurso.STOCK_AUDITORIA_APROBAR, "editar"),
    # 0063: revisar un remito recibido con diferencia.
    ("dueno", Recurso.STOCK_REMITO_REVISAR, "editar"),
    ("distribucion", Recurso.STOCK_REMITO_REVISAR, "editar"),
    # 0058 (materializado del general): retiro de caja, motivos de baja,
    # promociones y dólar.
    ("supervisor", Recurso.CAJA_RETIRO, "crear"),
    ("vendedor", Recurso.CAJA_RETIRO, "crear"),
    ("dueno", Recurso.STOCK_MOTIVOS_BAJA, "editar"),
    ("supervisor", Recurso.PROMOCIONES, "editar"),
    ("distribucion", Recurso.DOLAR_CAMBIO_MASIVO, "editar"),
])
def test_los_recursos_que_dejaron_las_migraciones(permisos, rol, recurso, accion):
    assert _puede(permisos, rol, recurso, accion)


@pytest.mark.parametrize("rol, recurso, accion", [
    # 0058: la vendedora nunca da de baja.
    ("vendedor", Recurso.STOCK_BAJA, "crear"),
    ("vendedor", Recurso.GIFTCARD_ADMINISTRAR, "editar"),
    ("supervisor", Recurso.STOCK_AUDITORIA_APROBAR, "editar"),
])
def test_lo_que_no_tiene_cada_rol(permisos, rol, recurso, accion):
    assert not _puede(permisos, rol, recurso, accion)


def test_los_permisos_generales_que_dejaron_las_migraciones(permisos):
    # 0027: Caja para quienes operan el local.
    for rol in ("supervisor", "vendedor"):
        assert permisos[(rol, "caja", None)]["ver"] and permisos[(rol, "caja", None)]["crear"]
    # 0033: la vendedora arma y manda remitos.
    assert permisos[("vendedor", "stock", None)]["crear"]
