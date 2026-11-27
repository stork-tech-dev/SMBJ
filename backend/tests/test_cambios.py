"""
Tests de la primera pantalla del cambio en el celular: los productos del
ticket del código de cambio, para elegir ahí cuáles devuelve el cliente.
"""

from decimal import Decimal

import pytest

from app.models.cambio import TipoCambio
from app.services import cambios as servicio_cambios
from app.services import medios_pago as servicio_medios
from app.services import ventas as servicio_ventas
from app.services.roles import NoEncontrado, ReglaDeNegocio

# Los fixtures de venta de los tests de arqueo: local, dispositivo, catálogo
# con variantes y stock.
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


@pytest.fixture
def venta(db, autor, dispositivo, crear_variante, con_stock, asegurar_turno):
    """Venta confirmada de dos productos distintos, con su código de cambio."""
    anillo = crear_variante("Anillo", "1000")
    aro = crear_variante("Aro", "500")
    for v in (anillo, aro):
        con_stock(v, 5)

    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, LIBRE)
    for v in (anillo, aro):
        servicio_ventas.agregar_item(db, autor, venta, variante_id=v.id)
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")
    servicio_ventas.registrar_pagos(
        db, autor, venta, [{"medio_de_pago_id": efectivo.id, "monto": venta.total}]
    )
    servicio_ventas.confirmar_venta(db, autor, venta, LIBRE)
    db.flush()
    return venta


def test_items_del_ticket_trae_cada_producto_de_la_venta(db, venta):
    ticket = servicio_cambios.items_del_ticket(db, venta.codigo_cambio.lower())

    assert ticket["origen"] == "venta"
    assert [i["descripcion"] for i in ticket["items"]] == ["Anillo", "Aro"]
    assert all(i["disponible"] for i in ticket["items"])
    primero = ticket["items"][0]
    item_venta = min(venta.items, key=lambda i: i.id)
    assert primero["venta_item_id"] == item_venta.id
    # El código como está en la etiqueta: con el dígito verificador.
    variante = item_venta.variante
    assert primero["codigo"] == variante.codigo_completo + variante.verificador
    assert primero["precio"] == item_venta.precio_unitario
    assert "foto_url" in primero


def test_items_del_ticket_valida_el_codigo(db, venta):
    with pytest.raises(NoEncontrado):
        servicio_cambios.items_del_ticket(db, "ZZZZ9999")

    venta.codigo_cambio_activo = False
    db.flush()
    with pytest.raises(ReglaDeNegocio, match="ya fue utilizado"):
        servicio_cambios.items_del_ticket(db, venta.codigo_cambio)


def test_api_ticket(client, db, venta):
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get("/api/v1/cambios/ticket", params={"codigo": venta.codigo_cambio})
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["items"]) == 2
    assert client.get("/api/v1/cambios/ticket", params={"codigo": "ZZZZ9999"}).status_code == 404


def test_la_primera_pantalla_ofrece_elegir_del_ticket(client, db, autor, dispositivo):
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    html = client.get("/cambios/nuevo").text
    assert "buscarTicket()" in html
    assert "¿Qué devuelve el cliente?" in html


# ── Solo el cambio confirmado se lleva los ítems ────────────────────────────


def _cambio_con(db, autor, local, venta, item):
    """Cambio común que devuelve `item` del ticket y se lleva lo mismo (diferencia 0)."""
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    servicio_cambios.agregar_item_devuelto(db, cambio, item["variante_id"], item["venta_item_id"])
    servicio_cambios.agregar_item_nuevo(db, cambio, item["variante_id"])
    db.flush()
    db.refresh(cambio)
    return cambio


def _disponibles(db, venta):
    return {
        i["descripcion"]: i["disponible"]
        for i in servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"]
    }


def test_un_cambio_sin_confirmar_no_se_lleva_los_items(db, autor, local, venta):
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    _cambio_con(db, autor, local, venta, anillo)  # queda sin realizar

    # Sigue siendo de la venta original: se ofrece y otro cambio lo puede tomar.
    assert _disponibles(db, venta)["Anillo"] is True
    otro = _cambio_con(db, autor, local, venta, anillo)
    servicio_cambios.confirmar_cambio(db, autor, otro)
    db.flush()

    assert _disponibles(db, venta)["Anillo"] is False


def test_al_confirmar_se_controla_que_no_se_haya_devuelto_en_otro(db, autor, local, venta):
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    primero = _cambio_con(db, autor, local, venta, anillo)
    segundo = _cambio_con(db, autor, local, venta, anillo)

    servicio_cambios.confirmar_cambio(db, autor, primero)
    db.flush()
    with pytest.raises(ReglaDeNegocio, match="ya se devolvió en otro cambio confirmado"):
        servicio_cambios.confirmar_cambio(db, autor, segundo)


