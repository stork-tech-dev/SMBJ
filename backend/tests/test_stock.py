"""
Tests del control de stock.

El foco está en la regla que gobierna el módulo: el stock NUNCA cambia sin un
movimiento que lo explique, y los dos se confirman o se descartan juntos. Lo
segundo en importancia es el aislamiento por dispositivo: un vendedor no
puede ver ni tocar mercadería de otro local.
"""

from decimal import Decimal
from pathlib import Path

import pytest

from app.core.device_scope import DeviceScope, get_punto_de_venta_scope
from app.core.permisos import (
    ROL_AUDITOR,
    ROL_CUENTA_MAESTRA,
    ROL_DISTRIBUCION,
    ROL_DUENO,
    ROL_VENDEDOR,
)
from app.models.configuracion import ConfiguracionSistema
from app.models.punto_de_venta import TipoPuntoVenta
from app.models.remito import EstadoRemito
from app.models.stock import MovimientoStock, Stock, TipoMovimiento
from app.services import auditoria_inventario as servicio_auditoria
from app.services import bajas_stock as servicio_bajas
from app.services import categorias as servicio_categorias
from app.services import productos as servicio_productos
from app.services import proveedores as servicio_proveedores
from app.services import remitos as servicio_remitos
from app.services import stock as servicio
from app.services.roles import NoEncontrado, ReglaDeNegocio

# Sin restricción: es lo que devuelve `get_device_scope` para cualquier rol
# que no sea vendedor.
LIBRE = DeviceScope(restringido=False)


@pytest.fixture
def autor(crear_usuario):
    return crear_usuario("admin", ROL_CUENTA_MAESTRA)


@pytest.fixture
def config(db, autor):
    fila = ConfiguracionSistema(
        redondeo=Decimal("1000.00"),
        descuento_maximo=Decimal("30.00"),
        metodo_descuento="encadenado",
        letra_empresa="S",
        updated_by=autor.id,
    )
    db.add(fila)
    db.flush()
    return fila


@pytest.fixture
def cd(crear_punto_de_venta):
    return crear_punto_de_venta("CD", "Depósito central", TipoPuntoVenta.CD)


@pytest.fixture
def local(crear_punto_de_venta):
    return crear_punto_de_venta("MPO", "Patio Olmos", TipoPuntoVenta.LOCAL)


@pytest.fixture
def otro_local(crear_punto_de_venta):
    return crear_punto_de_venta("MPJ", "Paseo del Jockey", TipoPuntoVenta.LOCAL)


@pytest.fixture
def variante(db, autor, config):
    """Un producto con su variante BASE, que es la que tiene stock."""
    categoria = servicio_categorias.crear_categoria(db, autor, nombre="Calzado")
    proveedor = servicio_proveedores.crear_proveedor(
        db, autor, nombre="Distribuidora Norte", dolar_actual=Decimal("1000")
    )
    producto = servicio_productos.crear_producto(
        db, autor,
        categoria_id=categoria.id,
        proveedor_id=proveedor.id,
        precio_usd=Decimal("10"),
        descripcion="Zapatilla running",
    )
    db.flush()
    return producto.variantes[0]


@pytest.fixture
def con_stock(db, autor, variante, cd):
    """100 unidades en el CD, ingresadas como corresponde: con un movimiento."""
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id,
        cantidad=100,
        punto_venta_destino_id=cd.id,
    )
    db.flush()
    return variante


# ============================================================================
# LA REGLA FUNDAMENTAL: EL STOCK NO CAMBIA SIN MOVIMIENTO
# ============================================================================


def test_el_ingreso_crea_la_fila_de_stock_y_su_movimiento(db, autor, variante, cd):
    """
    Las dos cosas en la misma transacción. Un stock sin movimiento no se
    puede explicar, y un movimiento sin stock no pasó.
    """
    movimiento = servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id,
        cantidad=40,
        punto_venta_destino_id=cd.id,
    )

    assert servicio.cantidad_en(db, variante.id, cd.id) == 40
    assert movimiento.tipo == TipoMovimiento.INGRESO_PROVEEDOR
    assert movimiento.cantidad == 40


def test_la_fila_de_stock_se_crea_recien_con_el_primer_movimiento(db, variante, cd):
    """
    5.000 variantes por 6 ubicaciones serían 30.000 filas en cero que no
    dicen nada. "Sin fila" y "cantidad 0" significan lo mismo.
    """
    assert servicio.cantidad_en(db, variante.id, cd.id) == 0
    assert db.query(Stock).count() == 0


def test_no_se_puede_sacar_mas_de_lo_que_hay(db, autor, con_stock, cd, local):
    with pytest.raises(ReglaDeNegocio, match="No hay stock suficiente"):
        servicio.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.ENVIO_CD_LOCAL,
            variante_id=con_stock.id,
            cantidad=101,
            punto_venta_origen_id=cd.id,
            punto_venta_destino_id=local.id,
        )


def test_si_el_movimiento_falla_el_stock_no_cambia(db, autor, con_stock, cd, local):
    """
    Atomicidad: es el criterio de aceptación del módulo. Se valida ANTES de
    tocar el stock, así que un rechazo no deja nada a medias.
    """
    antes = servicio.cantidad_en(db, con_stock.id, cd.id)
    movimientos_antes = db.query(MovimientoStock).count()

    with pytest.raises(ReglaDeNegocio):
        servicio.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.ENVIO_CD_LOCAL,
            variante_id=con_stock.id,
            cantidad=999,
            punto_venta_origen_id=cd.id,
            punto_venta_destino_id=local.id,
        )

    assert servicio.cantidad_en(db, con_stock.id, cd.id) == antes
    assert db.query(MovimientoStock).count() == movimientos_antes


def test_una_transferencia_con_origen_igual_al_destino_no_se_permite(
    db, autor, con_stock, cd
):
    with pytest.raises(ReglaDeNegocio, match="no mueve nada"):
        servicio.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.ENVIO_CD_LOCAL,
            variante_id=con_stock.id,
            cantidad=1,
            punto_venta_origen_id=cd.id,
            punto_venta_destino_id=cd.id,
        )


def test_el_stock_infinito_no_lleva_la_cuenta(db, autor, variante, cd, local):
    """
    Servicios y productos a pedido: descontarles unidades sería inventar un
    inventario que no existe. El movimiento igual queda registrado.
    """
    variante.producto.stock_infinito = True
    db.flush()

    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.ENVIO_CD_LOCAL,
        variante_id=variante.id,
        cantidad=5,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
    )

    # Ni se fue de un lado ni llegó al otro, y no hizo falta stock previo.
    assert servicio.cantidad_en(db, variante.id, cd.id) == 0
    assert servicio.cantidad_en(db, variante.id, local.id) == 0
    assert db.query(MovimientoStock).count() == 1


# ============================================================================
# MÍNIMOS Y ALERTAS
# ============================================================================


def test_el_minimo_que_aplica_depende_del_tipo_de_ubicacion(db, autor, variante, cd, local):
    """
    El CD abastece a todos los locales: su colchón es de otro orden que el de
    una góndola. Cuál aplica lo decide el tipo, no quien carga el dato.
    """
    servicio.fila_de_stock(db, variante.id, cd.id)
    servicio.fila_de_stock(db, variante.id, local.id)
    db.flush()

    servicio.definir_minimos(
        db, autor, variante.id, stock_minimo_cd=20, stock_minimo_local=3
    )

    assert servicio.fila_de_stock(db, variante.id, cd.id).stock_minimo == 20
    assert servicio.fila_de_stock(db, variante.id, local.id).stock_minimo == 3


def test_definir_minimos_aplica_a_todas_las_filas_de_la_variante(
    db, autor, variante, cd, local
):
    """
    Guardar desde cualquier fila de un código actualiza TODAS sus
    ubicaciones: el mínimo de CD en el depósito, el de local en cada local
    — no solo la fila desde la que se abrió el modal.
    """
    from app.models.punto_de_venta import PuntoDeVenta

    otro_local = PuntoDeVenta(
        codigo="OTR", nombre="Otro Local", tipo=TipoPuntoVenta.LOCAL, activo=True,
    )
    db.add(otro_local)
    db.flush()

    servicio.fila_de_stock(db, variante.id, cd.id)
    servicio.fila_de_stock(db, variante.id, local.id)
    servicio.fila_de_stock(db, variante.id, otro_local.id)
    db.flush()

    servicio.definir_minimos(
        db, autor, variante.id, stock_minimo_cd=15, stock_minimo_local=4
    )

    assert servicio.fila_de_stock(db, variante.id, cd.id).stock_minimo_cd == 15
    assert servicio.fila_de_stock(db, variante.id, local.id).stock_minimo_local == 4
    assert servicio.fila_de_stock(db, variante.id, otro_local.id).stock_minimo_local == 4


def test_definir_minimos_no_crea_filas_en_ubicaciones_sin_stock(
    db, autor, variante, cd, local
):
    """Solo toca las filas que ya existen — no inventa stock en cero en otro lado."""
    from sqlalchemy import select

    servicio.fila_de_stock(db, variante.id, cd.id)
    db.flush()

    servicio.definir_minimos(
        db, autor, variante.id, stock_minimo_cd=10, stock_minimo_local=2
    )

    fila_local = db.execute(
        select(Stock).where(
            Stock.variante_id == variante.id, Stock.punto_de_venta_id == local.id
        )
    ).scalar_one_or_none()
    assert fila_local is None


def test_bajo_minimo_es_solo_por_debajo_del_minimo(db, autor, variante, cd):
    """
    Justo en el mínimo todavía no es faltante: ni alerta, ni reporte, ni
    marca. Una unidad menos, sí. La misma regla en todos lados.
    """
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id,
        cantidad=5,
        punto_venta_destino_id=cd.id,
    )
    servicio.definir_minimos(db, autor, variante.id, stock_minimo_cd=5)
    db.flush()

    def bajo_minimo():
        reporte, total = servicio.listar_stock(db, LIBRE, solo_bajo_minimo=True)
        fila = servicio.fila_de_stock(db, variante.id, cd.id)
        return len(servicio.alertas(db, LIBRE)), total, fila.bajo_minimo

    assert bajo_minimo() == (0, 0, False)  # 5 con mínimo 5

    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.AJUSTE_AUDITORIA,
        variante_id=variante.id,
        cantidad=1,
        punto_venta_origen_id=cd.id,
    )
    db.flush()
    db.expire_all()

    assert bajo_minimo() == (1, 1, True)  # 4 con mínimo 5


def test_las_alertas_ignoran_las_filas_con_minimo_en_cero(db, autor, variante, cd):
    """
    El mínimo nace en 1, pero se puede bajar a 0 para que un artículo deje de
    avisar: en cero no es alerta aunque no haya stock.
    """
    servicio.fila_de_stock(db, variante.id, cd.id)
    db.flush()
    assert len(servicio.alertas(db, LIBRE)) == 1

    servicio.definir_minimos(db, autor, variante.id, stock_minimo_cd=0)
    db.flush()
    assert servicio.alertas(db, LIBRE) == []


def test_los_minimos_no_pueden_ser_negativos(db, autor, variante, cd):
    with pytest.raises(ReglaDeNegocio, match="no puede ser negativo"):
        servicio.definir_minimos(db, autor, variante.id, stock_minimo_cd=-1)


@pytest.fixture
def online(crear_punto_de_venta):
    return crear_punto_de_venta("WEB", "Tienda online", TipoPuntoVenta.ONLINE)


@pytest.fixture
def especial(crear_punto_de_venta):
    return crear_punto_de_venta("FAL", "Productos Fallados", TipoPuntoVenta.ESPECIAL)


