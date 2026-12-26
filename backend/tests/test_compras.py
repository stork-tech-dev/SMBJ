"""
Tests del módulo de compras a proveedores.

Cubre el flujo completo: iniciar borrador → agregar ítems → cerrar (con
actualización de stock y precios), detección del cambio de precio >30%,
y los borradores: varios por usuario, cada uno atado a su proveedor.
"""

from decimal import Decimal

import pytest

from app.core.permisos import ROL_CUENTA_MAESTRA, ROL_DISTRIBUCION
from app.models.compra import EstadoCompra
from app.models.configuracion import ConfiguracionSistema
from app.models.punto_de_venta import TipoPuntoVenta
from app.models.stock import Stock, TipoMovimiento
from app.services import categorias as servicio_categorias
from app.services import compras as servicio
from app.services import productos as servicio_productos
from app.services import proveedores as servicio_proveedores
from app.services import stock as servicio_stock
from app.services.roles import ReglaDeNegocio


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def autor(crear_usuario):
    return crear_usuario("admin", ROL_CUENTA_MAESTRA)


@pytest.fixture
def otro_usuario(crear_usuario):
    return crear_usuario("operador", ROL_DISTRIBUCION)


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
    return crear_punto_de_venta("CD", "Centro de Distribución", TipoPuntoVenta.CD)


@pytest.fixture
def proveedor(db, autor):
    return servicio_proveedores.crear_proveedor(
        db, autor, nombre="Proveedor Test", dolar_actual=Decimal("1000"),
    )


@pytest.fixture
def variante(db, autor, config, proveedor):
    """Un producto con su variante BASE."""
    categoria = servicio_categorias.crear_categoria(db, autor, nombre="Joyas")
    producto = servicio_productos.crear_producto(
        db, autor,
        categoria_id=categoria.id,
        proveedor_id=proveedor.id,
        precio_usd=Decimal("10"),
        descripcion="Anillo plata",
    )
    db.flush()
    return producto.variantes[0]


# ---------------------------------------------------------------------------
# Iniciar compra
# ---------------------------------------------------------------------------

def test_iniciar_compra_crea_borrador(db, autor, proveedor, cd, config):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    assert compra.estado == EstadoCompra.BORRADOR
    assert compra.proveedor_id == proveedor.id
    assert compra.punto_de_venta_id == cd.id


@pytest.fixture
def otro_proveedor(db, autor):
    return servicio_proveedores.crear_proveedor(
        db, autor, nombre="Otro Proveedor", dolar_actual=Decimal("1000"),
    )


def test_iniciar_compra_crea_otro_borrador(db, autor, proveedor, otro_proveedor, cd, config):
    """
    "Nuevo ingreso" siempre empieza una compra de cero: aunque ya haya un
    borrador, se crea otro, con el proveedor que se eligió ahora.
    """
    primera = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    segunda = servicio.iniciar_compra(
        db, autor, proveedor_id=otro_proveedor.id, punto_de_venta_id=cd.id,
    )
    assert primera.id != segunda.id
    assert (primera.proveedor_id, segunda.proveedor_id) == (proveedor.id, otro_proveedor.id)
    assert primera.estado == segunda.estado == EstadoCompra.BORRADOR


def test_listar_borradores_trae_solo_los_del_usuario_sin_cerrar(
    db, autor, otro_usuario, proveedor, otro_proveedor, cd, variante, config
):
    """Los borradores del usuario, el más reciente primero; ni los de otro ni las cerradas."""
    from datetime import timedelta

    from app.core.utils import ahora_db

    vieja = servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id)
    vieja.fecha_carga = ahora_db() - timedelta(hours=2)
    nueva = servicio.iniciar_compra(db, autor, proveedor_id=otro_proveedor.id, punto_de_venta_id=cd.id)
    cerrada = servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id)
    servicio.agregar_item(
        db, autor, compra_id=cerrada.id, variante_id=variante.id,
        cantidad=1, precio_usd=Decimal("10"),
    )
    servicio.cerrar_compra(db, autor, compra_id=cerrada.id)
    servicio.iniciar_compra(db, otro_usuario, proveedor_id=proveedor.id, punto_de_venta_id=cd.id)
    db.flush()

    assert [c.id for c in servicio.listar_borradores(db, autor.id)] == [nueva.id, vieja.id]


