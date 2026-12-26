"""
Tests del servicio de arqueo (cierre de turno).

El arqueo esperado tiene que listar SIEMPRE todos los medios de pago
activos, hayan tenido pagos en el turno o no: si un medio sin movimiento
queda afuera de la lista, la pantalla de cierre no ofrece dónde declararlo
y la vendedora no puede cerrar correctamente (bug reportado en producción
con Efectivo y Débito faltando cuando el turno solo tuvo ventas con otro
medio).
"""

from decimal import Decimal

import pytest

from app.core.device_scope import DeviceScope
from app.core.permisos import ROL_CUENTA_MAESTRA
from app.models.configuracion import ConfiguracionSistema
from app.models.dispositivo import Dispositivo
from app.models.punto_de_venta import TipoPuntoVenta
from app.models.stock import TipoMovimiento
from app.models.turno import EstadoTurno
from app.services import arqueo as servicio_arqueo
from app.services import categorias as servicio_categorias
from app.services import medios_pago as servicio_medios
from app.services import productos as servicio_productos
from app.services import proveedores as servicio_proveedores
from app.services import stock as servicio_stock
from app.services import turnos as servicio_turnos
from app.services import ventas as servicio_ventas

LIBRE = DeviceScope(restringido=False)


@pytest.fixture
def autor(crear_usuario):
    return crear_usuario("admin", ROL_CUENTA_MAESTRA)


@pytest.fixture
def config(db, autor):
    fila = ConfiguracionSistema(
        redondeo=Decimal("1.00"),
        descuento_maximo=Decimal("50.00"),
        metodo_descuento="encadenado",
        letra_empresa="S",
        updated_by=autor.id,
    )
    db.add(fila)
    db.flush()
    return fila


@pytest.fixture
def local(crear_punto_de_venta):
    return crear_punto_de_venta("MPO", "Patio Olmos", TipoPuntoVenta.LOCAL)


@pytest.fixture
def dispositivo(db, local):
    equipo = Dispositivo(punto_de_venta_id=local.id, activo=True, descripcion="Celu 1")
    db.add(equipo)
    db.flush()
    return equipo


@pytest.fixture
def catalogo(db, autor, config):
    categoria = servicio_categorias.crear_categoria(db, autor, nombre="Plata")
    proveedor = servicio_proveedores.crear_proveedor(
        db, autor, nombre="Joyas del Sur", dolar_actual=Decimal("1")
    )
    return categoria, proveedor


@pytest.fixture
def crear_variante(db, autor, catalogo):
    categoria, proveedor = catalogo

    def _crear(descripcion: str, precio: str):
        producto = servicio_productos.crear_producto(
            db, autor,
            categoria_id=categoria.id,
            proveedor_id=proveedor.id,
            precio_usd=Decimal(precio),
            descripcion=descripcion,
        )
        db.flush()
        return producto.variantes[0]

    return _crear


@pytest.fixture
def con_stock(db, autor, local):
    def _cargar(variante, cantidad: int):
        servicio_stock.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=variante.id,
            cantidad=cantidad,
            punto_venta_destino_id=local.id,
        )

    return _cargar


def _medio(db, nombre):
    """Los medios base (Efectivo, Débito, Tarjeta de Crédito, Seña) vienen
    del seed de la migración 0024: crear otro con el mismo nombre choca
    contra el UNIQUE, así que se buscan en vez de crearse."""
    return next(m for m in servicio_medios.listar_medios(db) if m.nombre == nombre)


def _turno(db, autor, local, efectivo_apertura=0):
    return servicio_turnos.abrir_turno(
        punto_de_venta_id=local.id,
        usuario_id=autor.id,
        efectivo_apertura=efectivo_apertura,
        notas=None,
        db=db,
    )


