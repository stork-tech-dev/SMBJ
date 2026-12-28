"""
Tests de la primera pantalla del cambio en el celular: los productos del
ticket del código de cambio, para elegir ahí cuáles devuelve el cliente.
"""

from decimal import Decimal

import pytest
from fastapi import Response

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
        with pytest.raises(ReglaDeNegocio, match="juntó otro ticket"):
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

    with pytest.raises(ReglaDeNegocio, match="juntó otro ticket"):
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


# ── Productos comprados en promoción: se cambian como común ─────────────────
#
# Regla: cada unidad que ENTRÓ en la promoción de su venta vale el 100% de su
# lista si lo que se lleva estaba en esa promoción (en la compra); si no, el
# 50% en un 2x1, el 66% en un 3x2, o lo que pagó en una de porcentaje.


@pytest.fixture
def venta_promo(db, autor, dispositivo, catalogo, crear_variante, con_stock, asegurar_turno):
    """
    Fábrica de ventas confirmadas con una promoción sobre "Plata" (la
    categoría de `crear_variante`). Devuelve (venta, promoción).
    """
    from itertools import count

    from app.models.promocion import TipoAlcance
    from app.services import promociones as servicio_promociones

    categoria, _ = catalogo
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")
    numero = count(1)

    def _hacer(tipo, precios, porcentaje=None, promo=None):
        if promo is None:
            promo = servicio_promociones.crear_promocion(
                db, autor, nombre=f"Promo {next(numero)}", tipo=tipo,
                porcentaje_descuento=porcentaje,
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


@pytest.fixture
def fuera_de_promo(db, autor, catalogo):
    """Un producto de "Oro", que ninguna promo de estos tests alcanza."""
    from app.services import categorias as servicio_categorias
    from app.services import productos as servicio_productos

    _, proveedor = catalogo
    oro = servicio_categorias.crear_categoria(db, autor, nombre="Oro")

    def _crear(precio):
        producto = servicio_productos.crear_producto(
            db, autor, categoria_id=oro.id, proveedor_id=proveedor.id,
            precio_usd=Decimal(precio), descripcion=f"Cadena de oro {precio}",
        )
        db.flush()
        return producto.variantes[0]

    return _crear


def _cambio_comun(db, autor, local, ventas, devolver, llevar):
    """Cambio común: devuelve los ítems `devolver` y se lleva `llevar`."""
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[v.codigo_cambio for v in ventas],
    )
    for item in devolver:
        servicio_cambios.agregar_item_devuelto(db, cambio, item.variante_id, item.id)
    for variante in llevar:
        servicio_cambios.agregar_item_nuevo(db, cambio, variante.id)
    db.flush()
    return cambio


def _item(venta, precio):
    return next(i for i in venta.items if Decimal(i.precio_lista) == Decimal(precio))


def _diferencia(db, cambio):
    return servicio_cambios.calcular_diferencia(db, cambio)["diferencia"]


def _reconocidos(cambio):
    return sorted(Decimal(d.precio_reconocido) for d in cambio.items_devueltos)


def test_ya_no_se_crea_un_cambio_de_promocion(db, autor, local, venta):
    with pytest.raises(ReglaDeNegocio, match="hacé un cambio común"):
        servicio_cambios.iniciar_cambio(
            db, autor, tipo=TipoCambio.PROMOCION, punto_de_venta_id=local.id,
            codigos_cambio=[venta.codigo_cambio],
        )


def test_la_venta_marca_todas_las_unidades_de_los_grupos_completos(db, venta_promo):
    """2x1 de tres: entran las dos más caras (la paga y la gratis); la tercera no."""
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500", "300"])
    assert {Decimal(i.precio_lista) for i in venta.items if i.en_grupo_promocion} == {
        Decimal("1000"), Decimal("500")
    }
    assert [Decimal(i.precio_lista) for i in venta.items if i.en_promocion] == [Decimal("500")]


def test_las_ventas_con_la_misma_promocion_comparten_la_foto(db, venta_promo):
    from app.models.promocion import TipoPromocion

    primera, promo = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    segunda, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["800", "400"], promo=promo)
    assert primera.promocion_aplicada_id is not None
    assert primera.promocion_aplicada_id == segunda.promocion_aplicada_id
    assert primera.promocion_aplicada.nombre == promo.nombre


def test_la_unidad_devuelta_queda_marcada_con_su_promocion(db, autor, local, venta_promo):
    """La paga del 2x1 también: entró en la promoción aunque no fue la gratis."""
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    cambio = _cambio_comun(db, autor, local, [venta], [_item(venta, "1000")], [])
    devuelto = cambio.items_devueltos[0]
    assert devuelto.en_promocion and devuelto.tipo_promo.value == "dos_x_uno"


@pytest.mark.parametrize("en_la_promo, reconocido, diferencia", [
    (True, "12000", "3000"),   # lo nuevo estaba en el 2x1: 100% de la lista
    (False, "6000", "9000"),   # no estaba: 50%
])
def test_2x1_vale_el_100_o_el_50_segun_lo_que_se_lleva(
    db, autor, local, venta_promo, crear_variante, fuera_de_promo,
    en_la_promo, reconocido, diferencia,
):
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["40000", "12000"])
    nuevo = crear_variante("Anillo nuevo", "15000") if en_la_promo else fuera_de_promo("15000")
    cambio = _cambio_comun(db, autor, local, [venta], [_item(venta, "12000")], [nuevo])

    assert _diferencia(db, cambio) == Decimal(diferencia)
    assert _reconocidos(cambio) == [Decimal(reconocido)]