def test_no_se_devuelve_dos_veces_lo_mismo_en_un_cambio(db, autor, local, venta):
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    servicio_cambios.agregar_item_devuelto(db, cambio, anillo["variante_id"], anillo["venta_item_id"])
    db.flush()
    db.refresh(cambio)
    with pytest.raises(ReglaDeNegocio, match="ya está entre los devueltos"):
        servicio_cambios.agregar_item_devuelto(
            db, cambio, anillo["variante_id"], anillo["venta_item_id"]
        )


def test_items_nuevos_muestra_la_diferencia_y_finalizar_cambio(client, db, autor, dispositivo):
    """La diferencia se ve al sumar lo nuevo, con el mismo bloque que Confirmar."""
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    nuevos = client.get("/cambios/nuevo/nuevos?id=1").text
    assert "Finalizar Cambio" in nuevos
    assert "Ver diferencia" not in nuevos
    assert "pesos(diferencia.total_devuelto)" in nuevos
    assert "El cliente paga" in nuevos

    confirmar = client.get("/cambios/nuevo/confirmar?id=1").text
    assert "pesos(diferencia.total_devuelto)" in confirmar


def test_la_vendedora_ve_los_medios_para_pagar_la_diferencia_y_confirma(
    client, db, autor, local, dispositivo, venta, crear_usuario, dar_permiso, roles,
):
    """
    Bug real: Confirmar pedía los medios al catálogo de Configuración, que
    la vendedora no puede ver — el combo quedaba vacío y el cambio con
    diferencia a pagar no se podía terminar. Ahora los da el propio cambio,
    con el permiso de Ventas: los activos, sin la seña.
    """
    from app.core.permisos import ROL_VENDEDOR, Modulo
    from app.models.medio_pago import MedioDePago

    inactivo = servicio_medios.crear_medio(db, autor, nombre="Cheque")
    inactivo.activo = False

    # Devuelve el aro ($500) y se lleva otro anillo ($1000): paga la diferencia.
    items = {i["descripcion"]: i for i in servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"]}
    aro = next(v for k, v in items.items() if k.startswith("Aro"))
    anillo = next(v for k, v in items.items() if k.startswith("Anillo"))
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    servicio_cambios.agregar_item_devuelto(db, cambio, aro["variante_id"], aro["venta_item_id"])
    servicio_cambios.agregar_item_nuevo(db, cambio, anillo["variante_id"])

    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.VENTAS, ver=True, crear=True)
    crear_usuario("vende", ROL_VENDEDOR)
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    # El catálogo de Configuración le sigue cerrado: no es el camino.
    assert client.get("/api/v1/configuracion/medios-de-pago").status_code == 403

    resp = client.get(f"/api/v1/cambios/{cambio.id}/medios-de-pago")
    assert resp.status_code == 200, resp.text
    nombres = {m["nombre"] for m in resp.json()}
    assert "Efectivo" in nombres
    assert "Cheque" not in nombres
    sena = db.query(MedioDePago).filter(MedioDePago.es_sena.is_(True)).first()
    assert sena is None or sena.nombre not in nombres

    efectivo = next(m for m in resp.json() if m["nombre"] == "Efectivo")
    resp = client.post(f"/api/v1/cambios/{cambio.id}/confirmar", json={
        "medio_pago_diferencia_id": efectivo["id"],
        "plan_cuotas_diferencia_id": None,
        "notas": None,
    })
    assert resp.status_code == 200, resp.text


def test_el_codigo_nuevo_de_un_cambio_tiene_4_caracteres_como_el_de_la_venta(
    db, autor, local, venta,
):
    """
    Los códigos de cambio pasaron a 4 caracteres, pero el cambio seguía
    dando uno de 8 con su propio generador. Ahora sale del mismo que las
    ventas: mismo largo, mismo alfabeto, misma unicidad.
    """
    item = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio = _cambio_con(db, autor, local, venta, item)

    servicio_cambios.confirmar_cambio(db, autor, cambio)

    nuevo = cambio.codigo_cambio_nuevo
    assert len(nuevo) == servicio_ventas.LARGO_CODIGO_CAMBIO == 4
    assert set(nuevo) <= set(servicio_ventas._ALFABETO_CAMBIO)


def test_un_codigo_viejo_de_8_caracteres_se_sigue_encontrando(db, venta):
    """Las ventas anteriores al cambio a 4 caracteres tienen códigos de 8."""
    venta.codigo_cambio = "ABCD2345"
    db.flush()

    assert servicio_cambios.items_del_ticket(db, "ABCD2345")["items"]