def test_arqueo_incluye_medios_sin_movimiento_en_el_turno(
    db, autor, local, dispositivo, crear_variante, con_stock,
):
    """Si el turno solo tuvo ventas con Tarjeta de Crédito, Efectivo igual
    tiene que listarse en $0 — antes del fix desaparecía. La tarjeta va en el
    renglón de tarjetas (Crédito y Débito juntos, migración 0039)."""
    turno = _turno(db, autor, local)

    tarjeta = _medio(db, "Tarjeta de Crédito")
    variante = crear_variante("Anillo", "1000")
    con_stock(variante, 5)

    venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio_ventas.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio_ventas.registrar_pagos(
        db, autor, venta, [{"medio_de_pago_id": tarjeta.id, "monto": Decimal("1000")}]
    )
    servicio_ventas.confirmar_venta(db, autor, venta, LIBRE)

    resultado = servicio_arqueo.calcular_esperado(turno.id, db)
    montos = {i["medio_nombre"]: i["monto_esperado"] for i in resultado["items"]}

    assert montos["Efectivo"] == Decimal("0")
    assert montos[servicio_arqueo.GRUPO_TARJETAS] == Decimal("1000")


def test_arqueo_sin_ninguna_venta_lista_igual_todos_los_medios_activos(
    db, autor, local,
):
    """Turno recién abierto, sin ventas: todos los medios activos tienen
    que aparecer en $0, no una lista vacía."""
    turno = _turno(db, autor, local)

    resultado = servicio_arqueo.calcular_esperado(turno.id, db)
    nombres = {i["medio_nombre"] for i in resultado["items"]}

    assert {"Efectivo", servicio_arqueo.GRUPO_TARJETAS, "Seña"} <= nombres
    # Crédito y Débito no aparecen sueltos: se arquean juntos.
    assert not {"Débito", "Tarjeta de Crédito"} & nombres
    assert all(i["monto_esperado"] == Decimal("0") for i in resultado["items"])
    assert resultado["total_esperado"] == Decimal("0")


def test_retiro_sin_ventas_en_efectivo_se_descuenta_de_la_apertura(
    db, autor, local, crear_usuario,
):
    """Sin ventas en efectivo, la línea de Efectivo igual existe y refleja
    apertura menos retiros (antes del fix, sin pagos el retiro no se veía)."""
    from app.services import retiros as servicio_retiros

    dueno = crear_usuario("dueno1", "dueno")
    servicio_retiros.asignar_codigo(db, autor, dueno.id, "4321")
    turno = _turno(db, autor, local, efectivo_apertura=1000)
    servicio_retiros.registrar_retiro(
        db, autor, punto_de_venta_id=local.id, monto=Decimal("400"), codigo="4321"
    )

    resultado = servicio_arqueo.calcular_esperado(turno.id, db)
    montos = {i["medio_nombre"]: i["monto_esperado"] for i in resultado["items"]}

    assert montos["Efectivo"] == Decimal("600")


def test_registrar_arqueo_cierra_el_turno_sin_diferencia(db, autor, local):
    """
    Extremo a extremo: declarar exactamente lo esperado tiene que cerrar el
    turno y dejar `diferencia` en $0. `diferencia` es GENERATED ALWAYS AS en
    la base (arqueos.diferencia / arqueo_items.diferencia); si el modelo
    SQLAlchemy no la marca con `Computed()`, el INSERT falla con
    "cannot insert a non-DEFAULT value into column" apenas se intenta cerrar
    cualquier turno — el bug real detrás de "No se pudo cerrar el turno".
    """
    turno = _turno(db, autor, local, efectivo_apertura=1000)

    resultado = servicio_arqueo.calcular_esperado(turno.id, db)
    items = [{**i, "monto_declarado": i["monto_esperado"]} for i in resultado["items"]]

    arqueo = servicio_arqueo.registrar_arqueo(
        turno_id=turno.id,
        items_declarados=items,
        total_declarado=resultado["total_esperado"],
        usuario_id=autor.id,
        db=db,
    )

    assert arqueo.diferencia == Decimal("0")
    assert all(item.diferencia == Decimal("0") for item in arqueo.items)
    assert turno.estado == EstadoTurno.CERRADO