def test_3x2_fuera_de_la_promocion_vale_el_66(
    db, autor, local, venta_promo, fuera_de_promo
):
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.TRES_X_DOS, ["30000", "20000", "10000"])
    cambio = _cambio_comun(
        db, autor, local, [venta], [_item(venta, "30000")], [fuera_de_promo("25000")]
    )
    # Provisorio: la lista, hasta saber qué se lleva.
    assert _reconocidos(cambio) == [Decimal("30000")]
    assert _diferencia(db, cambio) == Decimal("5200")
    assert _reconocidos(cambio) == [Decimal("19800")]


def test_la_unidad_que_no_completo_el_grupo_se_cambia_como_comun(
    db, autor, local, venta_promo, fuera_de_promo
):
    """2x1 de tres: la tercera la pagó entera y vale su lista, se lleve lo que se lleve."""
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500", "300"])
    cambio = _cambio_comun(
        db, autor, local, [venta], [_item(venta, "300")], [fuera_de_promo("400")]
    )
    assert _diferencia(db, cambio) == Decimal("100")
    assert not cambio.items_devueltos[0].en_promocion


@pytest.mark.parametrize("en_la_promo, diferencia", [
    (True, "2000"),    # vale el 100% de la lista: $10.000
    (False, "4000"),   # vale lo que pagó: $10.000 con 20% = $8.000
])
def test_porcentaje_vale_la_lista_o_lo_que_pago(
    db, autor, local, venta_promo, crear_variante, fuera_de_promo, en_la_promo, diferencia
):
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.PORCENTAJE, ["10000"], porcentaje=20)
    assert Decimal(venta.items[0].precio_final) == Decimal("8000")
    nuevo = crear_variante("Anillo nuevo", "12000") if en_la_promo else fuera_de_promo("12000")
    cambio = _cambio_comun(db, autor, local, [venta], [venta.items[0]], [nuevo])

    assert _diferencia(db, cambio) == Decimal(diferencia)


def test_con_varias_joyas_se_empareja_uno_a_uno(
    db, autor, local, venta_promo, crear_variante, fuera_de_promo
):
    """
    Devuelve las dos del 2x1 ($1.000 y $500) y se lleva una de la promo ($900)
    y una de afuera ($800). La de $1.000 toma la de la promo (100%) y la de
    $500 queda sin pareja (50%): se reconocen $1.250 y paga $450.
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    cambio = _cambio_comun(
        db, autor, local, [venta], list(venta.items),
        [crear_variante("Anillo 900", "900"), fuera_de_promo("800")],
    )
    assert _diferencia(db, cambio) == Decimal("450")
    assert _reconocidos(cambio) == [Decimal("250"), Decimal("1000")]


def test_si_devuelve_toda_la_promo_y_lleva_menos_se_reconoce_lo_que_pago(
    db, autor, local, venta_promo, crear_variante
):
    """
    Pagó $40.000 por un 2x1 de $40.000 + $12.000. Devuelve las dos y se lleva
    una sola de $52.000: sin tope serían $46.000 (100% + 50%), pero no se
    reconoce más de lo que pagó: $40.000, y paga $12.000.
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["40000", "12000"])
    cambio = _cambio_comun(
        db, autor, local, [venta], list(venta.items), [crear_variante("Collar", "52000")]
    )
    assert _diferencia(db, cambio) == Decimal("12000")
    assert sum(_reconocidos(cambio)) == Decimal("40000")


def test_vale_la_promocion_de_la_compra_aunque_despues_se_edite(
    db, autor, local, venta_promo, crear_variante, catalogo
):
    """
    Después de la venta la promo pasa a alcanzar solo "Oro" y se apaga. Un
    anillo de "Plata" estaba en la promo de la compra: vale el 100%.
    """
    from app.models.promocion import TipoAlcance, TipoPromocion
    from app.services import categorias as servicio_categorias
    from app.services import promociones as servicio_promociones

    venta, promo = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    oro = servicio_categorias.crear_categoria(db, autor, nombre="Oro")
    servicio_promociones.editar_promocion(
        db, autor, promo.id,
        alcances=[{"tipo_alcance": TipoAlcance.CATEGORIA, "referencia_id": oro.id}],
    )
    servicio_promociones.cambiar_estado(db, autor, promo.id, activo=False)
    db.flush()

    cambio = _cambio_comun(
        db, autor, local, [venta], [_item(venta, "500")], [crear_variante("Anillo", "700")]
    )
    assert _diferencia(db, cambio) == Decimal("200")


def test_tickets_de_promociones_distintas_van_en_el_mismo_cambio(
    db, autor, local, venta_promo, crear_variante
):
    from app.models.promocion import TipoPromocion
    from app.services import promociones as servicio_promociones

    dos, promo = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    servicio_promociones.cambiar_estado(db, autor, promo.id, activo=False)
    tres, _ = venta_promo(TipoPromocion.TRES_X_DOS, ["300", "200", "100"])

    cambio = _cambio_comun(
        db, autor, local, [dos, tres], [_item(dos, "500"), _item(tres, "100")],
        [crear_variante("Anillo 450", "450"), crear_variante("Anillo 150", "150")],
    )
    # Cada una con su promoción y las dos con pareja: 500 + 100 = 600.
    assert _diferencia(db, cambio) == Decimal("0")


def test_el_cambio_de_algo_en_promocion_se_confirma(
    db, autor, local, venta_promo, fuera_de_promo
):
    from app.models.cambio import EstadoCambio
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    cambio = _cambio_comun(
        db, autor, local, [venta], [_item(venta, "500")], [fuera_de_promo("250")]
    )
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    assert cambio.estado == EstadoCambio.CONFIRMADO
    assert Decimal(cambio.diferencia) == 0