# ── Varios tickets en un mismo cambio ───────────────────────────────────────


@pytest.fixture
def hacer_venta(db, autor, dispositivo, crear_variante, con_stock, asegurar_turno):
    """Fábrica de ventas confirmadas de UN producto, opcionalmente con cliente."""
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")

    def _hacer(descripcion, precio, cliente=None):
        variante = crear_variante(descripcion, precio)
        con_stock(variante, 5)
        venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, LIBRE)
        servicio_ventas.agregar_item(db, autor, venta, variante_id=variante.id)
        if cliente is not None:
            servicio_ventas.asociar_cliente(db, autor, venta, cliente.id)
        servicio_ventas.registrar_pagos(
            db, autor, venta, [{"medio_de_pago_id": efectivo.id, "monto": venta.total}]
        )
        servicio_ventas.confirmar_venta(db, autor, venta, LIBRE)
        db.flush()
        return venta

    return _hacer


def _cliente(db, autor, apellido, dni):
    from app.services import clientes as servicio_clientes

    return servicio_clientes.crear_cliente(
        db, autor, apellido=apellido, nombre="Ana", email=f"{dni}@prueba.com", dni=dni
    )


def _devolver_todo(db, cambio, venta):
    for i in servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"]:
        servicio_cambios.agregar_item_devuelto(db, cambio, i["variante_id"], i["venta_item_id"])


def test_dos_tickets_suman_lo_devuelto_para_llevar_algo_de_mas_valor(
    db, autor, local, hacer_venta, crear_variante, con_stock,
):
    """
    Dos tickets de $1000 y $500 se juntan: el cliente se lleva algo de
    $2000 y paga solo la diferencia contra los dos ($500).
    """
    from sqlalchemy import select

    from app.models.stock import MovimientoStock, TipoMovimiento

    t1 = hacer_venta("Anillo", "1000")
    t2 = hacer_venta("Aro", "500")
    caro = crear_variante("Collar", "2000")
    con_stock(caro, 3)

    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[t1.codigo_cambio, t2.codigo_cambio.lower()],
    )
    _devolver_todo(db, cambio, t1)
    _devolver_todo(db, cambio, t2)
    servicio_cambios.agregar_item_nuevo(db, cambio, caro.id)

    calculo = servicio_cambios.calcular_diferencia(db, cambio)
    assert calculo["total_devuelto"] == Decimal("1500")
    assert calculo["diferencia"] == Decimal("500")

    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")
    servicio_cambios.confirmar_cambio(db, autor, cambio, medio_pago_diferencia_id=efectivo.id)
    db.flush()

    assert {o.codigo for o in cambio.origenes} == {t1.codigo_cambio, t2.codigo_cambio}
    # Cada devolución de stock queda referida a la venta de la que salió.
    referencias = set(db.execute(
        select(MovimientoStock.referencia_venta_id).where(
            MovimientoStock.tipo == TipoMovimiento.DEVOLUCION_VENTA,
            MovimientoStock.notas.like(f"Cambio #{cambio.id}%"),
        )
    ).scalars())
    assert referencias == {t1.id, t2.id}


def test_no_se_devuelve_algo_que_no_es_de_ningun_ticket(db, autor, local, hacer_venta):
    t1 = hacer_venta("Anillo", "1000")
    otra = hacer_venta("Pulsera", "800")
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[t1.codigo_cambio],
    )
    item = servicio_cambios.items_del_ticket(db, otra.codigo_cambio)["items"][0]

    with pytest.raises(ReglaDeNegocio, match="ninguno de los tickets"):
        servicio_cambios.agregar_item_devuelto(
            db, cambio, item["variante_id"], item["venta_item_id"]
        )


def test_el_mismo_ticket_no_entra_dos_veces(db, autor, local, hacer_venta):
    t1 = hacer_venta("Anillo", "1000")

    with pytest.raises(ReglaDeNegocio, match="repetido"):
        servicio_cambios.iniciar_cambio(
            db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
            codigos_cambio=[t1.codigo_cambio, t1.codigo_cambio.lower()],
        )

    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[t1.codigo_cambio],
    )
    with pytest.raises(ReglaDeNegocio, match="ya está en este cambio"):
        servicio_cambios.agregar_origen(db, autor, cambio, t1.codigo_cambio)