def test_registrar_arqueo_calcula_diferencia_cuando_lo_declarado_no_coincide(
    db, autor, local,
):
    """Declarar de más también tiene que insertar bien (columna generada
    calculada por Postgres, no por el ORM) y reflejarse en `diferencia`."""
    turno = _turno(db, autor, local)

    resultado = servicio_arqueo.calcular_esperado(turno.id, db)
    items = [{**i, "monto_declarado": i["monto_esperado"]} for i in resultado["items"]]
    efectivo_item = next(i for i in items if i["medio_nombre"] == "Efectivo")
    efectivo_item["monto_declarado"] = efectivo_item["monto_esperado"] + Decimal("200")

    arqueo = servicio_arqueo.registrar_arqueo(
        turno_id=turno.id,
        items_declarados=items,
        total_declarado=resultado["total_esperado"] + Decimal("200"),
        usuario_id=autor.id,
        db=db,
    )

    assert arqueo.diferencia == Decimal("200")


# ── Efectivo inicial: lo contado al cierre anterior ─────────────────────────


def _cerrar_declarando_efectivo(db, autor, turno, efectivo):
    """Cierra el turno declarando `efectivo` en la línea de Efectivo."""
    esperado = servicio_arqueo.calcular_esperado(turno.id, db)
    items = [{**i, "monto_declarado": i["monto_esperado"]} for i in esperado["items"]]
    linea = next(i for i in items if i["medio_nombre"] == "Efectivo")
    linea["monto_declarado"] = Decimal(efectivo)
    servicio_arqueo.registrar_arqueo(
        turno_id=turno.id, items_declarados=items,
        total_declarado=sum(i["monto_declarado"] for i in items),
        usuario_id=autor.id, db=db,
    )


def test_sin_cierre_anterior_no_hay_efectivo_sugerido(db, local):
    assert servicio_turnos.efectivo_cierre_anterior(local.id, db) is None


def test_efectivo_del_cierre_anterior_es_lo_contado_del_ultimo_cierre(
    db, autor, local, crear_punto_de_venta,
):
    otro = crear_punto_de_venta("MPJ", "Paseo del Jockey", TipoPuntoVenta.LOCAL)

    primero = _turno(db, autor, local, efectivo_apertura=1000)
    _cerrar_declarando_efectivo(db, autor, primero, "900")  # contó menos de lo esperado
    segundo = _turno(db, autor, local, efectivo_apertura=900)
    _cerrar_declarando_efectivo(db, autor, segundo, "15000")
    _cerrar_declarando_efectivo(db, autor, _turno(db, autor, otro), "1")

    anterior = servicio_turnos.efectivo_cierre_anterior(local.id, db)
    assert anterior["efectivo"] == Decimal("15000")
    assert anterior["turno_id"] == segundo.id


def test_abrir_turno_deja_en_la_auditoria_el_cierre_anterior(db, autor, local):
    from sqlalchemy import select

    from app.models.auditoria import Auditoria

    _cerrar_declarando_efectivo(db, autor, _turno(db, autor, local), "15000")
    nuevo = _turno(db, autor, local, efectivo_apertura=14000)  # la vendedora corrigió

    registro = db.execute(
        select(Auditoria).where(
            Auditoria.accion == "turno.abierto", Auditoria.entidad_id == nuevo.id
        )
    ).scalar_one()
    assert Decimal(str(registro.estado_nuevo["efectivo_cierre_anterior"])) == Decimal("15000")
    assert Decimal(str(registro.estado_nuevo["efectivo_apertura"])) == Decimal("14000")


def test_api_efectivo_cierre_anterior(
    client, db, autor, local, dispositivo, crear_usuario, dar_permiso, roles,
):
    """Una vendedora en el celular del local, que es quien abre el turno."""
    from app.core.permisos import ROL_VENDEDOR

    _cerrar_declarando_efectivo(db, autor, _turno(db, autor, local), "15000")
    crear_usuario("vende", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo="caja", ver=True, crear=True)
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    datos = client.get("/api/v1/turnos/efectivo-cierre-anterior").json()
    assert Decimal(str(datos["efectivo"])) == Decimal("15000")
    assert datos["fecha_cierre"] is not None