def test_api_devolver_una_unidad_de_un_2x1(client, db, autor, venta_promo, dispositivo):
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    r = client.post("/api/v1/cambios", json={
        "tipo": "promocion", "codigos_cambio": [venta.codigo_cambio],
        "punto_de_venta_id": dispositivo.punto_de_venta_id,
    })
    assert r.status_code == 409, r.text

    r = client.post("/api/v1/cambios", json={
        "tipo": "comun", "codigos_cambio": [venta.codigo_cambio],
        "punto_de_venta_id": dispositivo.punto_de_venta_id,
    })
    assert r.status_code == 201, r.text
    paga = _item(venta, "1000")
    r = client.post(
        f"/api/v1/cambios/{r.json()['id']}/items-devueltos",
        json={"variante_id": paga.variante_id, "venta_item_id": paga.id},
    )
    assert r.status_code == 201, r.text
    assert r.json()["en_promocion"] is True
    assert r.json()["tipo_promo"] == "dos_x_uno"


def test_consultar_la_diferencia_no_reescribe_un_cambio_confirmado(
    db, autor, local, venta_promo, fuera_de_promo
):
    """
    Confirmado el cambio, lo reconocido queda como estaba aunque después
    cambie el contexto (acá, alguien le pisa el valor a mano para detectarlo).
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["1000", "500"])
    cambio = _cambio_comun(
        db, autor, local, [venta], [_item(venta, "500")], [fuera_de_promo("250")]
    )
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    devuelto = cambio.items_devueltos[0]
    devuelto.precio_reconocido = Decimal("123")
    db.flush()

    servicio_cambios.calcular_diferencia(db, cambio)
    assert Decimal(devuelto.precio_reconocido) == Decimal("123")


# ── Cambio por el mismo producto: no paga el aumento ───────────────────────


@pytest.fixture
def subir_precio(db, autor):
    """Cambia el precio de un producto (y de sus variantes que lo heredan)."""
    from app.services import productos as servicio_productos

    def _subir(variante, precio):
        servicio_productos.editar_producto(
            db, autor, variante.producto_id, precio_usd=Decimal(precio)
        )
        db.flush()
        db.refresh(variante)

    return _subir


@pytest.fixture
def dos_variantes(db, autor, crear_variante, con_stock):
    """
    Un producto con dos variantes reales (talle 1 y talle 2), con stock.
    La segunda puede tener precio propio. Devuelve (talle_1, talle_2).
    """
    from app.services import productos as servicio_productos

    def _crear(precio, precio_segunda=None):
        base = crear_variante("Anillo con talles", precio)
        uno = servicio_productos.agregar_variante(
            db, autor, base.producto_id, sufijo="1", descripcion_sufijo="Talle 1"
        )
        dos = servicio_productos.agregar_variante(
            db, autor, base.producto_id, sufijo="2", descripcion_sufijo="Talle 2"
        )
        if precio_segunda is not None:
            dos.precio_usd = Decimal(precio_segunda)
            dos.precio_venta = Decimal(precio_segunda)
        db.flush()
        for v in (uno, dos):
            con_stock(v, 3)
        return uno, dos

    return _crear


def _anillo(venta):
    return next(i for i in venta.items if i.variante.producto.descripcion == "Anillo")


def test_mismo_codigo_con_aumento_no_paga_diferencia(db, autor, local, venta, subir_precio):
    item = _anillo(venta)
    subir_precio(item.variante, "1300")
    cambio = _cambio_comun(db, autor, local, [venta], [item], [item.variante])

    calculo = servicio_cambios.calcular_diferencia(db, cambio)
    assert calculo["diferencia"] == 0
    assert calculo["unidades_mismo_producto"] == 1
    assert _reconocidos(cambio) == [Decimal("1300")]


def test_otra_variante_mas_cara_del_mismo_producto_no_paga(
    db, autor, local, dispositivo, dos_variantes, asegurar_turno
):
    talle_1, talle_2 = dos_variantes("1000", "1800")
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    efectivo = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")
    venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio_ventas.agregar_item(db, autor, venta, variante_id=talle_1.id)
    servicio_ventas.registrar_pagos(
        db, autor, venta, [{"medio_de_pago_id": efectivo.id, "monto": venta.total}]
    )
    servicio_ventas.confirmar_venta(db, autor, venta, LIBRE)
    db.flush()

    cambio = _cambio_comun(db, autor, local, [venta], list(venta.items), [talle_2])
    assert _diferencia(db, cambio) == 0


def test_con_otro_producto_ademas_solo_se_cobra_el_otro(
    db, autor, local, venta, subir_precio, crear_variante
):
    item = _anillo(venta)
    subir_precio(item.variante, "1300")
    collar = crear_variante("Collar", "700")
    cambio = _cambio_comun(db, autor, local, [venta], [item], [item.variante, collar])

    assert _diferencia(db, cambio) == Decimal("700")


def test_cada_nueva_empareja_una_sola_devuelta(
    db, autor, local, venta, subir_precio, crear_variante
):
    """Devuelve el anillo y el aro y se lleva el anillo (más caro): el aro vale lo normal."""
    item = _anillo(venta)
    aro = next(i for i in venta.items if i.id != item.id)
    subir_precio(item.variante, "1300")
    cambio = _cambio_comun(db, autor, local, [venta], [item, aro], [item.variante])

    calculo = servicio_cambios.calcular_diferencia(db, cambio)
    assert calculo["unidades_mismo_producto"] == 1
    # 1300 (anillo emparejado) + 500 (aro) - 1300 nuevo: quedan 500 a favor.
    assert calculo["diferencia"] == Decimal("-500")


def test_si_el_precio_bajo_queda_a_favor_como_siempre(db, autor, local, venta, subir_precio):
    item = _anillo(venta)
    subir_precio(item.variante, "800")
    cambio = _cambio_comun(db, autor, local, [venta], [item], [item.variante])

    assert _diferencia(db, cambio) == Decimal("-200")


def test_si_saca_la_pareja_vuelve_al_valor_normal(
    db, autor, local, venta, subir_precio, crear_variante
):
    """El valor se recalcula siempre: no queda pegado el del emparejamiento."""
    from app.models.cambio import CambioItemNuevo

    item = _anillo(venta)
    subir_precio(item.variante, "1300")
    cambio = _cambio_comun(db, autor, local, [venta], [item], [item.variante])
    assert _diferencia(db, cambio) == 0

    for n in list(cambio.items_nuevos):
        db.delete(n)
    db.flush()
    servicio_cambios.agregar_item_nuevo(db, cambio, crear_variante("Collar", "1300").id)
    db.flush()
    assert db.query(CambioItemNuevo).filter_by(cambio_id=cambio.id).count() == 1
    assert _diferencia(db, cambio) == Decimal("300")


def test_falla_por_otra_variante_mas_cara_no_paga(
    db, autor, local, dos_variantes, crear_usuario
):
    from app.core.permisos import ROL_DUENO

    talle_1, talle_2 = dos_variantes("1000", "1500")
    autoriza = crear_usuario("auto", ROL_DUENO, nombre="Autoriza", es_autorizador=True)
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.FALLA, punto_de_venta_id=local.id,
        autorizador_id=autoriza.id,
    )
    servicio_cambios.agregar_item_devuelto(db, cambio, talle_1.id)
    servicio_cambios.agregar_item_nuevo(db, cambio, talle_2.id)

    assert _diferencia(db, cambio) == 0


def test_en_cadena_por_el_mismo_producto_no_paga(db, autor, local, venta, subir_precio):
    item = _anillo(venta)
    primero = _cambio_comun(db, autor, local, [venta], [item], [item.variante])
    servicio_cambios.confirmar_cambio(db, autor, primero)
    db.flush()
    db.refresh(primero)

    subir_precio(item.variante, "1500")
    segundo, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[primero.codigo_cambio_nuevo],
    )
    servicio_cambios.agregar_item_devuelto(db, segundo, item.variante_id)
    servicio_cambios.agregar_item_nuevo(db, segundo, item.variante_id)

    assert _diferencia(db, segundo) == 0


def test_2x1_la_unidad_del_mismo_producto_no_paga_y_la_otra_va_por_la_promo(
    db, autor, local, venta_promo, subir_precio
):
    """
    2x1 de $40.000 + $12.000. Devuelve las dos y se lleva solo la de $40.000,
    que ahora vale $45.000: esa no paga el aumento; la de $12.000 se devuelve
    sin llevarse otra cosa y se le reconoce a lo sumo lo que se pagó por ella.
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["40000", "12000"])
    cara = _item(venta, "40000")
    barata = _item(venta, "12000")
    subir_precio(cara.variante, "45000")
    cambio = _cambio_comun(db, autor, local, [venta], [cara, barata], [cara.variante])

    calculo = servicio_cambios.calcular_diferencia(db, cambio)
    assert calculo["unidades_mismo_producto"] == 1
    reconocido_barata = next(
        Decimal(d.precio_reconocido) for d in cambio.items_devueltos if d.venta_item_id == barata.id
    )
    assert reconocido_barata <= Decimal(barata.precio_final)
    assert calculo["diferencia"] == -reconocido_barata