def _filas(db, variante_id) -> dict[int, Stock]:
    from sqlalchemy import select

    return {
        f.punto_de_venta_id: f
        for f in db.execute(select(Stock).where(Stock.variante_id == variante_id)).scalars()
    }


def test_una_variante_nueva_nace_con_minimo_1_en_cada_sucursal(
    db, autor, config, cd, local, online, especial,
):
    """CD, online y locales activos: fila en 0 con mínimo 1. Especiales, no."""
    producto = servicio_productos.crear_producto(
        db, autor,
        categoria_id=servicio_categorias.crear_categoria(db, autor, nombre="Aros").id,
        proveedor_id=servicio_proveedores.crear_proveedor(
            db, autor, nombre="Prov", dolar_actual=Decimal("1")
        ).id,
        precio_usd=Decimal("10"),
        descripcion="Aro",
    )
    db.flush()
    filas = _filas(db, producto.variantes[0].id)

    assert set(filas) == {cd.id, local.id, online.id}
    assert all(f.cantidad == 0 and f.stock_minimo == 1 for f in filas.values())
    # Nace pidiendo reposición en todos lados.
    assert len(servicio.alertas(db, LIBRE)) == 3


def test_la_primera_fila_en_una_sucursal_nueva_nace_con_minimo_1(db, autor, variante, local):
    assert servicio.fila_de_stock(db, variante.id, local.id).stock_minimo == 1


def test_online_usa_su_propio_minimo_y_especial_no_lleva(
    db, autor, variante, cd, local, online, especial,
):
    for punto in (cd, local, online, especial):
        servicio.fila_de_stock(db, variante.id, punto.id)
    db.flush()

    servicio.definir_minimos(
        db, autor, variante.id,
        stock_minimo_cd=20, stock_minimo_online=7, stock_minimo_local=3,
    )
    filas = _filas(db, variante.id)

    assert filas[cd.id].stock_minimo == 20
    assert filas[online.id].stock_minimo == 7
    assert filas[local.id].stock_minimo == 3
    assert filas[especial.id].stock_minimo == 0
    # La especial está en 0 unidades y sin mínimo: no es alerta.
    assert especial.id not in {f.punto_de_venta_id for f in servicio.alertas(db, LIBRE)}


def test_minimo_de_un_solo_local(db, autor, variante, cd, local, otro_local):
    for punto in (cd, local, otro_local):
        servicio.fila_de_stock(db, variante.id, punto.id)
    db.flush()

    servicio.definir_minimos(
        db, autor, variante.id,
        stock_minimo_cd=9, stock_minimo_local=5, solo_punto_de_venta_id=local.id,
    )
    filas = _filas(db, variante.id)

    assert filas[local.id].stock_minimo_local == 5
    assert filas[otro_local.id].stock_minimo_local == 1  # no se tocó
    assert filas[cd.id].stock_minimo_cd == 9  # CD aplica igual


def test_minimo_de_un_solo_local_exige_la_fila_de_un_local(db, autor, variante, cd):
    servicio.fila_de_stock(db, variante.id, cd.id)
    with pytest.raises(ReglaDeNegocio, match="un solo local"):
        servicio.definir_minimos(
            db, autor, variante.id, stock_minimo_local=5, solo_punto_de_venta_id=cd.id,
        )


def test_api_minimos_con_aplica_a_todos_los_locales(
    client, db, autor, variante, local, otro_local, online,
):
    for punto in (local, otro_local, online):
        servicio.fila_de_stock(db, variante.id, punto.id)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})
    url = f"/api/v1/stock/minimos/{variante.id}"

    # Sin decir qué local, "No" no tiene sentido.
    assert client.put(url, json={
        "stock_minimo_local": 4, "aplica_a_todos_los_locales": False,
    }).status_code == 422

    resp = client.put(url, json={
        "stock_minimo_online": 6, "stock_minimo_local": 4,
        "aplica_a_todos_los_locales": False, "punto_de_venta_id": local.id,
    })
    assert resp.status_code == 200, resp.text
    db.expire_all()
    filas = _filas(db, variante.id)
    assert filas[local.id].stock_minimo_local == 4
    assert filas[otro_local.id].stock_minimo_local == 1
    assert filas[online.id].stock_minimo_online == 6

    client.put(url, json={"stock_minimo_local": 2})
    db.expire_all()
    filas = _filas(db, variante.id)
    assert filas[local.id].stock_minimo_local == filas[otro_local.id].stock_minimo_local == 2


# ============================================================================
# REMITOS
# ============================================================================


def test_el_envio_descuenta_del_origen_al_crearse(db, autor, con_stock, cd, local):
    """
    Criterio de aceptación: el stock del CD se descuenta al crear el envío, no
    al confirmar la recepción. La mercadería se bajó de la estantería ahora.
    """
    servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 30}],
    )
    db.flush()

    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 70
    # Y NO llegó al local todavía: está en el camión.
    assert servicio.cantidad_en(db, con_stock.id, local.id) == 0


def test_la_recepcion_suma_al_destino(db, autor, con_stock, cd, local):
    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 30}],
    )
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
    )
    db.flush()

    assert servicio.cantidad_en(db, con_stock.id, local.id) == 30
    assert remito.estado == EstadoRemito.CONFIRMADO
    # Las dos puntas quedaron registradas: la salida y la entrada.
    assert db.query(MovimientoStock).filter_by(remito_id=remito.id).count() == 2


def test_un_numero_de_confirmacion_incorrecto_no_recibe_nada(
    db, autor, con_stock, cd, local
):
    """
    Criterio de aceptación: un código de confirmación incorrecto devuelve 403.
    El número del remito es el que está impreso en el papel que viaja con la
    carga: tenerlo es la prueba de que la mercadería llegó.
    """
    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 10}],
    )
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)

    with pytest.raises(servicio_remitos.CodigoIncorrecto):
        servicio_remitos.confirmar_recepcion(
            db, autor, LIBRE, remito.id,
            numero_confirmacion="R-999999",
            recibidos={},
        )

    assert servicio.cantidad_en(db, con_stock.id, local.id) == 0


def test_alcanza_con_los_ultimos_4_digitos_del_numero(db, autor, con_stock, cd, local):
    """Con el papel en la mano, en el celular alcanza con el final del número."""
    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 10}],
    )
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    otros = "9999" if remito.numero[-4:] != "9999" else "1234"
    for incorrecto in (otros, remito.numero[-2:]):
        with pytest.raises(servicio_remitos.CodigoIncorrecto):
            servicio_remitos.confirmar_recepcion(
                db, autor, LIBRE, remito.id, numero_confirmacion=incorrecto, recibidos={}
            )

    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero[-4:], recibidos={}
    )
    db.flush()
    assert servicio.cantidad_en(db, con_stock.id, local.id) == 10


def test_numero_confirma_completo_o_sus_ultimos_4_digitos():
    confirma = servicio_remitos.numero_confirma
    assert confirma("R-000011", "R-000011")
    assert confirma("  r-000011 ", "R-000011")
    assert confirma("0011", "R-000011")
    assert confirma(" 0011 ", "R-000011")
    assert not confirma("11", "R-000011")
    assert not confirma("011", "R-000011")
    assert not confirma("00011", "R-000011")
    assert not confirma("0012", "R-000011")
    assert not confirma("", "R-000011")
    assert not confirma(None, "R-000011")


def test_recibir_menos_ajusta_el_origen(db, autor, con_stock, cd, local):
    """
    Cuando se recibe menos de lo enviado la diferencia vuelve al origen: el
    impacto neto en el sistema es lo que se recibió efectivamente, no lo que
    se despachó. Sin el ajuste, esas unidades desaparecerían del sistema.
    """
    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 30}],
    )
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id,
        numero_confirmacion=remito.numero,
        recibidos={con_stock.id: 28},
    )
    db.flush()

    assert remito.estado == EstadoRemito.CON_DIFERENCIA
    assert servicio.cantidad_en(db, con_stock.id, local.id) == 28
    # Las 2 unidades faltantes vuelven al origen: el sistema queda balanceado.
    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 72
    assert remito.items[0].diferencia == -2


def test_recibir_mas_ajusta_el_origen(db, autor, con_stock, cd, local):
    """
    Cuando se recibe más de lo enviado, la diferencia extra se descuenta del
    origen: el impacto neto es lo que llegó efectivamente al destino.
    """
    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 10}],
    )
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id,
        numero_confirmacion=remito.numero,
        recibidos={con_stock.id: 11},
    )
    db.flush()

    assert remito.estado == EstadoRemito.CON_DIFERENCIA
    assert servicio.cantidad_en(db, con_stock.id, local.id) == 11
    # 1 unidad extra descontada del origen (100 - 10 al despachar - 1 de ajuste)
    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 89
    assert remito.items[0].diferencia == 1


def test_un_remito_confirmado_no_se_confirma_dos_veces(db, autor, con_stock, cd, local):
    """Sin esto, cada confirmación volvería a sumar el stock al destino."""
    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 10}],
    )
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
    )

    with pytest.raises(ReglaDeNegocio, match="no se puede recibir"):
        servicio_remitos.confirmar_recepcion(
            db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
        )

    assert servicio.cantidad_en(db, con_stock.id, local.id) == 10


def test_los_numeros_de_remito_son_correlativos_y_no_se_repiten(
    db, autor, con_stock, cd, local
):
    numeros = {
        servicio_remitos.crear_remito(
            db, autor, LIBRE,
            punto_venta_origen_id=cd.id,
            punto_venta_destino_id=local.id,
            items=[{"variante_id": con_stock.id, "cantidad": 1}],
        ).numero
        for _ in range(5)
    }

    assert len(numeros) == 5
    assert all(n.startswith("R-") and len(n) == 8 for n in numeros)


def test_un_remito_sin_items_no_se_crea(db, autor, cd, local):
    with pytest.raises(ReglaDeNegocio, match="no mueve nada"):
        servicio_remitos.crear_remito(
            db, autor, LIBRE,
            punto_venta_origen_id=cd.id,
            punto_venta_destino_id=local.id,
            items=[],
        )


def test_no_se_manda_mercaderia_a_una_ubicacion_inactiva(
    db, autor, con_stock, cd, local
):
    local.activo = False
    db.flush()

    with pytest.raises(ReglaDeNegocio, match="inactivo"):
        servicio_remitos.crear_remito(
            db, autor, LIBRE,
            punto_venta_origen_id=cd.id,
            punto_venta_destino_id=local.id,
            items=[{"variante_id": con_stock.id, "cantidad": 1}],
        )


def test_despachar_genera_el_pdf_y_no_mueve_stock(db, autor, con_stock, cd, local):
    """
    Criterio de aceptación: el PDF se genera automáticamente al despachar.
    El stock ya se descontó al armar el envío.
    """
    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 30}],
    )
    en_cd = servicio.cantidad_en(db, con_stock.id, cd.id)

    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    db.flush()

    assert remito.estado == EstadoRemito.EN_CAMINO
    # El PDF no es un archivo: es el endpoint que lo arma al pedirlo.
    assert remito.pdf_url == f"/api/v1/remitos/{remito.id}/pdf"
    assert servicio.cantidad_en(db, con_stock.id, cd.id) == en_cd


def test_el_pdf_del_remito_se_arma_al_pedirlo_sin_archivo_en_disco(
    client, db, autor, con_stock, cd, local,
):
    """
    En Railway el disco se rehace en cada deploy: el PDF de un remito viejo
    tiene que poder bajarse igual, y nunca quedar como archivo en /static.
    """
    from pathlib import Path

    estaticos = Path(servicio_remitos.__file__).resolve().parents[1] / "static" / "remitos"

    def archivos():
        return {(a.name, a.stat().st_mtime) for a in estaticos.glob("*")} if estaticos.exists() else set()

    antes = archivos()
    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 3}],
    )
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get(f"/api/v1/remitos/{remito.id}/pdf")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    assert remito.numero in resp.headers["content-disposition"]

    # Ni al despachar ni al bajarlo se escribió nada en /static/remitos.
    assert archivos() == antes