def test_credito_y_debito_se_arquean_en_un_solo_renglon(
    db, autor, local, dispositivo, crear_variante, con_stock,
):
    """
    En el local Crédito y Débito salen de la misma terminal: el cierre pide
    un solo importe, contra la suma de lo esperado de los dos.
    """
    from sqlalchemy import select

    from app.models.turno import ArqueoItem

    turno = _turno(db, autor, local)
    variante = crear_variante("Anillo", "1000")
    con_stock(variante, 5)
    for medio, monto in (("Tarjeta de Crédito", "1000"), ("Débito", "1000")):
        venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, LIBRE)
        servicio_ventas.agregar_item(db, autor, venta, variante_id=variante.id)
        servicio_ventas.registrar_pagos(
            db, autor, venta, [{"medio_de_pago_id": _medio(db, medio).id, "monto": Decimal(monto)}]
        )
        servicio_ventas.confirmar_venta(db, autor, venta, LIBRE)

    esperado = servicio_arqueo.calcular_esperado(turno.id, db)
    tarjetas = [i for i in esperado["items"] if i["medio_nombre"] == servicio_arqueo.GRUPO_TARJETAS]
    assert len(tarjetas) == 1
    assert tarjetas[0]["monto_esperado"] == Decimal("2000")
    assert tarjetas[0]["medio_de_pago_id"] is None

    items = [{**i, "monto_declarado": i["monto_esperado"]} for i in esperado["items"]]
    arqueo = servicio_arqueo.registrar_arqueo(
        turno_id=turno.id, items_declarados=items,
        total_declarado=esperado["total_esperado"], usuario_id=autor.id, db=db,
    )
    assert arqueo.diferencia == Decimal("0")
    guardado = db.execute(
        select(ArqueoItem).where(
            ArqueoItem.arqueo_id == arqueo.id,
            ArqueoItem.grupo_terminal == servicio_arqueo.GRUPO_TARJETAS,
        )
    ).scalar_one()
    assert guardado.medio_de_pago_id is None
    assert guardado.monto_declarado == Decimal("2000")



# ── Notificación de diferencia ──────────────────────────────────────────────


def _notificaciones_de_apertura(db):
    from sqlalchemy import select

    from app.models.turno import Notificacion, TipoNotificacion

    return db.execute(
        select(Notificacion).where(Notificacion.tipo == TipoNotificacion.DIFERENCIA_APERTURA)
    ).scalars().all()


@pytest.mark.parametrize(
    "apertura,palabra,diferencia",
    [(14000, "Faltante", "-1000"), (15500, "Sobrante", "500")],
)
def test_abrir_con_otro_efectivo_que_el_cierre_notifica_a_duenos(
    db, autor, local, crear_usuario, apertura, palabra, diferencia,
):
    from app.core.permisos import ROL_DUENO, ROL_VENDEDOR

    dueno = crear_usuario("dueno1", ROL_DUENO)
    inactivo = crear_usuario("dueno2", ROL_DUENO)
    inactivo.activo = False
    vende = crear_usuario("vende", ROL_VENDEDOR)
    _cerrar_declarando_efectivo(db, autor, _turno(db, autor, local), "15000")

    nuevo = _turno(db, autor, local, efectivo_apertura=apertura)

    notifs = _notificaciones_de_apertura(db)
    assert {n.usuario_id for n in notifs} == {autor.id, dueno.id}  # autor = Cuenta Maestra
    assert vende.id not in {n.usuario_id for n in notifs}
    n = notifs[0]
    assert n.titulo.startswith(f"{palabra} al abrir el turno — Patio Olmos")
    assert f"{palabra}: $" in n.cuerpo
    # Formato argentino, sin centavos si no los hay: "$15.000", no "$15,000.00".
    assert "Efectivo al cerrar el turno anterior" in n.cuerpo and "$15.000\n" in n.cuerpo
    assert ",00" not in n.cuerpo and "15,000" not in n.cuerpo
    assert n.metadata_["turno_id"] == nuevo.id
    assert Decimal(n.metadata_["diferencia"]) == Decimal(diferencia)


def test_abrir_con_el_mismo_efectivo_que_el_cierre_no_notifica(db, autor, local):
    _cerrar_declarando_efectivo(db, autor, _turno(db, autor, local), "15000")
    _turno(db, autor, local, efectivo_apertura=15000)

    assert _notificaciones_de_apertura(db) == []