def test_confirmado_queda_sin_diferencia_y_no_se_revalua(
    db, autor, local, venta, subir_precio
):
    item = _anillo(venta)
    subir_precio(item.variante, "1300")
    cambio = _cambio_comun(db, autor, local, [venta], [item], [item.variante])
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    db.flush()
    assert Decimal(cambio.diferencia) == 0

    subir_precio(item.variante, "2000")
    assert _reconocidos(cambio) == [Decimal("1300")]
    assert _diferencia(db, cambio) == Decimal("0")


def test_cambiar_por_el_mismo_y_despues_por_otra_cosa_no_saltea_el_aumento(
    db, autor, local, venta, subir_precio, crear_variante
):
    """
    Compró el anillo a $1.000; hoy vale $1.300. Lo cambia por el mismo (no
    paga el aumento) y después ese anillo por un collar de $1.300: paga los
    $300, igual que si hubiera cambiado el anillo directo por el collar.
    """
    item = _anillo(venta)
    subir_precio(item.variante, "1300")
    primero = _cambio_comun(db, autor, local, [venta], [item], [item.variante])
    servicio_cambios.confirmar_cambio(db, autor, primero)
    db.flush()
    db.refresh(primero)
    assert Decimal(primero.items_nuevos[0].valor_reconocible) == Decimal("1000")

    # El ticket del cambio muestra lo que vale devuelta: lo pagado.
    ticket = servicio_cambios.items_del_ticket(db, primero.codigo_cambio_nuevo)
    assert [i["precio"] for i in ticket["items"]] == [Decimal("1000")]

    segundo, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[primero.codigo_cambio_nuevo],
    )
    servicio_cambios.agregar_item_devuelto(db, segundo, item.variante_id)
    servicio_cambios.agregar_item_nuevo(db, segundo, crear_variante("Collar", "1300").id)
    assert _diferencia(db, segundo) == Decimal("300")


def test_sin_aumento_la_unidad_vale_su_precio(db, autor, local, venta, subir_precio):
    """Si el precio no subió, no hay nada que guardar: vale su precio, como siempre."""
    item = _anillo(venta)
    subir_precio(item.variante, "800")
    cambio = _cambio_comun(db, autor, local, [venta], [item], [item.variante])
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    db.flush()
    db.refresh(cambio)
    assert cambio.items_nuevos[0].valor_reconocible is None


# ── Aislamiento por dispositivo: una vendedora solo opera su local ─────────


@pytest.fixture
def local_ajeno(crear_punto_de_venta):
    from app.models.punto_de_venta import TipoPuntoVenta

    return crear_punto_de_venta("AJN", "Local ajeno", TipoPuntoVenta.LOCAL)