def test_tickets_de_clientes_distintos_no_se_juntan(db, autor, local, hacer_venta):
    ana = _cliente(db, autor, "Gómez", "30111222")
    eva = _cliente(db, autor, "Pérez", "30111333")
    de_ana = hacer_venta("Anillo", "1000", cliente=ana)
    de_eva = hacer_venta("Aro", "500", cliente=eva)
    sin_cliente = hacer_venta("Collar", "700")

    with pytest.raises(ReglaDeNegocio, match="clientes distintos"):
        servicio_cambios.iniciar_cambio(
            db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
            codigos_cambio=[de_ana.codigo_cambio, de_eva.codigo_cambio],
        )

    # Uno con cliente y uno sin cliente sí.
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[de_ana.codigo_cambio, sin_cliente.codigo_cambio],
    )
    assert len(cambio.origenes) == 2


def test_api_suma_otro_ticket_solo_a_un_cambio_pendiente(
    client, db, autor, local, hacer_venta,
):
    t1 = hacer_venta("Anillo", "1000")
    t2 = hacer_venta("Aro", "500")
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    r = client.post("/api/v1/cambios", json={
        "tipo": "comun", "codigos_cambio": [t1.codigo_cambio], "punto_de_venta_id": local.id,
    })
    assert r.status_code == 201, r.text
    cambio_id = r.json()["id"]

    r = client.post(f"/api/v1/cambios/{cambio_id}/origenes", json={"codigo_cambio": t2.codigo_cambio})
    assert r.status_code == 200, r.text
    assert [o["codigo"] for o in r.json()["origenes"]] == [t1.codigo_cambio, t2.codigo_cambio]

    client.patch(f"/api/v1/cambios/{cambio_id}/cancelar")
    otro = hacer_venta("Collar", "700")
    db.commit()
    r = client.post(f"/api/v1/cambios/{cambio_id}/origenes", json={"codigo_cambio": otro.codigo_cambio})
    assert r.status_code == 409


# ── Producto nuevo sin stock: se puede, como en la venta ────────────────────


def _cambio_por(db, autor, local, venta):
    """Cambio común que devuelve el Anillo ($1000) del ticket, sin ítems nuevos."""
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    servicio_cambios.agregar_item_devuelto(db, cambio, anillo["variante_id"], anillo["venta_item_id"])
    return cambio


def test_el_cambio_se_confirma_aunque_el_producto_nuevo_no_tenga_stock(
    db, autor, local, venta, crear_variante
):
    """
    Igual que la venta: si la vendedora tiene el producto en la mano y el
    sistema dice 0, el que está mal es el sistema. El cambio se confirma y
    el stock del local queda en negativo, para auditarlo.
    """
    from app.services import stock as servicio_stock

    pulsera = crear_variante("Pulsera", "1000")  # sin stock en ningún lado
    cambio = _cambio_por(db, autor, local, venta)
    item, aviso = servicio_cambios.agregar_item_nuevo(db, cambio, pulsera.id)
    assert item.variante_id == pulsera.id
    assert aviso == (
        "Sin stock de 'Pulsera' en este local: controlá bien el código antes de continuar."
    )
    db.flush()
    db.refresh(cambio)

    servicio_cambios.confirmar_cambio(db, autor, cambio)
    db.flush()

    assert servicio_stock.cantidad_en(db, pulsera.id, local.id) == -1


def test_el_aviso_cuenta_las_unidades_que_ya_estan_en_el_cambio(
    db, autor, local, venta, crear_variante, con_stock
):
    """Con 1 en stock, la primera unidad no avisa y la segunda sí."""
    pulsera = crear_variante("Pulsera", "500")
    con_stock(pulsera, 1)
    cambio = _cambio_por(db, autor, local, venta)

    _, primero = servicio_cambios.agregar_item_nuevo(db, cambio, pulsera.id)
    db.refresh(cambio)
    _, segundo = servicio_cambios.agregar_item_nuevo(db, cambio, pulsera.id)

    assert primero is None
    assert segundo is not None and "Sin stock de 'Pulsera'" in segundo