def test_primer_turno_del_local_no_notifica(db, autor, local):
    """Sin cierre anterior no hay con qué comparar."""
    _turno(db, autor, local, efectivo_apertura=5000)

    assert _notificaciones_de_apertura(db) == []


def test_la_diferencia_notifica_a_duenos_y_maestra_con_el_nombre_del_medio(
    db, autor, local, crear_usuario,
):
    from sqlalchemy import select

    from app.core.permisos import ROL_DUENO, ROL_VENDEDOR
    from app.models.turno import Notificacion

    dueno = crear_usuario("dueno1", ROL_DUENO)
    vende = crear_usuario("vende", ROL_VENDEDOR)
    turno = _turno(db, autor, local, efectivo_apertura=1000)
    _cerrar_declarando_efectivo(db, autor, turno, "800")

    notifs = db.execute(select(Notificacion)).scalars().all()
    destinatarios = {n.usuario_id for n in notifs}
    assert destinatarios == {autor.id, dueno.id}  # autor = Cuenta Maestra
    assert vende.id not in destinatarios
    cuerpo = notifs[0].cuerpo
    assert "Efectivo: esperado" in cuerpo
    assert "Medio #" not in cuerpo


def test_api_contador_de_notificaciones(client, db, autor, local):
    _cerrar_declarando_efectivo(db, autor, _turno(db, autor, local, efectivo_apertura=1000), "800")
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    assert client.get("/api/v1/notificaciones/contador").json() == {"no_leidas": 1}
    lista = client.get("/api/v1/notificaciones").json()
    assert client.patch(f"/api/v1/notificaciones/{lista[0]['id']}/leer").status_code == 200
    assert client.get("/api/v1/notificaciones/contador").json() == {"no_leidas": 0}


def test_sena_es_informativa_en_el_cierre(db, autor, local):
    """
    La Seña se muestra con su total pero no se cuenta: no suma al total
    esperado y, aunque el cliente mande otra cosa, se guarda como
    informativa con lo declarado igual a lo esperado.
    """
    turno = _turno(db, autor, local)
    esperado = servicio_arqueo.calcular_esperado(turno.id, db)
    sena = next(i for i in esperado["items"] if i["medio_nombre"] == "Seña")
    assert sena["es_informativo"] is True

    items = [{**i, "monto_declarado": i["monto_esperado"]} for i in esperado["items"]]
    for i in items:
        if i["medio_nombre"] == "Seña":
            i["es_informativo"] = False
            i["monto_declarado"] = Decimal("999")  # un cliente que no respeta la regla
    arqueo = servicio_arqueo.registrar_arqueo(
        turno_id=turno.id, items_declarados=items,
        total_declarado=esperado["total_esperado"], usuario_id=autor.id, db=db,
    )
    item_sena = next(i for i in arqueo.items if i.medio_de_pago_id == sena["medio_de_pago_id"])
    assert item_sena.es_informativo is True
    assert item_sena.monto_declarado == item_sena.monto_esperado
    assert arqueo.diferencia == Decimal("0")