def test_una_vendedora_no_toca_el_cambio_de_otro_local(db, autor, local, venta, local_ajeno):
    """
    Cada endpoint que pide el cambio por id corta con 403 si el cambio es de
    otro local: cambiando el número en la URL no se ve ni se confirma.
    """
    from fastapi import HTTPException

    from app.api.v1 import cambios as api
    from app.core.device_scope import DeviceScope

    cambio = _cambio_con(
        db, autor, local, venta, servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    )
    ajeno = DeviceScope(restringido=True, punto_de_venta_id=local_ajeno.id)
    propio = DeviceScope(restringido=True, punto_de_venta_id=local.id)

    for intento in (
        lambda s: api.obtener(cambio_id=cambio.id, db=db, scope=s),
        lambda s: api.diferencia(cambio_id=cambio.id, db=db, scope=s),
        lambda s: api.medios_de_pago(cambio_id=cambio.id, db=db, scope=s),
        lambda s: api.stock_en_cambio(
            cambio_id=cambio.id, variante_id=cambio.items_nuevos[0].variante_id, db=db, scope=s
        ),
    ):
        with pytest.raises(HTTPException) as error:
            intento(ajeno)
        assert error.value.status_code == 403
        intento(propio)  # en su local, anda

    with pytest.raises(HTTPException) as error:
        api.confirmar(
            cambio_id=cambio.id, datos=api.ConfirmarCambioRequest(), request=None,
            db=db, autor=autor, scope=ajeno,
        )
    assert error.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        api.cancelar(cambio_id=cambio.id, request=None, db=db, autor=autor, scope=ajeno)
    assert error.value.status_code == 403


def test_una_vendedora_no_inicia_un_cambio_en_otro_local(db, autor, venta, local_ajeno, local):
    from fastapi import HTTPException

    from app.api.v1 import cambios as api
    from app.core.device_scope import DeviceScope
    from app.schemas.cambios import IniciarCambioRequest

    datos = IniciarCambioRequest(
        tipo=TipoCambio.COMUN, punto_de_venta_id=local_ajeno.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    propio = DeviceScope(restringido=True, punto_de_venta_id=local.id)
    with pytest.raises(HTTPException) as error:
        api.iniciar(
            datos=datos, request=None, response=Response(), db=db, autor=autor, scope=propio,
            dispositivo=None,
        )
    assert error.value.status_code == 403


# ── La promoción se hereda en los cambios en cadena ────────────────────────


def _confirmar_y_seguir(db, autor, local, cambio, devolver_variante, llevar):
    """
    Confirma `cambio` (si hay diferencia, en efectivo) y arma otro con su
    ticket: devuelve esa variante y se lleva `llevar`.
    """
    medio = None
    if _diferencia(db, cambio) > 0:
        medio = next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo").id
    servicio_cambios.confirmar_cambio(db, autor, cambio, medio_pago_diferencia_id=medio)
    db.flush()
    db.refresh(cambio)
    siguiente, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[cambio.codigo_cambio_nuevo],
    )
    servicio_cambios.agregar_item_devuelto(db, siguiente, devolver_variante.id)
    for variante in llevar:
        servicio_cambios.agregar_item_nuevo(db, siguiente, variante.id)
    db.flush()
    return siguiente


def test_2x1_por_el_mismo_y_despues_fuera_de_la_promo_vale_el_50(
    db, autor, local, venta_promo, fuera_de_promo
):
    """
    La de $12.000 del 2x1 por otra fuera de la promo vale $6.000. Pasando
    antes por un cambio por la misma joya, sigue valiendo $6.000.
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["40000", "12000"])
    barata = _item(venta, "12000")
    primero = _cambio_comun(db, autor, local, [venta], [barata], [barata.variante])
    assert _diferencia(db, primero) == 0

    collar = fuera_de_promo("15000")
    segundo = _confirmar_y_seguir(db, autor, local, primero, barata.variante, [collar])
    assert _diferencia(db, segundo) == Decimal("9000")
    assert _reconocidos(segundo) == [Decimal("6000")]
    assert segundo.items_devueltos[0].en_promocion is True


def test_2x1_por_otra_de_la_promo_y_despues_fuera_paga_lo_mismo_que_directo(
    db, autor, local, venta_promo, crear_variante, fuera_de_promo
):
    """
    Directo: la de $12.000 por una de $15.000 fuera de la promo paga $9.000.
    En dos pasos: por una de $15.000 de la promo paga $3.000, y esa por la de
    afuera paga $6.000. Total, los mismos $9.000.
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["40000", "12000"])
    barata = _item(venta, "12000")
    de_la_promo = crear_variante("Anillo de la promo", "15000")
    primero = _cambio_comun(db, autor, local, [venta], [barata], [de_la_promo])
    assert _diferencia(db, primero) == Decimal("3000")

    segundo = _confirmar_y_seguir(
        db, autor, local, primero, de_la_promo, [fuera_de_promo("15000")]
    )
    assert _diferencia(db, segundo) == Decimal("6000")


def test_la_promo_heredada_vale_completa_si_vuelve_a_la_promo(
    db, autor, local, venta_promo, crear_variante, fuera_de_promo
):
    """
    Si en el cambio siguiente se lleva otra de la promo, vale completa, como
    siempre; y la promo pasa a esa: un tercer cambio fuera de la promo
    vuelve a valer el 50%.
    """
    from app.models.promocion import TipoPromocion

    venta, _ = venta_promo(TipoPromocion.DOS_X_UNO, ["40000", "12000"])
    barata = _item(venta, "12000")
    primero = _cambio_comun(db, autor, local, [venta], [barata], [barata.variante])

    otra = crear_variante("Otra de la promo", "12000")
    segundo = _confirmar_y_seguir(db, autor, local, primero, barata.variante, [otra])
    assert _diferencia(db, segundo) == 0

    tercero = _confirmar_y_seguir(db, autor, local, segundo, otra, [fuera_de_promo("12000")])
    assert _diferencia(db, tercero) == Decimal("6000")