# ============================================================================
# BAJAS
# ============================================================================


def test_la_baja_descuenta_y_queda_con_su_motivo(db, autor, con_stock, cd):
    motivo = servicio_bajas.crear_motivo(db, autor, "Rotura en depósito")

    movimiento = servicio_bajas.registrar_baja(
        db, autor, LIBRE,
        variante_id=con_stock.id,
        punto_de_venta_id=cd.id,
        cantidad=3,
        motivo_baja_id=motivo.id,
    )
    db.flush()

    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 97
    assert movimiento.tipo == TipoMovimiento.BAJA
    assert movimiento.motivo_baja_id == motivo.id


def test_no_se_da_de_baja_con_un_motivo_inactivo(db, autor, con_stock, cd):
    """
    Un motivo inactivo sigue explicando las bajas viejas, pero no se ofrece
    para nuevas.
    """
    motivo = servicio_bajas.crear_motivo(db, autor, "Motivo viejo")
    servicio_bajas.editar_motivo(db, autor, motivo.id, activo=False)

    with pytest.raises(ReglaDeNegocio, match="inactivo"):
        servicio_bajas.registrar_baja(
            db, autor, LIBRE,
            variante_id=con_stock.id,
            punto_de_venta_id=cd.id,
            cantidad=1,
            motivo_baja_id=motivo.id,
        )


def test_no_hay_dos_motivos_de_baja_con_el_mismo_nombre(db, autor):
    """Los reportes por motivo quedarían partidos en dos."""
    servicio_bajas.crear_motivo(db, autor, "Robo en local")

    with pytest.raises(ReglaDeNegocio, match="Ya existe un motivo"):
        servicio_bajas.crear_motivo(db, autor, "robo en local")


def test_el_catalogo_de_motivos_se_filtra_por_nombre(db, autor):
    """
    Principio 5: la pantalla del catálogo busca por texto, y el filtro se
    resuelve en el backend.
    """
    servicio_bajas.crear_motivo(db, autor, "Rotura en depósito")
    servicio_bajas.crear_motivo(db, autor, "Robo")

    encontrados = servicio_bajas.listar_motivos(db, nombre="rotura")

    assert [m.nombre for m in encontrados] == ["Rotura en depósito"]


def test_el_filtro_de_motivos_ignora_las_tildes(db, autor):
    """"deposito" tiene que encontrar "depósito", y al revés también."""
    servicio_bajas.crear_motivo(db, autor, "Rotura en depósito")

    assert len(servicio_bajas.listar_motivos(db, nombre="deposito")) == 1
    assert len(servicio_bajas.listar_motivos(db, nombre="DEPÓSITO")) == 1


def test_los_dos_filtros_de_motivos_se_combinan(db, autor):
    """
    Buscar por nombre no puede llevarse puesto el filtro de activos: la
    pantalla arranca mostrando solo los activos y escribir en el buscador no
    tiene que hacer aparecer los dados de baja.
    """
    rotura = servicio_bajas.crear_motivo(db, autor, "Rotura en depósito")
    servicio_bajas.crear_motivo(db, autor, "Rotura en viaje")
    servicio_bajas.editar_motivo(db, autor, rotura.id, activo=False)

    activos = servicio_bajas.listar_motivos(db, activo=True, nombre="rotura")

    assert [m.nombre for m in activos] == ["Rotura en viaje"]


# ============================================================================
# AUDITORÍA DE INVENTARIO
# ============================================================================


def test_la_diferencia_la_calcula_el_motor(db, autor, con_stock, cd):
    """
    Criterio de aceptación: `diferencia` es GENERATED ALWAYS AS. El código no
    la escribe — se pide la fila y ya viene calculada.
    """
    auditoria = servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)
    servicio_auditoria.registrar_items(
        db, autor, LIBRE, auditoria.id,
        [{"variante_id": con_stock.id, "cantidad_contada": 95}],
    )
    db.flush()
    db.expire_all()

    item = servicio_auditoria.obtener(db, auditoria.id).items[0]
    assert item.cantidad_sistema == 100
    assert item.cantidad_contada == 95
    assert item.diferencia == -5


def test_finalizar_ajusta_el_stock_a_lo_contado(db, autor, con_stock, cd):
    """
    Criterio de aceptación: cada variante con diferencia distinta de cero
    genera un movimiento `ajuste_auditoria` y el stock se actualiza.
    """
    auditoria = servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)
    servicio_auditoria.registrar_items(
        db, autor, LIBRE, auditoria.id,
        [{"variante_id": con_stock.id, "cantidad_contada": 95}],
    )
    servicio_auditoria.finalizar(db, autor, LIBRE, auditoria.id)
    db.flush()

    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 95
    ajustes = db.query(MovimientoStock).filter_by(
        tipo=TipoMovimiento.AJUSTE_AUDITORIA
    ).all()
    assert len(ajustes) == 1
    assert ajustes[0].cantidad == 5
    # Se contó MENOS que lo que decía el sistema: la mercadería sale.
    assert ajustes[0].punto_venta_origen_id == cd.id
    assert ajustes[0].punto_venta_destino_id is None


def test_contar_de_mas_suma_al_stock(db, autor, con_stock, cd):
    auditoria = servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)
    servicio_auditoria.registrar_items(
        db, autor, LIBRE, auditoria.id,
        [{"variante_id": con_stock.id, "cantidad_contada": 104}],
    )
    servicio_auditoria.finalizar(db, autor, LIBRE, auditoria.id)
    db.flush()

    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 104


def test_un_conteo_que_coincide_no_genera_ningun_ajuste(db, autor, con_stock, cd):
    """Una fila por cada código contado llenaría el historial de ruido."""
    auditoria = servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)
    servicio_auditoria.registrar_items(
        db, autor, LIBRE, auditoria.id,
        [{"variante_id": con_stock.id, "cantidad_contada": 100}],
    )
    servicio_auditoria.finalizar(db, autor, LIBRE, auditoria.id)

    assert db.query(MovimientoStock).filter_by(
        tipo=TipoMovimiento.AJUSTE_AUDITORIA
    ).count() == 0


def test_el_sistema_se_congela_al_contar_cada_item(db, autor, con_stock, cd, local):
    """
    `cantidad_sistema` se captura al registrar el ítem, no al abrir la
    auditoría. Si se congelara al inicio, una venta hecha entre la apertura y
    el conteo de ese estante aparecería como un faltante que nadie podría
    explicar.
    """
    auditoria = servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)

    # Entre la apertura y el conteo, salen 10 unidades.
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.ENVIO_CD_LOCAL,
        variante_id=con_stock.id,
        cantidad=10,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        puntas=("origen",),
    )
    servicio_auditoria.registrar_items(
        db, autor, LIBRE, auditoria.id,
        [{"variante_id": con_stock.id, "cantidad_contada": 90}],
    )
    db.flush()
    db.expire_all()

    item = servicio_auditoria.obtener(db, auditoria.id).items[0]
    assert item.cantidad_sistema == 90
    assert item.diferencia == 0, "el envío no puede aparecer como faltante"


def test_no_hay_dos_auditorias_abiertas_en_la_misma_ubicacion(db, autor, cd):
    """La segunda tomaría como "sistema" un número que la primera va a corregir."""
    servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)

    with pytest.raises(ReglaDeNegocio, match="sin cerrar"):
        servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)


def test_una_auditoria_vacia_no_se_puede_cerrar(db, autor, cd):
    auditoria = servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)

    with pytest.raises(ReglaDeNegocio, match="vacía"):
        servicio_auditoria.finalizar(db, autor, LIBRE, auditoria.id)


def test_recontar_un_codigo_sobreescribe(db, autor, con_stock, cd):
    """Contar dos veces un estante es normal: vale el último conteo."""
    auditoria = servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=cd.id)
    for contada in (80, 97):
        servicio_auditoria.registrar_items(
            db, autor, LIBRE, auditoria.id,
            [{"variante_id": con_stock.id, "cantidad_contada": contada}],
        )
    db.flush()

    auditoria = servicio_auditoria.obtener(db, auditoria.id)
    assert len(auditoria.items) == 1
    assert auditoria.items[0].cantidad_contada == 97


# ============================================================================
# LA PLANILLA EN PDF
# ============================================================================


def _auditoria_contada(db, autor, variante_id, punto):
    """Una auditoría con un código contado de menos, lista para imprimir."""
    auditoria = servicio_auditoria.iniciar(db, autor, LIBRE, punto_de_venta_id=punto.id)
    servicio_auditoria.registrar_items(
        db, autor, LIBRE, auditoria.id,
        [{"variante_id": variante_id, "cantidad_contada": 95}],
    )
    db.flush()
    return auditoria


def test_la_planilla_sale_en_pdf(db, autor, con_stock, cd):
    """
    Que el documento se ARME es la mitad del test; la otra es que sea un PDF
    de verdad. WeasyPrint falla tarde —al escribir— si la plantilla tiene CSS
    que no entiende, y un archivo vacío se vería igual de bien desde afuera.
    """
    from app.reports.auditoria_pdf import generar_pdf_auditoria

    auditoria = _auditoria_contada(db, autor, con_stock.id, cd)

    pdf = generar_pdf_auditoria(db, auditoria)

    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000


def test_la_planilla_no_se_guarda_en_disco(db, autor, con_stock, cd):
    """
    Al revés que el remito, se arma en cada descarga: lo que muestra ya está
    congelado en `auditoria_items`, así que guardar una copia sería el mismo
    dato en dos lados y podría quedar vieja.
    """
    from app.reports import auditoria_pdf

    auditoria = _auditoria_contada(db, autor, con_stock.id, cd)
    auditoria_pdf.generar_pdf_auditoria(db, auditoria)

    estaticos = Path(auditoria_pdf.__file__).resolve().parents[1] / "static"
    assert not list(estaticos.rglob(f"*auditoria*{auditoria.id}*"))


def test_dos_impresiones_de_la_misma_auditoria_dicen_lo_mismo(
    db, autor, con_stock, cd
):
    """El documento se rearma, pero los números que muestra están congelados."""
    from app.reports.auditoria_pdf import generar_pdf_auditoria

    auditoria = _auditoria_contada(db, autor, con_stock.id, cd)

    primera = generar_pdf_auditoria(db, auditoria)
    segunda = generar_pdf_auditoria(db, auditoria)

    # No se comparan los bytes: el PDF lleva la fecha de emisión y el
    # identificador que le pone WeasyPrint, que cambian entre corridas.
    assert abs(len(primera) - len(segunda)) < 200


def test_el_pdf_se_descarga_desde_la_pantalla(client, crear_usuario, db, con_stock, cd):
    """
    El recorrido completo, que es el que va a hacer el botón: HTTP, permiso,
    y el archivo bajando con nombre propio.
    """
    autor = crear_usuario("maestra", ROL_CUENTA_MAESTRA)
    auditoria = _auditoria_contada(db, autor, con_stock.id, cd)
    client.post(
        "/api/v1/auth/login", json={"username": "maestra", "password": "Test1234!"}
    )

    resp = client.get(f"/api/v1/auditorias-inventario/{auditoria.id}/pdf")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/pdf"
    assert f"auditoria-{auditoria.id}.pdf" in resp.headers["content-disposition"]
    assert resp.content.startswith(b"%PDF")