def test_una_venta_abierta_al_cerrar_la_caja_cuenta_en_el_turno_en_que_se_cobra(
    db, autor, local, dispositivo, crear_variante, con_stock, crear_usuario,
):
    """
    El carrito quedó abierto al cerrar el turno y se cobró en el siguiente:
    la plata es del turno nuevo. Antes se asignaba por la hora en que se
    abrió el carrito y caía en el turno ya cerrado.
    """
    from datetime import date

    from app.core.permisos import ROL_VENDEDOR
    from app.services import reportes_caja as servicio_reportes_caja

    tarjeta = _medio(db, "Tarjeta de Crédito")
    variante = crear_variante("Anillo", "1000")
    con_stock(variante, 5)

    turno_1 = _turno(db, autor, local)
    venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio_ventas.agregar_item(db, autor, venta, variante_id=variante.id)
    assert venta.turno_id is None  # en curso: todavía no es de ningún turno

    esperado_1 = servicio_arqueo.calcular_esperado(turno_1.id, db)
    servicio_arqueo.registrar_arqueo(
        turno_id=turno_1.id,
        items_declarados=[
            {**i, "monto_declarado": i["monto_esperado"]} for i in esperado_1["items"]
        ],
        total_declarado=esperado_1["total_esperado"],
        usuario_id=autor.id,
        db=db,
    )

    turno_2 = _turno(db, autor, local)
    servicio_ventas.registrar_pagos(
        db, autor, venta, [{"medio_de_pago_id": tarjeta.id, "monto": Decimal("1000")}]
    )
    servicio_ventas.confirmar_venta(db, autor, venta, LIBRE)

    assert venta.turno_id == turno_2.id

    def tarjetas(turno):
        montos = {
            i["medio_nombre"]: i["monto_esperado"]
            for i in servicio_arqueo.calcular_esperado(turno.id, db)["items"]
        }
        return montos[servicio_arqueo.GRUPO_TARJETAS]

    assert tarjetas(turno_1) == Decimal("0")
    assert tarjetas(turno_2) == Decimal("1000")

    # El reporte de caja y el resumen diario, con el mismo criterio.
    assert servicio_reportes_caja._ventas_del_turno(db, turno_1) == []
    assert [m["venta_id"] for m in servicio_reportes_caja._ventas_del_turno(db, turno_2)] == [
        venta.id
    ]
    por_turno = {
        f["turno_id"]: f["cantidad_ventas"]
        for f in servicio_ventas.resumen_diario_consolidado(db, date.today())
    }
    assert por_turno == {turno_1.id: 0, turno_2.id: 1}

    # El listado por turno (lo que usa "Anular venta" del celular).
    assert servicio_ventas.listar_ventas(db, LIBRE, turno_id=turno_1.id)[1] == 0
    assert servicio_ventas.listar_ventas(db, LIBRE, turno_id=turno_2.id)[1] == 1

    # Y una vendedora la puede anular desde el turno en que se cobró.
    vendedora = crear_usuario("vende", ROL_VENDEDOR)
    servicio_ventas.anular_venta(db, vendedora, venta, motivo="Se equivocó de talle")
    assert venta.estado.value == "anulada"


def test_una_vendedora_no_ve_ni_cierra_la_caja_de_otro_local(
    db, autor, local, crear_punto_de_venta
):
    """
    El turno y su arqueo se piden por id: desde el celular de otro local
    cortan con 403, y el turno sigue abierto.
    """
    from fastapi import HTTPException

    from app.api.v1 import turnos as api
    from app.core.device_scope import DeviceScope
    from app.models.punto_de_venta import TipoPuntoVenta
    from app.schemas.turnos import ArqueoRegistrarRequest

    turno = _turno(db, autor, local)
    ajeno = DeviceScope(
        restringido=True,
        punto_de_venta_id=crear_punto_de_venta("AJN", "Local ajeno", TipoPuntoVenta.LOCAL).id,
    )
    propio = DeviceScope(restringido=True, punto_de_venta_id=local.id)

    for intento in (
        lambda s: api.ver_turno(turno_id=turno.id, _=None, scope=s, db=db),
        lambda s: api.arqueo_esperado(turno_id=turno.id, _=None, scope=s, db=db),
    ):
        with pytest.raises(HTTPException) as error:
            intento(ajeno)
        assert error.value.status_code == 403
        intento(propio)

    for intento in (
        lambda: api.registrar_arqueo(
            turno_id=turno.id,
            body=ArqueoRegistrarRequest(items=[], total_declarado=0),
            request=None, usuario=autor, scope=ajeno, db=db,
        ),
        lambda: api.ver_arqueo(turno_id=turno.id, _=None, scope=ajeno, db=db),
    ):
        with pytest.raises(HTTPException) as error:
            intento()
        assert error.value.status_code == 403
    db.refresh(turno)
    assert turno.fecha_cierre is None

    # Un turno que no existe sigue siendo 404, no 403.
    with pytest.raises(HTTPException) as error:
        api.ver_turno(turno_id=999999, _=None, scope=ajeno, db=db)
    assert error.value.status_code == 404