def test_sin_promocion_la_nueva_no_hereda_nada(db, autor, local, venta, crear_variante):
    item = _anillo(venta)
    cambio = _cambio_comun(db, autor, local, [venta], [item], [crear_variante("Collar", "1000")])
    _diferencia(db, cambio)
    assert cambio.items_nuevos[0].promocion_aplicada is None
    assert cambio.items_nuevos[0].valor_fuera_de_promo is None


# ── La diferencia se paga en un pago, nunca en cuotas ──────────────────────


@pytest.fixture
def medios_con_cuotas(db, autor):
    """Una tarjeta con planes de 1 y de 6 cuotas, y un medio que solo existe en cuotas."""
    def _plan(medio, cuotas):
        return servicio_medios.crear_plan(
            db, autor, medio.id, cuotas=cuotas,
            recargo_cliente=Decimal("0"), costo_medio=Decimal("0"),
        )

    tarjeta = servicio_medios.crear_medio(db, autor, nombre="Tarjeta Prueba", soporta_cuotas=True)
    un_pago = _plan(tarjeta, 1)
    seis = _plan(tarjeta, 6)
    go = servicio_medios.crear_medio(db, autor, nombre="Go Cuotas Prueba", soporta_cuotas=True)
    _plan(go, 3)
    db.flush()
    db.refresh(tarjeta)
    db.refresh(go)
    return {"tarjeta": tarjeta, "un_pago": un_pago, "seis": seis, "go": go}


@pytest.fixture
def cambio_que_paga(db, autor, local, venta, crear_variante):
    """Devuelve el anillo de $1.000 y se lleva un collar de $3.000: paga $2.000."""
    cambio = _cambio_comun(
        db, autor, local, [venta], [_anillo(venta)], [crear_variante("Collar", "3000")]
    )
    assert _diferencia(db, cambio) == Decimal("2000")
    return cambio


def _efectivo(db):
    return next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")


def test_para_la_diferencia_solo_se_ofrecen_medios_en_un_pago(
    db, cambio_que_paga, medios_con_cuotas
):
    from app.api.v1 import cambios as api
    from app.core.device_scope import DeviceScope

    filas = {
        m.nombre: m for m in api.medios_de_pago(
            cambio_id=cambio_que_paga.id, db=db, scope=DeviceScope(restringido=False)
        )
    }
    assert "Go Cuotas Prueba" not in filas
    assert [p.cuotas for p in filas["Tarjeta Prueba"].planes] == [1]
    assert filas["Efectivo"].planes == []


def test_la_diferencia_no_se_paga_en_cuotas(db, autor, cambio_que_paga, medios_con_cuotas):
    with pytest.raises(ReglaDeNegocio, match="en un pago, sin cuotas"):
        servicio_cambios.confirmar_cambio(
            db, autor, cambio_que_paga,
            medio_pago_diferencia_id=medios_con_cuotas["tarjeta"].id,
            plan_cuotas_diferencia_id=medios_con_cuotas["seis"].id,
        )


def test_un_medio_que_solo_cobra_en_cuotas_no_se_puede_usar(
    db, autor, cambio_que_paga, medios_con_cuotas
):
    with pytest.raises(ReglaDeNegocio, match="solo cobra en cuotas"):
        servicio_cambios.confirmar_cambio(
            db, autor, cambio_que_paga,
            medio_pago_diferencia_id=medios_con_cuotas["go"].id,
        )


def test_con_tarjeta_sin_plan_se_guarda_el_de_un_pago(
    db, autor, cambio_que_paga, medios_con_cuotas
):
    cambio = servicio_cambios.confirmar_cambio(
        db, autor, cambio_que_paga, medio_pago_diferencia_id=medios_con_cuotas["tarjeta"].id,
    )
    assert cambio.plan_cuotas_diferencia_id == medios_con_cuotas["un_pago"].id


def test_efectivo_no_lleva_plan(db, autor, cambio_que_paga, medios_con_cuotas):
    with pytest.raises(ReglaDeNegocio, match="en un pago, sin cuotas"):
        servicio_cambios.confirmar_cambio(
            db, autor, cambio_que_paga,
            medio_pago_diferencia_id=_efectivo(db).id,
            plan_cuotas_diferencia_id=medios_con_cuotas["un_pago"].id,
        )
    cambio = servicio_cambios.confirmar_cambio(
        db, autor, cambio_que_paga, medio_pago_diferencia_id=_efectivo(db).id,
    )
    assert cambio.plan_cuotas_diferencia_id is None


# ── Al crear un cambio, el local lo pone el dispositivo ────────────────────


@pytest.fixture
def iniciar_desde(db, autor, venta):
    """Llama al endpoint de iniciar como lo haría ese equipo, con ese alcance."""
    from app.api.v1 import cambios as api
    from app.core.device_scope import DeviceScope
    from app.schemas.cambios import IniciarCambioRequest

    def _iniciar(dispositivo, punto_de_venta_id, scope=None, codigo=None):
        datos = IniciarCambioRequest(
            tipo=TipoCambio.COMUN, punto_de_venta_id=punto_de_venta_id,
            codigos_cambio=[codigo or venta.codigo_cambio],
        )
        return api.iniciar(
            datos=datos, request=None, response=Response(), db=db, autor=autor,
            scope=scope or DeviceScope(restringido=False), dispositivo=dispositivo,
        )

    return _iniciar


def test_desde_el_celular_de_un_local_no_se_registra_a_nombre_de_otro(
    db, iniciar_desde, dispositivo, local_ajeno
):
    """Aunque sea un Supervisor (sin restricción): el local es el del celular."""
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        iniciar_desde(dispositivo, local_ajeno.id)
    assert error.value.status_code == 403
    assert "local asignado a este dispositivo" in error.value.detail


