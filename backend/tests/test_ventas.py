"""
Tests del módulo de ventas.

El foco está en las tres reglas que, si se rompen, cuestan plata:

  1. Los descuentos: de 5 en 5, con tope del 50% controlado SUMANDO y precio
     calculado ENCADENANDO.
  2. Las promociones: se cobran las más caras y quedan en $0 las más
     baratas de cada grupo COMPLETO.
  3. La confirmación: stock, puntos y señas se aplican juntos o no se aplica
     ninguno.

Lo cuarto es el aislamiento por dispositivo: una vendedora no ve ni toca
ventas de otro local.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.core.device_scope import DeviceScope
from app.core.permisos import ROL_CUENTA_MAESTRA, ROL_SUPERVISOR, ROL_VENDEDOR
from app.models.cliente import PuntoCliente, TipoPunto
from app.models.configuracion import ConfiguracionSistema
from app.models.dispositivo import Dispositivo
from app.models.promocion import TipoAlcance, TipoPromocion
from app.models.punto_de_venta import TipoPuntoVenta
from app.models.stock import MovimientoStock, TipoMovimiento
from app.models.venta import EstadoVenta
from app.services import categorias as servicio_categorias
from app.services import clientes as servicio_clientes
from app.services import configuracion as servicio_configuracion
from app.services import descuentos as servicio_descuentos
from app.services import medios_pago as servicio_medios
from app.services import productos as servicio_productos
from app.services import promociones as servicio_promociones
from app.services import proveedores as servicio_proveedores
from app.services import senas as servicio_senas
from app.services import stock as servicio_stock
from app.services import ventas as servicio
from app.services.roles import NoEncontrado, ReglaDeNegocio

LIBRE = DeviceScope(restringido=False)


# ============================================================================
# FIXTURES
# ============================================================================


@pytest.fixture
def autor(crear_usuario):
    return crear_usuario("admin", ROL_CUENTA_MAESTRA)


@pytest.fixture
def config(db, autor):
    """
    Redondeo de 1 peso: los tests de descuento comparan importes exactos, y
    con un múltiplo grande el redondeo taparía la cuenta que se quiere
    verificar. El de 100 tiene su propio test.
    """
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
def otro_local(crear_punto_de_venta):
    return crear_punto_de_venta("MPJ", "Paseo del Jockey", TipoPuntoVenta.LOCAL)


@pytest.fixture
def dispositivo(db, local):
    equipo = Dispositivo(punto_de_venta_id=local.id, activo=True, descripcion="Celu 1")
    db.add(equipo)
    db.flush()
    return equipo


@pytest.fixture
def catalogo(db, autor, config):
    """Categoría y proveedor con dólar a $1: así `precio_usd` es el precio final."""
    categoria = servicio_categorias.crear_categoria(db, autor, nombre="Plata")
    proveedor = servicio_proveedores.crear_proveedor(
        db, autor, nombre="Joyas del Sur", dolar_actual=Decimal("1")
    )
    return categoria, proveedor


@pytest.fixture
def crear_variante(db, autor, catalogo):
    """Fábrica de productos: devuelve la variante BASE, que es la que tiene stock."""
    categoria, proveedor = catalogo

    def _crear(descripcion: str, precio: str, descuento_producto: str = "0"):
        producto = servicio_productos.crear_producto(
            db, autor,
            categoria_id=categoria.id,
            proveedor_id=proveedor.id,
            precio_usd=Decimal(precio),
            descripcion=descripcion,
        )
        producto.descuento_producto = Decimal(descuento_producto)
        db.flush()
        return producto.variantes[0]

    return _crear


@pytest.fixture
def con_stock(db, autor, local):
    """Deja unidades en el local, ingresadas como corresponde: con movimiento."""

    def _cargar(variante, cantidad: int):
        servicio_stock.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=variante.id,
            cantidad=cantidad,
            punto_venta_destino_id=local.id,
        )

    return _cargar


@pytest.fixture
def efectivo(db):
    """
    El medio que siembra la migración 0024, no uno nuevo: sin al menos un
    medio de pago no se puede confirmar ninguna venta el día que se instala,
    así que el seed lo trae y crear otro "Efectivo" choca contra el UNIQUE.
    """
    return next(m for m in servicio_medios.listar_medios(db) if m.nombre == "Efectivo")


@pytest.fixture
def medio_sena(db):
    """El medio marcado `es_sena`, que también viene del seed."""
    return servicio_medios.medio_de_sena(db)


@pytest.fixture
def dejar_sena(db, autor, local, efectivo, asegurar_turno):
    """
    Registra una seña en efectivo. Abre el turno del local la primera vez:
    sin turno no hay caja donde recibir la plata.
    """

    def _dejar(cliente, monto: str):
        asegurar_turno(local.id, autor.id)
        return servicio_senas.registrar_sena(
            db, autor, cliente_id=cliente.id, monto=Decimal(monto),
            punto_de_venta_id=local.id, medio_de_pago_id=efectivo.id,
        )

    return _dejar


@pytest.fixture
def venta(db, autor, dispositivo, asegurar_turno):
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    return servicio.iniciar_venta(db, autor, dispositivo, LIBRE)


@pytest.fixture
def cliente(db, autor):
    return servicio_clientes.crear_cliente(
        db, autor, apellido="Carballo", nombre="Leandra", email="leandra@prueba.com", dni="39059158"
    )


def _cobrar_todo(db, autor, venta, medio):
    """Registra un único pago que cubre la venta entera."""
    a_cobrar = sum((Decimal(i.precio_final) for i in venta.items), Decimal("0"))
    return servicio.registrar_pagos(
        db, autor, venta, [{"medio_de_pago_id": medio.id, "monto": a_cobrar}]
    )


# ============================================================================
# DESCUENTOS
# ============================================================================


def test_porcentaje_fuera_de_la_lista_se_rechaza(db):
    """De 5 en 5 y hasta 50: la lista es la interfaz, no un campo libre."""
    for valido in (5, 25, 50):
        assert servicio_descuentos.validar_porcentaje(db, valido) == Decimal(valido)

    for invalido in (7, 12.5, 55, 0, -10):
        with pytest.raises(ReglaDeNegocio):
            servicio_descuentos.validar_porcentaje(db, invalido)


def test_el_tope_se_controla_sumando_no_encadenando(db):
    """
    30% + 30% da 60% sumado y 51% encadenado.

    Es EL test del tope: si se controlara encadenando, ese caso pasaría por
    debajo del límite de 50 y el cliente se llevaría el producto a menos de
    la mitad.
    """
    with pytest.raises(ReglaDeNegocio, match="60%"):
        servicio_descuentos.validar_tope(db, Decimal("30"), Decimal("30"))

    # Encadenado, ese mismo par descuenta 51%: más que el tope.
    efectivo = servicio_descuentos.calcular_descuento_total(Decimal("30"), Decimal("30"))
    assert efectivo == Decimal("51.00")

    # Justo en el tope sí pasa.
    servicio_descuentos.validar_tope(db, Decimal("20"), Decimal("30"))


def test_el_precio_se_calcula_encadenando():
    """20% y 30% sobre $10.000 dan $5.600, no $5.000 (que sería sumar)."""
    assert servicio_descuentos.aplicar_descuentos(
        Decimal("10000"), Decimal("20"), Decimal("30"), Decimal("1")
    ) == Decimal("5600")


def test_el_redondeo_del_descuento_va_hacia_abajo():
    """
    El precio de lista redondea hacia arriba y el descontado hacia abajo.

    Los dos por el mismo motivo: el redondeo no puede jugar en contra de
    quien está del otro lado. $9.999 al 10% da 8.999,1 y con múltiplo 100
    queda en 8.900 — si fuera hacia arriba, el 10% prometido sería 9,99%.
    """
    assert servicio_descuentos.aplicar_descuentos(
        Decimal("9999"), Decimal("0"), Decimal("10"), Decimal("100")
    ) == Decimal("8900")


def test_el_descuento_nunca_deja_el_precio_en_cero(db):
    """
    Con múltiplo 100, un producto de $80 al 50% daría $40 y el FLOOR lo
    dejaría en $0. Regalarlo no es lo que pidió nadie.
    """
    resultado = servicio_descuentos.aplicar_descuentos(
        Decimal("80"), Decimal("0"), Decimal("50"), Decimal("100")
    )
    assert resultado > 0


def test_descuento_en_venta_respeta_motivo_y_tope(db, autor, venta, crear_variante):
    """El motivo es obligatorio y el tope suma el descuento propio del producto."""
    motivo = servicio_descuentos.crear_motivo(
        db, autor, nombre="Aniversario", porcentaje_sugerido=Decimal("20")
    )
    # El producto ya trae 40% propio: con 20% más suman 60% y no entra.
    variante = crear_variante("Anillo", "10000", descuento_producto="40")
    item, _ = servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="60%"):
        servicio.aplicar_descuento_item(
            db, autor, venta, item.id, motivo_id=motivo.id, porcentaje=Decimal("20")
        )

    # Con 10% suman 50%: justo el tope.
    servicio.aplicar_descuento_item(
        db, autor, venta, item.id, motivo_id=motivo.id, porcentaje=Decimal("10")
    )
    # Encadenado: 10000 × 0,60 × 0,90 = 5400.
    assert Decimal(item.precio_final) == Decimal("5400")


def test_porcentaje_modificado_queda_registrado(db, autor, venta, crear_variante):
    """
    Si la vendedora se aparta del sugerido, queda el rastro.

    No la bloquea —el caso "hoy hacemos 30 en vez de 20" es real— pero el
    reporte de descuentos tiene que poder distinguirlo.
    """
    motivo = servicio_descuentos.crear_motivo(
        db, autor, nombre="Empleada", porcentaje_sugerido=Decimal("20")
    )
    variante = crear_variante("Cadena", "10000")
    item, _ = servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    servicio.aplicar_descuento_item(
        db, autor, venta, item.id, motivo_id=motivo.id, porcentaje=Decimal("20")
    )
    assert item.porcentaje_modificado is False

    servicio.aplicar_descuento_item(
        db, autor, venta, item.id, motivo_id=motivo.id, porcentaje=Decimal("30")
    )
    assert item.porcentaje_modificado is True


def test_motivo_nuevo_es_seleccionable_por_vendedor_y_se_puede_sacar(db, autor):
    motivo = servicio_descuentos.crear_motivo(db, autor, nombre="Gerencia")
    assert motivo.seleccionable_por_vendedor is True

    servicio_descuentos.editar_motivo(db, autor, motivo.id, seleccionable_por_vendedor=False)
    assert motivo.seleccionable_por_vendedor is False
    assert servicio_descuentos.listar_motivos(db, seleccionable_por_vendedor=False) == [motivo]
    assert motivo not in servicio_descuentos.listar_motivos(db, seleccionable_por_vendedor=True)


def test_un_vendedor_no_aplica_un_motivo_no_seleccionable(
    db, autor, venta, crear_variante, crear_usuario
):
    """Ocultarlo de la lista no alcanza: la API se puede llamar sin la pantalla."""
    motivo = servicio_descuentos.crear_motivo(
        db, autor, nombre="Gerencia", porcentaje_sugerido=Decimal("20"),
        seleccionable_por_vendedor=False,
    )
    variante = crear_variante("Anillo", "10000")
    item, _ = servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    vendedora = crear_usuario("vende", ROL_VENDEDOR)
    with pytest.raises(ReglaDeNegocio, match="no lo puede elegir un vendedor"):
        servicio.aplicar_descuento_item(db, vendedora, venta, item.id, motivo_id=motivo.id)

    supervisora = crear_usuario("super", ROL_SUPERVISOR)
    servicio.aplicar_descuento_item(db, supervisora, venta, item.id, motivo_id=motivo.id)
    assert item.motivo_descuento_id == motivo.id


def test_la_lista_del_porcentaje_oculta_al_vendedor_los_no_seleccionables(
    client, db, autor, crear_usuario, dar_permiso, roles
):
    servicio_descuentos.crear_motivo(db, autor, nombre="Aniversario")
    servicio_descuentos.crear_motivo(
        db, autor, nombre="Gerencia", seleccionable_por_vendedor=False
    )
    crear_usuario("vende", ROL_VENDEDOR)
    crear_usuario("super", ROL_SUPERVISOR)
    for rol in (ROL_VENDEDOR, ROL_SUPERVISOR):
        dar_permiso(rol_id=roles[rol].id, modulo="ventas", ver=True)
    db.commit()

    def nombres(usuario):
        client.post("/api/v1/auth/login", json={"username": usuario, "password": "Test1234!"})
        motivos = client.get("/api/v1/ventas/opciones-descuento").json()["motivos"]
        return {m["nombre"] for m in motivos}

    del_vendedor = nombres("vende")
    assert "Aniversario" in del_vendedor and "Gerencia" not in del_vendedor
    client.cookies.clear()
    assert {"Aniversario", "Gerencia"} <= nombres("super")


def test_motivo_sin_sugerido_obliga_a_elegir(db, autor, venta, crear_variante):
    motivo = servicio_descuentos.crear_motivo(db, autor, nombre="Liquidación")
    variante = crear_variante("Pulsera", "5000")
    item, _ = servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="porcentaje sugerido"):
        servicio.aplicar_descuento_item(
            db, autor, venta, item.id, motivo_id=motivo.id, porcentaje=None
        )


# ============================================================================
# PROMOCIONES
# ============================================================================


def _promo(db, autor, categoria, tipo, nombre="Promo"):
    return servicio_promociones.crear_promocion(
        db, autor,
        nombre=nombre,
        tipo=tipo,
        alcances=[{"tipo_alcance": TipoAlcance.CATEGORIA, "referencia_id": categoria.id}],
    )


def test_dos_x_uno_deja_en_cero_las_mas_baratas(
    db, autor, venta, crear_variante, catalogo
):
    """
    Cinco productos con un 2x1: dos grupos completos, dos unidades gratis, y
    las gratis son las MÁS BARATAS.

    Los grupos se arman de más caro a más barato: [100, 90] y [80, 70],
    y sobra el de 60, que no completa ninguno y se cobra entero. Se regalan
    90 y 70 — nunca 100, que es la más cara de su grupo.
    """
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.DOS_X_UNO, "2x1 Plata")

    for precio in ("100", "90", "80", "70", "60"):
        variante = crear_variante(f"Anillo {precio}", precio)
        servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    gratis = sorted(Decimal(i.precio_unitario) for i in venta.items if i.en_promocion)
    assert gratis == [Decimal("70"), Decimal("90")]
    # 100 + 80 + 60 = 240.
    assert Decimal(venta.total) == Decimal("240")


def test_tres_x_dos_cobra_dos_por_grupo(db, autor, venta, crear_variante, catalogo):
    """
    Siete productos con un 3x2: dos grupos completos, dos unidades gratis.

    Con [100, 90, 80, 70, 60, 50, 40] se regalan 80 y 50: la más barata de
    cada grupo de tres. Sobra uno, que se cobra entero.
    """
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.TRES_X_DOS, "3x2 Acero")

    for precio in ("100", "90", "80", "70", "60", "50", "40"):
        variante = crear_variante(f"Dije {precio}", precio)
        servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    gratis = sorted(Decimal(i.precio_unitario) for i in venta.items if i.en_promocion)
    assert gratis == [Decimal("50"), Decimal("80")]
    # 100 + 90 + 70 + 60 + 40 = 360: se cobran dos por grupo más el sobrante.
    assert Decimal(venta.total) == Decimal("360")


def test_grupo_incompleto_se_cobra_entero(db, autor, venta, crear_variante, catalogo):
    """Un solo producto con un 2x1 activo no regala nada."""
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.DOS_X_UNO)

    variante = crear_variante("Anillo solo", "1000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    assert venta.promocion_id is None
    assert Decimal(venta.total) == Decimal("1000")


def test_promocion_bloquea_descuento_en_el_item(
    db, autor, venta, crear_variante, catalogo
):
    """Promoción y descuento sobre la misma unidad serían dos beneficios."""
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.DOS_X_UNO)
    motivo = servicio_descuentos.crear_motivo(
        db, autor, nombre="Aniversario", porcentaje_sugerido=Decimal("10")
    )

    for precio in ("1000", "800"):
        variante = crear_variante(f"Aro {precio}", precio)
        servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    regalado = next(i for i in venta.items if i.en_promocion)
    with pytest.raises(ReglaDeNegocio, match="promoción"):
        servicio.aplicar_descuento_item(
            db, autor, venta, regalado.id, motivo_id=motivo.id, porcentaje=Decimal("10")
        )


def _motivo10(db, autor):
    return servicio_descuentos.crear_motivo(
        db, autor, nombre="Aniversario", porcentaje_sugerido=Decimal("10")
    )


def _cargar(db, autor, venta, crear_variante, precios, nombre="Aro"):
    for precio in precios:
        variante = crear_variante(f"{nombre} {precio}", precio)
        servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    return sorted(venta.items, key=lambda i: -Decimal(i.precio_unitario))


def test_descontar_la_unidad_paga_de_un_2x1_avisa_y_no_toca_la_venta(
    db, autor, venta, crear_variante, catalogo
):
    """
    En el 2x1 solo la unidad gratis queda `en_promocion`: la paga se podía
    descontar y el grupo se rompía sin aviso — el cliente pagaba más.
    """
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.DOS_X_UNO, "2x1 Plata")
    motivo = _motivo10(db, autor)
    cara, barata = _cargar(db, autor, venta, crear_variante, ("38000", "18000"))
    assert Decimal(venta.total) == Decimal("38000")

    with pytest.raises(servicio.PerderiaPromocion) as aviso:
        servicio.aplicar_descuento_item(db, autor, venta, cara.id, motivo_id=motivo.id)

    assert aviso.value.se_pierde is True
    assert aviso.value.promocion == "2x1 Plata"
    assert aviso.value.total_actual == Decimal("38000")
    assert aviso.value.total_nuevo > Decimal("38000")
    # La venta quedó como estaba: promoción, precios y total.
    db.refresh(venta)
    assert venta.promocion_id is not None
    assert Decimal(venta.total) == Decimal("38000")
    assert Decimal(cara.descuento_item) == 0
    assert barata.en_promocion is True


def test_confirmado_el_descuento_se_aplica_y_la_promocion_cae(
    db, autor, venta, crear_variante, catalogo
):
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.DOS_X_UNO)
    motivo = _motivo10(db, autor)
    cara, _ = _cargar(db, autor, venta, crear_variante, ("38000", "18000"))

    servicio.aplicar_descuento_item(
        db, autor, venta, cara.id, motivo_id=motivo.id, confirmar_cambio_promocion=True
    )

    assert venta.promocion_id is None
    assert Decimal(cara.descuento_item) == Decimal("10")
    assert Decimal(venta.total) == Decimal("34200") + Decimal("18000")


def test_avisa_aunque_la_promocion_siga_con_menos_unidades(
    db, autor, venta, crear_variante, catalogo
):
    """Cuatro productos en un 2x1: descontar uno pago deja un solo grupo."""
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.DOS_X_UNO)
    motivo = _motivo10(db, autor)
    items = _cargar(db, autor, venta, crear_variante, ("100", "90", "80", "70"))

    with pytest.raises(servicio.PerderiaPromocion) as aviso:
        servicio.aplicar_descuento_item(db, autor, venta, items[0].id, motivo_id=motivo.id)
    assert aviso.value.se_pierde is False


def test_el_3x2_tambien_avisa(db, autor, venta, crear_variante, catalogo):
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.TRES_X_DOS)
    motivo = _motivo10(db, autor)
    items = _cargar(db, autor, venta, crear_variante, ("100", "90", "80"), "Dije")

    with pytest.raises(servicio.PerderiaPromocion):
        servicio.aplicar_descuento_item(db, autor, venta, items[0].id, motivo_id=motivo.id)


def test_un_descuento_que_no_toca_la_promocion_no_avisa(
    db, autor, venta, crear_variante, catalogo
):
    """Tres productos en un 2x1: el más barato sobra, no completa ningún grupo, y
    descontarlo no cambia la promoción."""
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.DOS_X_UNO)
    motivo = _motivo10(db, autor)
    items = _cargar(db, autor, venta, crear_variante, ("100", "90", "60"))

    servicio.aplicar_descuento_item(db, autor, venta, items[-1].id, motivo_id=motivo.id)
    assert Decimal(items[-1].descuento_item) == Decimal("10")
    assert venta.promocion_id is not None


def test_sin_promocion_el_descuento_no_avisa(db, autor, venta, crear_variante):
    motivo = _motivo10(db, autor)
    (item,) = _cargar(db, autor, venta, crear_variante, ("1000",))

    servicio.aplicar_descuento_item(db, autor, venta, item.id, motivo_id=motivo.id)
    assert Decimal(venta.total) == Decimal("900")


def test_en_una_promocion_de_porcentaje_el_item_alcanzado_sigue_bloqueado(
    db, autor, venta, crear_variante, catalogo
):
    categoria, _ = catalogo
    servicio_promociones.crear_promocion(
        db, autor, nombre="20% Plata", tipo=TipoPromocion.PORCENTAJE,
        porcentaje_descuento=Decimal("20"),
        alcances=[{"tipo_alcance": TipoAlcance.CATEGORIA, "referencia_id": categoria.id}],
    )
    motivo = _motivo10(db, autor)
    (item,) = _cargar(db, autor, venta, crear_variante, ("1000",))
    assert item.en_promocion is True

    with pytest.raises(ReglaDeNegocio, match="ya está en una promoción"):
        servicio.aplicar_descuento_item(db, autor, venta, item.id, motivo_id=motivo.id)


def test_api_el_descuento_que_rompe_la_promocion_da_409_estructurado(
    client, db, crear_usuario, dar_permiso, roles, local, equipo_en, crear_variante,
    asegurar_turno, catalogo,
):
    from app.core.permisos import Recurso

    categoria, _ = catalogo
    admin = crear_usuario("jefa", ROL_CUENTA_MAESTRA)
    _promo(db, admin, categoria, TipoPromocion.DOS_X_UNO, "2x1 Plata")
    motivo = _motivo10(db, admin)
    asegurar_turno(local.id, admin.id)
    variantes = [crear_variante(f"Aro {p}", p) for p in ("38000", "18000")]
    db.commit()

    client.cookies.set("device_uuid", equipo_en(local))
    client.post("/api/v1/auth/login", json={"username": "jefa", "password": "Test1234!"})
    venta_id = client.post("/api/v1/ventas", json={"variante_id": variantes[0].id}).json()["venta"]["id"]
    datos = client.post(
        f"/api/v1/ventas/{venta_id}/items", json={"variante_id": variantes[1].id}
    ).json()["venta"]
    cara = next(i for i in datos["items"] if Decimal(i["precio_lista"]) == Decimal("38000"))

    pedido = {"item_id": cara["id"], "motivo_id": motivo.id}
    resp = client.post(f"/api/v1/ventas/{venta_id}/descuento", json=pedido)
    assert resp.status_code == 409
    detalle = resp.json()["detail"]
    assert detalle["codigo"] == "cambia_promocion"
    assert detalle["se_pierde"] is True
    assert Decimal(detalle["total_actual"]) == Decimal("38000")

    resp = client.post(
        f"/api/v1/ventas/{venta_id}/descuento",
        json={**pedido, "confirmar_cambio_promocion": True},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["promocion"] is None


def test_quitar_un_item_recalcula_la_promocion(
    db, autor, venta, crear_variante, catalogo
):
    """
    Sacar un producto del carrito no puede dejar regalado uno que ya no
    completa ningún grupo. Es lo que garantiza el reset de `_recalcular`.
    """
    categoria, _ = catalogo
    _promo(db, autor, categoria, TipoPromocion.DOS_X_UNO)

    ids = []
    for precio in ("1000", "800"):
        variante = crear_variante(f"Aro {precio}", precio)
        item, _ = servicio.agregar_item(db, autor, venta, variante_id=variante.id)
        ids.append(item.id)

    assert Decimal(venta.total) == Decimal("1000")

    servicio.quitar_item(db, autor, venta, ids[0])
    assert not any(i.en_promocion for i in venta.items)
    assert Decimal(venta.total) == Decimal("800")


# ============================================================================
# STOCK EN CERO
# ============================================================================


def test_stock_cero_avisa_pero_no_bloquea(db, autor, venta, crear_variante):
    """
    La vendedora tiene el producto en la mano: el que está mal es el sistema.

    Frenar la venta ahí significaría no vender algo que está sobre el
    mostrador, así que el aviso viaja como dato, no como error.
    """
    variante = crear_variante("Anillo fantasma", "1000")
    item, aviso = servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    assert item is not None
    assert aviso is not None and "controlá bien el código" in aviso


def test_confirmar_sin_stock_deja_la_cantidad_en_negativo(
    db, autor, venta, crear_variante, efectivo, local
):
    """
    El negativo es la señal de que ese artículo necesita una auditoría de
    inventario. Lo que NO puede pasar es que la venta no se registre.
    """
    variante = crear_variante("Anillo fantasma", "1000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)
    servicio.confirmar_venta(db, autor, venta, LIBRE)

    assert venta.estado == EstadoVenta.CONFIRMADA
    assert servicio_stock.cantidad_en(db, variante.id, local.id) == -1


def test_el_faltante_sigue_bloqueando_a_los_demas_movimientos(
    db, autor, crear_variante, local
):
    """
    La excepción es SOLO de la venta: un remito no puede mandar mercadería
    que no está.
    """
    variante = crear_variante("Anillo", "1000")
    with pytest.raises(ReglaDeNegocio, match="stock suficiente"):
        servicio_stock.aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.BAJA,
            variante_id=variante.id,
            cantidad=1,
            punto_venta_origen_id=local.id,
        )


# ============================================================================
# COBRO
# ============================================================================


def test_recargo_solo_sobre_la_parte_financiada(
    db, autor, venta, crear_variante, con_stock, efectivo
):
    """
    Mitad efectivo y mitad tarjeta al 20%: el recargo es de la mitad
    financiada, no del total.

    Es el error caro del módulo: cobrado sobre el total serían $2.000 de
    interés en vez de $1.000.
    """
    tarjeta = servicio_medios.crear_medio(db, autor, nombre="Visa", soporta_cuotas=True)
    plan = servicio_medios.crear_plan(
        db, autor, tarjeta.id,
        cuotas=6, recargo_cliente=Decimal("20"), costo_medio=Decimal("8"),
    )

    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    servicio.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": efectivo.id, "monto": Decimal("5000")},
        {"medio_de_pago_id": tarjeta.id, "monto": Decimal("5000"),
         "plan_cuotas_id": plan.id},
    ])

    assert Decimal(venta.recargo_total) == Decimal("1000")
    assert Decimal(venta.total) == Decimal("11000")


def test_el_resumen_trae_el_subtotal_con_descuento_sin_el_recargo(
    db, autor, venta, crear_variante, con_stock, efectivo
):
    """
    La fila del Resumen de Ventas Netas separa lo vendido (lista menos
    descuento) del recargo por cuotas: subtotal + recargo = importe final.
    """
    from app.schemas.ventas import VentaResumen

    tarjeta = servicio_medios.crear_medio(db, autor, nombre="Visa", soporta_cuotas=True)
    plan = servicio_medios.crear_plan(
        db, autor, tarjeta.id,
        cuotas=6, recargo_cliente=Decimal("20"), costo_medio=Decimal("0"),
    )
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": tarjeta.id, "monto": Decimal("10000"),
         "plan_cuotas_id": plan.id},
    ])

    fila = VentaResumen.model_validate(venta).model_dump()
    assert fila["subtotal_con_descuento"] == Decimal("10000")
    assert fila["recargo_total"] == Decimal("2000")
    assert fila["total"] == fila["subtotal_con_descuento"] + fila["recargo_total"]


def test_costo_medio_no_toca_lo_que_paga_el_cliente(
    db, autor, venta, crear_variante, efectivo
):
    """
    `costo_medio` es lo que cobra la terminal y solo va a reportes.

    Un plan con 0% de recargo y 8% de costo se cobra sin un peso de más.
    """
    tarjeta = servicio_medios.crear_medio(db, autor, nombre="Maestro", soporta_cuotas=True)
    plan = servicio_medios.crear_plan(
        db, autor, tarjeta.id,
        cuotas=1, recargo_cliente=Decimal("0"), costo_medio=Decimal("8"),
    )

    variante = crear_variante("Anillo", "10000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": tarjeta.id, "monto": Decimal("10000"),
         "plan_cuotas_id": plan.id},
    ])

    assert Decimal(venta.recargo_total) == Decimal("0")
    assert Decimal(venta.total) == Decimal("10000")


def test_plan_por_debajo_del_monto_minimo_no_se_ofrece(db, autor):
    """La vendedora solo ve los planes que el monto habilita."""
    tarjeta = servicio_medios.crear_medio(db, autor, nombre="Visa", soporta_cuotas=True)
    servicio_medios.crear_plan(
        db, autor, tarjeta.id,
        cuotas=12, recargo_cliente=Decimal("30"), costo_medio=Decimal("0"),
        monto_minimo=Decimal("50000"),
    )

    assert servicio_medios.planes_disponibles(db, tarjeta.id, Decimal("10000")) == []
    assert len(servicio_medios.planes_disponibles(db, tarjeta.id, Decimal("50000"))) == 1


def _medio_con_plan(db, autor, nombre="Go Cuotas", **plan):
    medio = servicio_medios.crear_medio(db, autor, nombre=nombre, soporta_cuotas=True)
    datos = {"cuotas": 3, "recargo_cliente": Decimal("10"), "costo_medio": Decimal("0"), **plan}
    return medio, servicio_medios.crear_plan(db, autor, medio.id, **datos)


def test_un_medio_con_planes_no_se_cobra_sin_elegir_uno(
    db, autor, venta, crear_variante
):
    """Con planes cargados no hay "un pago" sin plan: la API lo rechaza."""
    medio, plan = _medio_con_plan(db, autor)
    variante = crear_variante("Anillo", "10000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="Elegí el plan de cuotas de 'Go Cuotas'"):
        servicio.registrar_pagos(db, autor, venta, [
            {"medio_de_pago_id": medio.id, "monto": Decimal("10000")},
        ])

    servicio.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": medio.id, "monto": Decimal("10000"), "plan_cuotas_id": plan.id},
    ])
    assert Decimal(venta.recargo_total) == Decimal("1000")


def test_un_medio_sin_planes_para_ese_monto_no_sirve(db, autor, venta, crear_variante):
    """Tiene planes, pero todos piden más: con ese medio no se cobra este monto."""
    medio, _ = _medio_con_plan(db, autor, monto_minimo=Decimal("50000"))
    variante = crear_variante("Anillo", "10000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="no tiene planes de cuotas para un pago de"):
        servicio.registrar_pagos(db, autor, venta, [
            {"medio_de_pago_id": medio.id, "monto": Decimal("10000")},
        ])


def test_con_los_planes_inactivos_el_medio_se_cobra_sin_plan(
    db, autor, venta, crear_variante
):
    medio, plan = _medio_con_plan(db, autor)
    plan.activo = False
    db.flush()
    variante = crear_variante("Anillo", "10000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    servicio.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": medio.id, "monto": Decimal("10000")},
    ])
    assert Decimal(venta.recargo_total) == Decimal("0")


def test_los_medios_para_cobrar_dicen_si_requieren_plan(db, autor, efectivo):
    from app.api.v1.ventas import medios_disponibles_response

    medio, plan = _medio_con_plan(db, autor)
    filas = {
        f.id: f for f in medios_disponibles_response(
            servicio_medios.medios_para_cobrar(db, Decimal("10000"))
        )
    }
    assert filas[medio.id].requiere_plan is True
    assert [p.id for p in filas[medio.id].planes] == [plan.id]
    assert filas[efectivo.id].requiere_plan is False


def test_motivo_habilita_cuotas_sin_interes_por_debajo_del_minimo(db, autor):
    """
    Los planes SIN INTERÉS se ofrecen igual si el motivo lo habilita.

    Solo los sin interés: un motivo de descuento no puede habilitar un plan
    que le sale más caro al cliente.
    """
    tarjeta = servicio_medios.crear_medio(db, autor, nombre="Visa", soporta_cuotas=True)
    sin_interes = servicio_medios.crear_plan(
        db, autor, tarjeta.id,
        cuotas=3, recargo_cliente=Decimal("0"), costo_medio=Decimal("5"),
        monto_minimo=Decimal("90000"),
    )
    servicio_medios.crear_plan(
        db, autor, tarjeta.id,
        cuotas=12, recargo_cliente=Decimal("30"), costo_medio=Decimal("0"),
        monto_minimo=Decimal("90000"),
    )

    disponibles = servicio_medios.planes_disponibles(
        db, tarjeta.id, Decimal("10000"), habilita_sin_interes=True
    )
    assert [p.id for p in disponibles] == [sin_interes.id]


def test_los_pagos_tienen_que_cubrir_el_total(db, autor, venta, crear_variante, efectivo):
    variante = crear_variante("Anillo", "10000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="coincidir"):
        servicio.registrar_pagos(db, autor, venta, [
            {"medio_de_pago_id": efectivo.id, "monto": Decimal("9000")},
        ])


def test_no_se_admiten_mas_de_dos_medios(db, autor, venta, crear_variante, efectivo):
    variante = crear_variante("Anillo", "3000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="hasta 2"):
        servicio.registrar_pagos(db, autor, venta, [
            {"medio_de_pago_id": efectivo.id, "monto": Decimal("1000")},
            {"medio_de_pago_id": efectivo.id, "monto": Decimal("1000")},
            {"medio_de_pago_id": efectivo.id, "monto": Decimal("1000")},
        ])


# ============================================================================
# CONFIRMACIÓN
# ============================================================================


def test_confirmar_descuenta_stock_y_genera_codigo(
    db, autor, venta, crear_variante, con_stock, efectivo, local
):
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)

    servicio.confirmar_venta(db, autor, venta, LIBRE)

    assert venta.estado == EstadoVenta.CONFIRMADA
    assert servicio_stock.cantidad_en(db, variante.id, local.id) == 3

    assert venta.codigo_cambio is not None
    assert len(venta.codigo_cambio) == 4
    # Sin caracteres que se confundan al leer una letra escrita a mano.
    assert not set(venta.codigo_cambio) & set("IO01")

    # Un movimiento de 2, no dos de 1: el movimiento describe lo que salió.
    movimiento = db.query(MovimientoStock).filter_by(referencia_venta_id=venta.id).one()
    assert movimiento.tipo == TipoMovimiento.VENTA
    assert movimiento.cantidad == 2


def test_confirmar_suma_puntos_al_cliente(
    db, autor, venta, crear_variante, con_stock, efectivo, cliente
):
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)
    _cobrar_todo(db, autor, venta, efectivo)

    servicio.confirmar_venta(db, autor, venta, LIBRE)

    esperados = servicio_clientes.puntos_por_venta(db, venta.total)
    assert venta.puntos_acumulados == esperados
    assert servicio_clientes.saldo_puntos(db, cliente.id) == esperados


def test_los_puntos_no_cuentan_el_recargo_por_cuotas(
    db, autor, venta, crear_variante, con_stock, cliente
):
    """$10.000 en 6 cuotas al 20% se cobran $12.000, pero suman los puntos de $10.000."""
    tarjeta = servicio_medios.crear_medio(db, autor, nombre="Visa", soporta_cuotas=True)
    plan = servicio_medios.crear_plan(
        db, autor, tarjeta.id,
        cuotas=6, recargo_cliente=Decimal("20"), costo_medio=Decimal("0"),
    )
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)
    servicio.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": tarjeta.id, "monto": Decimal("10000"),
         "plan_cuotas_id": plan.id},
    ])

    servicio.confirmar_venta(db, autor, venta, LIBRE)

    assert Decimal(venta.total) == Decimal("12000")
    esperados = servicio_clientes.puntos_por_venta(db, Decimal("10000"))
    assert esperados < servicio_clientes.puntos_por_venta(db, Decimal("12000"))
    assert venta.puntos_acumulados == esperados
    assert servicio_clientes.saldo_puntos(db, cliente.id) == esperados


def test_venta_sin_cliente_se_completa(
    db, autor, venta, crear_variante, con_stock, efectivo
):
    """El caso normal del mostrador: nadie se identifica."""
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)

    servicio.confirmar_venta(db, autor, venta, LIBRE)

    assert venta.estado == EstadoVenta.CONFIRMADA
    assert venta.cliente_id is None
    assert venta.puntos_acumulados == 0


def test_confirmar_es_atomico(db, autor, venta, crear_variante, con_stock, efectivo, local):
    """
    Si algo falla a mitad de la confirmación, no queda NADA aplicado.

    Se fuerza el fallo con un código de cambio imposible de generar. Sin
    atomicidad, el stock quedaría descontado por una venta que nunca se
    cerró.
    """
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)

    antes = servicio_stock.cantidad_en(db, variante.id, local.id)

    def _explota(_db):
        raise ReglaDeNegocio("falla simulada al generar el código de cambio")

    original = servicio.generar_codigo_cambio
    servicio.generar_codigo_cambio = _explota
    # Un SAVEPOINT y no `db.rollback()`: el rollback llano se llevaría puesta
    # la transacción del test entera —con el producto y el local que armaron
    # el escenario— y el assert de abajo no tendría contra qué comparar. El
    # savepoint deshace exactamente lo que hizo la confirmación, que es lo
    # que se quiere medir.
    punto = db.begin_nested()
    try:
        with pytest.raises(ReglaDeNegocio):
            servicio.confirmar_venta(db, autor, venta, LIBRE)
    finally:
        punto.rollback()
        servicio.generar_codigo_cambio = original

    assert servicio_stock.cantidad_en(db, variante.id, local.id) == antes
    assert venta.estado == EstadoVenta.EN_CURSO


def test_no_se_confirma_una_venta_sin_productos(db, autor, venta):
    with pytest.raises(ReglaDeNegocio, match="sin productos"):
        servicio.confirmar_venta(db, autor, venta, LIBRE)


def test_no_se_confirma_sin_medios_de_pago(db, autor, venta, crear_variante, con_stock):
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="medios de pago"):
        servicio.confirmar_venta(db, autor, venta, LIBRE)


def test_una_venta_confirmada_no_se_modifica(
    db, autor, venta, crear_variante, con_stock, efectivo
):
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)
    servicio.confirmar_venta(db, autor, venta, LIBRE)

    with pytest.raises(ReglaDeNegocio, match="confirmada"):
        servicio.agregar_item(db, autor, venta, variante_id=variante.id)


# ============================================================================
# SEÑAS
# ============================================================================


def test_sena_cubre_parte_y_el_resto_va_a_otro_medio(
    db, autor, venta, crear_variante, con_stock, efectivo, cliente, dejar_sena
):
    """
    Si la seña no alcanza, el sistema la aplica entera y los medios cubren
    el resto. La vendedora no reparte montos: solo dice "usar la seña".
    """
    sena = dejar_sena(cliente, "4000")

    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)

    servicio.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": efectivo.id, "monto": Decimal("6000")},
    ], usar_sena=True)
    pago_sena = next(p for p in venta.pagos if p.sena_id == sena.id)
    assert pago_sena.monto == Decimal("4000")

    servicio.confirmar_venta(db, autor, venta, LIBRE)

    assert Decimal(sena.saldo) == Decimal("0")
    # Sin saldo deja de ofrecerse, pero sigue explicando la venta.
    assert sena.activo is False
    assert servicio_senas.senas_disponibles(db, cliente.id) == []


def test_la_sena_se_usa_entera_y_la_diferencia_se_pierde(
    db, autor, venta, crear_variante, con_stock, cliente, dejar_sena
):
    """Seña de $10.000 y compra de $8.000: cubre todo y los $2.000 se pierden."""
    sena = dejar_sena(cliente, "10000")

    variante = crear_variante("Anillo", "8000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)

    # Sin otros medios: la seña cubre la venta entera.
    servicio.registrar_pagos(db, autor, venta, [], usar_sena=True)
    [pago] = venta.pagos
    assert (pago.monto, pago.sena_consumido) == (Decimal("8000"), Decimal("10000"))

    servicio.confirmar_venta(db, autor, venta, LIBRE)
    assert Decimal(sena.saldo) == Decimal("0")
    assert Decimal(venta.total) == Decimal("8000")


def test_sin_usar_la_sena_no_se_toca(
    db, autor, venta, crear_variante, con_stock, efectivo, cliente, dejar_sena
):
    sena = dejar_sena(cliente, "4000")
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)

    _cobrar_todo(db, autor, venta, efectivo)
    servicio.confirmar_venta(db, autor, venta, LIBRE)

    assert Decimal(sena.saldo) == Decimal("4000")
    assert sena.activo is True


def test_la_sena_no_se_elige_como_medio_de_pago(
    db, autor, venta, crear_variante, cliente, medio_sena, dejar_sena
):
    """Solo entra con `usar_sena`: así nadie puede usar "un poco" de una seña."""
    dejar_sena(cliente, "5000")
    variante = crear_variante("Anillo", "5000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)

    with pytest.raises(ReglaDeNegocio, match="usar seña"):
        servicio.registrar_pagos(db, autor, venta, [
            {"medio_de_pago_id": medio_sena.id, "monto": Decimal("5000")},
        ])


def test_usar_sena_exige_cliente_en_la_venta(db, autor, venta, crear_variante):
    variante = crear_variante("Anillo", "5000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="asociar el cliente"):
        servicio.registrar_pagos(db, autor, venta, [], usar_sena=True)


def test_la_sena_vencida_no_se_ofrece_ni_se_usa(
    db, autor, venta, crear_variante, cliente, dejar_sena
):
    sena = dejar_sena(cliente, "5000")
    sena.vence_el = servicio_senas.hoy() - timedelta(days=1)
    db.flush()

    assert servicio_senas.senas_disponibles(db, cliente.id) == []
    variante = crear_variante("Anillo", "5000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)
    with pytest.raises(ReglaDeNegocio, match="seña vigente"):
        servicio.registrar_pagos(db, autor, venta, [], usar_sena=True)


# ============================================================================
# ANULACIÓN
# ============================================================================


def test_anular_revierte_stock_puntos_y_sena(
    db, autor, venta, crear_variante, con_stock, efectivo, cliente, local, dejar_sena
):
    """
    Las tres reversiones en la misma transacción.

    Devolver el stock sin sacar los puntos dejaría al cliente con puntos de
    una compra que no existió.
    """
    sena = dejar_sena(cliente, "4000")

    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)
    servicio.registrar_pagos(db, autor, venta, [
        {"medio_de_pago_id": efectivo.id, "monto": Decimal("6000")},
    ], usar_sena=True)
    servicio.confirmar_venta(db, autor, venta, LIBRE)

    assert servicio_stock.cantidad_en(db, variante.id, local.id) == 4
    puntos_sumados = servicio_clientes.saldo_puntos(db, cliente.id)
    assert puntos_sumados > 0

    servicio.anular_venta(db, autor, venta, motivo="Se arrepintió")

    assert venta.estado == EstadoVenta.ANULADA
    assert servicio_stock.cantidad_en(db, variante.id, local.id) == 5
    assert servicio_clientes.saldo_puntos(db, cliente.id) == 0
    assert Decimal(sena.saldo) == Decimal("4000")
    assert sena.activo is True

    # Los importes NO se tocan: la venta ocurrió y la caja de ese día tiene
    # que poder explicarse.
    assert Decimal(venta.total) == Decimal("10000")


def test_los_puntos_se_revierten_con_un_ajuste_no_borrando(
    db, autor, venta, crear_variante, con_stock, efectivo, cliente
):
    """
    `puntos_cliente` es append-only: el historial muestra que se sumaron y
    que se sacaron, no que nunca se sumaron.
    """
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    servicio.asociar_cliente(db, autor, venta, cliente.id)
    _cobrar_todo(db, autor, venta, efectivo)
    servicio.confirmar_venta(db, autor, venta, LIBRE)
    servicio.anular_venta(db, autor, venta)

    movimientos = servicio_clientes.historial_puntos(db, cliente.id)
    tipos = sorted(m.tipo for m in movimientos)
    assert tipos == [TipoPunto.ACUMULACION, TipoPunto.AJUSTE]


def test_solo_se_anulan_las_confirmadas(db, autor, venta, crear_variante):
    variante = crear_variante("Anillo", "10000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)

    with pytest.raises(ReglaDeNegocio, match="solo se anulan"):
        servicio.anular_venta(db, autor, venta)


def test_puntos_cliente_es_inmutable_en_la_base(db, autor, cliente):
    """
    La garantía vive en la base, no en el código: un UPDATE directo tiene
    que fallar aunque alguien evite el service.
    """
    from sqlalchemy.exc import DatabaseError

    movimiento = servicio_clientes.registrar_movimiento_puntos(
        db, autor, cliente_id=cliente.id, tipo=TipoPunto.ACUMULACION, cantidad=10
    )
    db.flush()

    with pytest.raises(DatabaseError):
        db.execute(
            PuntoCliente.__table__.update()
            .where(PuntoCliente.id == movimiento.id)
            .values(cantidad=9999)
        )
    db.rollback()


# ============================================================================
# CÓDIGO DE CAMBIO Y AISLAMIENTO
# ============================================================================


def test_el_codigo_de_cambio_encuentra_la_venta(
    db, autor, venta, crear_variante, con_stock, efectivo
):
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)
    servicio.confirmar_venta(db, autor, venta, LIBRE)

    # Insensible a mayúsculas: se copia de un papel escrito a mano.
    encontrada = servicio.por_codigo_cambio(db, venta.codigo_cambio.lower())
    assert encontrada.id == venta.id

    with pytest.raises(NoEncontrado):
        servicio.por_codigo_cambio(db, "NOEXISTE")


def test_una_vendedora_no_ve_ventas_de_otro_local(
    db, autor, venta, otro_local, crear_variante
):
    ajeno = DeviceScope(restringido=True, punto_de_venta_id=otro_local.id)

    with pytest.raises(Exception) as error:
        servicio.obtener_venta(db, venta.id, ajeno)
    assert "403" in str(error.value) or "local asignado" in str(error.value)


def test_iniciar_dos_veces_devuelve_la_misma_venta(db, autor, dispositivo, asegurar_turno):
    """
    Dos ventas `en_curso` de la misma vendedora significan que una quedó
    huérfana, con productos que nadie va a cobrar.
    """
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    primera = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    segunda = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    assert primera.id == segunda.id


def test_venta_en_curso_alimenta_el_banner(db, autor, dispositivo, local, asegurar_turno):
    assert servicio.venta_en_curso(db, autor.id, local.id) is None
    asegurar_turno(local.id, autor.id)

    abierta = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    assert servicio.venta_en_curso(db, autor.id, local.id).id == abierta.id


def test_sin_turno_abierto_no_se_inicia_una_venta(db, autor, dispositivo):
    """Sin turno no hay caja donde entre la plata: no se vende."""
    with pytest.raises(ReglaDeNegocio, match="turno"):
        servicio.iniciar_venta(db, autor, dispositivo, LIBRE)


def test_con_el_turno_cerrado_no_se_confirma_la_venta_en_curso(
    db, autor, venta, crear_variante, con_stock, efectivo, asegurar_turno
):
    """
    Una venta que quedó abierta cuando se cerró el turno tampoco se cobra:
    la plata no tendría turno al que sumarse.
    """
    from app.models.turno import EstadoTurno

    variante = crear_variante("Anillo", "1000")
    con_stock(variante, 1)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)

    asegurar_turno(venta.punto_de_venta_id, autor.id).estado = EstadoTurno.CERRADO
    db.flush()

    with pytest.raises(ReglaDeNegocio, match="turno"):
        servicio.confirmar_venta(db, autor, venta, LIBRE)


# ============================================================================
# API: PERMISOS Y AISLAMIENTO POR DISPOSITIVO
# ============================================================================
#
# Los tests de arriba prueban las reglas de negocio contra los services. Estos
# prueban la otra mitad: que la API no deje entrar por la puerta de al lado.
# Un service impecable con un endpoint sin `requiere_permiso` no protege nada.


@pytest.fixture
def equipo_en(db):
    """Registra un dispositivo activo en un local y devuelve su UUID."""

    def _crear(punto):
        equipo = Dispositivo(
            punto_de_venta_id=punto.id, activo=True, descripcion=f"Caja {punto.codigo}"
        )
        db.add(equipo)
        db.flush()
        return str(equipo.uuid)

    return _crear


def test_una_vendedora_no_toca_ventas_de_otro_local(
    client, db, crear_usuario, dar_permiso, roles, local, otro_local, equipo_en,
    autor, dispositivo, venta, crear_variante
):
    """
    El aislamiento por dispositivo, verificado end-to-end.

    La venta existe en Patio Olmos; la vendedora está parada en Paseo del
    Jockey. Cambiar un id a mano en la URL tiene que dar 403, no la venta.
    """
    variante = crear_variante("Anillo", "10000")
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    db.commit()

    crear_usuario("vende", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo="ventas", ver=True, crear=True)
    db.commit()

    client.cookies.set("device_uuid", equipo_en(otro_local))
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    assert client.get(f"/api/v1/ventas/{venta.id}").status_code == 403

    # Y su listado no la incluye: no es que la esconda de a una, es que el
    # filtro por local se aplica a la consulta entera.
    resp = client.get("/api/v1/ventas")
    assert resp.status_code == 200
    assert resp.json()["total"] == 0


def test_anular_exige_el_permiso_de_anulacion(
    client, db, crear_usuario, dar_permiso, roles, autor, venta, crear_variante,
    con_stock, efectivo
):
    """
    Vender y anular son dos permisos distintos. Una vendedora con acceso
    total al módulo de ventas sigue sin poder anular: `venta.anular` se
    asigna aparte, y es lo que reserva la operación a Supervisor y Dueño.
    """
    variante = crear_variante("Anillo", "10000")
    con_stock(variante, 5)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)
    servicio.confirmar_venta(db, autor, venta, LIBRE)
    db.commit()

    crear_usuario("vende", ROL_VENDEDOR)
    dar_permiso(
        rol_id=roles[ROL_VENDEDOR].id, modulo="ventas",
        ver=True, crear=True, editar=True, eliminar=True,
    )
    db.commit()

    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})
    resp = client.patch(f"/api/v1/ventas/{venta.id}/anular", json={"motivo": "prueba"})
    assert resp.status_code == 403


def test_el_descuento_exige_su_propio_permiso(
    client, db, crear_usuario, dar_permiso, roles, autor, venta, crear_variante
):
    """
    Descontar es una decisión comercial y no viene con el permiso de vender:
    `venta.descuento` se asigna aparte.
    """
    variante = crear_variante("Anillo", "10000")
    item, _ = servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    motivo = servicio_descuentos.crear_motivo(
        db, autor, nombre="Aniversario", porcentaje_sugerido=Decimal("10")
    )
    db.commit()

    crear_usuario("vende", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo="ventas", ver=True, crear=True)
    db.commit()

    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})
    resp = client.post(
        f"/api/v1/ventas/{venta.id}/descuento",
        json={"item_id": item.id, "motivo_id": motivo.id, "porcentaje": 10},
    )
    assert resp.status_code == 403


def test_los_porcentajes_validos_los_sirve_la_api(
    client, db, crear_usuario, dar_permiso, roles
):
    """
    La lista sale del backend, de la MISMA configuración que valida. Si la
    pantalla la tuviera escrita, terminaría ofreciendo un valor que la API
    rechaza y el error aparecería recién al guardar.
    """
    crear_usuario("vende", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo="ventas", ver=True)
    db.commit()

    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})
    datos = client.get("/api/v1/ventas/opciones-descuento").json()

    assert datos["porcentajes"] == servicio_configuracion.porcentajes_descuento(db)
    assert Decimal(datos["tope"]) == servicio_configuracion.tope_descuento_venta(db)


def test_el_aviso_de_stock_viaja_en_el_cuerpo_y_no_como_error(
    client, db, crear_usuario, dar_permiso, roles, local, equipo_en, crear_variante,
    asegurar_turno,
):
    """
    Sin stock, agregar al carrito devuelve 201 con un aviso — no un 4xx.

    Es la diferencia entre avisar y bloquear, y es la que decide si se vende
    o no algo que está sobre el mostrador.
    """
    variante = crear_variante("Anillo fantasma", "10000")
    db.commit()

    vendedora = crear_usuario("vende", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo="ventas", ver=True, crear=True)
    asegurar_turno(local.id, vendedora.id)
    db.commit()

    client.cookies.set("device_uuid", equipo_en(local))
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    # La venta nace con el primer producto: el aviso viaja en esa misma
    # respuesta, y también en la de los productos siguientes.
    resp = client.post("/api/v1/ventas", json={"variante_id": variante.id})
    assert resp.status_code == 201
    assert resp.json()["aviso"] is not None
    assert len(resp.json()["venta"]["items"]) == 1

    venta_id = resp.json()["venta"]["id"]
    resp = client.post(
        f"/api/v1/ventas/{venta_id}/items", json={"variante_id": variante.id}
    )
    assert resp.status_code == 201
    assert resp.json()["aviso"] is not None
    assert len(resp.json()["venta"]["items"]) == 2


def test_una_venta_sin_productos_no_existe(
    client, db, crear_usuario, dar_permiso, roles, local, equipo_en, crear_variante,
    asegurar_turno,
):
    """
    La venta nace con el primer producto y muere con el último: sin
    productos no hay venta, ni aviso de "venta sin concluir" en el home.
    """
    from app.models.auditoria import Auditoria
    from app.models.venta import Venta

    variante = crear_variante("Anillo", "1000")
    vendedora = crear_usuario("vende", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo="ventas", ver=True, crear=True)
    asegurar_turno(local.id, vendedora.id)
    db.commit()

    client.cookies.set("device_uuid", equipo_en(local))
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    # Sin producto no se abre nada.
    assert client.post("/api/v1/ventas", json={}).status_code == 422
    # Un código que no existe tampoco deja una venta vacía.
    assert client.post("/api/v1/ventas", json={"codigo": "NOEXISTE"}).status_code == 404
    assert client.get("/api/v1/ventas/en-curso").json()["venta"] is None

    # Con el primer producto, la venta existe y el home la avisa.
    venta = client.post("/api/v1/ventas", json={"variante_id": variante.id}).json()["venta"]
    assert client.get("/api/v1/ventas/en-curso").json()["venta"]["id"] == venta["id"]

    # Quitar el último producto la descarta.
    item_id = venta["items"][0]["id"]
    resp = client.delete(f"/api/v1/ventas/{venta['id']}/items/{item_id}")
    assert resp.status_code == 200
    assert resp.json() is None
    assert client.get("/api/v1/ventas/en-curso").json()["venta"] is None
    assert db.get(Venta, venta["id"]) is None
    assert db.query(Auditoria).filter_by(
        accion="venta.descartar", entidad_id=venta["id"]
    ).count() == 1


def test_el_recurso_de_promociones_no_abre_los_medios_de_pago(
    client, db, crear_usuario, dar_permiso, roles
):
    """
    El recurso `configuracion.promociones` existe para partir en dos lo que
    de otro modo sería un solo permiso.

    Sin él, habilitar al Supervisor a administrar promociones le abriría
    también los medios de pago y los motivos de descuento, que son de la
    Cuenta Maestra: ahí se define lo que se le cobra al cliente por
    financiar.

    El permiso se otorga acá a mano y no se toma del seed: en la base de
    tests los roles los crea una fixture DESPUÉS de correr las migraciones,
    así que el INSERT de la 0024 no encuentra a quién dárselo. Lo que este
    test verifica es la regla, que es lo que puede romperse al tocar código.
    """
    from app.core.permisos import ROL_SUPERVISOR

    crear_usuario("supervisora", ROL_SUPERVISOR)
    dar_permiso(
        rol_id=roles[ROL_SUPERVISOR].id,
        modulo="configuracion",
        recurso="configuracion.promociones",
        ver=True, crear=True, editar=True,
    )
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "supervisora", "password": "Test1234!"})

    assert client.get("/api/v1/configuracion/promociones").status_code == 200
    assert client.get("/api/v1/configuracion/medios-de-pago").status_code == 403
    assert client.get("/api/v1/configuracion/motivos-descuento").status_code == 403


def test_el_permiso_general_de_configuracion_no_llega_a_las_promociones(
    client, db, crear_usuario, dar_permiso, roles
):
    """
    Cada recurso lo decide su propia casilla (migración 0058): el permiso
    general de Configuración abre los medios de pago, pero las promociones
    piden la casilla "Promociones". Al Dueño la migración se la dejó puesta.
    """
    from app.core.permisos import ROL_DUENO, Recurso

    crear_usuario("duenio", ROL_DUENO)
    rol = roles[ROL_DUENO].id
    dar_permiso(rol_id=rol, modulo="configuracion", ver=True, crear=True, editar=True)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "duenio", "password": "Test1234!"})

    assert client.get("/api/v1/configuracion/medios-de-pago").status_code == 200
    assert client.get("/api/v1/configuracion/promociones").status_code == 403

    dar_permiso(
        rol_id=rol, modulo="configuracion", recurso=Recurso.PROMOCIONES, ver=True, editar=True,
    )
    db.commit()
    assert client.get("/api/v1/configuracion/promociones").status_code == 200


# ============================================================================
# REPORTE: ANÁLISIS DE VENTAS POR PRODUCTO
# ============================================================================


def _venta_confirmada(db, autor, dispositivo, crear_variante, efectivo, variante, hace_dias=0):
    """Una venta CONFIRMADA de una unidad, con `created_at` corrido a mano."""
    from datetime import timedelta

    from app.core.utils import ahora_db

    venta = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio.agregar_item(db, autor, venta, variante_id=variante.id)
    _cobrar_todo(db, autor, venta, efectivo)
    servicio.confirmar_venta(db, autor, venta, LIBRE)
    venta.created_at = ahora_db() - timedelta(days=hace_dias)
    db.flush()
    return venta


def test_analisis_por_producto_toma_confirmadas_de_los_ultimos_90_dias(
    db, autor, dispositivo, crear_variante, con_stock, efectivo, local, asegurar_turno
):
    """
    Solo entran variantes con una venta CONFIRMADA en los últimos 90 días.
    "Primera venta" es sobre TODO el historial, no solo esa ventana: una
    venta de hace 120 días no cuenta para aparecer, pero si la variante ya
    entró por otra más reciente, esa venta vieja pasa a ser la primera.
    """
    asegurar_turno(local.id, autor.id)
    vendida = crear_variante("Anillo plata", "1000")
    con_stock(vendida, 10)
    nunca_reciente = crear_variante("Cadena vieja", "1000")
    con_stock(nunca_reciente, 10)

    # Dentro de los 90 días: una a los 10 días (cuenta para 30 y 90) y otra
    # a los 60 (cuenta solo para 90). Más una de hace 120 días: no cuenta
    # para ninguna ventana, pero sigue siendo la primera venta histórica.
    primera = _venta_confirmada(
        db, autor, dispositivo, crear_variante, efectivo, vendida, hace_dias=120
    )
    _venta_confirmada(db, autor, dispositivo, crear_variante, efectivo, vendida, hace_dias=60)
    ultima = _venta_confirmada(
        db, autor, dispositivo, crear_variante, efectivo, vendida, hace_dias=10
    )

    # Anulada: no es una venta real. Va ANTES que la "en curso" — si no,
    # `iniciar_venta` devolvería esa misma venta pendiente en vez de crear
    # una nueva (mismo autor y dispositivo).
    a_anular = _venta_confirmada(
        db, autor, dispositivo, crear_variante, efectivo, vendida, hace_dias=5
    )
    servicio.anular_venta(db, autor, a_anular)

    # En curso: tampoco es una venta real (todavía no pasó nada). Queda
    # sin confirmar a propósito, así que va última.
    en_curso = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio.agregar_item(db, autor, en_curso, variante_id=vendida.id)

    # Esta variante solo vendió hace 120 días: no aparece en el reporte.
    _venta_confirmada(
        db, autor, dispositivo, crear_variante, efectivo, nunca_reciente, hace_dias=120
    )
    db.flush()

    resultados, total = servicio.analisis_por_producto(db, pagina=1, tamano=50)

    assert total == 1
    fila = resultados[0]
    assert fila["variante_id"] == vendida.id
    assert fila["cantidad_30_dias"] == 1
    assert fila["cantidad_90_dias"] == 2
    assert fila["fecha_primera_venta"] == primera.created_at
    assert fila["fecha_ultima_venta"] == ultima.created_at


def test_analisis_productos_no_choca_con_el_detalle_de_venta(client, crear_usuario):
    """
    `/ventas/analisis-productos` tiene que estar declarado ANTES de
    `/ventas/{venta_id}` en el router: si no, FastAPI intenta leer
    "analisis-productos" como el id de una venta y devuelve 422 en vez de
    correr el reporte. Bug real que llegó a pasar (ver comentario en el
    endpoint, `api/v1/ventas.py`).
    """
    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get("/api/v1/ventas/analisis-productos")

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert "resultados" in cuerpo
    assert "opciones_locales" in cuerpo


# ============================================================================
# REPORTE: RESUMEN POR PUNTO DE VENTA
# ============================================================================


def test_resumen_por_punto_de_venta_solo_cuenta_confirmadas(
    db, autor, dispositivo, local, otro_local, crear_variante, con_stock, efectivo,
    asegurar_turno,
):
    """
    Una fila por local con su total, y el porcentaje cobrado con cada medio
    de pago — solo de ventas CONFIRMADAS. Una anulada y una en curso en el
    mismo local no entran ni al total ni al denominador del porcentaje.
    """
    from app.services import medios_pago as servicio_medios

    tarjeta = servicio_medios.crear_medio(db, autor, nombre="Visa", soporta_cuotas=False)

    otro_dispositivo = Dispositivo(
        punto_de_venta_id=otro_local.id, activo=True, descripcion="Caja 2"
    )
    db.add(otro_dispositivo)
    db.flush()
    for punto in (local, otro_local):
        asegurar_turno(punto.id, autor.id)

    vendida = crear_variante("Anillo plata", "1000")
    con_stock(vendida, 10)
    servicio_stock.aplicar_movimiento(
        db, autor,
        tipo=TipoMovimiento.INGRESO_PROVEEDOR,
        variante_id=vendida.id,
        cantidad=10,
        punto_venta_destino_id=otro_local.id,
    )

    # Local 1: una venta confirmada en efectivo.
    venta1 = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio.agregar_item(db, autor, venta1, variante_id=vendida.id)
    _cobrar_todo(db, autor, venta1, efectivo)
    servicio.confirmar_venta(db, autor, venta1, LIBRE)

    # Local 1: una venta anulada y otra en curso, ninguna debe contar.
    a_anular = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio.agregar_item(db, autor, a_anular, variante_id=vendida.id)
    _cobrar_todo(db, autor, a_anular, efectivo)
    servicio.confirmar_venta(db, autor, a_anular, LIBRE)
    servicio.anular_venta(db, autor, a_anular)

    en_curso = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio.agregar_item(db, autor, en_curso, variante_id=vendida.id)

    # Local 2: una venta confirmada con tarjeta.
    scope_otro = DeviceScope(restringido=True, punto_de_venta_id=otro_local.id)
    venta2 = servicio.iniciar_venta(db, autor, otro_dispositivo, scope_otro)
    servicio.agregar_item(db, autor, venta2, variante_id=vendida.id)
    servicio.registrar_pagos(
        db, autor, venta2,
        [{"medio_de_pago_id": tarjeta.id, "monto": venta2.items[0].precio_final}],
    )
    servicio.confirmar_venta(db, autor, venta2, scope_otro)
    db.flush()

    filas, columnas_medios = servicio.resumen_por_punto_de_venta(db)

    assert columnas_medios == ["Efectivo", "Visa"]
    assert len(filas) == 2

    por_local = {f["punto_de_venta_id"]: f for f in filas}
    fila_local = por_local[local.id]
    fila_otro = por_local[otro_local.id]

    assert fila_local["total"] == venta1.total
    assert fila_local["porcentajes"]["Efectivo"] == Decimal("100")
    assert fila_local["porcentajes"]["Visa"] == Decimal("0")

    assert fila_otro["total"] == venta2.total
    assert fila_otro["porcentajes"]["Visa"] == Decimal("100")
    assert fila_otro["porcentajes"]["Efectivo"] == Decimal("0")


def test_resumen_por_punto_no_choca_con_el_detalle_de_venta(client, crear_usuario):
    """
    Mismo bug que `analisis-productos`: `/ventas/resumen-por-punto` tiene que
    estar declarado ANTES de `/ventas/{venta_id}`, o FastAPI intenta leer
    "resumen-por-punto" como un id numérico y devuelve 422.
    """
    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get("/api/v1/ventas/resumen-por-punto")

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert "filas" in cuerpo
    assert "columnas_medios" in cuerpo


# ============================================================================
# REPORTE: RESUMEN DIARIO CONSOLIDADO
# ============================================================================


def test_resumen_diario_consolidado_un_turno_por_fila(
    db, autor, dispositivo, local, otro_local, crear_variante, con_stock, efectivo
):
    """
    Una fila por turno del día (no una por local): un turno sin ninguna
    venta aparece igual, en 0 — es justo lo que hay que poder controlar al
    cerrar caja. Un turno de otro día no entra, aunque sea del mismo local.
    """
    from datetime import timedelta

    from app.core.utils import ahora_db
    from app.models.turno import EstadoTurno, Turno
    from app.services import turnos as servicio_turnos

    vendida = crear_variante("Anillo plata", "1000")
    con_stock(vendida, 10)

    ahora = ahora_db()
    hoy = ahora.date()

    # Local 1: turno de hoy, todavía abierto, con una venta confirmada.
    turno_hoy = servicio_turnos.abrir_turno(
        punto_de_venta_id=local.id, usuario_id=autor.id,
        efectivo_apertura=Decimal("0"), notas=None, db=db,
    )
    venta = servicio.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio.agregar_item(db, autor, venta, variante_id=vendida.id)
    _cobrar_todo(db, autor, venta, efectivo)
    servicio.confirmar_venta(db, autor, venta, LIBRE)

    # Local 2: turno de hoy YA CERRADO, sin ninguna venta.
    turno_sin_ventas = Turno(
        punto_de_venta_id=otro_local.id,
        estado=EstadoTurno.CERRADO,
        efectivo_apertura=Decimal("0"),
        usuario_apertura_id=autor.id,
        usuario_cierre_id=autor.id,
        fecha_apertura=ahora,
        fecha_cierre=ahora,
    )
    db.add(turno_sin_ventas)

    # Local 1: turno de AYER — no tiene que entrar al filtrar por hoy.
    db.add(Turno(
        punto_de_venta_id=local.id,
        estado=EstadoTurno.CERRADO,
        efectivo_apertura=Decimal("0"),
        usuario_apertura_id=autor.id,
        usuario_cierre_id=autor.id,
        fecha_apertura=ahora - timedelta(days=1),
        fecha_cierre=ahora - timedelta(days=1) + timedelta(hours=8),
    ))
    db.flush()

    filas = servicio.resumen_diario_consolidado(db, fecha=hoy)

    assert len(filas) == 2
    por_local = {f["punto_de_venta_id"]: f for f in filas}

    fila_local = por_local[local.id]
    assert fila_local["turno_id"] == turno_hoy.id
    assert fila_local["cantidad_ventas"] == 1
    assert fila_local["total"] == venta.total
    assert fila_local["fecha_cierre"] is None

    fila_otro = por_local[otro_local.id]
    assert fila_otro["turno_id"] == turno_sin_ventas.id
    assert fila_otro["cantidad_ventas"] == 0
    assert fila_otro["total"] == Decimal("0")

    # Filtrado por local: solo esa fila.
    solo_local = servicio.resumen_diario_consolidado(db, fecha=hoy, punto_de_venta_id=local.id)
    assert len(solo_local) == 1
    assert solo_local[0]["punto_de_venta_id"] == local.id


def test_resumen_diario_no_choca_con_el_detalle_de_venta(client, crear_usuario):
    """
    Mismo bug que `analisis-productos` y `resumen-por-punto`:
    `/ventas/resumen-diario` tiene que estar declarado ANTES de
    `/ventas/{venta_id}`, o FastAPI intenta leer "resumen-diario" como un
    id numérico y devuelve 422.
    """
    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    resp = client.get("/api/v1/ventas/resumen-diario")

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert "filas" in cuerpo
    assert "opciones_locales" in cuerpo