def test_un_vendedor_no_se_baja_la_planilla_de_otro_local(
    db, autor, con_stock, cd, local
):
    """
    Mismo aislamiento que el detalle en pantalla: el listado ya filtra, pero
    la planilla se pide por número y cambiar el id de la URL no puede alcanzar.
    """
    from fastapi import HTTPException

    auditoria = _auditoria_contada(db, autor, con_stock.id, cd)
    scope = DeviceScope(restringido=True, punto_de_venta_id=local.id)

    with pytest.raises(HTTPException) as error:
        scope.exigir(auditoria.punto_de_venta_id)

    assert error.value.status_code == 403


# ============================================================================
# AISLAMIENTO POR DISPOSITIVO
# ============================================================================


def _dispositivo(db, activo=True, punto_de_venta_id=None):
    from app.models.dispositivo import Dispositivo

    d = Dispositivo(descripcion="Equipo de prueba", activo=activo,
                    punto_de_venta_id=punto_de_venta_id)
    db.add(d)
    db.flush()
    return d


def test_un_vendedor_queda_limitado_al_local_de_su_dispositivo(
    db, crear_usuario, local
):
    vendedor = crear_usuario("vende", ROL_VENDEDOR)
    scope = get_punto_de_venta_scope(vendedor, _dispositivo(db, True, local.id))

    assert scope.restringido is True
    assert scope.punto_de_venta_id == local.id
    assert scope.sin_asignacion is False


@pytest.mark.parametrize(
    "rol", [ROL_CUENTA_MAESTRA, ROL_DUENO, ROL_DISTRIBUCION, ROL_AUDITOR]
)
def test_los_demas_roles_no_estan_limitados(db, crear_usuario, local, rol):
    """
    Un supervisor que solo pudiera ver el local donde está parado no podría
    supervisar nada.
    """
    usuario = crear_usuario(f"u_{rol}", rol)
    scope = get_punto_de_venta_scope(usuario, _dispositivo(db, True, local.id))

    assert scope.restringido is False
    assert scope.permite(local.id) and scope.permite(999)


@pytest.mark.parametrize(
    "activo,con_local", [(True, False), (False, True), (False, False)]
)
def test_un_vendedor_sin_asignacion_no_ve_nada(
    db, crear_usuario, local, activo, con_local
):
    """
    Un equipo sin registrar, desactivado o sin local son el mismo caso: no hay
    ubicación de la que hablar. Mostrarle el stock de todos los locales sería
    peor que no mostrarle ninguno.
    """
    vendedor = crear_usuario("vende", ROL_VENDEDOR)
    dispositivo = _dispositivo(db, activo, local.id if con_local else None)
    scope = get_punto_de_venta_scope(vendedor, dispositivo)

    assert scope.sin_asignacion is True
    assert not scope.permite(local.id)


def test_un_vendedor_sin_dispositivo_registrado_tampoco_ve_nada(db, crear_usuario):
    vendedor = crear_usuario("vende", ROL_VENDEDOR)
    assert get_punto_de_venta_scope(vendedor, None).sin_asignacion is True


def test_el_listado_de_stock_se_filtra_al_local_del_vendedor(
    db, autor, variante, cd, local, otro_local
):
    """El filtro lo aplica el service, no el endpoint: es una sola puerta."""
    for punto in (cd, local, otro_local):
        servicio.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=variante.id,
            cantidad=10,
            punto_venta_destino_id=punto.id,
        )
    db.flush()

    _, total_libre = servicio.listar_stock(db, LIBRE)
    filas, total = servicio.listar_stock(
        db, DeviceScope(restringido=True, punto_de_venta_id=local.id)
    )

    assert total_libre == 3
    assert total == 1
    assert filas[0].punto_de_venta_id == local.id


def test_todos_los_locales_es_la_excepcion_de_solo_lectura(
    db, autor, variante, cd, local, otro_local
):
    """
    La vendedora restringida a un local puede pedir explícitamente ver los
    demás (y el CD) — es la única excepción de lectura al aislamiento por
    dispositivo. Sin el flag sigue viendo solo el suyo (test de arriba).
    """
    for punto in (cd, local, otro_local):
        servicio.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=variante.id,
            cantidad=10,
            punto_venta_destino_id=punto.id,
        )
    db.flush()

    filas, total = servicio.listar_stock(
        db, DeviceScope(restringido=True, punto_de_venta_id=local.id),
        todos_los_locales=True,
    )

    assert total == 3
    assert {f.punto_de_venta_id for f in filas} == {cd.id, local.id, otro_local.id}


def test_todos_los_locales_trae_de_los_otros_solo_los_que_tienen_stock(
    db, autor, variante, cd, local, otro_local
):
    """
    "¿Dónde sí hay?": los otros locales en cero no suman. El propio aparece
    igual aunque esté en cero, para saber que acá no hay.
    """
    servicio.aplicar_movimiento(
        db, autor, tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id, cantidad=4, punto_venta_destino_id=otro_local.id,
    )
    for punto in (cd, local):
        servicio.fila_de_stock(db, variante.id, punto.id)
    db.flush()

    filas, total = servicio.listar_stock(
        db, DeviceScope(restringido=True, punto_de_venta_id=local.id),
        todos_los_locales=True,
    )
    assert {f.punto_de_venta_id for f in filas} == {local.id, otro_local.id}
    assert total == 2

    # Sin local propio (rol sin restricción, equipo sin local): solo con stock.
    filas, _ = servicio.listar_stock(db, LIBRE, todos_los_locales=True)
    assert {f.punto_de_venta_id for f in filas} == {otro_local.id}


def test_api_todos_los_locales_le_muestra_al_vendedor_otros_locales(
    client, db, crear_usuario, dar_permiso, roles, autor, variante, cd, local, otro_local,
):
    """Extremo a extremo: un vendedor real, logueado, con su dispositivo."""
    from app.core.permisos import Modulo
    from app.models.dispositivo import Dispositivo

    for punto in (cd, local, otro_local):
        servicio.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=variante.id,
            cantidad=10,
            punto_venta_destino_id=punto.id,
        )
    db.flush()

    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.STOCK, ver=True)
    crear_usuario("vende", ROL_VENDEDOR)
    equipo = Dispositivo(descripcion="Mostrador", activo=True, punto_de_venta_id=local.id)
    db.add(equipo)
    db.flush()

    client.cookies.set("device_uuid", str(equipo.uuid))
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    sin_flag = client.get("/api/v1/stock").json()
    assert sin_flag["total"] == 1

    con_flag = client.get("/api/v1/stock", params={"todos_los_locales": "true"}).json()
    assert con_flag["total"] == 3
    puntos = {fila["punto_de_venta"]["id"] for fila in con_flag["resultados"]}
    assert puntos == {cd.id, local.id, otro_local.id}


def test_sin_stock_solo_aparece_si_hay_en_otra_ubicacion(db, autor, variante, local, otro_local):
    """
    Consulta del celular: lo que está en cero acá no se muestra, salvo que
    haya en otro lado — ahí la fila avisa con `hay_en_otros`.
    """
    servicio.fila_de_stock(db, variante.id, local.id)
    db.flush()
    scope = DeviceScope(restringido=True, punto_de_venta_id=local.id)

    filas, total = servicio.listar_stock(db, scope, sin_stock_solo_si_hay_en_otros=True)
    assert (filas, total) == ([], 0)

    servicio.aplicar_movimiento(
        db, autor, tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id, cantidad=4, punto_venta_destino_id=otro_local.id,
    )
    db.flush()

    filas, total = servicio.listar_stock(db, scope, sin_stock_solo_si_hay_en_otros=True)
    assert total == 1
    assert filas[0].punto_de_venta_id == local.id
    assert filas[0].cantidad == 0
    assert filas[0].hay_en_otros is True


def test_orden_por_stock_de_mayor_a_menor_con_el_local_propio_primero(
    db, autor, variante, otra_variante, local, otro_local
):
    for var, cantidad in ((variante, 8), (otra_variante, 3)):
        servicio.aplicar_movimiento(
            db, autor, tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=var.id, cantidad=cantidad, punto_venta_destino_id=local.id,
        )
    servicio.aplicar_movimiento(
        db, autor, tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id, cantidad=50, punto_venta_destino_id=otro_local.id,
    )
    db.flush()
    scope = DeviceScope(restringido=True, punto_de_venta_id=local.id)

    # Por defecto, alfabético: "Campera" antes que "Zapatilla".
    filas, _ = servicio.listar_stock(db, scope)
    assert [f.variante_id for f in filas] == [otra_variante.id, variante.id]

    filas, _ = servicio.listar_stock(db, scope, orden="stock")
    assert [f.variante_id for f in filas] == [variante.id, otra_variante.id]

    # Con todos los locales, las 50 del otro local van después de las propias.
    filas, _ = servicio.listar_stock(
        db, scope, orden="stock", todos_los_locales=True, punto_propio_id=local.id,
    )
    assert [f.punto_de_venta_id for f in filas][:2] == [local.id, local.id]
    assert filas[0].hay_en_otros is True
    assert filas[1].hay_en_otros is True  # la Campera tiene stock en el CD


def test_el_listado_de_stock_de_un_vendedor_sin_asignacion_viene_vacio(
    db, autor, con_stock
):
    filas, total = servicio.listar_stock(
        db, DeviceScope(restringido=True, sin_asignacion=True)
    )

    assert (filas, total) == ([], 0)


def test_un_vendedor_no_puede_dar_de_baja_en_otro_local(
    db, autor, con_stock, cd, local
):
    """
    Criterio de aceptación: cualquier intento de acceder a otro local devuelve
    403. Se corta en el service, que es la última barrera antes del stock.
    """
    from fastapi import HTTPException

    motivo = servicio_bajas.crear_motivo(db, autor, "Rotura")
    scope = DeviceScope(restringido=True, punto_de_venta_id=local.id)

    with pytest.raises(HTTPException) as error:
        servicio_bajas.registrar_baja(
            db, autor, scope,
            variante_id=con_stock.id,
            punto_de_venta_id=cd.id,
            cantidad=1,
            motivo_baja_id=motivo.id,
        )

    assert error.value.status_code == 403
    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 100


def test_el_mensaje_del_dispositivo_sin_asignar_es_uno_solo(db):
    """
    El texto lo muestran las tres pantallas y lo devuelve la API en el 403:
    vive en un solo lugar para que digan exactamente lo mismo (Principio 2).
    """
    from fastapi import HTTPException

    from app.core.device_scope import MENSAJE_SIN_ASIGNACION

    scope = DeviceScope(restringido=True, sin_asignacion=True)
    with pytest.raises(HTTPException) as error:
        scope.exigir(1)

    assert error.value.detail == MENSAJE_SIN_ASIGNACION
    assert "no tiene un local asignado" in MENSAJE_SIN_ASIGNACION


def test_un_vendedor_solo_confirma_los_remitos_de_su_local(
    db, autor, con_stock, cd, local, otro_local
):
    from fastapi import HTTPException

    remito = servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 5}],
    )
    ajeno = DeviceScope(restringido=True, punto_de_venta_id=otro_local.id)

    with pytest.raises(HTTPException) as error:
        servicio_remitos.confirmar_recepcion(
            db, autor, ajeno, remito.id,
            numero_confirmacion=remito.numero,
            recibidos={},
        )

    assert error.value.status_code == 403
    assert servicio.cantidad_en(db, con_stock.id, local.id) == 0


# ============================================================================
# EL TOTAL QUE VE EL LISTADO DE PRODUCTOS
# ============================================================================


def test_el_stock_total_de_la_variante_suma_las_ubicaciones(
    db, autor, variante, cd, local
):
    """
    El listado de productos muestra el total. Es un dato DERIVADO: la verdad
    son las filas de `stock` y el total se calcula, no se guarda.
    """
    for punto, cantidad in ((cd, 80), (local, 12)):
        servicio.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=variante.id,
            cantidad=cantidad,
            punto_venta_destino_id=punto.id,
        )
    db.flush()
    db.expire_all()

    filas, _ = servicio_productos.listar_variantes(db)
    assert filas[0].stock_total == 92


