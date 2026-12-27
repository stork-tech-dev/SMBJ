"""
La diferencia cobrada en un cambio suma en los reportes de ventas.

Lo que la clienta paga de diferencia entra en la caja del turno, y es venta
del local y de la vendedora que hizo el cambio: suma en "Ventas por local",
"Resumen diario" y "Productividad de vendedoras", y en sus Excel. La que
queda a favor de la clienta (no se devuelve) no suma, y un cambio que no
está confirmado tampoco.
"""

from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.models.cambio import TipoCambio
from app.reports import reportes_productividad_excel
from app.reports.resumen_diario_excel import generar_xls_resumen_diario
from app.reports.resumen_por_punto_excel import generar_xls_resumen_por_punto
from app.services import cambios as servicio_cambios
from app.services import reportes_productividad
from app.services import ventas as servicio_ventas

from tests.test_arqueo import (  # noqa: F401
    LIBRE,
    autor,
    catalogo,
    con_stock,
    config,
    crear_variante,
    dispositivo,
    local,
)
from tests.test_cambios import hacer_venta  # noqa: F401
from tests.test_cambios_cadena import _cambiar


@pytest.fixture
def escenario(db, autor, local, hacer_venta, crear_variante, con_stock):
    """
    Venta de $1.000 y otra de $500 (ventas: $1.500).
    - Cambio que paga $500: el Anillo de $1.000 por un Collar de $1.500.
    - Cambio a favor de la clienta (−$200): el Aro de $500 por un Dije de $300.
    - Un cambio pendiente, que todavía no cobró nada.
    """
    collar = crear_variante("Collar", "1500")
    dije = crear_variante("Dije", "300")
    for v in (collar, dije):
        con_stock(v, 5)
    anillo = hacer_venta("Anillo", "1000")
    aro = hacer_venta("Aro", "500")
    paga = _cambiar(db, autor, local, anillo.codigo_cambio, collar)
    a_favor = _cambiar(db, autor, local, aro.codigo_cambio, dije)
    assert (paga.diferencia, a_favor.diferencia) == (Decimal("500"), Decimal("-200"))

    pendiente, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[hacer_venta("Pulsera", "800").codigo_cambio],
    )
    pendiente.diferencia = Decimal("999")
    db.flush()
    return paga


def test_ventas_por_local_suma_la_diferencia_cobrada(db, local, escenario):
    filas, medios = servicio_ventas.resumen_por_punto_de_venta(db)
    fila = next(f for f in filas if f["punto_de_venta_id"] == local.id)
    # $1.000 + $500 + $800 de ventas, + $500 de diferencia del cambio.
    assert fila["total"] == Decimal("2800")
    assert fila["diferencias_cambios"] == Decimal("500")
    assert sum(fila["porcentajes"].values()) == pytest.approx(100)

    hoja = load_workbook(BytesIO(generar_xls_resumen_por_punto(filas, medios))).active
    assert [c.value for c in hoja[1]][:3] == ["Local", "Total", "Dif. cambios"]
    fila_xls = next(r for r in hoja.iter_rows(min_row=2, values_only=True) if r[0] == local.nombre)
    assert fila_xls[1:3] == (2800, 500)


def test_resumen_diario_suma_la_diferencia_en_el_turno(db, local, escenario):
    filas = servicio_ventas.resumen_diario_consolidado(db, date.today(), local.id)
    assert len(filas) == 1
    turno = filas[0]
    assert turno["turno_id"] == escenario.turno_id
    assert (turno["cantidad_ventas"], turno["cantidad_cambios"]) == (3, 1)
    assert turno["diferencias_cambios"] == Decimal("500")
    assert turno["total"] == Decimal("2800")

    hoja = load_workbook(BytesIO(generar_xls_resumen_diario(filas))).active
    assert [c.value for c in hoja[1]] == ["Local", "Turno", "Cant. ventas", "Dif. cambios", "Total"]
    assert [c.value for c in hoja[2]][2:] == [3, 500, 2800]


def test_productividad_suma_el_importe_de_los_cambios_de_la_vendedora(db, autor, escenario):
    hoy = date.today()
    datos = reportes_productividad.vendedores(db, hoy, hoy)
    fila = next(f for f in datos["filas"] if f["usuario_id"] == autor.id)
    # Cuenta los dos cambios confirmados, pero solo suma la diferencia cobrada.
    assert fila["cambios"] == 2
    assert fila["importe_cambios"] == Decimal("500")
    assert fila["importe"] == Decimal("2800")
    assert datos["totales"]["importe_cambios"] == Decimal("500")

    hoja = load_workbook(BytesIO(reportes_productividad_excel.xls_vendedores(datos))).active
    assert [c.value for c in hoja[1]][-2:] == ["Cambios", "Importe cambios"]
    assert [c.value for c in hoja[2]][-2:] == [2, 500]


def test_sin_diferencia_cobrada_los_reportes_quedan_igual(db, local, hacer_venta):
    """Una venta sola: el campo nuevo viene en 0 y el total es el de siempre."""
    hacer_venta("Anillo", "1000")
    fila = next(f for f in servicio_ventas.resumen_por_punto_de_venta(db)[0]
                if f["punto_de_venta_id"] == local.id)
    assert (fila["total"], fila["diferencias_cambios"]) == (Decimal("1000"), Decimal("0"))
    turno = servicio_ventas.resumen_diario_consolidado(db, date.today(), local.id)[0]
    assert (turno["total"], turno["cantidad_cambios"]) == (Decimal("1000"), 0)