def test_api_stock_del_producto_nuevo_y_aviso_al_agregarlo(
    client, db, autor, local, venta, crear_variante, con_stock
):
    """
    La pantalla pregunta el stock en el local del cambio ANTES de agregar
    (para el popup "¿Agregar sin stock?"), y el alta trae el aviso.
    """
    sin_stock = crear_variante("Pulsera", "1000")
    con_dos = crear_variante("Cadena", "1000")
    con_stock(con_dos, 2)
    cambio = _cambio_por(db, autor, local, venta)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get(f"/api/v1/cambios/{cambio.id}/stock/{sin_stock.id}")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"variante_id": sin_stock.id, "stock": 0, "stock_infinito": False}
    assert client.get(f"/api/v1/cambios/{cambio.id}/stock/{con_dos.id}").json()["stock"] == 2
    assert client.get(f"/api/v1/cambios/{cambio.id}/stock/999999").status_code == 404

    resp = client.post(f"/api/v1/cambios/{cambio.id}/items-nuevos",
                       json={"variante_id": sin_stock.id})
    assert resp.status_code == 201, resp.text
    assert "Sin stock de 'Pulsera'" in resp.json()["aviso"]
    # El código del ítem es el de la etiqueta, con el dígito verificador.
    assert resp.json()["variante_sku"] == sin_stock.codigo_completo + sin_stock.verificador
    resp = client.post(f"/api/v1/cambios/{cambio.id}/items-nuevos",
                       json={"variante_id": con_dos.id})
    assert resp.json()["aviso"] is None


# ── La diferencia del cambio en la caja del turno ───────────────────────────


def _esperado_por_medio(db, turno_id, medio_id):
    from app.services import arqueo as servicio_arqueo

    items = servicio_arqueo.calcular_esperado(turno_id, db)["items"]
    return next(i["monto_esperado"] for i in items if i["medio_de_pago_id"] == medio_id)


def test_la_diferencia_cobrada_suma_a_la_caja_del_turno_por_su_medio(
    db, autor, local, venta, crear_variante, con_stock, asegurar_turno
):
    """
    Devuelve el Anillo ($1000) y se lleva un Collar de $1500: los $500 que
    paga entran a la caja del turno por su medio, en el arqueo y en
    Movimientos de caja.
    """
    from app.services import reportes_caja

    turno = asegurar_turno(local.id, autor.id)
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")
    antes = _esperado_por_medio(db, turno.id, efectivo.id)

    collar = crear_variante("Collar", "1500")
    con_stock(collar, 2)
    cambio = _cambio_por(db, autor, local, venta)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)
    servicio_cambios.confirmar_cambio(db, autor, cambio, medio_pago_diferencia_id=efectivo.id)
    db.flush()

    assert cambio.turno_id == turno.id
    assert _esperado_por_medio(db, turno.id, efectivo.id) == antes + Decimal("500")

    datos = reportes_caja.movimientos(db, turno.fecha_apertura.date(), local.id)
    grupo = next(g for g in datos["turnos"] if g["turno_id"] == turno.id)
    filas = [m for m in grupo["movimientos"] if m["tipo"] == "cambio"]
    assert [(m["detalle"], m["medio_de_pago"], m["ingreso"]) for m in filas] == [
        (f"Cambio #{cambio.id} — diferencia", "Efectivo", Decimal("500")),
    ]
    assert grupo["efectivo_esperado"] == antes + Decimal("500")


def test_la_diferencia_a_favor_del_cliente_no_mueve_la_caja(
    db, autor, local, venta, crear_variante, con_stock, asegurar_turno
):
    """Se lleva algo de $300 por el Anillo de $1000: no se devuelve plata."""
    from app.services import reportes_caja

    turno = asegurar_turno(local.id, autor.id)
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")
    antes = _esperado_por_medio(db, turno.id, efectivo.id)

    barato = crear_variante("Dije", "300")
    con_stock(barato, 2)
    cambio = _cambio_por(db, autor, local, venta)
    servicio_cambios.agregar_item_nuevo(db, cambio, barato.id)
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    db.flush()

    assert cambio.diferencia == Decimal("-700")
    assert cambio.turno_id is None
    assert _esperado_por_medio(db, turno.id, efectivo.id) == antes
    datos = reportes_caja.movimientos(db, turno.fecha_apertura.date(), local.id)
    assert not [m for g in datos["turnos"] for m in g["movimientos"] if m["tipo"] == "cambio"]


def test_sin_turno_abierto_no_se_cobra_la_diferencia(
    db, autor, local, venta, crear_variante, con_stock, asegurar_turno
):
    """
    Sin turno no hay caja donde entre la plata: con diferencia a cobrar el
    cambio no se confirma. Sin diferencia a cobrar, sí.
    """
    from app.core.utils import ahora_db
    from app.models.turno import EstadoTurno

    turno = asegurar_turno(local.id, autor.id)
    turno.estado = EstadoTurno.CERRADO
    turno.fecha_cierre = ahora_db()
    db.flush()
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")

    collar = crear_variante("Collar", "1500")
    con_stock(collar, 2)
    cambio = _cambio_por(db, autor, local, venta)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)
    with pytest.raises(ReglaDeNegocio, match="No hay un turno abierto"):
        servicio_cambios.confirmar_cambio(
            db, autor, cambio, medio_pago_diferencia_id=efectivo.id
        )

    # Los pendientes no reservan: otro cambio puede tomar el mismo Anillo.
    barato = crear_variante("Dije", "300")
    con_stock(barato, 2)
    a_favor = _cambio_por(db, autor, local, venta)
    servicio_cambios.agregar_item_nuevo(db, a_favor, barato.id)
    servicio_cambios.confirmar_cambio(db, autor, a_favor)
    assert a_favor.turno_id is None