def test_bajo_minimo_se_enciende_si_alguna_ubicacion_esta_en_su_minimo(
    db, autor, variante, cd, local
):
    """
    La pregunta que responde la columna Stock en rojo: "¿hay algún lugar donde
    esto esté por reponerse?".
    """
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id,
        cantidad=50,
        punto_venta_destino_id=cd.id,
    )
    servicio.definir_minimos(db, autor, variante.id, stock_minimo_cd=10)
    db.flush()
    db.expire_all()

    filas, _ = servicio_productos.listar_variantes(db)
    assert filas[0].bajo_minimo is False

    # El local recibe 2 unidades con un mínimo de 5: ahí sí hay que reponer.
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id,
        cantidad=2,
        punto_venta_destino_id=local.id,
    )
    servicio.definir_minimos(db, autor, variante.id, stock_minimo_local=5)
    db.flush()
    db.expire_all()

    filas, _ = servicio_productos.listar_variantes(db)
    assert filas[0].bajo_minimo is True


def test_no_se_divide_en_variantes_un_producto_con_stock_en_algun_local(
    db, autor, variante, local
):
    """
    La guarda de `agregar_variante` mira la tabla `stock`: con que UNA
    ubicación tenga mercadería alcanza para frenar la división.
    """
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id,
        cantidad=1,
        punto_venta_destino_id=local.id,
    )
    db.flush()

    with pytest.raises(ReglaDeNegocio, match="stock cargado"):
        servicio_productos.agregar_variante(
            db, autor, variante.producto_id, sufijo="R", descripcion_sufijo="Rojo"
        )


# ============================================================================
# MOVIMIENTOS Y VALORIZADO
# ============================================================================


def test_el_historial_trae_los_movimientos_del_mas_nuevo_al_mas_viejo(
    db, autor, con_stock, cd, local
):
    servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 5}],
    )
    db.flush()

    filas, total = servicio.listar_movimientos(db, LIBRE)

    assert total == 2
    assert filas[0].timestamp >= filas[1].timestamp


def test_un_vendedor_ve_los_movimientos_que_tocan_su_local(
    db, autor, con_stock, cd, local, otro_local
):
    """Por las dos puntas: lo que le llegó y lo que salió de ahí."""
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=con_stock.id,
        cantidad=5,
        punto_venta_destino_id=otro_local.id,
    )
    servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=cd.id,
        punto_venta_destino_id=local.id,
        items=[{"variante_id": con_stock.id, "cantidad": 5}],
    )
    db.flush()

    _, total = servicio.listar_movimientos(
        db, DeviceScope(restringido=True, punto_de_venta_id=local.id)
    )

    assert total == 1


def test_el_valorizado_usa_el_precio_efectivo(db, autor, con_stock, cd):
    """
    100 unidades a 10 USD con el dólar en 1.000 y redondeo al millar:
    el precio de venta es 10.000 y el valorizado 1.000.000.
    """
    assert servicio.valorizado(db, LIBRE) == Decimal("1000000.00")


def test_una_variante_inexistente_no_mueve_stock(db, autor, cd):
    with pytest.raises(NoEncontrado):
        servicio.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=99999,
            cantidad=1,
            punto_venta_destino_id=cd.id,
        )


# ============================================================================
# CONSULTA CRUZADA Y SU EXPORTACIÓN A EXCEL
# ============================================================================


@pytest.fixture
def otra_variante(db, autor, config, cd):
    """Un segundo producto, con stock, para distinguirlo por búsqueda."""
    categoria = servicio_categorias.crear_categoria(db, autor, nombre="Ropa")
    proveedor = servicio_proveedores.crear_proveedor(
        db, autor, nombre="Textil del Este", dolar_actual=Decimal("1000")
    )
    producto = servicio_productos.crear_producto(
        db, autor,
        categoria_id=categoria.id,
        proveedor_id=proveedor.id,
        precio_usd=Decimal("10"),
        descripcion="Campera de cuero",
    )
    db.flush()
    variante = producto.variantes[0]
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id,
        cantidad=7,
        punto_venta_destino_id=cd.id,
    )
    db.flush()
    return variante


def test_consulta_cruzada_sin_paginar_trae_todo(db, con_stock, otra_variante):
    """
    `tamano=None` es lo que usa la exportación: tiene que traer TODAS las
    filas que matchean, no solo una página — a diferencia del listado en
    pantalla, que sí pagina.
    """
    filas, _columnas, total, _opciones = servicio.consulta_cruzada(db, tamano=None)

    assert total == 2
    assert len(filas) == 2
    codigos = {f["codigo_completo"] for f in filas}
    assert con_stock.codigo_completo in codigos
    assert otra_variante.codigo_completo in codigos


def test_consulta_cruzada_trae_la_foto_para_la_miniatura(db, con_stock, otra_variante):
    """
    Cada fila trae `foto_url` con el mismo criterio que /productos: la foto
    de la variante si tiene, si no la del producto; None si no hay ninguna.
    """
    from app.models.producto_foto import ProductoFoto

    db.add(ProductoFoto(
        producto_id=con_stock.producto_id, url="/media/productos/p.jpg", es_principal=True,
    ))
    db.flush()
    db.expire_all()

    filas, _columnas, _total, _opciones = servicio.consulta_cruzada(db, tamano=None)
    fotos = {f["variante_id"]: f["foto_url"] for f in filas}

    assert fotos[con_stock.id] == "/media/productos/p.jpg"
    if otra_variante.producto_id != con_stock.producto_id:
        assert fotos[otra_variante.id] is None


def test_consulta_cruzada_sin_paginar_respeta_filtros(db, con_stock, otra_variante):
    """El export no ignora los filtros activos: solo trae lo que matchea."""
    filas, _columnas, total, _opciones = servicio.consulta_cruzada(
        db, busqueda="campera", tamano=None
    )

    assert total == 1
    assert filas[0]["codigo_completo"] == otra_variante.codigo_completo


def test_exportar_consulta_stock_devuelve_xlsx_con_todas_las_filas(
    client, login, autor, con_stock, otra_variante, cd,
):
    """
    Extremo a extremo: el endpoint de exportación devuelve un .xlsx real,
    con encabezado Código/Descripción + una columna por local, y sin
    paginar (las dos variantes, no solo una página de 10).
    """
    from io import BytesIO

    from openpyxl import load_workbook

    headers = login(autor.username)
    resp = client.get("/api/v1/stock/consulta/exportar", headers=headers)

    assert resp.status_code == 200
    assert resp.headers["content-type"] == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert "attachment" in resp.headers["content-disposition"]

    wb = load_workbook(BytesIO(resp.content))
    hoja = wb.active
    filas = list(hoja.iter_rows(values_only=True))

    assert filas[0][:2] == ("Código", "Descripción")
    assert cd.nombre in filas[0]
    # La celda de código lleva codigo_completo + verificador pegados, igual
    # que el export de Auditoría de Stock.
    codigos = {fila[0] for fila in filas[1:]}
    assert any(c.startswith(con_stock.codigo_completo) for c in codigos)
    assert any(c.startswith(otra_variante.codigo_completo) for c in codigos)


def test_exportar_consulta_stock_respeta_busqueda(client, login, autor, con_stock, otra_variante):
    """El botón "Exportar" del filtro activo no trae de más."""
    from io import BytesIO

    from openpyxl import load_workbook

    headers = login(autor.username)
    resp = client.get(
        "/api/v1/stock/consulta/exportar", params={"busqueda": "campera"}, headers=headers
    )

    wb = load_workbook(BytesIO(resp.content))
    filas = list(wb.active.iter_rows(values_only=True))

    assert len(filas) == 2  # encabezado + 1 fila
    assert filas[1][0].startswith(otra_variante.codigo_completo)


def test_consulta_cruzada_con_punto_de_venta_angosta_columnas_no_filas(
    db, con_stock, otra_variante, cd, local,
):
    """
    Elegir un local en el filtro acota las COLUMNAS a CD + ese local — pero
    las filas de productos son las mismas que sin filtro (el filtro no
    oculta productos, solo columnas de stock).
    """
    sin_filtro, _c, _t, _o = servicio.consulta_cruzada(db, tamano=None)
    con_filtro, columnas, total, _opciones = servicio.consulta_cruzada(
        db, punto_de_venta_id=local.id, tamano=None
    )

    assert {c.id for c in columnas} == {cd.id, local.id}
    assert total == len(sin_filtro) == len(con_filtro)


def test_consulta_api_respeta_filtro_punto_de_venta(
    client, login, autor, con_stock, cd, local, otro_local,
):
    """El JSON que consume la pantalla también angosta columnas, no filas."""
    headers = login(autor.username)
    resp = client.get(
        "/api/v1/stock/consulta",
        params={"punto_de_venta_id": local.id},
        headers=headers,
    )

    assert resp.status_code == 200
    datos = resp.json()
    ids_columnas = {c["id"] for c in datos["columnas"]}
    assert ids_columnas == {cd.id, local.id}
    assert otro_local.id not in ids_columnas


def test_exportar_consulta_stock_respeta_punto_de_venta(
    client, login, autor, con_stock, cd, local, otro_local,
):
    """Mismo criterio en la exportación: el Excel solo trae CD + el local elegido."""
    from io import BytesIO

    from openpyxl import load_workbook

    headers = login(autor.username)
    resp = client.get(
        "/api/v1/stock/consulta/exportar",
        params={"punto_de_venta_id": local.id},
        headers=headers,
    )

    wb = load_workbook(BytesIO(resp.content))
    encabezado = next(wb.active.iter_rows(values_only=True))

    assert encabezado[2:] == (cd.nombre, local.nombre)
    assert otro_local.nombre not in encabezado


def test_listar_stock_busqueda_con_el_digito_verificador_incluido(db, con_stock, cd):
    """
    El caso del lector: entrega el código CON dígito verificador, y la
    columna guarda el cuerpo sin él. Antes de este fix, `listar_stock`
    solo comparaba contra `codigo_completo` y este código no aparecía.
    """
    filas, total = servicio.listar_stock(
        db, LIBRE, busqueda=con_stock.codigo_con_verificador
    )

    assert total == 1
    assert filas[0].variante_id == con_stock.id


def test_listar_stock_busqueda_sin_el_digito_verificador_sigue_andando(db, con_stock, cd):
    """El código sin verificador (como ya funcionaba) no se rompe con el fix."""
    filas, total = servicio.listar_stock(db, LIBRE, busqueda=con_stock.codigo_completo)

    assert total == 1
    assert filas[0].variante_id == con_stock.id


def test_consulta_cruzada_busqueda_con_el_digito_verificador_incluido(db, con_stock):
    """Mismo caso que `listar_stock`, ahora en la tabla cruzada / export a Excel."""
    filas, _columnas, total, _opciones = servicio.consulta_cruzada(
        db, busqueda=con_stock.codigo_con_verificador, tamano=None
    )

    assert total == 1
    assert filas[0]["codigo_completo"] == con_stock.codigo_completo


@pytest.mark.parametrize(
    "busqueda,encuentra",
    [
        ("cruz equilibrio", True),     # palabras salteadas
        ("equilibrio cruz", True),     # en otro orden
        ("CRUZ  Equilibrio ", True),   # mayúsculas y espacios de más
        ("equilíbrio", True),          # la tilde no decide
        ("cruz plata", False),         # se exigen TODAS las palabras
    ],
)
def test_listar_stock_busca_la_descripcion_por_palabras(db, con_stock, busqueda, encuentra):
    """
    La vendedora recuerda palabras, no la descripción exacta: "cruz
    equilibrio" tiene que encontrar "Anillo Cruz del Equilibrio".
    """
    con_stock.producto.descripcion = "Anillo Cruz del Equilibrio"
    db.flush()

    _filas, total = servicio.listar_stock(db, LIBRE, busqueda=busqueda)

    assert (total == 1) is encuentra


