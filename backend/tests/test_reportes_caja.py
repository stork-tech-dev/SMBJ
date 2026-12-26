"""
Tests de Reportes de Caja: el grupo en el hub de Reportes, los siete
reportes (filtrados por día y local) y su exportación a Excel.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.core.permisos import ROL_DUENO, ROL_VENDEDOR
from app.core.utils import ahora_db
from app.models.punto_de_venta import TipoPuntoVenta
from app.services import arqueo as servicio_arqueo
from app.services import clientes as servicio_clientes
from app.services import cobros_joyero as servicio_joyero
from app.services import configuracion as servicio_configuracion
from app.services import medios_pago as servicio_medios
from app.services import novedades_caja as servicio_novedades
from app.services import reportes_caja as servicio
from app.services import retiros as servicio_retiros
from app.services import retiros_mercaderia as servicio_mercaderia
from app.services import senas as servicio_senas
from app.services import turnos as servicio_turnos

# Reusa los fixtures de la sesión 09 (autor, config, local, turno, dueno,
# variante, motivo_empleada): los reportes leen exactamente esos datos.
from tests.test_operaciones_caja import (  # noqa: F401
    autor,
    config,
    dueno,
    local,
    motivo_empleada,
    turno,
    variante,
)


def _hoy():
    return ahora_db().date()


def _medio(db, nombre):
    return next(m for m in servicio_medios.listar_medios(db) if m.nombre == nombre)


@pytest.fixture
def otro_local(crear_punto_de_venta):
    return crear_punto_de_venta("MPJ", "Paseo del Jockey", TipoPuntoVenta.LOCAL)


@pytest.fixture
def autorizador(crear_usuario):
    return crear_usuario("auto", ROL_DUENO, nombre="Autoriza", es_autorizador=True)


def _novedad(db, autor, local, concepto, monto, autorizador):
    return servicio_novedades.registrar_novedad(
        db, autor, punto_de_venta_id=local.id, concepto_id=concepto.id,
        monto=Decimal(monto), autorizador_id=autorizador.id,
    )


# ── Hub ─────────────────────────────────────────────────────────────────────


def test_el_hub_tiene_el_grupo_de_caja_con_sus_siete_reportes(client, db, autor):
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    hub = client.get("/reportes").text
    assert 'href="/reportes/caja"' in hub
    assert "Reportes de Caja" in hub
    assert "Novedades de caja, Arqueos de caja" in hub

    grupo = client.get("/reportes/caja").text
    for slug in ("novedades", "arqueos", "movimientos", "retiros-efectivo",
                 "cobros-joyero", "senas", "retiros-mercaderia"):
        assert f'href="/reportes/caja/{slug}"' in grupo
        assert client.get(f"/reportes/caja/{slug}").status_code == 200

    # Retiros de mercadería se mudó de Producto a Caja.
    assert "/reportes/caja/retiros-mercaderia" not in client.get("/reportes/productos").text
    assert client.get("/reportes/retiros-mercaderia", follow_redirects=False).headers[
        "location"
    ] == "/reportes/caja/retiros-mercaderia"
    assert client.get("/reportes/caja/no-existe").status_code == 404


def test_sin_permiso_de_reportes_no_se_ve_el_grupo_de_caja(client, db, crear_usuario):
    crear_usuario("vende", ROL_VENDEDOR)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    assert 'href="/reportes/caja"' not in client.get("/reportes").text
    assert client.get("/api/v1/reportes/caja/novedades").status_code == 403


# ── Novedades ───────────────────────────────────────────────────────────────


def test_novedades_agrupa_por_turno_con_subtotales(db, autor, local, turno, autorizador):
    gasto = servicio_novedades.crear_concepto(db, autor, "Pago electricista", "salida")
    ingreso = servicio_novedades.crear_concepto(db, autor, "Falla del sistema", "entrada")
    _novedad(db, autor, local, gasto, "200", autorizador)
    _novedad(db, autor, local, gasto, "100", autorizador)
    _novedad(db, autor, local, ingreso, "50", autorizador)

    datos = servicio.novedades(db, _hoy(), _hoy())

    assert len(datos["turnos"]) == 1
    grupo = datos["turnos"][0]
    assert [n["concepto"] for n in grupo["novedades"]] == [
        "Pago electricista", "Pago electricista", "Falla del sistema",
    ]
    assert grupo["total_entradas"] == Decimal("50")
    assert grupo["total_salidas"] == Decimal("300")
    assert grupo["neto"] == Decimal("-250")
    assert datos["neto"] == Decimal("-250")


def test_novedades_filtra_por_local_y_por_dia(
    db, autor, local, otro_local, turno, autorizador,
):
    servicio_turnos.abrir_turno(
        punto_de_venta_id=otro_local.id, usuario_id=autor.id,
        efectivo_apertura=0, notas=None, db=db,
    )
    concepto = servicio_novedades.crear_concepto(db, autor, "Gasto", "salida")
    _novedad(db, autor, local, concepto, "10", autorizador)
    _novedad(db, autor, otro_local, concepto, "20", autorizador)

    hoy, ayer = _hoy(), _hoy() - timedelta(days=1)
    assert servicio.novedades(db, hoy, hoy)["total_salidas"] == Decimal("30")
    assert servicio.novedades(db, hoy, hoy, otro_local.id)["total_salidas"] == Decimal("20")
    assert servicio.novedades(db, ayer, ayer)["turnos"] == []


def test_novedades_suma_los_turnos_de_todo_el_rango(db, autor, local, turno, autorizador):
    """Desde/hasta inclusive: un turno de hace 3 días entra en el rango del mes."""
    concepto = servicio_novedades.crear_concepto(db, autor, "Gasto", "salida")
    _novedad(db, autor, local, concepto, "40", autorizador)
    turno.fecha_apertura = turno.fecha_apertura - timedelta(days=3)
    db.flush()
    hoy = _hoy()

    assert servicio.novedades(db, hoy - timedelta(days=5), hoy)["total_salidas"] == Decimal("40")
    assert servicio.novedades(db, hoy - timedelta(days=3), hoy - timedelta(days=3))["neto"] == Decimal("-40")
    assert servicio.novedades(db, hoy - timedelta(days=2), hoy)["turnos"] == []


def test_api_novedades_por_defecto_va_del_inicio_del_mes_a_hoy(client, db, autor, local, turno):
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})
    hoy = _hoy()

    datos = client.get("/api/v1/reportes/caja/novedades").json()
    assert datos["fecha_desde"] == hoy.replace(day=1).isoformat()
    assert datos["fecha_hasta"] == hoy.isoformat()

    resp = client.get("/api/v1/reportes/caja/novedades", params={
        "fecha_desde": hoy.isoformat(), "fecha_hasta": (hoy - timedelta(days=1)).isoformat(),
    })
    assert resp.status_code == 422

    pagina = client.get("/reportes/caja/novedades").text
    assert 'id="f-fecha-desde"' in pagina
    assert 'id="f-fecha-hasta"' in pagina


# ── Arqueos ─────────────────────────────────────────────────────────────────


def test_arqueos_compara_sistema_contra_contado(db, autor, local, turno):
    esperado = servicio_arqueo.calcular_esperado(turno.id, db)
    items = [{**i, "monto_declarado": i["monto_esperado"]} for i in esperado["items"]]
    efectivo = next(i for i in items if i["medio_nombre"] == "Efectivo")
    efectivo["monto_declarado"] = efectivo["monto_esperado"] - Decimal("150")
    servicio_arqueo.registrar_arqueo(
        turno_id=turno.id, items_declarados=items,
        total_declarado=esperado["total_esperado"] - Decimal("150"),
        usuario_id=autor.id, db=db,
    )

    datos = servicio.arqueos(db, _hoy())

    assert "Efectivo" in datos["columnas"]
    fila = datos["filas"][0]
    item = next(i for i in fila["items"] if i["columna"] == "Efectivo")
    assert item["monto_esperado"] == Decimal("1000")
    assert item["monto_declarado"] == Decimal("850")
    assert item["diferencia"] == Decimal("-150")
    assert fila["diferencia"] == Decimal("-150")


# ── Movimientos ─────────────────────────────────────────────────────────────


def test_movimientos_en_orden_y_cuadran_con_el_arqueo(
    db, autor, local, turno, dueno, autorizador,
):
    servicio_joyero.registrar_cobro(
        db, autor, punto_de_venta_id=local.id, medio_de_pago_id=_medio(db, "Efectivo").id,
        monto_efectivo=Decimal("500"), monto_otros=Decimal("600"),
    )
    concepto = servicio_novedades.crear_concepto(db, autor, "Gasto", "salida")
    _novedad(db, autor, local, concepto, "100", autorizador)
    servicio_retiros.registrar_retiro(
        db, autor, punto_de_venta_id=local.id, monto=Decimal("300"), codigo="1234"
    )

    grupo = servicio.movimientos(db, _hoy())["turnos"][0]

    assert [m["tipo"] for m in grupo["movimientos"]] == [
        "apertura", "cobro_joyero", "novedad", "retiro_efectivo",
    ]
    assert grupo["total_ingresos"] == Decimal("1500")
    assert grupo["total_egresos"] == Decimal("400")
    # Todo fue en efectivo: ingresos − egresos es lo que tiene que haber.
    assert grupo["efectivo_esperado"] == Decimal("1100")
    assert grupo["efectivo_esperado"] == servicio_arqueo.efectivo_esperado(turno.id, db)


def test_movimientos_totaliza_el_dia_por_medio_sumando_los_turnos(
    db, autor, local, otro_local, turno,
):
    """
    El totalizador del día suma los ingresos de todos los turnos por medio
    de pago, sin los saldos iniciales.
    """
    servicio_turnos.abrir_turno(
        punto_de_venta_id=otro_local.id, usuario_id=autor.id,
        efectivo_apertura=5000, notas=None, db=db,
    )
    efectivo, credito = _medio(db, "Efectivo"), _medio(db, "Tarjeta de Crédito")
    servicio_joyero.registrar_cobro(
        db, autor, punto_de_venta_id=local.id, medio_de_pago_id=efectivo.id,
        monto_efectivo=Decimal("500"), monto_otros=Decimal("600"),
    )
    servicio_joyero.registrar_cobro(
        db, autor, punto_de_venta_id=otro_local.id, medio_de_pago_id=efectivo.id,
        monto_efectivo=Decimal("200"), monto_otros=Decimal("300"),
    )
    servicio_joyero.registrar_cobro(
        db, autor, punto_de_venta_id=otro_local.id, medio_de_pago_id=credito.id,
        monto_efectivo=Decimal("0"), monto_otros=Decimal("400"),
    )

    datos = servicio.movimientos(db, _hoy())
    por_medio = {f["medio_de_pago"]: f for f in datos["ingresos_por_medio_dia"]}

    assert len(datos["turnos"]) == 2
    assert por_medio["Efectivo"]["total"] == Decimal("700")
    assert por_medio["Efectivo"]["medio_de_pago_id"] == efectivo.id
    assert por_medio["Tarjeta de Crédito"]["total"] == Decimal("400")
    # Es la suma de los desgloses de cada turno, sin los saldos iniciales.
    assert datos["ingresos_dia"] == Decimal("1100") == sum(
        g["ingresos_sin_saldo_inicial"] for g in datos["turnos"]
    )
    # Con un local elegido, solo ese.
    solo = servicio.movimientos(db, _hoy(), otro_local.id)
    assert solo["ingresos_dia"] == Decimal("600")


# ── Retiros de efectivo y cobros de joyero ──────────────────────────────────


def test_retiros_de_efectivo_con_persona_y_total(db, autor, local, turno, dueno):
    servicio_retiros.registrar_retiro(
        db, autor, punto_de_venta_id=local.id, monto=Decimal("300"), codigo="1234"
    )
    servicio_retiros.registrar_retiro(
        db, autor, punto_de_venta_id=local.id, monto=Decimal("200"), codigo="1234"
    )

    datos = servicio.retiros_efectivo(db, _hoy(), local.id)

    assert [f["usuario_nombre"] for f in datos["filas"]] == [dueno.nombre, dueno.nombre]
    assert datos["total"] == Decimal("500")


def test_cobros_de_joyero_con_total_por_medio(db, autor, local, turno):
    for medio, reclamo in (("Efectivo", None), ("Débito", "R-1"), ("Débito", "R-2")):
        servicio_joyero.registrar_cobro(
            db, autor, punto_de_venta_id=local.id, medio_de_pago_id=_medio(db, medio).id,
            monto_efectivo=Decimal("500"), monto_otros=Decimal("600"), numero_reclamo=reclamo,
        )

    datos = servicio.cobros_joyero(db, _hoy())

    assert len(datos["filas"]) == 3
    assert datos["filas"][0]["vendedora_nombre"] == autor.nombre
    assert {t["medio_de_pago"]: t["monto"] for t in datos["totales_por_medio"]} == {
        "Débito": Decimal("1200"), "Efectivo": Decimal("500"),
    }
    assert datos["total"] == Decimal("1700")


# ── Señas ───────────────────────────────────────────────────────────────────


def test_senas_activa_usada_y_vencida(db, autor, config, local, turno):
    efectivo = _medio(db, "Efectivo")

    def dejar(nombre, dni, monto):
        cliente = servicio_clientes.crear_cliente(db, autor, apellido="Prueba", email="cliente@prueba.com", nombre=nombre, dni=dni)
        return servicio_senas.registrar_sena(
            db, autor, cliente_id=cliente.id, monto=Decimal(monto),
            punto_de_venta_id=local.id, medio_de_pago_id=efectivo.id,
        )

    activa = dejar("Leandra", "39059158", "1000")
    usada = dejar("Paula", "30111222", "500")
    servicio_senas.consumir(db, autor, usada)
    db.flush()

    datos = servicio.senas(db, _hoy())
    estados = {f["id"]: f["estado"] for f in datos["filas"]}
    assert estados == {activa.id: "activa", usada.id: "usada"}
    assert datos["filas"][0]["fecha_vencimiento"] == _hoy() + timedelta(days=config.dias_vigencia_sena)
    assert datos["total_saldo"] == Decimal("1000")

    # El vencimiento es el que quedó fijado en la seña: cambiar la vigencia
    # no la toca. Vencida es la que pasó su `vence_el` con saldo.
    servicio_configuracion.cambiar_dias_vigencia_sena(db, autor.id, 1)
    assert servicio.senas(db, _hoy(), "activa")["filas"][0]["id"] == activa.id
    activa.vence_el = _hoy() - timedelta(days=1)
    db.flush()
    assert servicio.senas(db, _hoy(), "vencida")["filas"][0]["id"] == activa.id
    assert servicio.senas(db, _hoy(), "activa")["filas"] == []


def test_la_sena_recibida_aparece_en_movimientos_y_suma_al_arqueo(db, autor, local, turno):
    efectivo = _medio(db, "Efectivo")
    antes = servicio_arqueo.efectivo_esperado(turno.id, db)
    cliente = servicio_clientes.crear_cliente(db, autor, apellido="Prueba", email="cliente@prueba.com", nombre="Leandra", dni="39059158")
    servicio_senas.registrar_sena(
        db, autor, cliente_id=cliente.id, monto=Decimal("7000"),
        punto_de_venta_id=local.id, medio_de_pago_id=efectivo.id,
    )

    movimientos = servicio.movimientos(db, _hoy(), local.id)["turnos"][0]["movimientos"]
    sena = next(m for m in movimientos if m["tipo"] == "sena")
    assert sena["ingreso"] == Decimal("7000")
    assert "Leandra" in sena["detalle"]

    # La plata entró hoy: el arqueo la espera en el medio con que se pagó.
    assert servicio_arqueo.efectivo_esperado(turno.id, db) == antes + Decimal("7000")


# ── Retiros de mercadería ───────────────────────────────────────────────────


def test_mercaderia_agrupa_por_empleada_con_subtotal(
    db, autor, local, turno, variante, motivo_empleada, crear_usuario,
):
    empleada = crear_usuario("zoe", ROL_VENDEDOR, nombre="Zoe")
    for _ in range(2):
        servicio_mercaderia.registrar_retiro(
            db, autor, punto_de_venta_id=local.id, variante_id=variante.id,
            empleada_usuario_id=empleada.id,
        )
    servicio_mercaderia.registrar_retiro(
        db, autor, punto_de_venta_id=local.id, variante_id=variante.id,
        empleada_nombre="Ana de la otra", empleada_dni="30111222",
    )

    datos = servicio.retiros_mercaderia(db, _hoy())

    assert [g["empleada_nombre"] for g in datos["empleadas"]] == ["Zoe", "Ana de la otra"]
    zoe = datos["empleadas"][0]
    assert len(zoe["retiros"]) == 2
    assert zoe["subtotal_lista"] == Decimal("20000")
    assert zoe["subtotal"] == Decimal("14000")
    assert datos["total"] == Decimal("21000")


# ── API y Excel ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "slug",
    ["novedades", "arqueos", "movimientos", "retiros-efectivo",
     "cobros-joyero", "senas", "retiros-mercaderia"],
)
def test_cada_reporte_responde_y_exporta(client, db, autor, config, local, turno, slug):
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get(f"/api/v1/reportes/caja/{slug}?fecha={_hoy().isoformat()}")
    assert resp.status_code == 200, resp.text
    if slug != "senas":
        assert any(o["id"] == local.id for o in resp.json()["opciones_locales"])

    excel = client.get(f"/api/v1/reportes/caja/{slug}/exportar")
    assert excel.status_code == 200
    assert excel.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert excel.content[:2] == b"PK"


def test_api_movimientos_trae_la_apertura(client, db, autor, local, turno):
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    datos = client.get(f"/api/v1/reportes/caja/movimientos?punto_de_venta_id={local.id}").json()
    apertura = datos["turnos"][0]["movimientos"][0]
    assert apertura["tipo"] == "apertura"
    assert Decimal(apertura["ingreso"]) == Decimal("1000")


def test_vigencia_de_senas_se_cambia_por_api_y_queda_auditada(client, db, autor, config):
    from sqlalchemy import select

    from app.models.auditoria import Auditoria

    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    assert client.get("/api/v1/configuracion/vigencia-senas").json() == {"dias": 60}
    assert client.put("/api/v1/configuracion/vigencia-senas", json={"dias": 0}).status_code == 422
    assert client.put("/api/v1/configuracion/vigencia-senas", json={"dias": 45}).json() == {"dias": 45}
    assert db.execute(
        select(Auditoria).where(Auditoria.accion == "configuracion.vigencia_senas")
    ).scalar_one_or_none() is not None


def test_arqueos_viejos_con_credito_y_debito_sueltos_van_a_la_columna_del_grupo(
    db, autor, local, turno,
):
    """
    Un arqueo guardado antes de agrupar Crédito y Débito tiene un renglón por
    medio: el reporte los muestra en la columna del grupo, sumados.
    """
    from app.models.turno import Arqueo, ArqueoItem

    arqueo = Arqueo(
        turno_id=turno.id, usuario_id=autor.id, total_esperado=Decimal("1500"),
        total_declarado=Decimal("1400"), notificacion_enviada=False, created_at=ahora_db(),
    )
    db.add(arqueo)
    db.flush()
    for medio, esperado, declarado in (("Tarjeta de Crédito", "1000", "1000"),
                                       ("Débito", "500", "400")):
        db.add(ArqueoItem(
            arqueo_id=arqueo.id, medio_de_pago_id=_medio(db, medio).id,
            monto_esperado=Decimal(esperado), monto_declarado=Decimal(declarado),
            es_informativo=False,
        ))
    db.flush()
    db.expire_all()

    datos = servicio.arqueos(db, _hoy())

    assert "Débito" not in datos["columnas"]
    assert "Tarjeta de Crédito" not in datos["columnas"]
    item = next(i for i in datos["filas"][0]["items"]
                if i["columna"] == servicio_arqueo.GRUPO_TARJETAS)
    assert item["monto_esperado"] == Decimal("1500")
    assert item["monto_declarado"] == Decimal("1400")
    assert item["diferencia"] == Decimal("-100")


def _venta_con_sena(db, autor, local, variante, cliente):
    """Venta de $10.000 que usa la seña del cliente y cubre el resto en efectivo."""
    from app.core.device_scope import DeviceScope
    from app.models.dispositivo import Dispositivo
    from app.services import ventas as servicio_ventas

    equipo = Dispositivo(punto_de_venta_id=local.id, activo=True, descripcion="Celu")
    db.add(equipo)
    db.flush()
    venta = servicio_ventas.iniciar_venta(db, autor, equipo, DeviceScope(restringido=False))
    servicio_ventas.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio_ventas.asociar_cliente(db, autor, venta, cliente.id)
    servicio_ventas.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": _medio(db, "Efectivo").id, "monto": Decimal("7500")},
    ], usar_sena=True)
    servicio_ventas.confirmar_venta(db, autor, venta, DeviceScope(restringido=False))
    return venta


def test_el_pago_con_sena_de_una_venta_no_suma_a_la_caja(db, autor, local, turno, variante):
    """
    La plata de la seña entra cuando se deja. Usarla en una venta —el mismo
    día o después— no es plata nueva: se muestra, pero no suma.
    """
    cliente = servicio_clientes.crear_cliente(db, autor, apellido="Prueba", email="cliente@prueba.com", nombre="Sergio G", dni="30111222")
    servicio_senas.registrar_sena(
        db, autor, cliente_id=cliente.id, monto=Decimal("2500"),
        punto_de_venta_id=local.id, medio_de_pago_id=_medio(db, "Efectivo").id,
    )
    venta = _venta_con_sena(db, autor, local, variante, cliente)

    grupo = servicio.movimientos(db, _hoy(), local.id)["turnos"][0]
    con_sena = next(m for m in grupo["movimientos"] if "seña de" in m["detalle"])
    assert con_sena["detalle"] == f"Venta {venta.numero} (seña de Prueba, Sergio G)"
    assert (con_sena["ingreso"], con_sena["informativo"]) == (Decimal("0"), Decimal("2500"))

    # Apertura 1000 + seña dejada 2500 + efectivo de la venta 7500: la seña
    # una sola vez, igual que el efectivo esperado del arqueo.
    assert grupo["total_ingresos"] == Decimal("11000")
    assert grupo["efectivo_esperado"] == Decimal("11000")


def test_cada_pago_de_venta_trae_su_venta_para_abrir_el_detalle(
    db, autor, local, turno, variante
):
    """
    Desde Movimientos de caja se toca una venta para ver su detalle: los
    pagos de venta traen el id; el resto de los movimientos, no. Y el
    detalle trae los nombres del medio de pago, sin depender de otro catálogo.
    """
    from app.api.v1.ventas import _respuesta

    cliente = servicio_clientes.crear_cliente(db, autor, apellido="Prueba", email="cliente@prueba.com", nombre="Sergio G", dni="30111222")
    servicio_senas.registrar_sena(
        db, autor, cliente_id=cliente.id, monto=Decimal("2500"),
        punto_de_venta_id=local.id, medio_de_pago_id=_medio(db, "Efectivo").id,
    )
    venta = _venta_con_sena(db, autor, local, variante, cliente)

    grupo = servicio.movimientos(db, _hoy(), local.id)["turnos"][0]
    de_venta = [m for m in grupo["movimientos"] if m["tipo"] == "venta"]
    assert de_venta and all(m["venta_id"] == venta.id for m in de_venta)
    assert all(m["venta_id"] is None for m in grupo["movimientos"] if m["tipo"] != "venta")

    detalle = _respuesta(venta)
    assert {p.medio_de_pago.nombre for p in detalle.pagos} >= {"Efectivo"}
    assert detalle.codigo_cambio


def test_ingresos_por_medio_sin_saldo_inicial_ni_lo_pagado_con_sena(
    db, autor, local, turno, variante
):
    """
    El desglose por medio de la sección Totales: agrupa por medio, deja
    afuera el saldo inicial (Totales no lo incluye) y la parte pagada con
    seña (no suma).
    """
    cliente = servicio_clientes.crear_cliente(db, autor, apellido="Prueba", email="cliente@prueba.com", nombre="Sergio G", dni="30111222")
    servicio_senas.registrar_sena(
        db, autor, cliente_id=cliente.id, monto=Decimal("2500"),
        punto_de_venta_id=local.id, medio_de_pago_id=_medio(db, "Efectivo").id,
    )
    _venta_con_sena(db, autor, local, variante, cliente)
    credito = _medio(db, "Tarjeta de Crédito")
    servicio_joyero.registrar_cobro(
        db, autor, punto_de_venta_id=local.id, medio_de_pago_id=credito.id,
        monto_efectivo=Decimal("0"), monto_otros=Decimal("600"),
    )

    grupo = servicio.movimientos(db, _hoy(), local.id)["turnos"][0]
    por_medio = {f["medio_de_pago"]: f for f in grupo["ingresos_por_medio"]}

    # Seña dejada 2500 + efectivo de la venta 7500; la seña usada no suma.
    assert por_medio["Efectivo"]["total"] == Decimal("10000")
    assert por_medio["Tarjeta de Crédito"]["total"] == Decimal("600")
    assert por_medio["Tarjeta de Crédito"]["medio_de_pago_id"] == credito.id
    # De mayor a menor, y con un color fijo por medio.
    assert [f["medio_de_pago"] for f in grupo["ingresos_por_medio"]][0] == "Efectivo"
    assert all(f["serie"] for f in grupo["ingresos_por_medio"])

    # La suma de los medios son los ingresos del turno sin el saldo inicial;
    # con él, el total de siempre.
    suma = sum(f["total"] for f in grupo["ingresos_por_medio"])
    assert suma == grupo["ingresos_sin_saldo_inicial"] == Decimal("10600")
    apertura = next(m for m in grupo["movimientos"] if m["tipo"] == "apertura")
    assert apertura["ingreso"] + suma == grupo["total_ingresos"]


def test_sena_de_otro_dia_solo_suma_lo_cobrado_aparte(db, autor, local, turno, variante):
    """Venta de 10.000 con 2.500 de una seña anterior: a la caja entran 7.500."""
    cliente = servicio_clientes.crear_cliente(db, autor, apellido="Prueba", email="cliente@prueba.com", nombre="Sergio G", dni="30111222")
    sena = servicio_senas.registrar_sena(
        db, autor, cliente_id=cliente.id, monto=Decimal("2500"),
        punto_de_venta_id=local.id, medio_de_pago_id=_medio(db, "Efectivo").id,
    )
    # Como si se hubiera dejado en un turno de otro día.
    sena.turno_id = None
    db.flush()
    _venta_con_sena(db, autor, local, variante, cliente)

    grupo = servicio.movimientos(db, _hoy(), local.id)["turnos"][0]
    assert grupo["total_ingresos"] == Decimal("1000") + Decimal("7500")


def _venta_en_efectivo(db, autor, local, variante):
    """Venta confirmada de una unidad, cobrada entera en efectivo."""
    from app.core.device_scope import DeviceScope
    from app.models.dispositivo import Dispositivo
    from app.services import ventas as servicio_ventas

    equipo = Dispositivo(punto_de_venta_id=local.id, activo=True, descripcion="Celu")
    db.add(equipo)
    db.flush()
    venta = servicio_ventas.iniciar_venta(db, autor, equipo, DeviceScope(restringido=False))
    servicio_ventas.agregar_item(db, autor, venta, variante_id=variante.id)
    a_cobrar = sum((Decimal(i.precio_final) for i in venta.items), Decimal("0"))
    servicio_ventas.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": _medio(db, "Efectivo").id, "monto": a_cobrar},
    ])
    servicio_ventas.confirmar_venta(db, autor, venta, DeviceScope(restringido=False))
    return venta, a_cobrar


def test_la_venta_anulada_aparece_en_movimientos_pero_no_suma(db, autor, local, turno, variante):
    """
    Anular una venta no la borra: tiene que seguir viéndose en la caja,
    marcada como anulada, con su importe a la vista pero sin sumar. Los
    totales siguen cuadrando con el arqueo, que tampoco la cuenta.
    """
    from app.services import ventas as servicio_ventas

    vigente, monto_vigente = _venta_en_efectivo(db, autor, local, variante)
    anulada, monto_anulada = _venta_en_efectivo(db, autor, local, variante)
    servicio_ventas.anular_venta(db, autor, anulada, motivo="Error de carga")

    grupo = servicio.movimientos(db, _hoy(), local.id)["turnos"][0]
    por_venta = {m["venta_id"]: m for m in grupo["movimientos"] if m["tipo"] == "venta"}

    m = por_venta[anulada.id]
    assert m["anulada"] is True
    # Con quién la anuló (nombre y apellido).
    assert m["detalle"] == f"Venta {anulada.numero} — anulada por {autor.nombre}"
    assert m["anulada_por"] == autor.nombre
    assert (m["ingreso"], m["informativo"]) == (Decimal("0"), monto_anulada)
    assert por_venta[vigente.id]["anulada"] is False

    # Apertura 1000 + solo la venta vigente.
    assert grupo["total_ingresos"] == Decimal("1000") + monto_vigente
    assert sum(f["total"] for f in grupo["ingresos_por_medio"]) == monto_vigente
    assert grupo["efectivo_esperado"] == servicio_arqueo.efectivo_esperado(turno.id, db)
    assert grupo["efectivo_esperado"] == Decimal("1000") + monto_vigente


def test_cada_venta_de_movimientos_trae_su_vendedor(db, autor, local, turno, variante):
    """Para identificar la venta en la caja: quién la registró."""
    venta, _ = _venta_en_efectivo(db, autor, local, variante)

    grupo = servicio.movimientos(db, _hoy(), local.id)["turnos"][0]
    m = next(m for m in grupo["movimientos"] if m["venta_id"] == venta.id)
    # El nombre y apellido, no el usuario de login.
    assert m["vendedor"] == autor.nombre
    # La apertura dice quién abrió la caja.
    apertura = next(m for m in grupo["movimientos"] if m["tipo"] == "apertura")
    assert apertura["vendedor"] == grupo["usuario_apertura_nombre"]


def test_el_excel_de_movimientos_dice_quien_hizo_cada_uno(db, autor, local, turno, variante):
    from io import BytesIO

    from openpyxl import load_workbook

    from app.reports.reportes_caja_excel import xls_movimientos

    _venta_en_efectivo(db, autor, local, variante)
    hoja = load_workbook(BytesIO(xls_movimientos(servicio.movimientos(db, _hoy(), local.id)))).active
    filas = [[c.value for c in fila] for fila in hoja.iter_rows()]
    # La columna dice quién hizo cada movimiento (antes, "Vendedora").
    encabezado = next(f for f in filas if "Quién" in f)
    col = encabezado.index("Quién")
    assert autor.nombre in [f[col] for f in filas]


def test_la_caja_muestra_nombre_y_apellido_en_cada_movimiento(
    db, autor, local, turno, variante, autorizador, dueno
):
    """
    Turno, ventas, anulaciones, novedades, cobros y retiros: el nombre y
    apellido de quien lo hizo, no el usuario de login.
    """
    from app.services import ventas as servicio_ventas

    autor.nombre = "Laura Gómez"
    db.flush()
    _venta_en_efectivo(db, autor, local, variante)
    anulada, _ = _venta_en_efectivo(db, autor, local, variante)
    servicio_ventas.anular_venta(db, autor, anulada, motivo="Error de carga")
    concepto = servicio_novedades.crear_concepto(db, autor, "Gasto", "salida")
    _novedad(db, autor, local, concepto, "100", autorizador)
    servicio_joyero.registrar_cobro(
        db, autor, punto_de_venta_id=local.id, medio_de_pago_id=_medio(db, "Efectivo").id,
        monto_efectivo=Decimal("500"), monto_otros=Decimal("0"),
    )
    servicio_retiros.registrar_retiro(
        db, autor, punto_de_venta_id=local.id, monto=Decimal("50"), codigo="1234"
    )
    db.flush()

    grupo = servicio.movimientos(db, _hoy(), local.id)["turnos"][0]
    assert grupo["usuario_apertura_nombre"] == turno.usuario_apertura.nombre
    por_tipo = {}
    for m in grupo["movimientos"]:
        por_tipo.setdefault(m["tipo"], []).append(m)

    assert all(m["vendedor"] == "Laura Gómez" for m in por_tipo["venta"])
    assert any(m["anulada_por"] == "Laura Gómez" for m in por_tipo["venta"])
    for tipo in ("novedad", "cobro_joyero"):
        assert por_tipo[tipo][0]["vendedor"] == "Laura Gómez", tipo
    # El retiro es de quien se lleva el efectivo (el del código).
    assert por_tipo["retiro_efectivo"][0]["vendedor"] == dueno.nombre
    assert all(autor.username not in (m["vendedor"] or "") for m in grupo["movimientos"])

    # La anulación queda registrada en la venta.
    db.refresh(anulada)
    assert anulada.usuario_anulacion_id == autor.id and anulada.fecha_anulacion is not None