def test_no_se_carga_un_producto_de_otro_proveedor(
    db, autor, otro_proveedor, cd, variante, config
):
    """La compra es a un proveedor: un producto de otro se rechaza, aunque llegue por la API."""
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=otro_proveedor.id, punto_de_venta_id=cd.id,
    )
    with pytest.raises(ReglaDeNegocio, match="otro proveedor: la compra es a Otro Proveedor"):
        servicio.agregar_item(
            db, autor, compra_id=compra.id, variante_id=variante.id,
            cantidad=1, precio_usd=Decimal("10"),
        )


def test_api_borradores_devuelve_la_lista(client, db, autor, proveedor, otro_proveedor, cd, config):
    servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id)
    servicio.iniciar_compra(db, autor, proveedor_id=otro_proveedor.id, punto_de_venta_id=cd.id)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get("/api/v1/compras/borradores")
    assert resp.status_code == 200, resp.text
    assert sorted(c["proveedor"]["nombre"] for c in resp.json()) == ["Otro Proveedor", "Proveedor Test"]
    assert all(c["total_items"] == 0 for c in resp.json())


def test_otro_usuario_puede_tener_su_borrador(
    db, autor, otro_usuario, proveedor, cd, config
):
    c1 = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    c2 = servicio.iniciar_compra(
        db, otro_usuario, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    assert c1.id != c2.id


# ---------------------------------------------------------------------------
# Agregar ítems
# ---------------------------------------------------------------------------

def test_agregar_item(db, autor, proveedor, cd, variante, config):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    item, requiere = servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("10"),
    )
    assert item.cantidad == 5
    assert item.precio_usd_anterior == Decimal("10")
    assert item.precio_usd_nuevo == Decimal("10")
    assert not requiere


def test_agregar_una_variante_ya_cargada_se_rechaza(
    db, autor, proveedor, cd, variante, config
):
    """
    Una variante va una sola vez en la compra: la segunda se rechaza con un
    mensaje, y la línea que ya estaba queda como estaba (cantidad y precio).
    """
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    item, _ = servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=3, precio_usd=Decimal("12"),
    )
    with pytest.raises(ReglaDeNegocio, match="Este producto ya está cargado en la compra"):
        servicio.agregar_item(
            db, autor,
            compra_id=compra.id, variante_id=variante.id,
            cantidad=1, precio_usd=Decimal("10"),
        )
    db.refresh(item)
    assert (item.cantidad, item.precio_usd_nuevo) == (3, Decimal("12"))


def test_detecta_cambio_precio_mayor_30(
    db, autor, proveedor, cd, variante, config
):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    # Precio actual: 10. Nuevo: 15 (+50%)
    item, requiere = servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("15"),
    )
    assert requiere is True
    assert not item.precio_actualizado


def test_no_detecta_cambio_precio_menor_30(
    db, autor, proveedor, cd, variante, config
):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    # Precio actual: 10. Nuevo: 12 (+20%)
    item, requiere = servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("12"),
    )
    assert requiere is False
    assert item.precio_actualizado is True


# ---------------------------------------------------------------------------
# Confirmar precio
# ---------------------------------------------------------------------------

def test_confirmar_precio_acepta(db, autor, proveedor, cd, variante, config):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    item, _ = servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("15"),
    )
    item = servicio.confirmar_cambio_precio(
        db, autor, compra_item_id=item.id, confirmar=True,
    )
    assert item.precio_actualizado is True
    assert item.precio_usd_nuevo == Decimal("15")


def test_confirmar_precio_rechaza(db, autor, proveedor, cd, variante, config):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    item, _ = servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("15"),
    )
    item = servicio.confirmar_cambio_precio(
        db, autor, compra_item_id=item.id, confirmar=False,
    )
    assert item.precio_actualizado is False
    assert item.precio_usd_nuevo == Decimal("10")  # Volvió al anterior


# ---------------------------------------------------------------------------
# Cerrar compra
# ---------------------------------------------------------------------------

def test_cerrar_compra_actualiza_stock(
    db, autor, proveedor, cd, variante, config
):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=10, precio_usd=Decimal("10"),
    )
    servicio.cerrar_compra(db, autor, compra_id=compra.id)

    stock = db.query(Stock).filter_by(
        variante_id=variante.id, punto_de_venta_id=cd.id,
    ).first()
    assert stock is not None
    assert stock.cantidad == 10