def test_consulta_cruzada_busca_la_descripcion_por_palabras(db, con_stock):
    con_stock.producto.descripcion = "Anillo Cruz del Equilibrio"
    db.flush()

    filas, _columnas, total, _opciones = servicio.consulta_cruzada(
        db, busqueda="equilibrio anillo", tamano=None
    )

    assert total == 1


def test_listar_variantes_busca_la_descripcion_por_palabras(db, variante):
    variante.producto.descripcion = "Anillo Cruz del Equilibrio"
    db.flush()

    variantes, total = servicio_productos.listar_variantes(db, busqueda="equilibrio cruz")

    assert total == 1
    assert variantes[0].id == variante.id


# ============================================================================
# PRECIO CON DESCUENTO Y STOCK RESERVADO EN CARRITO
# ============================================================================


def test_listar_stock_incluye_precio_con_descuento(db, con_stock):
    """
    Mismo cálculo que usa el carrito real (`agregar_item`): el precio de
    esta consulta y el que se termina cobrando tienen que ser el mismo
    número.
    """
    from app.services import descuentos as servicio_descuentos

    producto = con_stock.producto
    producto.descuento_producto = Decimal("10")
    db.flush()

    filas, _total = servicio.listar_stock(db, LIBRE, busqueda=con_stock.codigo_completo)

    esperado = servicio_descuentos.aplicar_descuentos(
        Decimal(con_stock.precio_venta_efectivo),
        Decimal("10"),
        Decimal("0"),
        Decimal("1000.00"),  # redondeo del fixture `config`
    )
    assert filas[0].precio_con_descuento == esperado
    assert filas[0].precio_con_descuento < producto.precio_venta


def test_listar_stock_sin_restar_carrito_no_calcula_reservado(db, con_stock, autor, cd):
    """Comportamiento por defecto (pantalla general de Stock): sin pedirlo, 0."""
    filas, _total = servicio.listar_stock(db, LIBRE, busqueda=con_stock.codigo_completo)

    assert filas[0].reservado_carrito == 0
    assert filas[0].cantidad == 100  # el stock real, sin tocar


def test_listar_stock_restar_carrito_resta_lo_reservado(db, autor, con_stock, cd, asegurar_turno):
    """
    Lo que ya está en el carrito en curso del usuario NO se toca en
    `cantidad` (el stock real sigue igual), pero se informa aparte para que
    la consulta de stock no ofrezca vender lo que ya se está vendiendo.
    """
    from app.core.device_scope import DeviceScope
    from app.services import ventas as servicio_ventas

    dispositivo = _dispositivo(db, True, cd.id)
    scope = DeviceScope(restringido=True, punto_de_venta_id=cd.id)
    asegurar_turno(cd.id, autor.id)
    venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, scope)
    servicio_ventas.agregar_item(db, autor, venta, variante_id=con_stock.id)
    db.flush()

    filas, _total = servicio.listar_stock(
        db, LIBRE, busqueda=con_stock.codigo_completo,
        usuario_id=autor.id, punto_de_venta_dispositivo=cd.id,
    )

    assert filas[0].cantidad == 100
    assert filas[0].reservado_carrito == 1


# ============================================================================
# UBICACIONES ESPECIALES — no cuentan como stock vendible
# ============================================================================


def test_listar_stock_excluye_ubicaciones_especiales(
    db, autor, variante, crear_punto_de_venta,
):
    especial = crear_punto_de_venta("FALLX", "Fallados de prueba", TipoPuntoVenta.ESPECIAL)
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante.id,
        cantidad=5,
        punto_venta_destino_id=especial.id,
    )
    db.flush()

    filas, total = servicio.listar_stock(db, LIBRE, busqueda=variante.codigo_completo)

    assert total == 0
    assert all(f.punto_de_venta_id != especial.id for f in filas)


def test_stock_total_excluye_ubicaciones_especiales(
    db, autor, con_stock, crear_punto_de_venta,
):
    """`Variante.stock_total` es lo que ve la vendedora como "cuánto hay"."""
    especial = crear_punto_de_venta("FALLX", "Fallados de prueba", TipoPuntoVenta.ESPECIAL)
    db.refresh(con_stock)  # `stock_total` quedó cacheado en 0 desde antes del movimiento
    assert con_stock.stock_total == 100

    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=con_stock.id,
        cantidad=5,
        punto_venta_destino_id=especial.id,
    )
    db.flush()
    db.refresh(con_stock)

    assert con_stock.stock_total == 100  # los 5 fallados no suman


def test_consulta_cruzada_excluye_especiales_por_defecto_pero_las_ofrece_como_filtro(
    db, con_stock, cd, crear_punto_de_venta,
):
    especial = crear_punto_de_venta("FALLX", "Fallados de prueba", TipoPuntoVenta.ESPECIAL)

    _filas, columnas, _total, opciones = servicio.consulta_cruzada(db, tamano=None)
    assert especial.id not in {c.id for c in columnas}
    assert especial.id in {o.id for o in opciones}
    assert cd.id not in {o.id for o in opciones}  # el CD nunca es una "opción"

    _filas2, columnas2, _total2, _opciones2 = servicio.consulta_cruzada(
        db, punto_de_venta_id=especial.id, tamano=None
    )
    assert {c.id for c in columnas2} == {cd.id, especial.id}


# ============================================================================
# ARMAR ENVÍOS DESDE EL CELULAR — origen fijo, destino CD/Especiales
# ============================================================================


def test_vendedor_restringido_puede_remitir_a_ubicacion_especial(
    db, autor, con_stock, local, crear_punto_de_venta,
):
    """
    El caso real: un vendedor atado a su local manda productos fallados al
    CD o a una Ubicación Especial — el mismo `crear_remito` de siempre, con
    un `scope` restringido al local de origen.
    """
    especial = crear_punto_de_venta("FALLX", "Fallados de prueba", TipoPuntoVenta.ESPECIAL)
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=con_stock.id,
        cantidad=10,
        punto_venta_destino_id=local.id,
    )
    db.flush()

    scope = DeviceScope(restringido=True, punto_de_venta_id=local.id)
    remito = servicio_remitos.crear_remito(
        db, autor, scope,
        punto_venta_origen_id=local.id,
        punto_venta_destino_id=especial.id,
        items=[{"variante_id": con_stock.id, "cantidad": 3}],
    )
    db.flush()

    assert remito.punto_venta_destino_id == especial.id
    assert servicio.cantidad_en(db, con_stock.id, local.id) == 7


def test_endpoint_ubicaciones_incluir_especiales_para_vendedor_restringido(
    client, db, crear_usuario, dar_permiso, roles, local, cd, otro_local,
    crear_punto_de_venta,
):
    """
    Sin esto el combo de destino de "Armar envío" en el celular queda
    siempre vacío: el endpoint recortaba TODO a la ubicación propia, sin
    dejar ver el CD ni las Ubicaciones Especiales.
    """
    from app.core.permisos import Modulo
    from app.models.dispositivo import Dispositivo

    especial = crear_punto_de_venta("FALLX", "Fallados de prueba", TipoPuntoVenta.ESPECIAL)

    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.STOCK, ver=True)
    crear_usuario("vende", ROL_VENDEDOR)
    equipo = Dispositivo(descripcion="Mostrador", activo=True, punto_de_venta_id=local.id)
    db.add(equipo)
    db.flush()

    client.cookies.set("device_uuid", str(equipo.uuid))
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    resp = client.get("/api/v1/stock/ubicaciones", params={"incluir_especiales": "true"})
    assert resp.status_code == 200
    nombres = {p["nombre"] for p in resp.json()}

    # >=: además de mis fixtures, puede aparecer la "Productos Fallados" del
    # seed de la migración 0032 — es otra Ubicación Especial activa más.
    assert nombres >= {local.nombre, cd.nombre, especial.nombre}
    assert otro_local.nombre not in nombres


# ── Precarga del modal de mínimos ───────────────────────────────────────────


def test_los_minimos_se_leen_de_la_fila_de_cada_tipo_no_de_la_clickeada(
    db, autor, variante, cd, local, online,
):
    """
    Cada fila guarda las tres columnas pero solo rige la de su tipo: las
    otras pueden tener valores viejos, y el modal no tiene que mostrarlos.
    """
    for punto in (cd, local, online):
        servicio.fila_de_stock(db, variante.id, punto.id)
    servicio.definir_minimos(
        db, autor, variante.id, stock_minimo_cd=8, stock_minimo_online=5, stock_minimo_local=2,
    )
    # Basura en columnas que no rigen: lo que causaba el valor "pegado".
    _filas(db, variante.id)[local.id].stock_minimo_cd = 99
    _filas(db, variante.id)[cd.id].stock_minimo_local = 77
    db.flush()

    desde_local = servicio.minimos_de_variante(db, variante.id, local.id)
    desde_cd = servicio.minimos_de_variante(db, variante.id, cd.id)

    esperado = {"stock_minimo_cd": 8, "stock_minimo_online": 5,
                "stock_minimo_local": 2, "locales_distintos": False}
    assert desde_local == esperado
    assert desde_cd == esperado


def test_minimo_de_local_desde_otra_fila_cuando_los_locales_difieren(
    db, autor, variante, cd, local, otro_local,
):
    for punto in (cd, local, otro_local):
        servicio.fila_de_stock(db, variante.id, punto.id)
    servicio.definir_minimos(
        db, autor, variante.id, stock_minimo_local=6, solo_punto_de_venta_id=local.id,
    )

    desde_cd = servicio.minimos_de_variante(db, variante.id, cd.id)
    assert desde_cd["stock_minimo_local"] is None
    assert desde_cd["locales_distintos"] is True
    # Desde un local, el de ese local.
    assert servicio.minimos_de_variante(db, variante.id, local.id)["stock_minimo_local"] == 6
    assert servicio.minimos_de_variante(db, variante.id, otro_local.id)["stock_minimo_local"] == 1


def test_api_ver_minimos_y_guardar_con_campo_vacio(client, db, autor, variante, cd, local):
    for punto in (cd, local):
        servicio.fila_de_stock(db, variante.id, punto.id)
    servicio.definir_minimos(db, autor, variante.id, stock_minimo_local=4)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})
    url = f"/api/v1/stock/minimos/{variante.id}"

    resp = client.get(url, params={"punto_de_venta_id": local.id})
    assert resp.status_code == 200
    assert resp.json() == {"stock_minimo_cd": 1, "stock_minimo_online": None,
                           "stock_minimo_local": 4, "locales_distintos": False}

    # Local vacío (null) = no se toca.
    assert client.put(url, json={"stock_minimo_cd": 3, "stock_minimo_local": None}).status_code == 200
    assert client.get(url).json()["stock_minimo_local"] == 4
    assert client.get(url).json()["stock_minimo_cd"] == 3