def test_la_diferencia_no_se_paga_con_una_sena(
    db, autor, local, venta, crear_variante, con_stock
):
    """La seña es saldo del cliente para compras, no un medio para la diferencia."""
    sena = next(m for m in servicio_medios.listar_medios(db) if m.es_sena)

    collar = crear_variante("Collar", "1500")
    con_stock(collar, 2)
    cambio = _cambio_por(db, autor, local, venta)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)
    with pytest.raises(ReglaDeNegocio, match="seña"):
        servicio_cambios.confirmar_cambio(db, autor, cambio, medio_pago_diferencia_id=sena.id)


# ── Anular una venta que ya tuvo un cambio ──────────────────────────────────


def test_anular_despues_de_un_cambio_devuelve_lo_que_tiene_el_cliente(
    db, autor, local, venta, crear_variante, con_stock
):
    """
    Compró Anillo y Aro, cambió el Anillo por un Collar. Al anular vuelven el
    Aro y el Collar, que es lo que tiene: el Anillo ya volvió con el cambio.
    """
    from app.services import stock as servicio_stock

    anillo, aro = (i.variante_id for i in sorted(venta.items, key=lambda i: i.id))
    collar = crear_variante("Collar", "500")
    con_stock(collar, 3)
    cambio = _cambio_por(db, autor, local, venta)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    db.flush()

    antes = {v: servicio_stock.cantidad_en(db, v, local.id) for v in (anillo, aro, collar.id)}
    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()

    despues = {v: servicio_stock.cantidad_en(db, v, local.id) for v in (anillo, aro, collar.id)}
    assert despues[anillo] == antes[anillo]
    assert despues[aro] == antes[aro] + 1
    assert despues[collar.id] == antes[collar.id] + 1


def test_anular_despues_de_un_cambio_deja_los_puntos_de_esa_venta_en_cero(
    db, autor, local, hacer_venta, crear_variante, con_stock
):
    """
    El cambio ya le sacó los puntos del Anillo y le sumó los del Collar: la
    anulación saca el neto, no otra vez los del Anillo.
    """
    from app.services import clientes as servicio_clientes

    ana = _cliente(db, autor, "Gómez", "30111222")
    venta = hacer_venta("Anillo", "10000", cliente=ana)
    assert servicio_clientes.saldo_puntos(db, ana.id) > 0

    collar = crear_variante("Collar", "15000")
    con_stock(collar, 3)
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    _devolver_todo(db, cambio, venta)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")
    servicio_cambios.confirmar_cambio(db, autor, cambio, medio_pago_diferencia_id=efectivo.id)
    db.flush()

    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()

    assert servicio_clientes.saldo_puntos(db, ana.id) == 0


def test_no_se_anula_una_venta_que_se_junto_con_otro_ticket_en_un_cambio(
    db, autor, local, hacer_venta, crear_variante, con_stock
):
    """Lo nuevo se pagó con los dos tickets: no hay forma de partirlo."""
    t1 = hacer_venta("Anillo", "1000")
    t2 = hacer_venta("Aro", "500")
    collar = crear_variante("Collar", "1500")
    con_stock(collar, 3)
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[t1.codigo_cambio, t2.codigo_cambio],
    )
    _devolver_todo(db, cambio, t1)
    _devolver_todo(db, cambio, t2)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    db.flush()

    for venta in (t1, t2):
        with pytest.raises(ReglaDeNegocio, match="se juntó con otro ticket"):
            servicio_ventas.anular_venta(db, autor, venta)


def test_no_se_anula_un_ticket_juntado_aunque_no_se_haya_devuelto_nada_de_el(
    db, autor, local, hacer_venta, crear_variante, con_stock
):
    """El cambio refiere los puntos de lo nuevo al primer ticket: también cuenta."""
    t1 = hacer_venta("Anillo", "1000")
    t2 = hacer_venta("Aro", "500")
    collar = crear_variante("Collar", "500")
    con_stock(collar, 3)
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[t1.codigo_cambio, t2.codigo_cambio],
    )
    _devolver_todo(db, cambio, t2)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    db.flush()

    with pytest.raises(ReglaDeNegocio, match="se juntó con otro ticket"):
        servicio_ventas.anular_venta(db, autor, t1)