def test_cerrar_compra_crea_movimientos_con_compra_id(
    db, autor, proveedor, cd, variante, config
):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=10, precio_usd=Decimal("10"),
    )
    servicio.cerrar_compra(db, autor, compra_id=compra.id)

    from app.models.stock import MovimientoStock
    mov = db.query(MovimientoStock).filter_by(compra_id=compra.id).all()
    assert len(mov) == 1
    assert mov[0].tipo == TipoMovimiento.INGRESO_PROVEEDOR
    assert mov[0].cantidad == 10


def test_cerrar_compra_actualiza_precios(
    db, autor, proveedor, cd, variante, config
):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    # Cambio de precio <= 30%, se marca automáticamente.
    servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("12"),
    )
    servicio.cerrar_compra(db, autor, compra_id=compra.id)

    db.refresh(variante)
    # La variante base refleja el nuevo precio.
    assert variante.precio_usd is None or variante.producto.precio_usd == Decimal("12")
    # El precio de venta se recalculó (12 * 1000 = 12000).
    assert variante.producto.precio_venta == Decimal("12000")


def test_cerrar_sin_items_falla(db, autor, proveedor, cd, config):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    with pytest.raises(ReglaDeNegocio, match="no tiene ítems"):
        servicio.cerrar_compra(db, autor, compra_id=compra.id)


def test_compra_cerrada_tiene_fecha_cierre(
    db, autor, proveedor, cd, variante, config
):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("10"),
    )
    compra = servicio.cerrar_compra(db, autor, compra_id=compra.id)
    assert compra.estado == EstadoCompra.CERRADA
    assert compra.fecha_cierre is not None


# ---------------------------------------------------------------------------
# Eliminar borrador
# ---------------------------------------------------------------------------

def test_eliminar_borrador(db, autor, proveedor, cd, config):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    servicio.eliminar_borrador(db, autor, compra_id=compra.id)
    db.refresh(compra)
    assert compra.estado == EstadoCompra.ELIMINADA


def test_no_se_puede_eliminar_cerrada(
    db, autor, proveedor, cd, variante, config
):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("10"),
    )
    servicio.cerrar_compra(db, autor, compra_id=compra.id)
    with pytest.raises(ReglaDeNegocio, match="borrador"):
        servicio.eliminar_borrador(db, autor, compra_id=compra.id)


def test_borrador_eliminado_permite_crear_otro(
    db, autor, proveedor, cd, config
):
    compra1 = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    servicio.eliminar_borrador(db, autor, compra_id=compra1.id)
    compra2 = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    assert compra2.id != compra1.id


# ---------------------------------------------------------------------------
# Modificar y quitar ítems
# ---------------------------------------------------------------------------

def test_modificar_cantidad(db, autor, proveedor, cd, variante, config):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    item, _ = servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("10"),
    )
    item, _ = servicio.modificar_item(
        db, autor, compra_id=compra.id, item_id=item.id, cantidad=8,
    )
    assert item.cantidad == 8


def test_quitar_item(db, autor, proveedor, cd, variante, config):
    compra = servicio.iniciar_compra(
        db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
    )
    item, _ = servicio.agregar_item(
        db, autor,
        compra_id=compra.id, variante_id=variante.id,
        cantidad=5, precio_usd=Decimal("10"),
    )
    servicio.quitar_item(db, autor, compra_id=compra.id, item_id=item.id)
    db.flush()
    compra = servicio.obtener_compra_completa(db, compra.id)
    assert len(compra.items) == 0


# ---------------------------------------------------------------------------
# Producto dado de baja
# ---------------------------------------------------------------------------

def test_un_producto_dado_de_baja_no_se_compra(client, db, autor, proveedor, cd, variante, config):
    from app.services.roles import ReglaDeNegocio

    compra = servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id)
    servicio_productos.cambiar_estado_producto(db, autor, variante.producto_id, activo=False)
    with pytest.raises(ReglaDeNegocio, match="está dado de baja: no se puede comprar"):
        servicio.agregar_item(
            db, autor, compra_id=compra.id, variante_id=variante.id,
            cantidad=1, precio_usd=Decimal("10"),
        )

    # La búsqueda de la compra (solo activos) no lo ofrece.
    filas, _ = servicio_productos.listar_variantes(db, busqueda="Anillo", activo=True)
    assert variante.id not in {v.id for v in filas}


# ---------------------------------------------------------------------------
# Datos raros: fecha futura, destino que no es el depósito, cantidad grande
# ---------------------------------------------------------------------------