def test_desde_el_celular_el_cambio_queda_en_su_local(db, iniciar_desde, dispositivo, local):
    assert iniciar_desde(dispositivo, None).punto_de_venta_id == local.id
    db.rollback()
    assert iniciar_desde(dispositivo, local.id).punto_de_venta_id == local.id


def test_una_vendedora_sin_dispositivo_de_local_no_inicia_cambios(db, iniciar_desde, local):
    from fastapi import HTTPException

    from app.core.device_scope import MENSAJE_SIN_ASIGNACION, DeviceScope

    with pytest.raises(HTTPException) as error:
        iniciar_desde(None, local.id, scope=DeviceScope(restringido=True, sin_asignacion=True))
    assert error.value.status_code == 403
    assert error.value.detail == MENSAJE_SIN_ASIGNACION


def test_desde_el_escritorio_se_elige_el_local(db, iniciar_desde, local_ajeno):
    from fastapi import HTTPException

    assert iniciar_desde(None, local_ajeno.id).punto_de_venta_id == local_ajeno.id
    db.rollback()
    with pytest.raises(HTTPException) as error:
        iniciar_desde(None, None)
    assert error.value.status_code == 409


def test_se_puede_cambiar_en_un_local_lo_comprado_en_otro(
    db, iniciar_desde, local_ajeno, venta
):
    """El ticket es de una venta del local; el cambio se hace en el celular de otro."""
    from app.models.dispositivo import Dispositivo

    celular_ajeno = Dispositivo(
        punto_de_venta_id=local_ajeno.id, activo=True, descripcion="Celu ajeno"
    )
    db.add(celular_ajeno)
    db.flush()
    cambio = iniciar_desde(celular_ajeno, None)
    assert cambio.punto_de_venta_id == local_ajeno.id
    assert venta.punto_de_venta_id != local_ajeno.id
    assert cambio.origenes[0].venta_id == venta.id


# ── Quitar productos y buscar para el cambio ───────────────────────────────


def test_se_quita_lo_cargado_por_error_en_los_dos_pasos(
    db, autor, local, venta, crear_variante
):
    item = _anillo(venta)
    collar = crear_variante("Collar", "3000")
    cambio = _cambio_comun(db, autor, local, [venta], [item], [collar])
    assert _diferencia(db, cambio) == Decimal("2000")

    servicio_cambios.quitar_item_nuevo(db, cambio, cambio.items_nuevos[0].id)
    assert cambio.items_nuevos == []
    assert _diferencia(db, cambio) == Decimal("-1000")

    servicio_cambios.quitar_item_devuelto(db, cambio, cambio.items_devueltos[0].id)
    assert cambio.items_devueltos == []
    # La unidad vuelve a estar disponible para devolverse.
    servicio_cambios.agregar_item_devuelto(db, cambio, item.variante_id, item.id)
    db.refresh(cambio)
    assert len(cambio.items_devueltos) == 1


def test_no_se_quita_de_un_cambio_confirmado_ni_de_otro_cambio(db, autor, local, venta):
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    confirmado = _cambio_con(db, autor, local, venta, anillo)
    servicio_cambios.confirmar_cambio(db, autor, confirmado)
    db.flush()
    with pytest.raises(ReglaDeNegocio, match="pendiente"):
        servicio_cambios.quitar_item_nuevo(db, confirmado, confirmado.items_nuevos[0].id)

    aro = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][1]
    otro = _cambio_con(db, autor, local, venta, aro)
    with pytest.raises(NoEncontrado):
        servicio_cambios.quitar_item_devuelto(db, otro, confirmado.items_devueltos[0].id)


def test_api_quitar_corta_desde_otro_local(db, autor, local, venta, local_ajeno):
    from fastapi import HTTPException

    from app.api.v1 import cambios as api
    from app.core.device_scope import DeviceScope

    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio = _cambio_con(db, autor, local, venta, anillo)
    ajeno = DeviceScope(restringido=True, punto_de_venta_id=local_ajeno.id)
    with pytest.raises(HTTPException) as error:
        api.quitar_item_nuevo(
            cambio_id=cambio.id, item_id=cambio.items_nuevos[0].id, db=db, scope=ajeno, _=None
        )
    assert error.value.status_code == 403

    resp = api.quitar_item_nuevo(
        cambio_id=cambio.id, item_id=cambio.items_nuevos[0].id, db=db,
        scope=DeviceScope(restringido=True, punto_de_venta_id=local.id), _=None,
    )
    assert resp.status_code == 204


def test_buscar_trae_nombre_completo_foto_y_stock_del_local(
    db, autor, local, venta, dos_variantes, local_ajeno
):
    from app.services import stock as servicio_stock
    from app.models.stock import TipoMovimiento

    talle_1, talle_2 = dos_variantes("1000")  # 3 de cada una en el local
    servicio_stock.aplicar_movimiento(
        db, autor, tipo=TipoMovimiento.INGRESO_PROVEEDOR, variante_id=talle_1.id,
        cantidad=7, punto_venta_destino_id=local_ajeno.id,
    )
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio = _cambio_con(db, autor, local, venta, anillo)

    filas, total = servicio_cambios.buscar_productos(db, cambio, "Anillo con talles")
    assert total == 2
    por_descripcion = {f["descripcion"]: f for f in filas}
    assert set(por_descripcion) == {"Anillo con talles — Talle 1", "Anillo con talles — Talle 2"}
    # El stock es el del local del cambio, no el total (el otro local tiene 7 más).
    assert por_descripcion["Anillo con talles — Talle 1"]["stock"] == 3
    assert "foto_url" in filas[0] and filas[0]["codigo"]


