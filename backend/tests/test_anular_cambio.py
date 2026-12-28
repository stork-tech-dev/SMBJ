"""
Anular un cambio confirmado, y anular la venta completa con sus cambios.

- El último cambio se anula solo: lo que la clienta se llevó vuelve al stock,
  lo que había devuelto sale otra vez, los puntos se revierten y la caja
  devuelve la diferencia cobrada. De a uno, del último al primero.
- La venta completa anula todos sus cambios y la venta: el stock queda como
  antes de la venta y la caja devuelve la venta y las diferencias.
- Lo que se devuelve sale de la caja abierta al anular, por el mismo medio:
  un turno ya cerrado no cambia.
- La vendedora anula solo lo de su turno abierto; la supervisora, cualquiera.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.core.permisos import ROL_SUPERVISOR, ROL_VENDEDOR
from app.models.cambio import EstadoCambio, TipoCambio
from app.services import arqueo as servicio_arqueo
from app.services import cambios as servicio_cambios
from app.services import reportes_caja
from app.services import turnos as servicio_turnos
from app.services import ventas as servicio_ventas
from app.services.roles import NoEncontrado, ReglaDeNegocio
from app.services.stock import cantidad_en

from tests.test_arqueo import (  # noqa: F401
    LIBRE,
    _cerrar_declarando_efectivo,
    autor,
    catalogo,
    con_stock,
    config,
    crear_variante,
    dispositivo,
    local,
)
from tests.test_cambios import _cliente, hacer_venta, venta  # noqa: F401
from tests.test_cambios_cadena import _cambiar, _efectivo


def _efectivo_esperado(db, local):
    return servicio_arqueo.efectivo_esperado(servicio_turnos.obtener_turno_activo(local.id, db).id, db)


def _abrir_con(db, local, autor, efectivo):
    """Abre el turno siguiente con ese efectivo de apertura (de ahí sale la devolución)."""
    return servicio_turnos.abrir_turno(
        punto_de_venta_id=local.id, usuario_id=autor.id,
        efectivo_apertura=efectivo, notas=None, db=db,
    )


@pytest.fixture
def collar(crear_variante, con_stock):
    variante = crear_variante("Collar", "19000")
    con_stock(variante, 5)
    return variante


@pytest.fixture
def con_cambio(db, autor, local, hacer_venta, collar):
    """V-000139: venta de $15.000 y un cambio que cobró $4.000 de diferencia en efectivo."""
    venta = hacer_venta("Anillo", "15000")
    cambio = _cambiar(db, autor, local, venta.codigo_cambio, collar)
    assert cambio.diferencia == Decimal("4000")
    return venta, cambio


# ── Anular el último cambio ─────────────────────────────────────────────────


def test_anular_el_cambio_deshace_stock_y_devuelve_la_diferencia(db, autor, local, con_cambio, collar):
    venta, cambio = con_cambio
    anillo_id = venta.items[0].variante_id
    stock_anillo, stock_collar = cantidad_en(db, anillo_id, local.id), cantidad_en(db, collar.id, local.id)
    efectivo = _efectivo_esperado(db, local)

    servicio_cambios.anular_cambio(db, autor, cambio, motivo="se arrepintió")
    db.flush()

    assert cambio.estado == EstadoCambio.ANULADO
    assert (cambio.usuario_anulacion_id, cambio.motivo_anulacion) == (autor.id, "se arrepintió")
    # Lo que se llevó vuelve; lo que había devuelto sale otra vez.
    assert cantidad_en(db, collar.id, local.id) == stock_collar + 1
    assert cantidad_en(db, anillo_id, local.id) == stock_anillo - 1
    # La caja abierta devuelve los $4.000.
    assert _efectivo_esperado(db, local) == efectivo - Decimal("4000")
    # El ticket del cambio ya no sirve, y el anillo se puede volver a cambiar.
    with pytest.raises(ReglaDeNegocio, match="se anuló"):
        servicio_cambios.items_del_ticket(db, cambio.codigo_cambio_nuevo)
    ticket = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)
    assert [i["disponible"] for i in ticket["items"]] == [True]
    assert ticket["historial"] == []


def test_anular_el_cambio_revierte_los_puntos(db, autor, local, hacer_venta, collar):
    from app.services import clientes as servicio_clientes

    ana = _cliente(db, autor, "Gómez", "30111222")
    venta = hacer_venta("Anillo", "15000", cliente=ana)
    antes = servicio_clientes.saldo_puntos(db, ana.id)
    cambio = _cambiar(db, autor, local, venta.codigo_cambio, collar)
    assert servicio_clientes.saldo_puntos(db, ana.id) != antes

    servicio_cambios.anular_cambio(db, autor, cambio)
    db.flush()
    assert servicio_clientes.saldo_puntos(db, ana.id) == antes


def test_los_cambios_se_anulan_del_ultimo_al_primero(db, autor, local, venta, collar, crear_variante, con_stock):
    """Un ticket de dos productos con dos cambios: primero el más nuevo."""
    dije = crear_variante("Dije", "900")
    con_stock(dije, 5)
    anillo, aro = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"]
    primero = _cambiar(db, autor, local, venta.codigo_cambio, collar, item=anillo)
    segundo = _cambiar(db, autor, local, venta.codigo_cambio, dije, item=aro)

    with pytest.raises(ReglaDeNegocio, match=f"Primero anulá el cambio #{segundo.id}"):
        servicio_cambios.anular_cambio(db, autor, primero)
    servicio_cambios.anular_cambio(db, autor, segundo)
    servicio_cambios.anular_cambio(db, autor, primero)
    assert (primero.estado, segundo.estado) == (EstadoCambio.ANULADO, EstadoCambio.ANULADO)


def test_en_una_cadena_se_anula_primero_el_cambio_mas_nuevo(db, autor, local, con_cambio, crear_variante, con_stock):
    venta, cambio = con_cambio
    pulsera = crear_variante("Pulsera", "20000")
    con_stock(pulsera, 5)
    segundo = _cambiar(db, autor, local, cambio.codigo_cambio_nuevo, pulsera)

    with pytest.raises(ReglaDeNegocio, match=f"Primero anulá el cambio #{segundo.id}"):
        servicio_cambios.anular_cambio(db, autor, cambio)
    servicio_cambios.anular_cambio(db, autor, segundo)
    # Anulado el segundo, el ticket del primero vuelve a ofrecer el collar.
    ticket = servicio_cambios.items_del_ticket(db, cambio.codigo_cambio_nuevo)
    assert [i["disponible"] for i in ticket["items"]] == [True]


def test_solo_se_anulan_cambios_confirmados(db, autor, local, hacer_venta):
    venta = hacer_venta("Anillo", "1000")
    pendiente, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id, codigos_cambio=[venta.codigo_cambio],
    )
    with pytest.raises(ReglaDeNegocio, match="solo se anulan los confirmados"):
        servicio_cambios.anular_cambio(db, autor, pendiente)


# ── Anular la venta completa ────────────────────────────────────────────────


def test_anular_la_venta_completa_devuelve_la_venta_y_la_diferencia(db, autor, local, con_cambio, collar):
    """El caso del pedido: $15.000 + $4.000 de diferencia salen de la caja."""
    venta, cambio = con_cambio
    anillo_id = venta.items[0].variante_id
    stock_anillo, stock_collar = cantidad_en(db, anillo_id, local.id), cantidad_en(db, collar.id, local.id)
    efectivo = _efectivo_esperado(db, local)

    opciones = servicio_ventas.opciones_de_anulacion(db, venta)
    assert (opciones["cambios"], opciones["ultimo_cambio"]["id"]) == (1, cambio.id)
    assert (opciones["devolver_venta"], opciones["devolver_cambios"]) == (Decimal("15000"), Decimal("4000"))

    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()

    assert cambio.estado == EstadoCambio.ANULADO
    assert _efectivo_esperado(db, local) == efectivo - Decimal("19000")
    # El stock, como antes de la venta: el anillo ya había vuelto con el
    # cambio (sale con su anulación y vuelve con la de la venta), y el collar
    # que se llevó vuelve.
    assert cantidad_en(db, anillo_id, local.id) == stock_anillo
    assert cantidad_en(db, collar.id, local.id) == stock_collar + 1


def test_una_venta_sin_cambios_se_anula_como_siempre(db, autor, local, hacer_venta):
    venta = hacer_venta("Anillo", "1000")
    assert servicio_ventas.opciones_de_anulacion(db, venta)["cambios"] == 0
    efectivo = _efectivo_esperado(db, local)
    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()
    assert _efectivo_esperado(db, local) == efectivo - Decimal("1000")


def test_un_cambio_que_junto_otro_ticket_se_anula_primero_solo(db, autor, local, hacer_venta, collar):
    t1 = hacer_venta("Anillo", "1000")
    t2 = hacer_venta("Aro", "500")
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[t1.codigo_cambio, t2.codigo_cambio],
    )
    for venta in (t1, t2):
        item = venta.items[0]
        servicio_cambios.agregar_item_devuelto(db, cambio, item.variante_id, item.id)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)
    db.flush()
    db.refresh(cambio)
    servicio_cambios.confirmar_cambio(db, autor, cambio, medio_pago_diferencia_id=_efectivo(db).id)
    db.flush()

    assert "juntó otro ticket" in servicio_ventas.opciones_de_anulacion(db, t1)["bloqueo"]
    with pytest.raises(ReglaDeNegocio, match="juntó otro ticket"):
        servicio_ventas.anular_venta(db, autor, t1)
    servicio_cambios.anular_cambio(db, autor, cambio)
    servicio_ventas.anular_venta(db, autor, t1)
    servicio_ventas.anular_venta(db, autor, t2)


# ── La caja: lo devuelto sale del turno abierto ─────────────────────────────


def test_anular_en_otro_turno_no_cambia_el_turno_cerrado(db, autor, local, con_cambio):
    venta, cambio = con_cambio
    viejo = servicio_turnos.obtener_turno_activo(local.id, db)
    esperado_viejo = servicio_arqueo.efectivo_esperado(viejo.id, db)
    _cerrar_declarando_efectivo(db, autor, viejo, esperado_viejo)
    nuevo = _abrir_con(db, local, autor, 20000)

    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()

    assert venta.turno_anulacion_id == nuevo.id and cambio.turno_anulacion_id == nuevo.id
    assert servicio_arqueo.efectivo_esperado(viejo.id, db) == esperado_viejo
    # El nuevo arrancó con $20.000 y devolvió $19.000.
    assert servicio_arqueo.efectivo_esperado(nuevo.id, db) == Decimal("1000")
    pagos = servicio_arqueo._pagos_del_turno(nuevo, db)
    diferencias = servicio_arqueo._diferencias_cambio_del_turno(nuevo.id, db)
    efectivo_id = _efectivo(db).id
    assert (pagos[efectivo_id], diferencias[efectivo_id]) == (Decimal("-15000"), Decimal("-4000"))

    movimientos = reportes_caja.movimientos(db, date.today(), local.id)["turnos"]
    del_nuevo = next(t for t in movimientos if t["turno_id"] == nuevo.id)["movimientos"]
    devoluciones = {m["detalle"].split(" — ")[0]: m["egreso"] for m in del_nuevo if m["egreso"]}
    assert devoluciones == {
        f"Devolución de la venta {venta.numero}": Decimal("15000"),
        f"Devolución del cambio #{cambio.id}": Decimal("4000"),
    }
    del_viejo = next(t for t in movimientos if t["turno_id"] == viejo.id)["movimientos"]
    assert sum(m["ingreso"] for m in del_viejo if m["tipo"] in ("venta", "cambio")) == Decimal("19000")


def test_sin_caja_abierta_no_se_devuelve(db, autor, local, con_cambio):
    venta, cambio = con_cambio
    turno = servicio_turnos.obtener_turno_activo(local.id, db)
    _cerrar_declarando_efectivo(db, autor, turno, servicio_arqueo.efectivo_esperado(turno.id, db))

    with pytest.raises(ReglaDeNegocio, match="tiene que haber una caja abierta"):
        servicio_cambios.anular_cambio(db, autor, cambio)
    with pytest.raises(ReglaDeNegocio, match="tiene que haber una caja abierta"):
        servicio_ventas.anular_venta(db, autor, venta)


# ── Quién puede ─────────────────────────────────────────────────────────────


def test_la_vendedora_anula_solo_lo_de_su_turno_abierto(
    db, autor, local, con_cambio, crear_usuario, asegurar_turno,
):
    venta, cambio = con_cambio
    vendedora = crear_usuario("vende", ROL_VENDEDOR)
    supervisora = crear_usuario("super", ROL_SUPERVISOR)

    viejo = servicio_turnos.obtener_turno_activo(local.id, db)
    _cerrar_declarando_efectivo(db, autor, viejo, servicio_arqueo.efectivo_esperado(viejo.id, db))
    _abrir_con(db, local, autor, 20000)

    with pytest.raises(ReglaDeNegocio, match="solo la supervisora o una cuenta autorizada"):
        servicio_cambios.anular_cambio(db, vendedora, cambio)
    with pytest.raises(ReglaDeNegocio, match="solo la supervisora o una cuenta autorizada"):
        servicio_ventas.anular_venta(db, vendedora, venta)
    servicio_cambios.anular_cambio(db, supervisora, cambio)
    servicio_ventas.anular_venta(db, supervisora, venta)


def test_la_vendedora_anula_el_cambio_y_la_venta_de_su_turno(db, local, con_cambio, crear_usuario):
    venta, cambio = con_cambio
    vendedora = crear_usuario("vende", ROL_VENDEDOR)
    servicio_cambios.anular_cambio(db, vendedora, cambio)
    servicio_ventas.anular_venta(db, vendedora, venta)
    assert venta.usuario_anulacion_id == vendedora.id


# ── API ─────────────────────────────────────────────────────────────────────


def test_api_opciones_y_anular_el_cambio(client, db, autor, con_cambio):
    venta, cambio = con_cambio
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    opciones = client.get(f"/api/v1/ventas/{venta.id}/anulacion").json()
    assert opciones["cambios"] == 1 and opciones["ultimo_cambio"]["id"] == cambio.id
    assert [p["descripcion"] for p in opciones["ultimo_cambio"]["nuevos"]] == ["Collar"]

    resp = client.post(f"/api/v1/cambios/{cambio.id}/anular", json={"motivo": "error"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["estado"] == "anulado"
    assert client.post(f"/api/v1/cambios/{cambio.id}/anular", json={}).status_code == 409


def test_el_listado_para_anular_trae_las_ventas_con_un_cambio_del_turno(db, autor, local, con_cambio, asegurar_turno):
    """En el celular: una venta de un turno anterior con un cambio de hoy también se ofrece."""
    from app.core.device_scope import DeviceScope

    venta, cambio = con_cambio
    viejo = servicio_turnos.obtener_turno_activo(local.id, db)
    _cerrar_declarando_efectivo(db, autor, viejo, servicio_arqueo.efectivo_esperado(viejo.id, db))
    nuevo = asegurar_turno(local.id, autor.id)
    # Un cambio del turno nuevo sobre la venta del anterior.
    cambio.turno_id = nuevo.id
    db.flush()

    scope = DeviceScope(restringido=False, punto_de_venta_id=None, sin_asignacion=False)
    solo_cobradas, _ = servicio_ventas.listar_ventas(db, scope, turno_id=nuevo.id)
    con_cambios, _ = servicio_ventas.listar_ventas(db, scope, turno_id=nuevo.id, con_cambios_del_turno=True)
    assert venta.id not in [v.id for v in solo_cobradas]
    assert venta.id in [v.id for v in con_cambios]


def test_las_dos_pantallas_usan_el_mismo_aviso_de_anulacion():
    from pathlib import Path

    plantillas = Path(__file__).resolve().parents[1] / "app" / "templates" / "pages" / "ventas"
    for pantalla in ("desktop/listado.html", "mobile/anular.html"):
        assert "{{ opciones_anulacion() }}" in (plantillas / pantalla).read_text()


def test_un_cambio_pendiente_con_el_ticket_de_uno_anulado_no_se_confirma(
    db, autor, local, con_cambio, crear_variante, con_stock,
):
    """Si no, lo que se llevó en el primero volvería al stock dos veces."""
    venta, cambio = con_cambio
    pulsera = crear_variante("Pulsera", "20000")
    con_stock(pulsera, 5)
    pendiente, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[cambio.codigo_cambio_nuevo],
    )
    item = servicio_cambios.items_del_ticket(db, cambio.codigo_cambio_nuevo)["items"][0]
    servicio_cambios.agregar_item_devuelto(
        db, pendiente, item["variante_id"], None, None, item["cambio_item_nuevo_id"],
    )
    servicio_cambios.agregar_item_nuevo(db, pendiente, pulsera.id)
    db.flush()
    db.refresh(pendiente)

    servicio_cambios.anular_cambio(db, autor, cambio)
    with pytest.raises(ReglaDeNegocio, match=f"El cambio #{cambio.id} del ticket se anuló"):
        servicio_cambios.confirmar_cambio(db, autor, pendiente, medio_pago_diferencia_id=_efectivo(db).id)


def test_no_se_anula_un_cambio_del_que_depende_otro_confirmado(db, autor, local, con_cambio, crear_variante, con_stock):
    """Aunque se recorra en orden (`controlar_orden=False`), la cadena manda."""
    venta, cambio = con_cambio
    pulsera = crear_variante("Pulsera", "20000")
    con_stock(pulsera, 5)
    segundo = _cambiar(db, autor, local, cambio.codigo_cambio_nuevo, pulsera)
    with pytest.raises(ReglaDeNegocio, match=f"Primero anulá el cambio #{segundo.id}, que se hizo con el ticket"):
        servicio_cambios.anular_cambio(db, autor, cambio, controlar_orden=False)


# ── Controles de la revisión de seguridad ───────────────────────────────────


def test_no_se_devuelve_mas_efectivo_del_que_hay_en_la_caja(db, autor, local, con_cambio):
    """Como un retiro: la devolución en efectivo no puede pasar de lo que hay."""
    venta, cambio = con_cambio
    viejo = servicio_turnos.obtener_turno_activo(local.id, db)
    _cerrar_declarando_efectivo(db, autor, viejo, servicio_arqueo.efectivo_esperado(viejo.id, db))
    _abrir_con(db, local, autor, 10000)

    # La venta completa son $19.000 en efectivo: no alcanza, y no se toca nada.
    with pytest.raises(ReglaDeNegocio, match="no alcanza para la devolución"):
        servicio_ventas.anular_venta(db, autor, venta)
    assert cambio.estado == EstadoCambio.CONFIRMADO
    # El cambio solo son $4.000: sí.
    servicio_cambios.anular_cambio(db, autor, cambio)
    assert cambio.estado == EstadoCambio.ANULADO


def test_no_se_anula_un_cambio_de_una_venta_ya_anulada(db, autor, local, con_cambio):
    """Las ventas anuladas antes de la 0067 devolvían lo del cambio sin anularlo."""
    from app.models.venta import EstadoVenta

    venta, cambio = con_cambio
    venta.estado = EstadoVenta.ANULADA
    db.flush()
    with pytest.raises(ReglaDeNegocio, match="el cambio ya no se puede anular"):
        servicio_cambios.anular_cambio(db, autor, cambio)
    assert cambio.estado == EstadoCambio.CONFIRMADO


def test_la_devolucion_de_algo_cobrado_sin_turno_resta_en_la_caja(db, autor, local, con_cambio, hacer_venta):
    """`turno_id` NULL: la devolución igual sale del turno en que se anula."""
    venta, cambio = con_cambio
    turno = servicio_turnos.obtener_turno_activo(local.id, db)
    venta.turno_id = None
    cambio.turno_id = None
    db.flush()
    hacer_venta("Pulsera", "20000")  # el efectivo del que sale la devolución
    efectivo_id = _efectivo(db).id
    antes = servicio_arqueo._pagos_del_turno(turno, db).get(efectivo_id, Decimal("0"))
    diferencias_antes = servicio_arqueo._diferencias_cambio_del_turno(turno.id, db).get(
        efectivo_id, Decimal("0"),
    )

    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()

    assert servicio_arqueo._pagos_del_turno(turno, db)[efectivo_id] == antes - Decimal("15000")
    assert servicio_arqueo._diferencias_cambio_del_turno(turno.id, db)[efectivo_id] == (
        diferencias_antes - Decimal("4000")
    )


def test_cada_local_devuelve_de_su_caja(db, autor, local, hacer_venta, collar, crear_punto_de_venta):
    """
    Venta en un local y cambio en otro: la diferencia sale de la caja del
    local del cambio, y se controla contra el efectivo de ESA caja.
    """
    from app.models.punto_de_venta import TipoPuntoVenta
    from app.models.stock import TipoMovimiento
    from app.services import stock as servicio_stock

    otro = crear_punto_de_venta("MPJ", "Paseo del Jockey", TipoPuntoVenta.LOCAL)
    servicio_stock.aplicar_movimiento(
        db, autor, tipo=TipoMovimiento.INGRESO_PROVEEDOR, variante_id=collar.id,
        cantidad=2, punto_venta_destino_id=otro.id,
    )
    venta = hacer_venta("Anillo", "15000")
    hacer_venta("Pulsera", "20000")  # en la caja del primer local sobra efectivo
    _abrir_con(db, otro, autor, 0)
    cambio = _cambiar(db, autor, otro, venta.codigo_cambio, collar)
    # La caja del otro local cierra y abre con $1.000: no alcanza para los $4.000.
    turno_otro = servicio_turnos.obtener_turno_activo(otro.id, db)
    _cerrar_declarando_efectivo(db, autor, turno_otro, servicio_arqueo.efectivo_esperado(turno_otro.id, db))
    _abrir_con(db, otro, autor, 1000)

    with pytest.raises(ReglaDeNegocio, match=r"devolver \$4000.* hay \$1000"):
        servicio_ventas.anular_venta(db, autor, venta)
    assert cambio.estado == EstadoCambio.CONFIRMADO


# ── Migración 0068: los cambios de ventas anuladas antes ────────────────────


def _sql_0068():
    import importlib.util
    from pathlib import Path

    archivo = Path(__file__).parent.parent / "migrations/versions/0068_anular_cambios_de_ventas_anuladas.py"
    spec = importlib.util.spec_from_file_location("m0068", archivo)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo.SQL_UPGRADE


def test_la_0068_anula_el_cambio_de_una_venta_anulada_sin_mover_la_caja(
    db, autor, local, con_cambio, hacer_venta, collar,
):
    from sqlalchemy import text

    from app.models.venta import EstadoVenta

    venta, cambio = con_cambio
    vigente = hacer_venta("Pulsera", "1000")
    otro = _cambiar(db, autor, local, vigente.codigo_cambio, collar)
    turno = servicio_turnos.obtener_turno_activo(local.id, db)
    efectivo_id = _efectivo(db).id
    # Como dejaba las cosas la anulación de antes: la venta anulada en su
    # turno, el cambio confirmado.
    venta.estado = EstadoVenta.ANULADA
    venta.usuario_anulacion_id = autor.id
    venta.turno_anulacion_id = venta.turno_id
    db.flush()
    diferencias = servicio_arqueo._diferencias_cambio_del_turno(turno.id, db)[efectivo_id]

    db.execute(text(_sql_0068()))
    db.expire_all()

    assert cambio.estado == EstadoCambio.ANULADO
    assert (cambio.usuario_anulacion_id, cambio.turno_anulacion_id) == (autor.id, None)
    assert otro.estado == EstadoCambio.CONFIRMADO  # su venta sigue vigente
    # La caja no cambia: la diferencia no se devolvió por caja.
    assert servicio_arqueo._diferencias_cambio_del_turno(turno.id, db)[efectivo_id] == diferencias
    del_turno = next(
        t for t in reportes_caja.movimientos(db, date.today(), local.id)["turnos"]
        if t["turno_id"] == turno.id
    )["movimientos"]
    linea = next(m for m in del_turno if m["detalle"].startswith(f"Cambio #{cambio.id} "))
    assert linea["ingreso"] == Decimal("4000") and "sin devolución por caja" in linea["detalle"]
    # Y ya no se anula de nuevo.
    with pytest.raises(ReglaDeNegocio, match="solo se anulan los confirmados"):
        servicio_cambios.anular_cambio(db, autor, cambio)