def test_todos_los_locales_con_categoria_padre_trae_sus_subcategorias(
    db, autor, config, local, otro_local,
):
    """El filtro por categoría del celular elige un nivel y trae toda su rama."""
    aros = servicio_categorias.crear_categoria(db, autor, nombre="Aros")
    plata = servicio_categorias.crear_categoria(db, autor, nombre="Plata", parent_id=aros.id)
    anillos = servicio_categorias.crear_categoria(db, autor, nombre="Anillos")
    proveedor = servicio_proveedores.crear_proveedor(
        db, autor, nombre="Prov", dolar_actual=Decimal("1")
    )
    variantes = {}
    for nombre, categoria in (("Aro de plata", plata), ("Anillo", anillos)):
        producto = servicio_productos.crear_producto(
            db, autor, categoria_id=categoria.id, proveedor_id=proveedor.id,
            precio_usd=Decimal("10"), descripcion=nombre,
        )
        db.flush()
        variantes[nombre] = producto.variantes[0]
        servicio.aplicar_movimiento(
            db, autor, tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=producto.variantes[0].id, cantidad=2,
            punto_venta_destino_id=otro_local.id,
        )
    db.flush()

    filas, _ = servicio.listar_stock(
        db, DeviceScope(restringido=True, punto_de_venta_id=local.id),
        todos_los_locales=True, categoria_id=aros.id,
    )
    assert {f.variante_id for f in filas} == {variantes["Aro de plata"].id}


# ============================================================================
# CONSULTAS QUE NO PUEDEN QUEDARSE CON LA PRIMERA PÁGINA
# ============================================================================


def _otra_variante(db, autor, variante, descripcion):
    """Otro producto de la misma categoría y proveedor que `variante`."""
    producto = servicio_productos.crear_producto(
        db, autor,
        categoria_id=variante.producto.categoria_id,
        proveedor_id=variante.producto.proveedor_id,
        precio_usd=Decimal("10"),
        descripcion=descripcion,
    )
    db.flush()
    return producto.variantes[0]


def _ingresar(db, autor, variante_id, cantidad, punto_id):
    servicio.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=variante_id,
        cantidad=cantidad,
        punto_venta_destino_id=punto_id,
    )


def test_api_stock_filtra_por_variante_aunque_no_este_en_la_primera_pagina(
    client, db, autor, variante, cd,
):
    """
    El remito pregunta el stock de UN artículo en el origen. Antes pedía la
    primera página del local y, si el artículo no estaba ahí, lo daba por 0.
    """
    primera = _otra_variante(db, autor, variante, "Aaa primero en el orden")
    _ingresar(db, autor, primera.id, 3, cd.id)
    _ingresar(db, autor, variante.id, 7, cd.id)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    # Sin filtro, la página de 1 trae otra cosa: es lo que fallaba.
    sin_filtro = client.get(
        "/api/v1/stock", params={"punto_de_venta_id": cd.id, "tamano": 1}
    ).json()
    assert sin_filtro["resultados"][0]["variante"]["id"] == primera.id

    datos = client.get(
        "/api/v1/stock",
        params={"punto_de_venta_id": cd.id, "variante_id": variante.id, "tamano": 1},
    ).json()
    assert datos["total"] == 1
    assert datos["resultados"][0]["variante"]["id"] == variante.id
    assert datos["resultados"][0]["cantidad"] == 7


def test_el_resumen_suma_y_cuenta_todo_no_una_pagina(client, db, autor, variante, cd, local):
    """Unidades y alertas salen de la base, no de las primeras filas."""
    otra = _otra_variante(db, autor, variante, "Otra zapatilla")
    _ingresar(db, autor, variante.id, 7, cd.id)
    _ingresar(db, autor, otra.id, 4, cd.id)
    _ingresar(db, autor, otra.id, 2, local.id)
    servicio.definir_minimos(db, autor, otra.id, stock_minimo_cd=10)
    db.commit()

    assert servicio.unidades(db, LIBRE) == 13
    assert servicio.cantidad_alertas(db, LIBRE) == len(servicio.alertas(db, LIBRE))

    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})
    resumen = client.get("/api/v1/stock/resumen").json()
    filas, total = servicio.listar_stock(db, LIBRE, tamano=None)
    assert resumen["filas"] == total
    assert resumen["unidades"] == sum(f.cantidad for f in filas) == 13
    assert resumen["alertas"] == len(servicio.alertas(db, LIBRE, limite=500)) >= 1


def test_al_arrancar_se_borran_los_pdf_viejos_de_remitos(tmp_path, monkeypatch):
    """Los PDF que se guardaban en app/static/remitos se servían sin sesión."""
    from app.reports import remito_pdf

    viejo = tmp_path / "remitos"
    viejo.mkdir()
    (viejo / "R-000001.pdf").write_bytes(b"%PDF viejo")
    monkeypatch.setattr(remito_pdf, "_DIRECTORIO_VIEJO", viejo)

    remito_pdf.borrar_pdfs_viejos()
    assert not viejo.exists()
    remito_pdf.borrar_pdfs_viejos()  # sin carpeta, no falla


# ============================================================================
# CANCELAR Y RECHAZAR UN ENVÍO
# ============================================================================


def _envio(db, autor, variante, origen, destino, cantidad=10):
    return servicio_remitos.crear_remito(
        db, autor, LIBRE,
        punto_venta_origen_id=origen.id,
        punto_venta_destino_id=destino.id,
        items=[{"variante_id": variante.id, "cantidad": cantidad}],
    )


def _auditado(db, accion, remito_id):
    from app.models.auditoria import Auditoria

    return db.query(Auditoria).filter_by(accion=accion, entidad_id=remito_id).count()


@pytest.mark.parametrize("despachado", [False, True])
def test_cancelar_devuelve_el_stock_al_origen(db, autor, con_stock, cd, local, despachado):
    remito = _envio(db, autor, con_stock, cd, local)
    if despachado:
        servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 90

    servicio_remitos.cancelar(db, autor, LIBRE, remito.id, motivo="Se armó mal")
    db.flush()

    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 100
    assert servicio.cantidad_en(db, con_stock.id, local.id) == 0
    assert remito.estado == EstadoRemito.CANCELADO
    assert remito.usuario_cierre_id == autor.id
    assert remito.fecha_cierre is not None
    assert remito.motivo_cierre == "Se armó mal"
    assert _auditado(db, "remito.cancelar", remito.id) == 1
    # La vuelta queda atada al remito, junto a la salida.
    assert db.query(MovimientoStock).filter_by(remito_id=remito.id).count() == 2


def test_un_envio_cancelado_no_se_recibe_ni_despacha_ni_se_cancela_otra_vez(
    db, autor, con_stock, cd, local
):
    remito = _envio(db, autor, con_stock, cd, local)
    servicio_remitos.cancelar(db, autor, LIBRE, remito.id, motivo="No va")

    with pytest.raises(ReglaDeNegocio, match="no se puede recibir"):
        servicio_remitos.confirmar_recepcion(
            db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
        )
    with pytest.raises(ReglaDeNegocio, match="solo se despacha uno pendiente"):
        servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    with pytest.raises(ReglaDeNegocio, match="no se puede cancelar"):
        servicio_remitos.cancelar(db, autor, LIBRE, remito.id, motivo="Otra vez")
    assert servicio.cantidad_en(db, con_stock.id, cd.id) == 100


def test_no_se_cancela_un_envio_recibido_ni_sin_motivo(db, autor, con_stock, cd, local):
    remito = _envio(db, autor, con_stock, cd, local)
    with pytest.raises(ReglaDeNegocio, match="Indicá por qué"):
        servicio_remitos.cancelar(db, autor, LIBRE, remito.id, motivo="   ")

    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
    )
    with pytest.raises(ReglaDeNegocio, match="no se puede cancelar"):
        servicio_remitos.cancelar(db, autor, LIBRE, remito.id, motivo="Tarde")


def test_cancela_el_origen_no_el_destino(db, autor, con_stock, cd, local):
    from fastapi import HTTPException

    remito = _envio(db, autor, con_stock, cd, local)
    del_local = DeviceScope(restringido=True, punto_de_venta_id=local.id)
    with pytest.raises(HTTPException) as error:
        servicio_remitos.cancelar(db, autor, del_local, remito.id, motivo="No lo quiero")
    assert error.value.status_code == 403


@pytest.fixture
def stock_en_local(db, autor, con_stock, local):
    servicio.aplicar_movimiento(
        db, autor, tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=con_stock.id, cantidad=20, punto_venta_destino_id=local.id,
    )
    return con_stock


def test_el_deposito_rechaza_el_envio_de_un_local(db, autor, stock_en_local, cd, local):
    remito = _envio(db, autor, stock_en_local, local, cd, cantidad=5)
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    assert servicio.cantidad_en(db, stock_en_local.id, local.id) == 15

    servicio_remitos.rechazar(db, autor, LIBRE, remito.id, motivo="Viene fallado")
    db.flush()

    assert servicio.cantidad_en(db, stock_en_local.id, local.id) == 20
    assert servicio.cantidad_en(db, stock_en_local.id, cd.id) == 100
    assert remito.estado == EstadoRemito.RECHAZADO
    assert remito.motivo_cierre == "Viene fallado"
    assert _auditado(db, "remito.rechazar", remito.id) == 1


def test_no_se_rechaza_sin_despachar_ni_lo_que_manda_el_deposito(
    db, autor, stock_en_local, cd, local
):
    del_local = _envio(db, autor, stock_en_local, local, cd, cantidad=5)
    with pytest.raises(ReglaDeNegocio, match="lo cancela el que lo armó"):
        servicio_remitos.rechazar(db, autor, LIBRE, del_local.id, motivo="No")

    del_cd = _envio(db, autor, stock_en_local, cd, local)
    servicio_remitos.despachar(db, autor, LIBRE, del_cd.id)
    with pytest.raises(ReglaDeNegocio, match="Solo el depósito rechaza"):
        servicio_remitos.rechazar(db, autor, LIBRE, del_cd.id, motivo="No")


def test_rechaza_el_destino_no_el_local(db, autor, stock_en_local, cd, local):
    from fastapi import HTTPException

    remito = _envio(db, autor, stock_en_local, local, cd, cantidad=5)
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    del_local = DeviceScope(restringido=True, punto_de_venta_id=local.id)
    with pytest.raises(HTTPException) as error:
        servicio_remitos.rechazar(db, autor, del_local, remito.id, motivo="No")
    assert error.value.status_code == 403


def test_no_se_recibe_un_envio_sin_despachar(db, autor, con_stock, cd, local):
    remito = _envio(db, autor, con_stock, cd, local)
    with pytest.raises(ReglaDeNegocio, match="todavía no se despachó"):
        servicio_remitos.confirmar_recepcion(
            db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
        )
    assert servicio.cantidad_en(db, con_stock.id, local.id) == 0


def test_api_cancelar_responde_con_quien_y_por_que(client, db, autor, con_stock, cd, local):
    remito = _envio(db, autor, con_stock, cd, local)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.patch(f"/api/v1/remitos/{remito.id}/cancelar", json={"motivo": "Se armó mal"})
    assert resp.status_code == 200, resp.text
    datos = resp.json()
    assert datos["estado"] == "cancelado"
    assert datos["motivo_cierre"] == "Se armó mal"
    assert datos["usuario_cierre_nombre"]
    assert client.patch(f"/api/v1/remitos/{remito.id}/cancelar", json={"motivo": "x"}).status_code == 409
    assert client.patch(f"/api/v1/remitos/{remito.id}/cancelar", json={"motivo": ""}).status_code == 422


def test_el_pdf_de_un_envio_cancelado_lo_dice(db, autor, con_stock, cd, local):
    from app.reports.remito_pdf import pdf_del_remito

    remito = _envio(db, autor, con_stock, cd, local)
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.cancelar(db, autor, LIBRE, remito.id, motivo="Se armó mal")
    db.flush()
    assert pdf_del_remito(db, remito).startswith(b"%PDF")