def test_buscar_pagina_de_a_10(db, autor, local, venta, crear_variante):
    for n in range(12):
        crear_variante(f"Solitario {n:02d}", "1000")
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio = _cambio_con(db, autor, local, venta, anillo)

    primera, total = servicio_cambios.buscar_productos(db, cambio, "Solitario")
    segunda, _ = servicio_cambios.buscar_productos(db, cambio, "Solitario", pagina=2)
    assert total == 12
    assert len(primera) == 10 and len(segunda) == 2
    assert not {f["variante_id"] for f in primera} & {f["variante_id"] for f in segunda}


def test_las_pantallas_tienen_agregar_ver_mas_y_quitar(client, db, autor, dispositivo):
    """Los dos pasos del celular: botón Agregar, Ver más y el tacho para quitar."""
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    for paso, agregar in (("devueltos", "agregar(r)"), ("nuevos", "agregarConControl(r)")):
        html = client.get(f"/cambios/nuevo/{paso}?id=1").text
        assert f'@click="{agregar}"' in html
        assert "Ver más resultados" in html
        assert 'quitar(i)' in html
        assert "Stock en el local" in html


# ── Si se corta internet al confirmar ──────────────────────────────────────


def test_las_pantallas_de_confirmar_avisan_si_se_corta_internet(client, db, autor, dispositivo):
    """Venta y cambio (celular): el aviso y la recuperación están en la página."""
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    venta = client.get("/ventas/finalizar").text
    assert "Se cortó internet." in venta
    assert "si la venta quedó hecha" in venta
    assert "verificando" in venta

    cambio = client.get("/cambios/nuevo/confirmar?id=1").text
    assert "si el cambio quedó hecho" in cambio
    assert "No lo cargues de nuevo" in cambio


def test_la_consulta_de_recuperacion_trae_la_venta_confirmada_con_su_codigo(
    client, db, venta, dispositivo
):
    """Lo que pregunta el celular después de un corte: estado y código de cambio."""
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    datos = client.get(f"/api/v1/ventas/{venta.id}").json()
    assert datos["estado"] == "confirmada"
    assert datos["codigo_cambio"] == venta.codigo_cambio


def test_la_consulta_de_recuperacion_trae_el_cambio_confirmado(
    client, db, autor, local, venta, dispositivo
):
    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio = _cambio_con(db, autor, local, venta, anillo)
    servicio_cambios.confirmar_cambio(db, autor, cambio)
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    datos = client.get(f"/api/v1/cambios/{cambio.id}").json()
    assert datos["estado"] == "confirmado"


def test_la_diferencia_cobrada_en_un_cambio_dice_quien_la_cobro(
    db, autor, local, cambio_que_paga, crear_usuario
):
    """En los movimientos de caja, el nombre y apellido de quien confirmó el cambio."""
    from datetime import date

    from app.core.permisos import ROL_SUPERVISOR
    from app.services import reportes_caja

    cobra = crear_usuario("cobra", ROL_SUPERVISOR, nombre="Marta Ruiz")
    servicio_cambios.confirmar_cambio(
        db, cobra, cambio_que_paga, medio_pago_diferencia_id=_efectivo(db).id
    )
    db.flush()
    assert cambio_que_paga.usuario_confirmacion_id == cobra.id

    grupo = reportes_caja.movimientos(db, date.today(), local.id)["turnos"][0]
    m = next(m for m in grupo["movimientos"] if m["tipo"] == "cambio")
    assert m["vendedor"] == "Marta Ruiz"


# ── Producto dado de baja ───────────────────────────────────────────────────


def test_un_producto_dado_de_baja_no_se_lleva_en_un_cambio_pero_se_devuelve(
    db, autor, local, venta
):
    from app.models.producto import Variante
    from app.services import productos as servicio_productos
    from app.services.roles import ReglaDeNegocio

    anillo = servicio_cambios.items_del_ticket(db, venta.codigo_cambio)["items"][0]
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, tipo=TipoCambio.COMUN, punto_de_venta_id=local.id,
        codigos_cambio=[venta.codigo_cambio],
    )
    variante = db.get(Variante, anillo["variante_id"])
    servicio_productos.cambiar_estado_producto(db, autor, variante.producto_id, activo=False)

    # Lo que devuelve, sí: vuelve aunque ya no se venda.
    servicio_cambios.agregar_item_devuelto(db, cambio, anillo["variante_id"], anillo["venta_item_id"])
    # Lo que se lleva, no.
    with pytest.raises(ReglaDeNegocio, match="está dado de baja: no se puede cambiar"):
        servicio_cambios.agregar_item_nuevo(db, cambio, anillo["variante_id"])

    # Y la búsqueda del cambio no lo ofrece.
    filas, _total = servicio_cambios.buscar_productos(db, cambio, variante.producto.descripcion)
    assert anillo["variante_id"] not in {f["variante_id"] for f in filas}


def test_el_codigo_de_la_url_no_puede_meter_codigo_en_la_pantalla(client, db, autor, dispositivo):
    """
    `/cambios/nuevo?codigo=…` pre-llena el código. Viene de la URL: si no es
    un código de cambio, se ignora, y el valor va como literal de JS (`tojson`)
    para que no pueda cerrar el string de la expresión de Alpine.
    """
    from pathlib import Path

    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})
    malicioso = "');alert(1);('"
    for celular in (False, True):
        if celular:
            client.cookies.set("device_uuid", str(dispositivo.uuid))
        html = client.get("/cambios/nuevo", params={"codigo": malicioso}).text
        assert "alert(1)" not in html
        html = client.get("/cambios/nuevo", params={"codigo": " pma6 "}).text
        assert '"PMA6")' in html

    plantillas = Path(__file__).resolve().parents[1] / "app" / "templates"
    for plantilla in plantillas.rglob("*.html"):
        assert "'{{ codigo_inicial }}'" not in plantilla.read_text(), plantilla
