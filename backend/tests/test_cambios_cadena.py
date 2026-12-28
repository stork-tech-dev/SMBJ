"""
Tests de los cambios en cadena y del historial que muestra el popup.

El ticket de un cambio (`codigo_cambio_nuevo`) sirve para volver a cambiar
lo que el cliente se llevó: venta → cambio 1 → cambio 2… Al ingresar un
código, `GET /cambios/ticket` trae además el historial de cambios anteriores
de esos productos y si el ticket pasó el plazo habitual de Ajustes.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.models.cambio import TipoCambio
from app.services import cambios as servicio_cambios
from app.services import medios_pago as servicio_medios
from app.services import ventas as servicio_ventas
from app.services.roles import ReglaDeNegocio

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
from tests.test_cambios import _cliente, hacer_venta, venta  # noqa: F401


def _efectivo(db):
    return next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")


def _cambiar(db, autor, local, codigo, llevar, item=None):
    """
    Cambio común con el ticket `codigo`: devuelve `item` (o, sin él, lo único
    disponible del ticket) y se lleva `llevar`. Confirmado.
    """
    ticket = servicio_cambios.items_del_ticket(db, codigo)
    item = item or next(i for i in ticket["items"] if i["disponible"])
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id, codigos_cambio=[codigo],
    )
    servicio_cambios.agregar_item_devuelto(
        db, cambio, item["variante_id"], item["venta_item_id"], item["retiro_mercaderia_id"],
        item["cambio_item_nuevo_id"],
    )
    servicio_cambios.agregar_item_nuevo(db, cambio, llevar.id)
    db.flush()
    db.refresh(cambio)
    servicio_cambios.confirmar_cambio(db, autor, cambio, medio_pago_diferencia_id=_efectivo(db).id)
    db.flush()
    return cambio


@pytest.fixture
def productos(crear_variante, con_stock):
    collar = crear_variante("Collar", "1500")
    pulsera = crear_variante("Pulsera", "1800")
    for v in (collar, pulsera):
        con_stock(v, 5)
    return collar, pulsera


# ── La cadena ───────────────────────────────────────────────────────────────


def test_el_ticket_de_un_cambio_sirve_para_volver_a_cambiar(db, autor, local, hacer_venta, productos):
    collar, pulsera = productos
    venta = hacer_venta("Anillo", "1000")
    primero = _cambiar(db, autor, local, venta.codigo_cambio, collar)

    ticket = servicio_cambios.items_del_ticket(db, primero.codigo_cambio_nuevo)
    assert ticket["origen"] == "cambio"
    [item] = ticket["items"]
    assert item["variante_id"] == collar.id and item["disponible"]
    assert item["precio"] == Decimal("1500")

    segundo = _cambiar(db, autor, local, primero.codigo_cambio_nuevo, pulsera)
    [devuelto] = segundo.items_devueltos
    # Se reconoce el precio con el que entró en el cambio anterior.
    assert devuelto.precio_reconocido == Decimal("1500")
    assert devuelto.cambio_item_nuevo_id == item["cambio_item_nuevo_id"]
    assert segundo.diferencia == Decimal("300")
    assert segundo.contador_cambios_previos == 1

    # La unidad ya devuelta no se ofrece más.
    ticket = servicio_cambios.items_del_ticket(db, primero.codigo_cambio_nuevo)
    assert ticket["items"][0]["disponible"] is False


def test_sin_indicar_la_unidad_se_toma_la_del_ticket_del_cambio(db, autor, local, hacer_venta, productos):
    """El buscador de escritorio no conoce la unidad: se resuelve por la variante."""
    collar, pulsera = productos
    primero = _cambiar(db, autor, local, hacer_venta("Anillo", "1000").codigo_cambio, collar)
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[primero.codigo_cambio_nuevo],
    )
    item, avisos = servicio_cambios.agregar_item_devuelto(db, cambio, collar.id)
    assert item.cambio_item_nuevo_id == primero.items_nuevos[0].id
    assert avisos == ["Este producto ya se cambió 1 vez antes."]

    with pytest.raises(ReglaDeNegocio, match="no es uno de los que se llevó"):
        servicio_cambios.agregar_item_devuelto(db, cambio, pulsera.id)


def test_la_misma_unidad_no_se_devuelve_dos_veces(db, autor, local, hacer_venta, productos):
    collar, pulsera = productos
    primero = _cambiar(db, autor, local, hacer_venta("Anillo", "1000").codigo_cambio, collar)
    pendientes = []
    for _ in range(2):
        cambio, _ = servicio_cambios.iniciar_cambio(
            db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
            codigos_cambio=[primero.codigo_cambio_nuevo],
        )
        servicio_cambios.agregar_item_devuelto(db, cambio, collar.id)
        servicio_cambios.agregar_item_nuevo(db, cambio, pulsera.id)
        db.flush()
        db.refresh(cambio)
        pendientes.append(cambio)

    servicio_cambios.confirmar_cambio(db, autor, pendientes[0], medio_pago_diferencia_id=_efectivo(db).id)
    db.flush()
    with pytest.raises(ReglaDeNegocio, match="ya se devolvió en otro cambio confirmado"):
        servicio_cambios.confirmar_cambio(
            db, autor, pendientes[1], medio_pago_diferencia_id=_efectivo(db).id
        )


# La gift card física ya no lleva ticket (sesión 12): ver test_giftcard_canje.
@pytest.mark.parametrize("tipo", [TipoCambio.PROMOCION])
def test_el_ticket_de_un_cambio_solo_va_en_un_cambio_comun(db, autor, local, hacer_venta, productos, tipo):
    primero = _cambiar(db, autor, local, hacer_venta("Anillo", "1000").codigo_cambio, productos[0])
    with pytest.raises(ReglaDeNegocio, match="cambio común"):
        servicio_cambios.iniciar_cambio(
            db, autor, tipo=tipo, punto_de_venta_id=local.id,
            codigos_cambio=[primero.codigo_cambio_nuevo],
        )


def test_anulada_la_venta_el_ticket_del_cambio_ya_no_sirve(db, autor, local, hacer_venta, productos):
    venta = hacer_venta("Anillo", "1000")
    primero = _cambiar(db, autor, local, venta.codigo_cambio, productos[0])
    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()

    # Anular la venta anula también su cambio: su ticket ya no sirve.
    with pytest.raises(ReglaDeNegocio, match="se anuló"):
        servicio_cambios.items_del_ticket(db, primero.codigo_cambio_nuevo)


def test_anular_la_venta_anula_toda_la_cadena_de_cambios(db, autor, local, hacer_venta, productos):
    """La venta completa: se anulan sus cambios, también los de la cadena, del último al primero."""
    from app.models.cambio import EstadoCambio

    collar, pulsera = productos
    venta = hacer_venta("Anillo", "1000")
    primero = _cambiar(db, autor, local, venta.codigo_cambio, collar)
    segundo = _cambiar(db, autor, local, primero.codigo_cambio_nuevo, pulsera)

    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()
    assert (primero.estado, segundo.estado) == (EstadoCambio.ANULADO, EstadoCambio.ANULADO)
    assert segundo.fecha_anulacion <= primero.fecha_anulacion


def test_los_puntos_de_la_cadena_quedan_en_la_venta_raiz(db, autor, local, hacer_venta, crear_variante, con_stock):
    from app.services import clientes as servicio_clientes

    ana = _cliente(db, autor, "Gómez", "30111222")
    venta = hacer_venta("Anillo", "10000", cliente=ana)
    collar = crear_variante("Collar", "15000")
    pulsera = crear_variante("Pulsera", "18000")
    for v in (collar, pulsera):
        con_stock(v, 3)

    primero = _cambiar(db, autor, local, venta.codigo_cambio, collar)
    _cambiar(db, autor, local, primero.codigo_cambio_nuevo, pulsera)

    # Lo que tiene hoy es la pulsera: sus puntos, ni más ni menos.
    esperado = servicio_clientes.puntos_por_venta(db, Decimal("18000"))
    assert servicio_clientes.saldo_puntos(db, ana.id) == esperado


# ── Historial para el popup ─────────────────────────────────────────────────


def test_un_ticket_nuevo_no_tiene_historial(db, venta):
    ticket = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)
    assert ticket["historial"] == []
    assert ticket["fuera_de_plazo"] is False and ticket["dias"] == 0


def test_el_historial_muestra_la_cadena_del_mas_viejo_al_mas_nuevo(db, autor, local, hacer_venta, productos):
    collar, pulsera = productos
    primero = _cambiar(db, autor, local, hacer_venta("Anillo", "1000").codigo_cambio, collar)
    segundo = _cambiar(db, autor, local, primero.codigo_cambio_nuevo, pulsera)

    historial = servicio_cambios.items_del_ticket(db, segundo.codigo_cambio_nuevo)["historial"]
    assert [h["cambio_id"] for h in historial] == [primero.id, segundo.id]
    assert [p["descripcion"] for p in historial[0]["devueltos"]] == ["Anillo"]
    assert [p["descripcion"] for p in historial[0]["nuevos"]] == ["Collar"]
    assert [p["descripcion"] for p in historial[1]["devueltos"]] == ["Collar"]
    assert historial[1]["nuevos"][0]["codigo"] == pulsera.codigo_con_verificador
    assert "foto_url" in historial[1]["nuevos"][0]
    assert historial[1]["punto_de_venta"] == local.nombre


def test_el_historial_de_un_ticket_incluye_los_cambios_de_sus_otros_productos(
    db, autor, local, venta, productos,
):
    """Compró Anillo y Aro; ya cambió el Anillo. Vuelve con el mismo ticket por el Aro."""
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio = _cambiar(db, autor, local, venta.codigo_cambio, productos[0], item=anillo)

    historial = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["historial"]
    assert [h["cambio_id"] for h in historial] == [cambio.id]


def test_el_ticket_fuera_del_plazo_de_ajustes_avisa(db, autor, local, hacer_venta, productos):
    from app.services.configuracion import obtener_configuracion

    venta = hacer_venta("Anillo", "1000")
    venta.created_at -= timedelta(days=45)
    db.flush()

    ticket = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)
    assert (ticket["dias"], ticket["plazo"], ticket["fuera_de_plazo"]) == (45, 30, True)

    obtener_configuracion(db).dias_plazo_cambio = 60
    db.flush()
    assert servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["fuera_de_plazo"] is False


def test_el_plazo_del_ticket_de_un_cambio_corre_desde_el_cambio(db, autor, local, hacer_venta, productos):
    venta = hacer_venta("Anillo", "1000")
    venta.created_at -= timedelta(days=90)
    db.flush()
    primero = _cambiar(db, autor, local, venta.codigo_cambio, productos[0])

    ticket = servicio_cambios.items_del_ticket(db, primero.codigo_cambio_nuevo)
    assert ticket["dias"] == 0 and ticket["fuera_de_plazo"] is False


def test_api_ticket_de_un_cambio_con_historial(client, db, autor, local, hacer_venta, productos):
    collar, pulsera = productos
    primero = _cambiar(db, autor, local, hacer_venta("Anillo", "1000").codigo_cambio, collar)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get("/api/v1/cambios/ticket", params={"codigo": primero.codigo_cambio_nuevo})
    assert resp.status_code == 200, resp.text
    datos = resp.json()
    assert datos["origen"] == "cambio"
    assert datos["items"][0]["cambio_item_nuevo_id"] == primero.items_nuevos[0].id
    assert len(datos["historial"]) == 1
    assert {"fecha", "dias", "plazo", "fuera_de_plazo"} <= set(datos)


def test_con_el_ticket_original_cada_cambio_muestra_el_codigo_nuevo_que_dio(
    db, autor, local, venta, productos,
):
    """
    Ticket de Anillo y Aro: cambia el Anillo y, otro día, el Aro, siempre con
    el ticket original. Al volver con ese ticket, cada cambio del historial
    trae el código nuevo que dio: con ese se sigue cambiando lo que se llevó.
    """
    from app.schemas.cambios import TicketCambioResponse

    anillo, aro = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"]
    primero = _cambiar(db, autor, local, venta.codigo_cambio, productos[0], item=anillo)
    segundo = _cambiar(db, autor, local, venta.codigo_cambio, productos[1], item=aro)

    ticket = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)
    assert [h["codigo_cambio_nuevo"] for h in ticket["historial"]] == [
        primero.codigo_cambio_nuevo, segundo.codigo_cambio_nuevo,
    ]
    assert all(h["codigo_cambio_nuevo"] for h in ticket["historial"])
    # Lo que devuelve la API (`GET /cambios/ticket`) lo incluye.
    respuesta = TicketCambioResponse.model_validate(ticket).model_dump()
    assert respuesta["historial"][1]["codigo_cambio_nuevo"] == segundo.codigo_cambio_nuevo

    # Con el código nuevo se sigue: ofrece lo que se llevó.
    siguiente = servicio_cambios.items_del_ticket(db, segundo.codigo_cambio_nuevo)
    assert [i["descripcion"] for i in siguiente["items"] if i["disponible"]] == ["Pulsera"]


def test_el_popup_ofrece_seguir_con_el_codigo_nuevo_en_la_pc_y_el_celular():
    from pathlib import Path

    plantillas = Path(__file__).resolve().parents[1] / "app" / "templates"
    modal = (plantillas / "components" / "modal_historial_cambio.html").read_text()
    assert "h.codigo_cambio_nuevo" in modal and "usar-codigo-cambio" in modal
    for pantalla in ("pages/cambios/desktop/nuevo.html", "pages/cambios/mobile/tipo.html"):
        assert '@usar-codigo-cambio.window="seguirConCodigo($event.detail)"' in (plantillas / pantalla).read_text()