def test_un_cambio_pendiente_no_se_confirma_si_su_venta_se_anulo(
    db, autor, local, venta, crear_variante, con_stock
):
    """La anulación ya devolvió todo: confirmar el cambio lo devolvería otra vez."""
    collar = crear_variante("Collar", "500")
    con_stock(collar, 3)
    cambio = _cambio_por(db, autor, local, venta)
    servicio_cambios.agregar_item_nuevo(db, cambio, collar.id)

    servicio_ventas.anular_venta(db, autor, venta)
    db.flush()

    with pytest.raises(ReglaDeNegocio, match="fue anulada"):
        servicio_cambios.confirmar_cambio(db, autor, cambio)


# ── Cambio de promoción: se rearma el 2x1/3x2 ───────────────────────────────


@pytest.fixture
def venta_promo(db, autor, dispositivo, catalogo, crear_variante, con_stock, asegurar_turno):
    """
    Fábrica de ventas confirmadas con una promoción de grupo sobre "Plata".
    Devuelve (venta, promoción); las unidades gratis quedan `en_promocion`.
    """
    from app.models.promocion import TipoAlcance
    from app.services import promociones as servicio_promociones

    categoria, _ = catalogo
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")

    def _hacer(tipo, precios):
        promo = servicio_promociones.crear_promocion(
            db, autor, nombre=f"Promo {tipo.value}", tipo=tipo,
            alcances=[{"tipo_alcance": TipoAlcance.CATEGORIA, "referencia_id": categoria.id}],
        )
        venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, LIBRE)
        for precio in precios:
            variante = crear_variante(f"Anillo {precio}", precio)
            con_stock(variante, 3)
            servicio_ventas.agregar_item(db, autor, venta, variante_id=variante.id)
        assert venta.promocion_id == promo.id
        servicio_ventas.registrar_pagos(
            db, autor, venta, [{"medio_de_pago_id": efectivo.id, "monto": venta.total}]
        )
        servicio_ventas.confirmar_venta(db, autor, venta, LIBRE)
        db.flush()
        return venta, promo

    return _hacer


def _cambio_promo(db, autor, local, venta, devolver, llevar):
    """Cambio de promoción: devuelve los ítems `devolver` y se lleva `llevar`."""
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.PROMOCION, punto_de_venta_id=local.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    for item in devolver:
        servicio_cambios.agregar_item_devuelto(db, cambio, item.variante_id, item.id)
    for variante in llevar:
        servicio_cambios.agregar_item_nuevo(db, cambio, variante.id)
    db.flush()
    return cambio


def _gratis(venta):
    return next(i for i in venta.items if i.en_promocion)


def _paga(venta):
    return next(i for i in venta.items if not i.en_promocion)


def _diferencia(db, cambio):
    return servicio_cambios.calcular_diferencia(db, cambio)["diferencia"]


@pytest.mark.parametrize("tipo", [TipoCambio.PROMOCION, TipoCambio.COMUN])
def test_devolver_la_unidad_gratis_de_un_2x1_no_da_error(
    db, autor, local, venta_promo, tipo
):
    """Antes el tipo de promoción se guardaba con el nombre del enum y el INSERT fallaba."""
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=tipo, punto_de_venta_id=local.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    item, _ = servicio_cambios.agregar_item_devuelto(
        db, cambio, _gratis(venta).variante_id, _gratis(venta).id
    )
    db.refresh(item)
    assert item.en_promocion and item.tipo_promo.value == "dos_x_uno"