from datetime import timedelta  # noqa: E402

from sqlalchemy import func as _func, select as _select  # noqa: E402

from app.core.utils import ahora_db  # noqa: E402
from app.models.compra import Compra  # noqa: E402


@pytest.fixture
def local(crear_punto_de_venta):
    return crear_punto_de_venta("MPO", "Patio Olmos", TipoPuntoVenta.LOCAL)


def _compras(db):
    return db.execute(_select(_func.count(Compra.id))).scalar_one()


def test_la_fecha_de_compra_no_puede_ser_futura(db, autor, proveedor, cd, config):
    hoy = ahora_db().date()
    with pytest.raises(ReglaDeNegocio, match="no puede ser futura"):
        servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
                                fecha_compra=hoy + timedelta(days=1))
    assert _compras(db) == 0
    for fecha in (hoy, hoy - timedelta(days=1)):
        servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id,
                                fecha_compra=fecha)


def test_un_destino_que_no_es_el_deposito_pide_confirmacion(db, autor, proveedor, cd, local, config):
    with pytest.raises(servicio.DatoAConfirmar) as exc:
        servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id, punto_de_venta_id=local.id)
    assert exc.value.codigo == "destino_no_deposito"
    assert str(exc.value) == "La mercadería va a entrar directo en Patio Olmos, ¿está bien?"
    assert _compras(db) == 0

    compra = servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id,
                                     punto_de_venta_id=local.id, confirmar_destino=True)
    assert compra.punto_de_venta_id == local.id


def test_mas_de_1000_unidades_pide_confirmacion(db, autor, proveedor, cd, variante, config):
    compra = servicio.iniciar_compra(db, autor, proveedor_id=proveedor.id, punto_de_venta_id=cd.id)
    with pytest.raises(servicio.DatoAConfirmar) as exc:
        servicio.agregar_item(db, autor, compra_id=compra.id, variante_id=variante.id,
                              cantidad=1001, precio_usd=Decimal("10"))
    assert exc.value.codigo == "cantidad_grande"
    assert "1.001 unidades de Anillo plata" in str(exc.value)

    item, _ = servicio.agregar_item(db, autor, compra_id=compra.id, variante_id=variante.id,
                                    cantidad=1000, precio_usd=Decimal("10"))  # 1.000 justas: no pregunta
    with pytest.raises(servicio.DatoAConfirmar, match="100.000 unidades"):
        servicio.modificar_item(db, autor, compra_id=compra.id, item_id=item.id, cantidad=100000)
    assert item.cantidad == 1000

    servicio.modificar_item(db, autor, compra_id=compra.id, item_id=item.id, cantidad=100000,
                            confirmar_cantidad=True)
    assert item.cantidad == 100000


def test_api_datos_raros_de_la_compra(client, db, autor, proveedor, cd, local, variante, config):
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})
    cuerpo = {"proveedor_id": proveedor.id, "punto_de_venta_id": local.id}

    resp = client.post("/api/v1/compras", json=cuerpo)
    assert resp.status_code == 409
    assert resp.json()["detail"]["codigo"] == "destino_no_deposito"
    assert resp.json()["detail"]["nombre"] == "Patio Olmos"

    futura = (ahora_db().date() + timedelta(days=400)).isoformat()
    resp = client.post("/api/v1/compras", json={**cuerpo, "confirmar_destino": True, "fecha_compra": futura})
    assert resp.status_code == 409
    assert resp.json()["detail"] == "La fecha de compra no puede ser futura"

    resp = client.post("/api/v1/compras", json={**cuerpo, "confirmar_destino": True})
    assert resp.status_code == 201, resp.text
    compra_id = resp.json()["id"]

    item = client.post(f"/api/v1/compras/{compra_id}/items",
                       json={"variante_id": variante.id, "cantidad": 1, "precio_usd": "10"}).json()
    url = f"/api/v1/compras/{compra_id}/items/{item['id']}"
    resp = client.put(url, json={"cantidad": 100000})
    assert resp.status_code == 409
    assert resp.json()["detail"]["codigo"] == "cantidad_grande"
    resp = client.put(url, json={"cantidad": 100000, "confirmar_cantidad": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["cantidad"] == 100000


def test_la_pantalla_de_la_compra_confirma_los_datos_raros(client, db, autor, config):
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})
    html = client.get("/compras/nueva").text
    assert ':max="hoy"' in html
    assert "confirmacionDato" in html
