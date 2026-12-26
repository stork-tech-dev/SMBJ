"""
Reglas de negocio de compras a proveedores.

El flujo es: iniciar borrador → agregar ítems → cerrar. Al cerrar se
actualizan el stock (vía `aplicar_movimiento`) y, opcionalmente, los precios
de las variantes cuyo precio cambió.

Un usuario puede tener varias compras en borrador: `iniciar_compra` siempre
arranca una nueva, y un borrador se retoma por su id ("Continuar compra"). Cada
compra queda atada al proveedor y al punto de venta con los que se inició, y
solo admite productos de ese proveedor.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.auditoria import registrar_auditoria
from app.core.utils import ahora_db
from app.models.compra import Compra, CompraItem, EstadoCompra
from app.models.producto import Variante
from app.models.proveedor import EstadoProveedor, Proveedor
from app.models.punto_de_venta import PuntoDeVenta, TipoPuntoVenta
from app.models.stock import TipoMovimiento
from app.models.usuario import Usuario
from app.services.productos import calcular_precio_venta, exigir_activo
from app.services.roles import NoEncontrado, ReglaDeNegocio
from app.services.stock import aplicar_movimiento

# Más de esta cantidad de unidades de un producto en una compra pide
# confirmación: casi siempre es un cero de más.
CANTIDAD_A_CONFIRMAR = 1000


class DatoAConfirmar(ReglaDeNegocio):
    """
    Un dato raro que se puede usar, pero hay que confirmarlo: el destino no
    es el depósito (`destino_no_deposito`) o la cantidad es muy grande
    (`cantidad_grande`). El mensaje es la pregunta para la pantalla; no se
    guardó nada. Se repite con el flag de confirmación.
    """

    def __init__(self, codigo: str, mensaje: str, **datos):
        super().__init__(mensaje)
        self.codigo = codigo
        self.datos = datos


def _exigir_confirmacion_cantidad(variante: Variante, cantidad: int, confirmar: bool) -> None:
    if cantidad > CANTIDAD_A_CONFIRMAR and not confirmar:
        unidades = f"{cantidad:,}".replace(",", ".")
        raise DatoAConfirmar(
            "cantidad_grande",
            f"¿Seguro que son {unidades} unidades de {variante.producto.descripcion}?",
            variante_id=variante.id,
            cantidad=cantidad,
        )

# Umbral para el aviso de cambio de precio significativo.
_UMBRAL_PRECIO = Decimal("0.30")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _obtener_compra(db: Session, compra_id: int) -> Compra:
    compra = db.get(Compra, compra_id)
    if compra is None:
        raise NoEncontrado("Compra inexistente")
    return compra


def _validar_borrador_del_autor(compra: Compra, autor: Usuario) -> None:
    if compra.estado != EstadoCompra.BORRADOR:
        raise ReglaDeNegocio("Solo se puede modificar una compra en borrador")
    if compra.usuario_carga_id != autor.id:
        raise ReglaDeNegocio("La compra pertenece a otro usuario")


def _precio_anterior(variante: Variante) -> Decimal | None:
    """Precio USD efectivo de la variante antes de esta compra."""
    return variante.precio_usd_efectivo


def _requiere_confirmacion(anterior: Decimal | None, nuevo: Decimal) -> bool:
    """True si el cambio de precio supera el umbral del 30%."""
    if anterior is None or anterior == 0:
        return False
    return abs(nuevo - anterior) / anterior > _UMBRAL_PRECIO


# ---------------------------------------------------------------------------
# Consultas
# ---------------------------------------------------------------------------

def listar_borradores(db: Session, usuario_id: int) -> list[Compra]:
    """Las compras en borrador del usuario, la más reciente primero."""
    return list(db.execute(
        select(Compra)
        .options(
            joinedload(Compra.proveedor),
            joinedload(Compra.punto_de_venta),
            joinedload(Compra.items).joinedload(CompraItem.variante).joinedload(Variante.producto),
        )
        .where(Compra.usuario_carga_id == usuario_id)
        .where(Compra.estado == EstadoCompra.BORRADOR)
        .order_by(Compra.fecha_carga.desc(), Compra.id.desc())
    ).unique().scalars())


def obtener_compra_completa(db: Session, compra_id: int) -> Compra:
    """Compra con todos sus joins para la respuesta completa."""
    compra = db.execute(
        select(Compra)
        .options(
            joinedload(Compra.proveedor),
            joinedload(Compra.punto_de_venta),
            joinedload(Compra.usuario_carga),
            joinedload(Compra.items).joinedload(CompraItem.variante).joinedload(Variante.producto),
        )
        .where(Compra.id == compra_id)
    ).unique().scalars().first()
    if compra is None:
        raise NoEncontrado("Compra inexistente")
    return compra


def listar_compras(
    db: Session,
    *,
    proveedor_id: int | None = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    pagina: int = 1,
    tamano: int = 25,
) -> tuple[list[Compra], int]:
    """Compras cerradas, ordenadas por fecha_carga descendente."""
    base = (
        select(Compra)
        .options(
            joinedload(Compra.proveedor),
            joinedload(Compra.punto_de_venta),
            joinedload(Compra.usuario_carga),
        )
        .where(Compra.estado == EstadoCompra.CERRADA)
    )
    conteo = select(func.count(Compra.id)).where(Compra.estado == EstadoCompra.CERRADA)

    if proveedor_id is not None:
        base = base.where(Compra.proveedor_id == proveedor_id)
        conteo = conteo.where(Compra.proveedor_id == proveedor_id)
    if desde:
        base = base.where(Compra.fecha_carga >= desde)
        conteo = conteo.where(Compra.fecha_carga >= desde)
    if hasta:
        base = base.where(Compra.fecha_carga <= hasta)
        conteo = conteo.where(Compra.fecha_carga <= hasta)

    total = db.execute(conteo).scalar() or 0
    filas = (
        db.execute(
            base.order_by(Compra.fecha_carga.desc())
            .offset((pagina - 1) * tamano)
            .limit(tamano)
        )
        .unique()
        .scalars()
        .all()
    )
    return list(filas), total


# ---------------------------------------------------------------------------
# Operaciones
# ---------------------------------------------------------------------------

def iniciar_compra(
    db: Session,
    autor: Usuario,
    *,
    proveedor_id: int,
    punto_de_venta_id: int,
    fecha_compra: date | None = None,
    notas: str | None = None,
    ip_origen: str | None = None,
    confirmar_destino: bool = False,
) -> Compra:
    """
    Crea una compra en borrador, nueva siempre.

    Antes devolvía el borrador que el usuario ya tuviera, aunque se hubiera
    elegido otro proveedor: "Nuevo ingreso" terminaba en una compra vieja de
    otro proveedor. Ahora puede haber varios borradores, y uno existente se
    retoma por su id.
    """
    proveedor = db.get(Proveedor, proveedor_id)
    if proveedor is None:
        raise NoEncontrado("Proveedor inexistente")
    if proveedor.estado != EstadoProveedor.ACTIVO:
        raise ReglaDeNegocio("El proveedor no está activo")

    punto = db.get(PuntoDeVenta, punto_de_venta_id)
    if punto is None:
        raise NoEncontrado("Punto de venta inexistente")

    # Datos raros, antes de crear nada: una fecha futura no se guarda; un
    # destino que no es el depósito se pregunta.
    if fecha_compra is not None and fecha_compra > ahora_db().date():
        raise ReglaDeNegocio("La fecha de compra no puede ser futura")
    if punto.tipo != TipoPuntoVenta.CD and not confirmar_destino:
        raise DatoAConfirmar(
            "destino_no_deposito",
            f"La mercadería va a entrar directo en {punto.nombre}, ¿está bien?",
            punto_de_venta_id=punto.id,
            nombre=punto.nombre,
        )

    compra = Compra(
        proveedor_id=proveedor_id,
        punto_de_venta_id=punto_de_venta_id,
        estado=EstadoCompra.BORRADOR,
        fecha_compra=fecha_compra,
        fecha_carga=ahora_db(),
        usuario_carga_id=autor.id,
        notas=notas,
        created_at=ahora_db(),
        updated_at=ahora_db(),
    )
    db.add(compra)
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="compra.iniciar",
        entidad="compras",
        entidad_id=compra.id,
        estado_nuevo=compra,
        ip_origen=ip_origen,
    )

    return compra


def agregar_item(
    db: Session,
    autor: Usuario,
    *,
    compra_id: int,
    variante_id: int,
    cantidad: int,
    precio_usd: Decimal,
    es_producto_nuevo: bool = False,
    ip_origen: str | None = None,
    confirmar_cantidad: bool = False,
) -> tuple[CompraItem, bool]:
    """
    Agrega un ítem a la compra. Una variante va una sola vez: si ya está
    cargada, se rechaza (la cantidad se cambia en su línea).

    Retorna (ítem, requiere_confirmacion). Si el cambio de precio supera
    el 30%, `requiere_confirmacion=True` y `precio_actualizado` queda en
    False hasta que se confirme explícitamente.
    """
    compra = _obtener_compra(db, compra_id)
    _validar_borrador_del_autor(compra, autor)

    variante = db.get(Variante, variante_id)
    if variante is None:
        raise NoEncontrado("Variante inexistente")
    exigir_activo(variante, "comprar")
    _exigir_confirmacion_cantidad(variante, cantidad, confirmar_cantidad)

    # La compra es a UN proveedor: la búsqueda de la pantalla ya filtra por
    # él, pero la regla tiene que valer para cualquiera que llame a la API.
    if variante.producto.proveedor_id != compra.proveedor_id:
        raise ReglaDeNegocio(
            f"Este producto es de otro proveedor: la compra es a {compra.proveedor.nombre}"
        )

    # Antes se le sumaba la cantidad a la línea existente, en silencio y
    # pisando el precio USD que se hubiera cargado a mano con el de lista:
    # en pantalla parecía que no pasaba nada. Ahora se avisa, y la cantidad
    # se ajusta en la línea que ya está.
    ya_cargada = db.execute(
        select(CompraItem.id)
        .where(CompraItem.compra_id == compra_id)
        .where(CompraItem.variante_id == variante_id)
    ).first()
    if ya_cargada is not None:
        raise ReglaDeNegocio("Este producto ya está cargado en la compra")

    anterior = _precio_anterior(variante)
    confirmacion = _requiere_confirmacion(anterior, precio_usd)

    item = CompraItem(
        compra_id=compra_id,
        variante_id=variante_id,
        cantidad=cantidad,
        precio_usd_anterior=anterior,
        precio_usd_nuevo=precio_usd,
        precio_actualizado=(
            not confirmacion and anterior is not None and precio_usd != anterior
        ),
        es_producto_nuevo=es_producto_nuevo,
        created_at=ahora_db(),
    )
    db.add(item)
    compra.updated_at = ahora_db()
    db.flush()

    return item, confirmacion


def confirmar_cambio_precio(
    db: Session,
    autor: Usuario,
    *,
    compra_item_id: int,
    confirmar: bool,
    ip_origen: str | None = None,
) -> CompraItem:
    """
    Confirma o rechaza un cambio de precio que superó el umbral del 30%.
    """
    item = db.get(CompraItem, compra_item_id)
    if item is None:
        raise NoEncontrado("Ítem de compra inexistente")

    compra = _obtener_compra(db, item.compra_id)
    _validar_borrador_del_autor(compra, autor)

    if confirmar:
        item.precio_actualizado = True
    else:
        # Rechaza: vuelve al precio anterior.
        if item.precio_usd_anterior is not None:
            item.precio_usd_nuevo = item.precio_usd_anterior
        item.precio_actualizado = False

    compra.updated_at = ahora_db()
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="compra.confirmar_precio",
        entidad="compra_items",
        entidad_id=item.id,
        estado_nuevo={"confirmar": confirmar, "precio_usd_nuevo": str(item.precio_usd_nuevo)},
        ip_origen=ip_origen,
    )

    return item


def modificar_item(
    db: Session,
    autor: Usuario,
    *,
    compra_id: int,
    item_id: int,
    cantidad: int | None = None,
    precio_usd: Decimal | None = None,
    ip_origen: str | None = None,
    confirmar_cantidad: bool = False,
) -> tuple[CompraItem, bool]:
    """Modifica cantidad y/o precio de un ítem existente."""
    compra = _obtener_compra(db, compra_id)
    _validar_borrador_del_autor(compra, autor)

    item = db.get(CompraItem, item_id)
    if item is None or item.compra_id != compra_id:
        raise NoEncontrado("Ítem de compra inexistente")

    # Antes de tocar el ítem: sin confirmar, no queda nada a medias.
    if cantidad is not None:
        _exigir_confirmacion_cantidad(item.variante, cantidad, confirmar_cantidad)

    confirmacion = False

    if cantidad is not None:
        item.cantidad = cantidad

    if precio_usd is not None:
        anterior = item.precio_usd_anterior
        confirmacion = _requiere_confirmacion(anterior, precio_usd)
        item.precio_usd_nuevo = precio_usd
        if not confirmacion:
            item.precio_actualizado = (
                anterior is not None and precio_usd != anterior
            )
        else:
            item.precio_actualizado = False

    compra.updated_at = ahora_db()
    db.flush()

    return item, confirmacion


def quitar_item(
    db: Session,
    autor: Usuario,
    *,
    compra_id: int,
    item_id: int,
    ip_origen: str | None = None,
) -> None:
    """Elimina un ítem de la compra."""
    compra = _obtener_compra(db, compra_id)
    _validar_borrador_del_autor(compra, autor)

    item = db.get(CompraItem, item_id)
    if item is None or item.compra_id != compra_id:
        raise NoEncontrado("Ítem de compra inexistente")

    db.delete(item)
    compra.updated_at = ahora_db()
    db.flush()


def cerrar_compra(
    db: Session,
    autor: Usuario,
    *,
    compra_id: int,
    ip_origen: str | None = None,
) -> Compra:
    """
    Cierra la compra: actualiza stock y precios en una sola transacción.

    Por cada ítem:
    1. Crea un movimiento de stock INGRESO_PROVEEDOR.
    2. Si `precio_actualizado`: actualiza precio_usd en la variante (y en
       el producto si es variante base) y recalcula precio_venta.
    """
    compra = obtener_compra_completa(db, compra_id)
    _validar_borrador_del_autor(compra, autor)

    if not compra.items:
        raise ReglaDeNegocio("La compra no tiene ítems")

    for item in compra.items:
        # 1. Movimiento de stock
        aplicar_movimiento(
            db, autor,
            tipo=TipoMovimiento.INGRESO_PROVEEDOR,
            variante_id=item.variante_id,
            cantidad=item.cantidad,
            punto_venta_destino_id=compra.punto_de_venta_id,
            compra_id=compra.id,
            ip_origen=ip_origen,
        )

        # 2. Actualización de precio
        if item.precio_actualizado:
            variante = item.variante
            dolar = compra.proveedor.dolar_actual
            # Calcular ANTES de asignar: la lectura de ConfiguracionSistema
            # dispara autoflush, y si precio_usd ya cambió sin precio_venta
            # el CHECK constraint lo rechaza.
            nuevo_venta = calcular_precio_venta(
                db, item.precio_usd_nuevo, dolar
            )
            if variante.es_base:
                # La variante base no tiene precio propio: el precio vive
                # en el producto. Actualizarlo ahí.
                producto = variante.producto
                producto.precio_usd = item.precio_usd_nuevo
                producto.precio_venta = nuevo_venta
            else:
                variante.precio_usd = item.precio_usd_nuevo
                variante.precio_venta = nuevo_venta

    compra.estado = EstadoCompra.CERRADA
    compra.fecha_cierre = ahora_db()
    compra.updated_at = ahora_db()
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="compra.cerrada",
        entidad="compras",
        entidad_id=compra.id,
        estado_nuevo=compra,
        ip_origen=ip_origen,
    )

    return compra


def eliminar_borrador(
    db: Session,
    autor: Usuario,
    *,
    compra_id: int,
    ip_origen: str | None = None,
) -> None:
    """Elimina lógicamente un borrador (no se borra físicamente)."""
    compra = _obtener_compra(db, compra_id)
    _validar_borrador_del_autor(compra, autor)

    compra.estado = EstadoCompra.ELIMINADA
    compra.updated_at = ahora_db()
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="compra.eliminada",
        entidad="compras",
        entidad_id=compra.id,
        ip_origen=ip_origen,
    )