@pytest.mark.parametrize("precio_nuevo, esperada", [("700", "0"), ("1200", "200")])
def test_devolver_el_gratis_de_un_2x1_rearma_la_promocion(
    db, autor, local, venta_promo, crear_variante, precio_nuevo, esperada
):
    """
    2x1 de $1.000 + $500 (gratis): pagó $1.000. Se queda el de $1.000 y se
    lleva uno nuevo; se rearma el 2x1 y paga el más caro.
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    nuevo = crear_variante("Anillo nuevo", precio_nuevo)
    cambio = _cambio_promo(db, autor, local, venta, [_gratis(venta)], [nuevo])

    assert _diferencia(db, cambio) == Decimal(esperada)


def test_devolver_la_unidad_paga_de_un_2x1_deja_saldo_a_favor(
    db, autor, local, venta_promo, crear_variante
):
    """Devuelve el de $1.000 y lleva uno de $800: {800, 500} da $800, $200 a favor."""
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    nuevo = crear_variante("Anillo nuevo", "800")
    cambio = _cambio_promo(db, autor, local, venta, [_paga(venta)], [nuevo])

    calculo = servicio_cambios.calcular_diferencia(db, cambio)
    assert calculo["diferencia"] == Decimal("-200")
    assert calculo["a_favor_cliente"]


def test_el_cambio_de_promocion_se_confirma(db, autor, local, venta_promo, crear_variante):
    from app.models.cambio import EstadoCambio
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    nuevo = crear_variante("Anillo nuevo", "700")
    cambio = _cambio_promo(db, autor, local, venta, [_gratis(venta)], [nuevo])

    servicio_cambios.confirmar_cambio(db, autor, cambio)
    assert cambio.estado == EstadoCambio.CONFIRMADO
    assert Decimal(cambio.diferencia) == 0


def test_devolver_el_gratis_de_un_3x2_rearma_la_promocion(
    db, autor, local, venta_promo, crear_variante
):
    """3x2 de 300/200/100 (gratis): pagó 500. Lleva uno de 150: {300, 200, 150} da 500."""
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.TRES_X_DOS, ["300", "200", "100"])
    nuevo = crear_variante("Anillo nuevo", "150")
    cambio = _cambio_promo(db, autor, local, venta, [_gratis(venta)], [nuevo])

    assert _diferencia(db, cambio) == Decimal("0")


def test_la_promocion_se_rearma_aunque_haya_vencido(
    db, autor, local, venta_promo, crear_variante
):
    from datetime import date, timedelta

    from app.models.promocion import TipoPromocion
    from app.services import promociones as servicio_promociones

    venta, promo = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    promo.fecha_fin = date.today() - timedelta(days=1)
    servicio_promociones.cambiar_estado(db, autor, promo.id, activo=False)
    db.flush()

    nuevo = crear_variante("Anillo nuevo", "700")
    cambio = _cambio_promo(db, autor, local, venta, [_gratis(venta)], [nuevo])

    assert _diferencia(db, cambio) == Decimal("0")


def test_el_producto_nuevo_tiene_que_estar_en_la_promocion(
    db, autor, local, venta_promo, catalogo
):
    from app.models.promocion import TipoPromocion
    from app.services import categorias as servicio_categorias
    from app.services import productos as servicio_productos

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    _, proveedor = catalogo
    oro = servicio_categorias.crear_categoria(db, autor, nombre="Oro")
    producto = servicio_productos.crear_producto(
        db, autor, categoria_id=oro.id, proveedor_id=proveedor.id,
        precio_usd=Decimal("700"), descripcion="Cadena de oro",
    )
    db.flush()
    cambio = _cambio_promo(db, autor, local, venta, [_gratis(venta)], [])

    with pytest.raises(ReglaDeNegocio, match="no entra en la promoción"):
        servicio_cambios.agregar_item_nuevo(db, cambio, producto.variantes[0].id)


def test_un_ticket_sin_2x1_no_entra_en_un_cambio_de_promocion(db, autor, local, venta):
    with pytest.raises(ReglaDeNegocio, match="no tuvo un 2x1 ni un 3x2"):
        servicio_cambios.iniciar_cambio(
            db, autor, tipo=TipoCambio.PROMOCION, punto_de_venta_id=local.id,
            codigos_cambio=[venta.codigo_cambio],
        )


def test_api_devolver_el_gratis_de_un_2x1(client, db, autor, venta_promo, dispositivo):
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    r = client.post("/api/v1/cambios", json={
        "tipo": "promocion", "codigos_cambio": [venta.codigo_cambio],
        "punto_de_venta_id": dispositivo.punto_de_venta_id,
    })
    assert r.status_code == 201, r.text
    gratis = _gratis(venta)
    r = client.post(
        f"/api/v1/cambios/{r.json()['id']}/items-devueltos",
        json={"variante_id": gratis.variante_id, "venta_item_id": gratis.id},
    )
    assert r.status_code == 201, r.text
    assert r.json()["tipo_promo"] == "dos_x_uno"


def test_los_nuevos_de_mas_no_entran_en_la_promocion(
    db, autor, local, venta_promo, crear_variante
):
    """
    Devuelve una unidad y se lleva dos: entra al 2x1 la más cara ($700) y la
    otra ($600) se cobra entera. Si entraran las dos, el cliente se llevaría
    una compra nueva con la promoción.
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    nuevos = [crear_variante("Anillo 700", "700"), crear_variante("Anillo 600", "600")]
    cambio = _cambio_promo(db, autor, local, venta, [_gratis(venta)], nuevos)

    assert _diferencia(db, cambio) == Decimal("600")