def test_cancelar_bloquea_el_remito_antes_de_mirar_su_estado(db, autor, con_stock, cd, local):
    """
    Dos pedidos a la vez sobre el mismo envío no pueden mover el stock dos
    veces: la fila del remito se bloquea (FOR UPDATE) antes de leer el estado.
    """
    from sqlalchemy import event

    remito = _envio(db, autor, con_stock, cd, local)
    sentencias = []
    conexion = db.connection()

    def anotar(conn, cursor, sql, *args):
        sentencias.append(sql)

    event.listen(conexion, "before_cursor_execute", anotar)
    try:
        servicio_remitos.cancelar(db, autor, LIBRE, remito.id, motivo="Se armó mal")
    finally:
        event.remove(conexion, "before_cursor_execute", anotar)

    assert "FOR UPDATE" in sentencias[0] and "remitos" in sentencias[0]


# ============================================================================
# RECIBIDO CON DIFERENCIA: AVISO Y REVISIÓN
# ============================================================================


def _recibido_con_diferencia(db, autor, variante, cd, local, receptor=None):
    remito = _envio(db, autor, variante, cd, local, cantidad=30)
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, receptor or autor, LIBRE, remito.id,
        numero_confirmacion=remito.numero, recibidos={variante.id: 28},
    )
    db.flush()
    return remito


def _avisos(db, tipo="diferencia_remito"):
    from app.models.turno import Notificacion, TipoNotificacion

    return db.query(Notificacion).filter_by(tipo=TipoNotificacion(tipo)).all()


def test_recibir_con_diferencia_avisa_al_stock_central_y_a_la_maestra(
    db, autor, con_stock, cd, local, crear_usuario
):
    from app.core.permisos import ROL_DISTRIBUCION, ROL_DUENO, ROL_VENDEDOR

    deposito = crear_usuario("deposito", ROL_DISTRIBUCION)
    dueno = crear_usuario("dueno1", ROL_DUENO)
    vendedora = crear_usuario("vende1", ROL_VENDEDOR, nombre="Ana Vende")
    remito = _recibido_con_diferencia(db, autor, con_stock, cd, local, receptor=vendedora)

    avisos = _avisos(db)
    destinatarios = {a.usuario_id for a in avisos}
    assert deposito.id in destinatarios
    assert autor.id in destinatarios            # el autor de los tests es la Cuenta Maestra
    assert dueno.id not in destinatarios        # las diferencias de caja sí; esta no
    assert vendedora.id not in destinatarios

    aviso = avisos[0]
    assert remito.numero in aviso.titulo
    assert local.nombre in aviso.cuerpo and "Ana Vende" in aviso.cuerpo
    assert "se mandaron 30, llegaron 28" in aviso.cuerpo
    assert aviso.metadata_["productos"][0]["enviado"] == 30
    assert aviso.metadata_["productos"][0]["recibido"] == 28


def test_recibir_completo_no_avisa(db, autor, con_stock, cd, local):
    remito = _envio(db, autor, con_stock, cd, local)
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
    )
    db.flush()
    assert _avisos(db) == []


def test_con_diferencia_queda_a_revisar_hasta_que_lo_revisan(db, autor, con_stock, cd, local):
    remito = _recibido_con_diferencia(db, autor, con_stock, cd, local)
    filas, _ = servicio_remitos.listar_remitos(db, LIBRE, estado="a_revisar")
    assert remito.id in {r.id for r in filas}

    with pytest.raises(ReglaDeNegocio, match="Escribí qué pasó"):
        servicio_remitos.revisar_diferencia(db, autor, remito.id, nota="  ")
    servicio_remitos.revisar_diferencia(
        db, autor, remito.id, nota="Faltaron 2: quedaron en el depósito"
    )
    db.flush()

    assert remito.estado == EstadoRemito.CON_DIFERENCIA
    assert remito.usuario_revision_id == autor.id and remito.fecha_revision is not None
    assert remito.nota_revision == "Faltaron 2: quedaron en el depósito"
    assert _auditado(db, "remito.revisar_diferencia", remito.id) == 1
    filas, _ = servicio_remitos.listar_remitos(db, LIBRE, estado="a_revisar")
    assert remito.id not in {r.id for r in filas}

    with pytest.raises(ReglaDeNegocio, match="ya está revisado"):
        servicio_remitos.revisar_diferencia(db, autor, remito.id, nota="Otra vez")


def test_quien_recibio_no_revisa_su_propia_diferencia(db, autor, con_stock, cd, local, crear_usuario):
    from app.core.permisos import ROL_DISTRIBUCION

    receptor = crear_usuario("deposito1", ROL_DISTRIBUCION)
    otro = crear_usuario("deposito2", ROL_DISTRIBUCION)
    remito = _recibido_con_diferencia(db, autor, con_stock, cd, local, receptor=receptor)

    with pytest.raises(ReglaDeNegocio, match="Vos recibiste"):
        servicio_remitos.revisar_diferencia(db, receptor, remito.id, nota="Faltaron 2")
    assert remito.fecha_revision is None

    servicio_remitos.revisar_diferencia(db, otro, remito.id, nota="Faltaron 2")
    assert remito.usuario_revision_id == otro.id


def test_la_cuenta_maestra_puede_revisar_lo_que_recibio(db, autor, con_stock, cd, local):
    # El autor de los tests es la Cuenta Maestra y recibe el remito él mismo.
    remito = _recibido_con_diferencia(db, autor, con_stock, cd, local)
    assert remito.usuario_recepcion_id == autor.id
    servicio_remitos.revisar_diferencia(db, autor, remito.id, nota="Faltaron 2")
    assert remito.usuario_revision_id == autor.id


def test_un_dueno_puede_revisar_lo_que_recibio(db, autor, con_stock, cd, local, crear_usuario):
    from app.core.permisos import ROL_DUENO

    dueno = crear_usuario("dueno1", ROL_DUENO)
    remito = _recibido_con_diferencia(db, autor, con_stock, cd, local, receptor=dueno)
    servicio_remitos.revisar_diferencia(db, dueno, remito.id, nota="Faltaron 2")
    assert remito.usuario_revision_id == dueno.id


def test_el_listado_dice_quien_recibio_para_ocultar_revisar(
    client, db, autor, con_stock, cd, local, crear_usuario, roles, dar_permiso
):
    from app.core.permisos import ROL_DISTRIBUCION, Modulo, Recurso

    receptor = crear_usuario("deposito1", ROL_DISTRIBUCION)
    dar_permiso(rol_id=roles[ROL_DISTRIBUCION].id, modulo=Modulo.STOCK, ver=True, editar=True)
    dar_permiso(rol_id=roles[ROL_DISTRIBUCION].id, modulo=Modulo.STOCK,
                recurso=Recurso.STOCK_REMITO_REVISAR, editar=True)
    remito = _recibido_con_diferencia(db, autor, con_stock, cd, local, receptor=receptor)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "deposito1", "password": "Test1234!"})

    resp = client.get("/api/v1/remitos", params={"estado": "a_revisar"})
    assert resp.status_code == 200, resp.text
    filas = resp.json()["resultados"]
    fila = next(f for f in filas if f["id"] == remito.id)
    assert fila["usuario_recepcion_id"] == receptor.id

    resp = client.patch(f"/api/v1/remitos/{remito.id}/revisar", json={"nota": "Faltaron 2"})
    assert resp.status_code == 409 and "Vos recibiste" in resp.json()["detail"]


def test_solo_se_revisa_un_remito_con_diferencia(db, autor, con_stock, cd, local):
    remito = _envio(db, autor, con_stock, cd, local)
    with pytest.raises(ReglaDeNegocio, match="no tiene diferencia"):
        servicio_remitos.revisar_diferencia(db, autor, remito.id, nota="Nada")


def test_api_revisar_exige_el_permiso(client, db, autor, con_stock, cd, local, crear_usuario, roles, dar_permiso):
    from app.core.permisos import ROL_SUPERVISOR, Modulo, Recurso

    remito = _recibido_con_diferencia(db, autor, con_stock, cd, local)
    crear_usuario("super", ROL_SUPERVISOR)
    dar_permiso(rol_id=roles[ROL_SUPERVISOR].id, modulo=Modulo.STOCK, editar=True, ver=True)
    db.commit()

    client.post("/api/v1/auth/login", json={"username": "super", "password": "Test1234!"})
    url = f"/api/v1/remitos/{remito.id}/revisar"
    assert client.patch(url, json={"nota": "Revisado"}).status_code == 403

    dar_permiso(rol_id=roles[ROL_SUPERVISOR].id, modulo=Modulo.STOCK,
                recurso=Recurso.STOCK_REMITO_REVISAR, editar=True)
    db.commit()
    resp = client.patch(url, json={"nota": "Faltaron 2"})
    assert resp.status_code == 200, resp.text
    datos = resp.json()
    assert datos["a_revisar"] is False
    assert datos["nota_revision"] == "Faltaron 2"
    assert datos["usuario_revision_nombre"]


def test_distribucion_ve_la_campana_y_sus_avisos(client, db, autor, con_stock, cd, local, crear_usuario):
    from app.core.permisos import ROL_DISTRIBUCION

    crear_usuario("deposito", ROL_DISTRIBUCION)
    _recibido_con_diferencia(db, autor, con_stock, cd, local)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "deposito", "password": "Test1234!"})

    assert client.get("/api/v1/notificaciones/contador").json()["no_leidas"] == 1
    lista = client.get("/api/v1/notificaciones").json()
    assert lista[0]["tipo"] == "diferencia_remito"


# ── Etapa del movimiento: el envío y la recepción no se ven iguales ─────────


def _etapas(db, remito_id):
    from app.models.stock import MovimientoStock

    return [
        m.etapa for m in db.query(MovimientoStock)
        .filter_by(remito_id=remito_id).order_by(MovimientoStock.id)
    ]


def test_el_remito_marca_la_salida_y_la_recepcion(db, autor, con_stock, cd, local):
    remito = _envio(db, autor, con_stock, cd, local)
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
    )
    db.flush()
    assert _etapas(db, remito.id) == ["salida", "recepcion"]


def test_el_remito_cancelado_marca_la_vuelta(db, autor, con_stock, cd, local):
    remito = _envio(db, autor, con_stock, cd, local)
    servicio_remitos.cancelar(db, autor, LIBRE, remito.id, motivo="Se armó mal")
    db.flush()
    assert _etapas(db, remito.id) == ["salida", "vuelta"]


def test_el_historial_distingue_el_envio_de_la_recepcion(db, autor, con_stock, cd, local):
    from app.services import reportes_producto as servicio_historial

    remito = _envio(db, autor, con_stock, cd, local)
    servicio_remitos.despachar(db, autor, LIBRE, remito.id)
    servicio_remitos.confirmar_recepcion(
        db, autor, LIBRE, remito.id, numero_confirmacion=remito.numero, recibidos={}
    )
    db.flush()
    datos = servicio_historial.historial_producto(db, con_stock.producto_id)
    del_remito = [m for m in datos["movimientos"] if m["referencia"] == f"Remito {remito.numero}"]
    assert sorted(m["etapa"] for m in del_remito) == ["recepcion", "salida"]


def test_la_lista_de_remitos_trae_origen_y_destino(client, db, autor, con_stock, cd, local):
    """El celular mostraba "R-000037 · →": la plantilla tiene que usar r.origen / r.destino."""
    remito = _envio(db, autor, con_stock, cd, local)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": autor.username, "password": "Test1234!"})
    fila = next(
        r for r in client.get("/api/v1/remitos").json()["resultados"] if r["id"] == remito.id
    )
    assert fila["origen"]["nombre"] == cd.nombre and fila["destino"]["nombre"] == local.nombre

    import pathlib

    plantilla = (pathlib.Path(__file__).resolve().parents[1]
                 / "app/templates/pages/remitos/mobile/listado.html").read_text(encoding="utf-8")
    assert "r.origen?.nombre" in plantilla and "r.punto_venta_origen" not in plantilla
