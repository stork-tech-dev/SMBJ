"""
Service del módulo de cambios de producto.

Común, promoción y falla tienen reglas de valuación distintas para el
precio reconocido del ítem devuelto — ver calcular_precio_reconocido(). No
mezclar.

Los tres canjes de gift card (virtual, física y plataforma, sesión 12) no
devuelven productos: la gift card ocupa el lugar del total devuelto con su
`valor_gift_card`. Lo que sobra se pierde, nunca suman puntos, y entregan
código de cambio como una venta: con él, lo que se llevó la clienta se
cambia después como cambio común (ticket de un cambio, ver la cadena).

Reglas globales:
- El cambio puede hacerse en cualquier local de la empresa.
- Puede juntar varios tickets (`cambio_origenes`): lo devuelto de todos suma.
  Todos del mismo tipo de cambio y de compras del mismo cliente.
- Si pasaron 30 días desde la venta: aviso pero NO bloqueo.
- Si el producto ya fue cambiado antes: aviso con contador pero NO bloqueo.
- Si el producto nuevo no tiene stock en el local: aviso pero NO bloqueo,
  igual que en una venta (el stock queda en negativo para auditarlo).
- La diferencia a favor del cliente NO se devuelve en dinero.
- Todo el efecto (stock, puntos, nuevo código) va en una sola transacción.
"""

from datetime import date, timedelta
from decimal import Decimal, ROUND_FLOOR
from types import SimpleNamespace

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.auditoria import registrar_auditoria, snapshot
from app.core.utils import ahora_db
from app.models.cambio import (
    Cambio,
    CambioItemDevuelto,
    CambioItemNuevo,
    CambioOrigen,
    TIPOS_GIFT_CARD,
    EstadoCambio,
    TipoCambio,
    TipoPromo,
)
from app.models.categoria import Categoria
from app.models.operaciones_caja import RetiroMercaderia
from app.models.producto import Variante
from app.models.promocion import Promocion, TipoPromocion
from app.models.stock import TipoMovimiento
from app.models.usuario import Usuario
from app.models.venta import EstadoVenta, Venta, VentaItem
from app.services import clientes as servicio_clientes
from app.services import configuracion as servicio_configuracion
from app.services import promociones as servicio_promociones
from app.services import stock as servicio_stock
from app.services.roles import NoEncontrado, ReglaDeNegocio
from app.services.ventas import bloquear_ventas, generar_codigo_cambio


# ── Utilidades ──────────────────────────────────────────────────────────────


def _variante(db: Session, variante_id: int) -> Variante:
    v = db.execute(
        select(Variante)
        .where(Variante.id == variante_id)
        .options(joinedload(Variante.producto))
    ).unique().scalar_one_or_none()
    if v is None:
        raise NoEncontrado(f"Variante {variante_id} no encontrada")
    return v


def _material_de_variante(db: Session, variante: Variante) -> Categoria | None:
    """Nivel 1 del árbol de categorías — el 'Material' del producto."""
    cat = variante.producto.categoria
    if cat is None:
        return None
    while cat.nivel > 1 and cat.parent_id is not None:
        parent = db.get(Categoria, cat.parent_id)
        if parent is None:
            break
        cat = parent
    return cat if cat.nivel == 1 else None


def _venta_items_ya_devueltos(excepto_cambio_id: int | None = None):
    """
    Subconsulta: ítems de venta ya devueltos en un cambio CONFIRMADO.

    Un cambio pendiente es un cambio sin realizar: no reserva nada. Hasta que
    se confirma, sus ítems siguen siendo de la venta original y otro cambio
    puede tomarlos (`confirmar_cambio` vuelve a controlar al confirmar).
    """
    consulta = (
        select(CambioItemDevuelto.venta_item_id)
        .join(Cambio, CambioItemDevuelto.cambio_id == Cambio.id)
        .where(
            CambioItemDevuelto.venta_item_id.is_not(None),
            Cambio.estado == EstadoCambio.CONFIRMADO,
        )
    )
    if excepto_cambio_id is not None:
        consulta = consulta.where(Cambio.id != excepto_cambio_id)
    return consulta


def _retiro_ya_devuelto(db: Session, retiro_id: int, excepto_cambio_id: int | None = None) -> bool:
    """Si el producto de ese retiro ya se devolvió en un cambio CONFIRMADO."""
    consulta = (
        select(CambioItemDevuelto.id)
        .join(Cambio, CambioItemDevuelto.cambio_id == Cambio.id)
        .where(
            CambioItemDevuelto.retiro_mercaderia_id == retiro_id,
            Cambio.estado == EstadoCambio.CONFIRMADO,
        )
    )
    if excepto_cambio_id is not None:
        consulta = consulta.where(Cambio.id != excepto_cambio_id)
    return db.execute(consulta.limit(1)).first() is not None


def _en_este_cambio(db: Session, cambio: Cambio) -> set[int]:
    """
    Ítems de venta que este mismo cambio ya tiene como devueltos. Consulta la
    base y no `cambio.items_devueltos`, que no se entera de lo agregado en
    la misma sesión.
    """
    return set(db.execute(
        select(CambioItemDevuelto.venta_item_id).where(
            CambioItemDevuelto.cambio_id == cambio.id,
            CambioItemDevuelto.venta_item_id.is_not(None),
        )
    ).scalars())


def _retiro_en_este_cambio(db: Session, cambio: Cambio, retiro_id: int) -> bool:
    return db.execute(
        select(CambioItemDevuelto.id).where(
            CambioItemDevuelto.cambio_id == cambio.id,
            CambioItemDevuelto.retiro_mercaderia_id == retiro_id,
        ).limit(1)
    ).first() is not None


def _ids_ventas_origen(db: Session, cambio: Cambio) -> list[int]:
    """Las ventas de los tickets del cambio. Consulta la base: un origen
    recién agregado en la misma sesión no está en `cambio.origenes`."""
    return list(db.execute(
        select(CambioOrigen.venta_id).where(
            CambioOrigen.cambio_id == cambio.id, CambioOrigen.venta_id.is_not(None)
        )
    ).scalars())


def _ids_retiros_origen(db: Session, cambio: Cambio) -> list[int]:
    return list(db.execute(
        select(CambioOrigen.retiro_mercaderia_id).where(
            CambioOrigen.cambio_id == cambio.id,
            CambioOrigen.retiro_mercaderia_id.is_not(None),
        )
    ).scalars())


def _ids_cambios_previos_origen(db: Session, cambio: Cambio) -> list[int]:
    """Los cambios anteriores cuyos tickets trajo el cliente (cadena)."""
    return list(db.execute(
        select(CambioOrigen.cambio_previo_id).where(
            CambioOrigen.cambio_id == cambio.id,
            CambioOrigen.cambio_previo_id.is_not(None),
        ).order_by(CambioOrigen.id)
    ).scalars())


# ── Cambios en cadena ───────────────────────────────────────────────────────
# El ticket de un cambio (`codigo_cambio_nuevo`) sirve para volver a cambiar
# lo que el cliente se llevó: venta → cambio 1 → cambio 2… Lo devuelto en
# cadena se reconoce al precio con el que entró en el cambio anterior, y el
# cliente y los puntos son los de la venta raíz.


def _cambio_items_ya_devueltos(excepto_cambio_id: int | None = None):
    """
    Subconsulta: unidades llevadas en un cambio que ya se devolvieron en otro
    cambio CONFIRMADO. Mismo criterio que `_venta_items_ya_devueltos`.
    """
    consulta = (
        select(CambioItemDevuelto.cambio_item_nuevo_id)
        .join(Cambio, CambioItemDevuelto.cambio_id == Cambio.id)
        .where(
            CambioItemDevuelto.cambio_item_nuevo_id.is_not(None),
            Cambio.estado == EstadoCambio.CONFIRMADO,
        )
    )
    if excepto_cambio_id is not None:
        consulta = consulta.where(Cambio.id != excepto_cambio_id)
    return consulta


def _ventas_raiz(db: Session, cambio_id: int, _vistos: set[int] | None = None) -> list[Venta]:
    """
    Las ventas de los tickets del cambio, siguiendo la cadena hacia atrás:
    si un ticket es de un cambio anterior, cuentan las ventas de ese. En el
    orden de los tickets, sin repetir. Consulta la base: un origen recién
    agregado en la misma sesión no está en `cambio.origenes`.
    """
    vistos = _vistos if _vistos is not None else set()
    if cambio_id in vistos:
        return []
    vistos.add(cambio_id)
    resultado: list[Venta] = []
    for origen in db.execute(
        select(CambioOrigen).where(CambioOrigen.cambio_id == cambio_id).order_by(CambioOrigen.id)
    ).scalars():
        if origen.venta_id is not None:
            ventas = [db.get(Venta, origen.venta_id)]
        elif origen.cambio_previo_id is not None:
            ventas = _ventas_raiz(db, origen.cambio_previo_id, vistos)
        else:
            ventas = []
        resultado += [v for v in ventas if v not in resultado]
    return resultado


def cadena_de(db: Session, cambio_id: int) -> list[Cambio]:
    """
    El cambio y todos los anteriores de su cadena (los cambios cuyos tickets
    trajo el cliente, y así hacia atrás), del más viejo al más nuevo.
    """
    pendientes, vistos = [cambio_id], set()
    while pendientes:
        actual = pendientes.pop()
        if actual in vistos:
            continue
        vistos.add(actual)
        pendientes += db.execute(
            select(CambioOrigen.cambio_previo_id).where(
                CambioOrigen.cambio_id == actual, CambioOrigen.cambio_previo_id.is_not(None)
            )
        ).scalars().all()
    return list(db.execute(
        select(Cambio).where(Cambio.id.in_(vistos)).order_by(Cambio.created_at, Cambio.id)
    ).scalars())


def _venta_de_puntos(ventas: list[Venta]) -> Venta | None:
    """
    La venta a la que se refieren los puntos de lo nuevo de un cambio: la
    primera de sus ventas raíz con cliente. La misma regla al sumarlos y, en
    el cambio siguiente de la cadena, al restarlos por lo que se devuelve.
    """
    return next((v for v in ventas if v.cliente_id is not None), None)


def _venta_item_disponible(db: Session, cambio: Cambio, variante_id: int) -> int:
    """
    El ítem de alguna de las ventas de origen para esta variante que todavía
    no se devolvió en un cambio confirmado ni está ya en este mismo cambio.

    El frontend nunca manda `venta_item_id`: el buscador de producto del
    wizard es el catálogo general (`/productos/variantes`), que no sabe
    nada de la venta de origen. Se resuelve acá porque el service sí tiene
    los dos datos (la venta y la variante elegida) y evita que se devuelva
    dos veces la misma unidad física cuando la venta tenía la variante
    repetida (ej. compró dos anillos iguales).
    """
    ya_usados = _venta_items_ya_devueltos()
    en_este = _en_este_cambio(db, cambio)
    disponible = db.execute(
        select(VentaItem.id)
        .where(
            VentaItem.venta_id.in_(_ids_ventas_origen(db, cambio)),
            VentaItem.variante_id == variante_id,
            VentaItem.id.not_in(ya_usados),
            *([VentaItem.id.not_in(en_este)] if en_este else []),
        )
        .order_by(VentaItem.id)
        .limit(1)
    ).scalar_one_or_none()
    if disponible is None:
        raise ReglaDeNegocio(
            "No se encontró en los tickets del cambio un ítem de esa variante "
            "disponible para devolver (puede que ya se haya devuelto)."
        )
    return disponible


# ── Cambio de promoción ─────────────────────────────────────────────────────

_TIPOS_DE_GRUPO = (TipoPromocion.DOS_X_UNO, TipoPromocion.TRES_X_DOS)


def _promocion_de(venta: Venta) -> Promocion | None:
    """La promoción de la venta si es de grupo (2x1, 3x2); si no, None."""
    promo = venta.promocion
    return promo if promo is not None and promo.tipo in _TIPOS_DE_GRUPO else None


def _promocion_del_cambio(db: Session, cambio: Cambio) -> Promocion:
    """
    La promoción de los tickets de un cambio de promoción. `_sumar_origen` ya
    controló que todos tengan la misma y que sea de grupo.
    """
    ids = _ids_ventas_origen(db, cambio)
    venta = db.get(Venta, ids[0]) if ids else None
    promo = _promocion_de(venta) if venta is not None else None
    if promo is None:
        raise ReglaDeNegocio("El ticket del cambio no tuvo un 2x1 ni un 3x2")
    return promo


def _entra_en_promocion(db: Session, promo: Promocion, variante: Variante) -> bool:
    """
    Si el producto está en el alcance de la promoción. No mira la vigencia ni
    el estado: el cambio respeta la promoción con que se compró, aunque ya
    haya vencido.
    """
    productos = servicio_promociones.productos_alcanzados(db, promo)
    return productos is None or variante.producto_id in productos


def _rearmar_promocion(db: Session, cambio: Cambio, promo: Promocion) -> None:
    """
    Fija el precio reconocido de los devueltos de un cambio de promoción.

    Se rearma la promoción con lo que el cliente se queda de los tickets (a
    su precio de la compra) más lo que se lleva (a su precio actual), y se
    compara con lo que pagó por esas unidades:

        diferencia = total rearmado − pagado

    Ej. 2x1 de $1.000 + $500 (gratis), pagó $1.000. Devuelve el de $500 y se
    lleva uno de $700: {1000, 700} da $1.000, diferencia $0.

    Para que el resto del cambio (diferencia, puntos por venta) siga igual,
    ese resultado se expresa como el crédito de los devueltos:
    crédito = pagado + total nuevo − total rearmado, repartido entre los
    devueltos que estaban en la promoción según su precio de lista. Un
    devuelto del ticket que no estaba en la promoción vale su precio de
    lista, como en un cambio común.
    """
    productos = servicio_promociones.productos_alcanzados(db, promo)
    ya_devueltos = set(db.execute(
        _venta_items_ya_devueltos(excepto_cambio_id=cambio.id)
    ).scalars())
    ventas = [db.get(Venta, vid) for vid in _ids_ventas_origen(db, cambio)]
    # Las unidades que entraron en la promoción: mismo criterio que la venta
    # (alcance y sin descuento manual), menos las ya devueltas en otro cambio.
    grupo = [
        i for v in ventas for i in v.items
        if (productos is None or i.variante.producto_id in productos)
        and Decimal(i.descuento_item) == 0
        and i.id not in ya_devueltos
    ]
    ids_grupo = {i.id for i in grupo}
    devueltos = [d for d in cambio.items_devueltos if d.venta_item_id in ids_grupo]
    for d in cambio.items_devueltos:
        if d.venta_item_id not in ids_grupo and d.venta_item is not None:
            d.precio_reconocido = Decimal(d.venta_item.precio_lista)
    if not devueltos:
        return

    ids_devueltos = {d.venta_item_id for d in devueltos}
    pagado = sum((Decimal(i.precio_final) for i in grupo), Decimal("0"))
    # Entran al rearmado tantos nuevos como unidades de la promoción se
    # devuelven: es un cambio, no una compra nueva con la promo (que puede
    # estar vencida). Entran los más caros, lo que más le conviene al
    # cliente; los de más se cobran enteros (no suman al crédito).
    en_rearmado = sorted(
        cambio.items_nuevos, key=lambda n: -Decimal(n.precio_actual)
    )[: len(devueltos)]
    total_nuevo = sum((Decimal(n.precio_actual) for n in en_rearmado), Decimal("0"))

    quedan = [
        SimpleNamespace(precio_unitario=Decimal(i.precio_unitario), orden=k)
        for k, i in enumerate(grupo) if i.id not in ids_devueltos
    ]
    nuevos = [
        SimpleNamespace(precio_unitario=Decimal(n.precio_actual), orden=len(grupo) + k)
        for k, n in enumerate(en_rearmado)
    ]
    rearmado = quedan + nuevos
    gratis = servicio_promociones.elegir_unidades_gratis(rearmado, promo)
    total_rearmado = (
        sum((i.precio_unitario for i in rearmado), Decimal("0"))
        - sum((i.precio_unitario for i in gratis), Decimal("0"))
    )
    credito = max(Decimal("0"), pagado + total_nuevo - total_rearmado)

    # Reparto proporcional al precio de lista; el último lleva el resto del
    # redondeo para que la suma cierre exacta.
    listas = [Decimal(d.venta_item.precio_lista) for d in devueltos]
    suma_listas = sum(listas, Decimal("0"))
    asignado = Decimal("0")
    for k, d in enumerate(devueltos):
        if k == len(devueltos) - 1:
            parte = credito - asignado
        elif suma_listas > 0:
            parte = (credito * listas[k] / suma_listas).quantize(
                Decimal("0.01"), rounding=ROUND_FLOOR
            )
        else:
            parte = Decimal("0")
        d.precio_reconocido = parte
        asignado += parte


# ── Valuación del ítem devuelto ─────────────────────────────────────────────


def calcular_precio_reconocido(
    tipo: TipoCambio,
    venta_item: VentaItem | None,
    variante_devuelta: Variante,
    variante_nueva: Variante,
    material_devuelto: Categoria | None,
    material_nuevo: Categoria | None,
) -> Decimal:
    """
    CAMBIO COMÚN (comun):
      precio_lista del venta_item — el valor de lista al momento de la compra,
      SIN descuentos. Nunca precio_final.

    CAMBIO DE PROMOCIÓN (promocion):
      precio_lista del venta_item, PROVISORIO: en cuanto hay productos nuevos,
      `_rearmar_promocion` lo reemplaza rearmando el 2x1/3x2 con lo que el
      cliente se queda más lo que se lleva.

    CAMBIO POR FALLA (falla):
      Precio de venta ACTUAL de la variante devuelta (sin historial).
      Siempre 100%.

    Los canjes de gift card no devuelven productos (ver `iniciar_cambio`).
    """
    if tipo == TipoCambio.COMUN:
        if venta_item is None:
            raise ReglaDeNegocio("El cambio común requiere el ítem de venta original")
        return Decimal(venta_item.precio_lista)

    if tipo == TipoCambio.PROMOCION:
        if venta_item is None:
            raise ReglaDeNegocio("El cambio de promoción requiere el ítem de venta original")
        return Decimal(venta_item.precio_lista)

    if tipo == TipoCambio.FALLA:
        return Decimal(variante_devuelta.precio_venta_efectivo)

    raise ReglaDeNegocio(f"Tipo de cambio desconocido: {tipo}")


def es_mismo_producto_sin_diferencia(
    db: Session,
    variante_devuelta: Variante,
    variante_nueva: Variante,
) -> bool:
    """
    TRUE si ambas variantes pertenecen al mismo producto padre y TODAS las
    variantes de ese producto heredan el precio (precio_usd=NULL).

    Cuando aplica: el precio_reconocido = precio_actual de la variante nueva
    (el cliente no paga diferencia aunque el precio haya subido).
    """
    if variante_devuelta.producto_id != variante_nueva.producto_id:
        return False
    variantes = db.execute(
        select(Variante).where(Variante.producto_id == variante_devuelta.producto_id)
    ).scalars().all()
    return all(v.precio_usd is None and v.precio_venta is None for v in variantes)


# ── Búsqueda de venta para cambio ──────────────────────────────────────────


def buscar_ventas_para_cambio(
    db: Session,
    punto_de_venta_id: int,
    fecha_desde: date,
    fecha_hasta: date,
    sku: str | None = None,
    descripcion: str | None = None,
) -> list[Venta]:
    """
    Ventas del local en el rango de fechas con codigo_cambio_activo=TRUE.
    Filtros opcionales por SKU o descripción del producto vendido.
    """
    consulta = (
        select(Venta)
        .where(
            Venta.punto_de_venta_id == punto_de_venta_id,
            Venta.estado == EstadoVenta.CONFIRMADA,
            Venta.codigo_cambio_activo.is_(True),
            Venta.created_at >= fecha_desde,
            Venta.created_at < fecha_hasta + timedelta(days=1),
        )
        .options(
            joinedload(Venta.items).joinedload(VentaItem.variante).joinedload(Variante.producto)
        )
        .order_by(Venta.created_at.desc())
        .limit(50)
    )

    if sku or descripcion:
        from sqlalchemy import exists, ilike  # noqa — import local
        from app.models.producto import Producto

        sub = select(VentaItem.venta_id).join(
            Variante, VentaItem.variante_id == Variante.id
        ).join(Producto, Variante.producto_id == Producto.id)

        if sku:
            sku_clean = f"%{sku.strip()}%"
            sub = sub.where(Variante.codigo_completo.ilike(sku_clean))
        if descripcion:
            desc_clean = f"%{descripcion.strip()}%"
            sub = sub.where(Producto.descripcion.ilike(desc_clean))

        consulta = consulta.where(Venta.id.in_(sub))

    return db.execute(consulta).unique().scalars().all()


# ── Operaciones principales ─────────────────────────────────────────────────


def obtener_cambio(db: Session, cambio_id: int) -> Cambio:
    cambio = db.execute(
        select(Cambio)
        .where(Cambio.id == cambio_id)
        .options(
            joinedload(Cambio.items_devueltos).joinedload(CambioItemDevuelto.variante)
            .joinedload(Variante.producto),
            joinedload(Cambio.items_nuevos).joinedload(CambioItemNuevo.variante)
            .joinedload(Variante.producto),
            joinedload(Cambio.origenes).joinedload(CambioOrigen.venta),
            joinedload(Cambio.origenes).joinedload(CambioOrigen.retiro_mercaderia),
            joinedload(Cambio.punto_de_venta),
            joinedload(Cambio.usuario),
            joinedload(Cambio.autorizador),
            joinedload(Cambio.medio_pago_diferencia),
        )
    ).unique().scalar_one_or_none()
    if cambio is None:
        raise NoEncontrado(f"Cambio {cambio_id} no encontrado")
    return cambio


def _origen_por_codigo(
    db: Session, codigo_cambio: str
) -> tuple[Venta | None, RetiroMercaderia | None, Cambio | None]:
    """
    El origen del código de cambio del ticket: una venta, un retiro de
    mercadería de empleada (sesión 09: un producto para regalo que quien lo
    recibió viene a cambiar, como un cambio común al precio de lista) o un
    cambio confirmado (lo que el cliente se llevó en ese cambio, que vuelve a
    cambiar). Exactamente uno de los tres; NoEncontrado si no es ninguno.
    """
    codigo_clean = codigo_cambio.strip().upper()
    venta = db.execute(
        select(Venta)
        .where(Venta.codigo_cambio == codigo_clean)
        .options(
            joinedload(Venta.items).joinedload(VentaItem.variante)
            .joinedload(Variante.producto)
        )
    ).unique().scalar_one_or_none()
    if venta is not None:
        return venta, None, None

    retiro = db.execute(
        select(RetiroMercaderia).where(RetiroMercaderia.codigo_cambio == codigo_clean)
    ).scalar_one_or_none()
    if retiro is not None:
        return None, retiro, None

    # Solo confirmado: el código se genera al confirmar, pero un cambio que se
    # canceló después no tiene nada en poder del cliente.
    previo = db.execute(
        select(Cambio).where(
            Cambio.codigo_cambio_nuevo == codigo_clean,
            Cambio.estado == EstadoCambio.CONFIRMADO,
        )
    ).scalar_one_or_none()
    if previo is None:
        raise NoEncontrado(f"No hay ninguna venta con el código '{codigo_clean}'")
    return None, None, previo


def _validar_cambio_origen(db: Session, previo: Cambio) -> None:
    """
    El ticket de un cambio sirve mientras las ventas de las que viene la
    cadena sigan confirmadas: anulada la venta, lo que el cliente se llevó
    en sus cambios ya volvió al stock.
    """
    for venta in _ventas_raiz(db, previo.id):
        if venta.estado != EstadoVenta.CONFIRMADA:
            raise ReglaDeNegocio(
                f"La venta {venta.numero} de la que viene este cambio fue anulada: "
                "el ticket ya no sirve"
            )


def _fecha_del_ticket(
    venta: Venta | None, retiro: RetiroMercaderia | None, previo: Cambio | None
):
    """Desde cuándo corre el plazo: la venta, el retiro o el cambio que emitió el ticket."""
    if venta is not None:
        return venta.created_at
    if retiro is not None:
        return retiro.timestamp
    return previo.created_at


def _dias_desde(fecha) -> int:
    return (ahora_db().date() - fecha.date()).days


def _validar_venta_origen(venta: Venta) -> None:
    """Una venta sirve de origen si su código sigue activo y está confirmada."""
    if not venta.codigo_cambio_activo:
        raise ReglaDeNegocio(
            "Este código de cambio ya fue utilizado o la venta fue anulada"
        )
    if venta.estado != EstadoVenta.CONFIRMADA:
        raise ReglaDeNegocio("Solo se pueden cambiar artículos de ventas confirmadas")


def _descripcion(variante: Variante) -> str:
    descripcion = variante.producto.descripcion
    if variante.descripcion_sufijo:
        descripcion = f"{descripcion} — {variante.descripcion_sufijo}"
    return descripcion


def _producto_de(variante: Variante) -> dict:
    """Lo que el popup muestra de un producto: descripción, código y foto."""
    return {
        "variante_id": variante.id,
        "descripcion": _descripcion(variante),
        "codigo": variante.codigo_con_verificador,
        "foto_url": variante.foto_url,
    }


def _historial(db: Session, previo: Cambio | None, columna, origen_id: int) -> list[dict]:
    """
    Los cambios anteriores relacionados con el ticket, del más viejo al más
    nuevo: la cadena hacia atrás si el ticket es de un cambio, y los otros
    cambios confirmados que ya usaron este mismo ticket (otros productos del
    ticket, cambiados otro día). Por cada uno, cuándo, dónde, qué devolvió y
    qué se llevó.
    """
    ids = {c.id for c in cadena_de(db, previo.id)} if previo is not None else set()
    ids |= set(db.execute(
        select(CambioOrigen.cambio_id)
        .join(Cambio, CambioOrigen.cambio_id == Cambio.id)
        .where(columna == origen_id, Cambio.estado == EstadoCambio.CONFIRMADO)
    ).scalars())
    if not ids:
        return []

    cambios = db.execute(
        select(Cambio)
        .where(Cambio.id.in_(ids))
        .options(
            joinedload(Cambio.items_devueltos).joinedload(CambioItemDevuelto.variante)
            .joinedload(Variante.producto),
            joinedload(Cambio.items_nuevos).joinedload(CambioItemNuevo.variante)
            .joinedload(Variante.producto),
            joinedload(Cambio.punto_de_venta),
        )
        .order_by(Cambio.created_at, Cambio.id)
    ).unique().scalars().all()
    return [
        {
            "cambio_id": c.id,
            "fecha": c.created_at,
            "punto_de_venta": c.punto_de_venta.nombre if c.punto_de_venta else None,
            "devueltos": [_producto_de(i.variante) for i in sorted(c.items_devueltos, key=lambda i: i.id)],
            "nuevos": [_producto_de(i.variante) for i in sorted(c.items_nuevos, key=lambda i: i.id)],
        }
        for c in cambios
    ]


def items_del_ticket(db: Session, codigo_cambio: str) -> dict:
    """
    Los productos del ticket del código de cambio, para elegir en la primera
    pantalla del cambio cuáles devuelve el cliente. Cada ítem dice si todavía
    se puede devolver (`disponible`): una unidad ya devuelta en otro cambio
    no cancelado no vuelve a ofrecerse. Mismas validaciones que
    `iniciar_cambio`, para que el error aparezca apenas se ingresa el código.

    Trae también lo que la pantalla avisa en un popup (informativo, no
    bloquea): el `historial` de cambios anteriores de esos productos y si el
    ticket pasó el plazo habitual de cambio de Ajustes.
    """
    venta, retiro, previo = _origen_por_codigo(db, codigo_cambio)

    def _item(variante, precio, disponible, venta_item_id=None, retiro_id=None, item_nuevo_id=None):
        return {
            "venta_item_id": venta_item_id,
            "retiro_mercaderia_id": retiro_id,
            "cambio_item_nuevo_id": item_nuevo_id,
            **_producto_de(variante),
            "precio": precio,
            "disponible": disponible,
        }

    if retiro is not None:
        variante = _variante(db, retiro.variante_id)
        origen = "retiro"
        items = [_item(variante, retiro.precio_lista, not _retiro_ya_devuelto(db, retiro.id),
                       retiro_id=retiro.id)]
        historial = _historial(db, None, CambioOrigen.retiro_mercaderia_id, retiro.id)
    elif previo is not None:
        _validar_cambio_origen(db, previo)
        usados = set(db.execute(_cambio_items_ya_devueltos()).scalars())
        origen = "cambio"
        items = [
            _item(i.variante, i.precio_actual, i.id not in usados, item_nuevo_id=i.id)
            for i in sorted(previo.items_nuevos, key=lambda i: i.id)
        ]
        historial = _historial(db, previo, CambioOrigen.cambio_previo_id, previo.id)
    else:
        _validar_venta_origen(venta)
        usados = set(db.execute(_venta_items_ya_devueltos()).scalars())
        origen = "venta"
        items = [
            _item(vi.variante, vi.precio_unitario, vi.id not in usados, venta_item_id=vi.id)
            for vi in sorted(venta.items, key=lambda i: i.id)
        ]
        historial = _historial(db, None, CambioOrigen.venta_id, venta.id)

    fecha = _fecha_del_ticket(venta, retiro, previo)
    dias = _dias_desde(fecha)
    plazo = servicio_configuracion.dias_plazo_cambio(db)
    return {
        "origen": origen,
        "items": items,
        "fecha": fecha,
        "dias": dias,
        "plazo": plazo,
        "fuera_de_plazo": dias > plazo,
        "historial": historial,
    }


def _cliente_de_ventas(ventas: list[Venta]) -> int | None:
    """
    El cliente de los tickets del cambio. No se juntan compras de clientes
    distintos: los puntos de lo que se lleva tienen que ir a alguien. Las
    compras sin cliente se juntan con cualquiera.
    """
    clientes = {v.cliente_id for v in ventas if v.cliente_id is not None}
    if len(clientes) > 1:
        raise ReglaDeNegocio(
            "Los tickets son de compras de clientes distintos: no se pueden juntar "
            "en un mismo cambio"
        )
    return next(iter(clientes), None)


def _aviso_plazo(codigo: str, dias: int, plazo: int, desde: str) -> list[str]:
    if dias <= plazo:
        return []
    return [
        f"{codigo}: pasaron {dias} días desde {desde} (el plazo habitual es "
        f"{plazo} días). Podés continuar igual o cancelar."
    ]


def _sumar_origen(
    db: Session, cambio: Cambio, codigo_cambio: str, plazo: int
) -> list[str]:
    """
    Suma un ticket al cambio, con todas sus validaciones, y devuelve los
    avisos de plazo (no bloquean). La regla de mismo cliente se controla
    contra los tickets que el cambio ya tiene, siguiendo las cadenas hasta
    sus ventas.
    """
    if not (codigo_cambio or "").strip():
        raise ReglaDeNegocio("Ingresá el código de cambio del ticket")
    if cambio.tipo == TipoCambio.FALLA:
        raise ReglaDeNegocio("El cambio por falla no lleva ticket")

    codigo = codigo_cambio.strip().upper()
    venta, retiro, previo = _origen_por_codigo(db, codigo)
    dias = _dias_desde(_fecha_del_ticket(venta, retiro, previo))

    if retiro is not None:
        if cambio.tipo != TipoCambio.COMUN:
            raise ReglaDeNegocio(
                "Ese código es de un retiro de mercadería: se cambia como cambio común"
            )
        if retiro.id in _ids_retiros_origen(db, cambio):
            raise ReglaDeNegocio(f"El ticket {codigo} ya está en este cambio")
        avisos = _aviso_plazo(codigo, dias, plazo, "el retiro")
        db.add(CambioOrigen(cambio_id=cambio.id, retiro_mercaderia_id=retiro.id,
                            created_at=ahora_db()))
        db.flush()
        return avisos

    if previo is not None:
        if cambio.tipo != TipoCambio.COMUN:
            raise ReglaDeNegocio(
                "Ese código es del ticket de un cambio: se vuelve a cambiar como cambio común"
            )
        if previo.id == cambio.id or previo.id in _ids_cambios_previos_origen(db, cambio):
            raise ReglaDeNegocio(f"El ticket {codigo} ya está en este cambio")
        _validar_cambio_origen(db, previo)
        _cliente_de_ventas([*_ventas_raiz(db, cambio.id), *_ventas_raiz(db, previo.id)])
        avisos = _aviso_plazo(codigo, dias, plazo, "el cambio")
        db.add(CambioOrigen(cambio_id=cambio.id, cambio_previo_id=previo.id,
                            created_at=ahora_db()))
        db.flush()
        return avisos

    _validar_venta_origen(venta)
    ids = _ids_ventas_origen(db, cambio)
    if venta.id in ids:
        raise ReglaDeNegocio(f"El ticket {codigo} ya está en este cambio")
    otras = list(db.execute(select(Venta).where(Venta.id.in_(ids))).scalars()) if ids else []
    _cliente_de_ventas([*_ventas_raiz(db, cambio.id), venta])
    if cambio.tipo == TipoCambio.PROMOCION:
        # El cambio rearma la promoción del ticket: tiene que haber una de
        # grupo, y con varios tickets, la misma en todos.
        promo = _promocion_de(venta)
        if promo is None:
            raise ReglaDeNegocio(
                f"El ticket {codigo} no tuvo un 2x1 ni un 3x2: hacé un cambio común"
            )
        if any(o.promocion_id != promo.id for o in otras):
            raise ReglaDeNegocio(
                "Los tickets de un cambio de promoción tienen que ser de la misma promoción"
            )
    avisos = _aviso_plazo(codigo, dias, plazo, "la venta")
    db.add(CambioOrigen(cambio_id=cambio.id, venta_id=venta.id, created_at=ahora_db()))
    db.flush()
    return avisos


def iniciar_cambio(
    db: Session,
    autor: Usuario,
    tipo: TipoCambio,
    punto_de_venta_id: int,
    codigos_cambio: list[str] | None = None,
    autorizador_id: int | None = None,
    ip_origen: str | None = None,
    *,
    codigo_gift_card: str | None = None,
    clave: str | None = None,
    plataforma_id: int | None = None,
    monto_consumido: Decimal | None = None,
    dispositivo_id: int | None = None,
) -> tuple[Cambio, list[str]]:
    """
    Crea un cambio en estado 'pendiente' con sus tickets.

    Común y promoción llevan uno o más códigos de cambio: lo devuelto de
    todos suma, para que el cliente pueda llevarse algo de más valor. Falla
    no lleva ticket y sí un autorizador. Los canjes de gift card no llevan
    ticket (ver `_datos_del_canje`).

    Retorna (cambio, avisos): los avisos son mensajes informativos (plazo
    vencido) que el frontend debe mostrar pero no bloquean.
    """
    codigos = [c.strip().upper() for c in (codigos_cambio or []) if c and c.strip()]
    if len(set(codigos)) != len(codigos):
        raise ReglaDeNegocio("Hay un código de cambio repetido")

    canje = None
    if tipo in TIPOS_GIFT_CARD:
        if codigos:
            raise ReglaDeNegocio("Un canje de gift card no lleva código de ticket")
        canje = _datos_del_canje(
            db, autor, tipo, punto_de_venta_id, dispositivo_id,
            codigo_gift_card, clave, plataforma_id, monto_consumido, ip_origen,
        )
    elif tipo == TipoCambio.FALLA:
        if codigos:
            raise ReglaDeNegocio("El cambio por falla no lleva ticket")
        if autorizador_id is None:
            raise ReglaDeNegocio("El cambio por falla requiere un autorizador")
        if db.get(Usuario, autorizador_id) is None:
            raise NoEncontrado("Autorizador no encontrado")
    elif not codigos:
        raise ReglaDeNegocio("Ingresá el código de cambio del ticket")

    ahora = ahora_db()
    cambio = Cambio(
        tipo=tipo,
        punto_de_venta_id=punto_de_venta_id,
        usuario_id=autor.id,
        autorizador_id=autorizador_id,
        estado=EstadoCambio.PENDIENTE,
        created_at=ahora,
        updated_at=ahora,
        **(canje or {}),
    )
    db.add(cambio)
    db.flush()

    # Plazo habitual de cambio, de "Ajustes". Pasado, avisa: no bloquea.
    plazo = servicio_configuracion.dias_plazo_cambio(db)
    avisos: list[str] = []
    for codigo in codigos:
        avisos += _sumar_origen(db, cambio, codigo, plazo)

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="cambio.iniciado",
        entidad="cambios",
        entidad_id=cambio.id,
        estado_anterior=None,
        estado_nuevo={
            "tipo": tipo.value, "codigos_cambio": codigos,
            **({"valor_gift_card": str(cambio.valor_gift_card),
                "gift_card_id": cambio.gift_card_id,
                "plataforma_id": cambio.plataforma_id} if canje else {}),
        },
        ip_origen=ip_origen,
    )

    return cambio, avisos


def _datos_del_canje(
    db: Session,
    autor: Usuario,
    tipo: TipoCambio,
    punto_de_venta_id: int,
    dispositivo_id: int | None,
    codigo_gift_card: str | None,
    clave: str | None,
    plataforma_id: int | None,
    monto_consumido: Decimal | None,
    ip_origen: str | None,
) -> dict:
    """
    Lo que reconoce cada canje, validado:
    - virtual: código + clave de una gift card propia (`gift_cards.validar_para_canje`);
      un canje pendiente con la misma gift card se cancela solo.
    - física: el valor fijo de la configuración, sin código.
    - plataforma: una plataforma activa y el monto que consumió la clienta.
    """
    config = servicio_configuracion.config_gift_cards(db)
    if tipo == TipoCambio.GIFT_CARD_VIRTUAL:
        from app.services import gift_cards as servicio_gift_cards

        if not codigo_gift_card or not clave:
            raise ReglaDeNegocio("Ingresá el código de la gift card y la clave")
        gc = servicio_gift_cards.validar_para_canje(
            db, autor, punto_de_venta_id, dispositivo_id, codigo_gift_card, clave, ip_origen
        )
        for abandonado in db.execute(
            select(Cambio).where(Cambio.gift_card_id == gc.id,
                                 Cambio.estado == EstadoCambio.PENDIENTE)
        ).scalars():
            cancelar_cambio(db, autor, abandonado, ip_origen)
        return {"gift_card_id": gc.id, "valor_gift_card": Decimal(gc.valor)}

    if tipo == TipoCambio.GIFT_CARD_FISICA:
        if not config["giftcard_fisica_habilitada"]:
            raise ReglaDeNegocio("La gift card física está deshabilitada.")
        if config["giftcard_fisica_valor"] is None:
            raise ReglaDeNegocio("Falta cargar el valor de la gift card física.")
        return {"valor_gift_card": Decimal(config["giftcard_fisica_valor"])}

    # Plataforma
    from app.models.turno import PlataformaGiftCard

    if not config["giftcard_plataforma_habilitada"]:
        raise ReglaDeNegocio("Las gift cards de plataforma están deshabilitadas.")
    plataforma = db.get(PlataformaGiftCard, plataforma_id) if plataforma_id else None
    if plataforma is None or not plataforma.activo:
        raise ReglaDeNegocio("Elegí una plataforma activa")
    monto = Decimal(str(monto_consumido or 0))
    if monto <= 0:
        raise ReglaDeNegocio("Ingresá el monto consumido en la plataforma")
    return {"plataforma_id": plataforma.id, "valor_gift_card": monto}


def agregar_origen(
    db: Session,
    autor: Usuario,
    cambio: Cambio,
    codigo_cambio: str,
    ip_origen: str | None = None,
) -> tuple[Cambio, list[str]]:
    """Suma otro ticket a un cambio pendiente (mismas validaciones que al iniciar)."""
    if cambio.estado != EstadoCambio.PENDIENTE:
        raise ReglaDeNegocio("Solo se pueden agregar tickets a un cambio pendiente")

    avisos = _sumar_origen(
        db, cambio, codigo_cambio, servicio_configuracion.dias_plazo_cambio(db)
    )
    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="cambio.ticket_agregado",
        entidad="cambios",
        entidad_id=cambio.id,
        estado_nuevo={"codigo_cambio": codigo_cambio.strip().upper()},
        ip_origen=ip_origen,
    )
    return cambio, avisos


def agregar_item_devuelto(
    db: Session,
    cambio: Cambio,
    variante_id: int,
    venta_item_id: int | None = None,
    retiro_mercaderia_id: int | None = None,
    cambio_item_nuevo_id: int | None = None,
) -> tuple[CambioItemDevuelto, list[str]]:
    """
    Agrega un ítem devuelto al cambio pendiente.

    La unidad que el cliente se llevó en un cambio anterior (ticket de un
    cambio) llega con `cambio_item_nuevo_id`; sin él, si la variante es la de
    una unidad de esos tickets todavía no devuelta, se toma esa.

    Para tipos comun/promocion: hace falta el ítem de una de
    las ventas de los tickets. Si no llega `venta_item_id` (el buscador de
    producto del wizard no lo conoce, ver `_venta_item_disponible`), se
    resuelve solo buscándolo en esas ventas. La unidad de un retiro de
    mercadería llega con `retiro_mercaderia_id` (o, si el cambio tiene un
    solo retiro y ninguna venta con esa variante, se toma ese). Para falla:
    siempre None, no hay ticket.

    Retorna (item, avisos) — avisos incluye "ya fue cambiado N veces" si aplica.
    """
    if cambio.estado != EstadoCambio.PENDIENTE:
        raise ReglaDeNegocio("Solo se pueden agregar ítems a un cambio pendiente")
    if cambio.es_canje_gift_card:
        raise ReglaDeNegocio("En un canje de gift card no se devuelven productos.")

    avisos: list[str] = []
    variante = _variante(db, variante_id)
    venta_item = None

    if cambio_item_nuevo_id is not None:
        return _agregar_devuelto_de_cambio(db, cambio, variante, cambio_item_nuevo_id)
    if venta_item_id is None and retiro_mercaderia_id is None:
        unidad = _cambio_item_disponible(db, cambio, variante_id)
        if unidad is not None:
            return _agregar_devuelto_de_cambio(db, cambio, variante, unidad)
        if _ids_cambios_previos_origen(db, cambio) and not (
            _ids_ventas_origen(db, cambio) or _ids_retiros_origen(db, cambio)
        ):
            raise ReglaDeNegocio(
                "Ese producto no es uno de los que se llevó el cliente en los cambios "
                "del ticket, o ya se devolvió"
            )

    retiros = _ids_retiros_origen(db, cambio)
    if retiro_mercaderia_id is not None:
        return _agregar_devuelto_de_retiro(db, cambio, variante, retiro_mercaderia_id)
    if retiros and venta_item_id is None:
        # Sin indicar de qué ticket es: si la variante es la de un retiro del
        # cambio, es esa unidad (el buscador de producto no sabe de tickets).
        # Primero uno todavía no devuelto en este cambio; si todos ya están,
        # el primero, para que el error diga eso.
        del_producto = [
            r for r in retiros if db.get(RetiroMercaderia, r).variante_id == variante_id
        ]
        libres = [r for r in del_producto if not _retiro_en_este_cambio(db, cambio, r)]
        if del_producto:
            return _agregar_devuelto_de_retiro(db, cambio, variante, (libres or del_producto)[0])
        if not _ids_ventas_origen(db, cambio):
            raise ReglaDeNegocio("Ese producto no es el de ningún retiro de mercadería del cambio")

    if cambio.tipo in (TipoCambio.COMUN, TipoCambio.PROMOCION):
        if venta_item_id is None:
            venta_item_id = _venta_item_disponible(db, cambio, variante_id)
        venta_item = db.get(VentaItem, venta_item_id)
        if venta_item is None:
            raise NoEncontrado("Ítem de venta no encontrado")
        if venta_item.venta_id not in _ids_ventas_origen(db, cambio):
            raise ReglaDeNegocio("El ítem no pertenece a ninguno de los tickets del cambio")
        if venta_item.variante_id != variante_id:
            raise ReglaDeNegocio("El ítem de venta no corresponde a la variante indicada")
        if venta_item.id in _en_este_cambio(db, cambio):
            raise ReglaDeNegocio("Ese producto ya está entre los devueltos de este cambio")
        if db.execute(
            _venta_items_ya_devueltos().where(CambioItemDevuelto.venta_item_id == venta_item.id)
        ).first():
            raise ReglaDeNegocio("Ese producto ya se devolvió en otro cambio confirmado")

    # Una unidad de una venta todavía no se cambió nunca: el aviso de
    # "ya fue cambiado" es de las unidades en cadena
    # (`_agregar_devuelto_de_cambio`).
    material = _material_de_variante(db, variante)

    # Valor reconocido — necesitamos una variante nueva de referencia para
    # el cálculo de promo; si todavía no hay items nuevos, usamos la misma
    # variante devuelta (se recalcula al agregar items nuevos si hace falta).
    variante_nueva_ref = variante  # placeholder para calcular_precio_reconocido
    mat_nueva_ref = material

    precio = calcular_precio_reconocido(
        cambio.tipo,
        venta_item,
        variante,
        variante_nueva_ref,
        material,
        mat_nueva_ref,
    )

    tipo_promo = None
    en_promocion = False
    if venta_item and venta_item.en_promocion:
        en_promocion = True
        if venta_item.venta and venta_item.venta.promocion:
            tipo_promo_val = venta_item.venta.promocion.tipo.value
            tipo_promo = TipoPromo(tipo_promo_val) if tipo_promo_val in TipoPromo._value2member_map_ else None

    item = CambioItemDevuelto(
        cambio_id=cambio.id,
        venta_item_id=venta_item_id,
        variante_id=variante_id,
        precio_reconocido=precio,
        en_promocion=en_promocion,
        tipo_promo=tipo_promo,
        material_id=material.id if material else None,
    )
    db.add(item)
    db.flush()
    return item, avisos


def _agregar_devuelto_de_retiro(
    db: Session, cambio: Cambio, variante: Variante, retiro_id: int
) -> tuple[CambioItemDevuelto, list[str]]:
    """
    Ítem devuelto de un cambio cuyo origen es un retiro de mercadería.

    El retiro es de UNA unidad: se devuelve esa variante y una sola vez. Se
    reconoce el precio de lista del momento del retiro —no lo que pagó la
    empleada con su descuento—, igual que un cambio común.
    """
    if retiro_id not in _ids_retiros_origen(db, cambio):
        raise ReglaDeNegocio("Ese retiro de mercadería no es uno de los tickets del cambio")
    retiro = db.get(RetiroMercaderia, retiro_id)
    if retiro is None:
        raise NoEncontrado("Retiro de mercadería no encontrado")
    if retiro.variante_id != variante.id:
        raise ReglaDeNegocio("Ese producto no es el del retiro de mercadería del código")

    if _retiro_en_este_cambio(db, cambio, retiro.id):
        raise ReglaDeNegocio("Ese producto ya está entre los devueltos de este cambio")
    if _retiro_ya_devuelto(db, retiro.id):
        raise ReglaDeNegocio("El producto de ese retiro de mercadería ya se devolvió")

    material = _material_de_variante(db, variante)
    item = CambioItemDevuelto(
        cambio_id=cambio.id,
        venta_item_id=None,
        retiro_mercaderia_id=retiro.id,
        variante_id=variante.id,
        precio_reconocido=Decimal(retiro.precio_lista),
        en_promocion=False,
        tipo_promo=None,
        material_id=material.id if material else None,
    )
    db.add(item)
    db.flush()
    return item, []


def _cambio_item_disponible(db: Session, cambio: Cambio, variante_id: int) -> int | None:
    """
    La unidad de esa variante que el cliente se llevó en alguno de los
    cambios de los tickets y que todavía no devolvió (ni está ya en este
    cambio). None si no hay: puede ser un producto de una venta del cambio.
    """
    previos = _ids_cambios_previos_origen(db, cambio)
    if not previos:
        return None
    en_este = select(CambioItemDevuelto.cambio_item_nuevo_id).where(
        CambioItemDevuelto.cambio_id == cambio.id,
        CambioItemDevuelto.cambio_item_nuevo_id.is_not(None),
    )
    return db.execute(
        select(CambioItemNuevo.id)
        .where(
            CambioItemNuevo.cambio_id.in_(previos),
            CambioItemNuevo.variante_id == variante_id,
            CambioItemNuevo.id.not_in(_cambio_items_ya_devueltos()),
            CambioItemNuevo.id.not_in(en_este),
        )
        .order_by(CambioItemNuevo.id)
        .limit(1)
    ).scalar_one_or_none()


def _agregar_devuelto_de_cambio(
    db: Session, cambio: Cambio, variante: Variante, item_nuevo_id: int
) -> tuple[CambioItemDevuelto, list[str]]:
    """
    Ítem devuelto que el cliente se había llevado en un cambio anterior
    (cambio en cadena). Se reconoce el precio con el que entró en ese cambio
    —el de lista de ese día—, igual que un cambio común reconoce el de lista
    de la compra. Avisa cuántas veces ya se cambió (no bloquea).
    """
    unidad = db.get(CambioItemNuevo, item_nuevo_id)
    if unidad is None:
        raise NoEncontrado("Producto del cambio anterior no encontrado")
    if unidad.cambio_id not in _ids_cambios_previos_origen(db, cambio):
        raise ReglaDeNegocio("Ese producto no es de ninguno de los tickets del cambio")
    if unidad.variante_id != variante.id:
        raise ReglaDeNegocio("Ese producto no es el que se llevó el cliente en ese cambio")
    if db.execute(
        select(CambioItemDevuelto.id).where(
            CambioItemDevuelto.cambio_id == cambio.id,
            CambioItemDevuelto.cambio_item_nuevo_id == unidad.id,
        ).limit(1)
    ).first():
        raise ReglaDeNegocio("Ese producto ya está entre los devueltos de este cambio")
    if db.execute(
        _cambio_items_ya_devueltos().where(CambioItemDevuelto.cambio_item_nuevo_id == unidad.id)
    ).first():
        raise ReglaDeNegocio("Ese producto ya se devolvió en otro cambio confirmado")

    material = _material_de_variante(db, variante)
    item = CambioItemDevuelto(
        cambio_id=cambio.id,
        venta_item_id=None,
        cambio_item_nuevo_id=unidad.id,
        variante_id=variante.id,
        precio_reconocido=Decimal(unidad.precio_actual),
        en_promocion=False,
        tipo_promo=None,
        material_id=material.id if material else None,
    )
    db.add(item)
    db.flush()

    veces = len(cadena_de(db, unidad.cambio_id))
    aviso = f"Este producto ya se cambió {veces} vez{'es' if veces > 1 else ''} antes."
    return item, [aviso]


def agregar_item_nuevo(
    db: Session,
    cambio: Cambio,
    variante_id: int,
) -> tuple[CambioItemNuevo, str | None]:
    """
    Agrega un producto nuevo que el cliente se lleva. Devuelve el ítem y un
    aviso si no hay stock en el local: el mismo de la venta, que no bloquea.
    """
    if cambio.estado != EstadoCambio.PENDIENTE:
        raise ReglaDeNegocio("Solo se pueden agregar ítems a un cambio pendiente")

    variante = _variante(db, variante_id)
    if cambio.tipo == TipoCambio.PROMOCION:
        promo = _promocion_del_cambio(db, cambio)
        if not _entra_en_promocion(db, promo, variante):
            raise ReglaDeNegocio(
                f"Ese producto no entra en la promoción «{promo.nombre}»: para "
                "llevarlo hacé un cambio común"
            )
    material = _material_de_variante(db, variante)
    # Se calcula antes de sumar el ítem: las unidades que ya están en el
    # cambio cuentan, la que se está agregando todavía no. Se cuentan con
    # una consulta y no con `cambio.items_nuevos`: leer la relación acá la
    # dejaría cargada sin el ítem nuevo, y `confirmar_cambio` vería la
    # lista vieja.
    ya_agregadas = db.execute(
        select(func.count()).select_from(CambioItemNuevo).where(
            CambioItemNuevo.cambio_id == cambio.id,
            CambioItemNuevo.variante_id == variante_id,
        )
    ).scalar_one()
    aviso = servicio_stock.aviso_sin_stock(
        db, variante, cambio.punto_de_venta_id, ya_agregadas=ya_agregadas
    )

    precio_actual = Decimal(variante.precio_venta_efectivo)

    item = CambioItemNuevo(
        cambio_id=cambio.id,
        variante_id=variante_id,
        precio_actual=precio_actual,
        material_id=material.id if material else None,
    )
    db.add(item)
    db.flush()
    return item, aviso


def calcular_diferencia(db: Session, cambio: Cambio) -> dict:
    """
    Calcula la diferencia actual del cambio pendiente.

    Para cambios de promoción con productos nuevos: el precio reconocido de
    los devueltos sale de rearmar la promoción (ver `_rearmar_promocion`).
    """
    db.refresh(cambio)

    if cambio.tipo == TipoCambio.PROMOCION and cambio.items_nuevos:
        _rearmar_promocion(db, cambio, _promocion_del_cambio(db, cambio))
        db.flush()
    # En un canje, la gift card ocupa el lugar de lo devuelto.
    total_devuelto = sum(
        (Decimal(i.precio_reconocido) for i in cambio.items_devueltos), Decimal("0")
    ) + Decimal(cambio.valor_gift_card or 0)

    total_nuevo = sum((Decimal(i.precio_actual) for i in cambio.items_nuevos), Decimal("0"))
    diferencia = total_nuevo - total_devuelto
    a_favor = diferencia < 0
    sobrante = -diferencia if a_favor and cambio.es_canje_gift_card else Decimal("0")

    if sobrante:
        mensaje = f"Sobran ${sobrante:,.0f} que se pierden: ofrecele algo más a la clienta.".replace(",", ".")
    elif a_favor:
        mensaje = (
            "La diferencia queda a favor del cliente. No se devuelve en dinero: "
            "el cliente puede llevar más productos o la pierde."
        )
    else:
        mensaje = None
    return {
        "diferencia": diferencia,
        "total_devuelto": total_devuelto,
        "total_nuevo": total_nuevo,
        "a_favor_cliente": a_favor,
        "valor_gift_card": cambio.valor_gift_card,
        "sobrante": sobrante,
        "mensaje": mensaje,
    }


def _controlar_que_no_se_devolvio_antes(db: Session, cambio: Cambio) -> None:
    """
    Al confirmar: ninguno de sus devueltos puede estar ya en OTRO cambio
    confirmado. Pasa si dos cambios pendientes tomaron la misma unidad (los
    pendientes no reservan) y el otro se confirmó primero.
    """
    for item in cambio.items_devueltos:
        if item.retiro_mercaderia_id is not None and _retiro_ya_devuelto(
            db, item.retiro_mercaderia_id, excepto_cambio_id=cambio.id
        ):
            raise ReglaDeNegocio(
                "El producto de ese retiro de mercadería ya se devolvió en otro cambio confirmado"
            )
    en_cadena = [i.cambio_item_nuevo_id for i in cambio.items_devueltos if i.cambio_item_nuevo_id]
    if en_cadena:
        repetidos = set(db.execute(
            _cambio_items_ya_devueltos(excepto_cambio_id=cambio.id)
            .where(CambioItemDevuelto.cambio_item_nuevo_id.in_(en_cadena))
        ).scalars())
        if repetidos:
            codigos = [
                i.variante.codigo_con_verificador
                for i in cambio.items_devueltos if i.cambio_item_nuevo_id in repetidos
            ]
            raise ReglaDeNegocio(f"{', '.join(codigos)} ya se devolvió en otro cambio confirmado")
    ids = _en_este_cambio(db, cambio)
    if not ids:
        return
    repetidos = set(db.execute(
        _venta_items_ya_devueltos(excepto_cambio_id=cambio.id)
        .where(CambioItemDevuelto.venta_item_id.in_(ids))
    ).scalars())
    if repetidos:
        codigos = [
            i.variante.codigo_con_verificador
            for i in cambio.items_devueltos if i.venta_item_id in repetidos
        ]
        raise ReglaDeNegocio(
            f"{', '.join(codigos)} ya se devolvió en otro cambio confirmado"
        )


def confirmar_cambio(
    db: Session,
    autor: Usuario,
    cambio: Cambio,
    medio_pago_diferencia_id: int | None = None,
    plan_cuotas_diferencia_id: int | None = None,
    notas: str | None = None,
    ip_origen: str | None = None,
) -> Cambio:
    """
    Confirma el cambio: mueve el stock, ajusta puntos y genera el código nuevo.

    Todo en una sola transacción — si algo falla, nada se aplica.
    """
    if cambio.estado != EstadoCambio.PENDIENTE:
        raise ReglaDeNegocio("Solo se pueden confirmar cambios en estado pendiente")
    if not cambio.items_devueltos and not cambio.es_canje_gift_card:
        raise ReglaDeNegocio("El cambio debe tener al menos un ítem devuelto")
    if not cambio.items_nuevos:
        raise ReglaDeNegocio("El cambio debe tener al menos un ítem nuevo")
    # Un pendiente no reserva nada: su venta pudo anularse mientras tanto, y
    # la anulación ya devolvió todo al stock. Confirmarlo lo devolvería otra vez.
    # Con el lock de esas ventas, una anulación simultánea espera a que esto termine.
    # Las ventas raíz: también las de las cadenas de los tickets de cambios.
    raices = _ventas_raiz(db, cambio.id)
    bloquear_ventas(db, [v.id for v in raices])
    for venta in raices:
        if venta.estado != EstadoVenta.CONFIRMADA:
            raise ReglaDeNegocio(
                f"La venta {venta.numero} del ticket fue anulada: el cambio no se "
                "puede confirmar"
            )
    _controlar_que_no_se_devolvio_antes(db, cambio)

    calculo = calcular_diferencia(db, cambio)
    diferencia = calculo["diferencia"]

    if diferencia > 0 and medio_pago_diferencia_id is None:
        raise ReglaDeNegocio(
            f"La diferencia es ${diferencia:.2f}. Indicá el medio de pago."
        )

    # La diferencia cobrada entra a la caja del turno abierto del local, por
    # su medio de pago: la suman el arqueo y Movimientos de caja. Sin turno
    # no hay caja donde registrarla, igual que una seña o un cobro de
    # joyero. Sin diferencia a cobrar no se exige turno: no entra plata.
    from app.services.turnos import turno_para_operar

    turno = None
    if diferencia > 0:
        from app.services import medios_pago as servicio_medios

        medio = servicio_medios.obtener_medio(db, medio_pago_diferencia_id)
        if not medio.activo:
            raise ReglaDeNegocio(f"El medio de pago '{medio.nombre}' está inactivo")
        if medio.es_sena:
            raise ReglaDeNegocio("La diferencia de un cambio no se puede pagar con una seña")
        turno = turno_para_operar(cambio.punto_de_venta_id, db)
    elif cambio.es_canje_gift_card:
        # Un canje siempre va al turno: lo suma la línea informativa "Gift
        # cards canjeadas" del arqueo aunque no haya diferencia a cobrar.
        turno = turno_para_operar(cambio.punto_de_venta_id, db)

    antes = snapshot(cambio)

    # ── Gift card propia: un solo uso (UPDATE condicional) ──────────────────
    if cambio.tipo == TipoCambio.GIFT_CARD_VIRTUAL:
        from app.services import gift_cards as servicio_gift_cards

        servicio_gift_cards.marcar_usada(db, cambio.gift_card, cambio, autor, ip_origen)

    # ── Stock: devolver ítems entregados por el cliente ─────────────────────
    # Agrupado por (variante, venta de la unidad): con varios tickets, cada
    # devolución queda referida a la venta de la que salió.
    conteo_devueltos: dict[tuple[int, int | None], int] = {}
    for item in cambio.items_devueltos:
        clave = (item.variante_id, item.venta_item.venta_id if item.venta_item else None)
        conteo_devueltos[clave] = conteo_devueltos.get(clave, 0) + 1

    for (variante_id, venta_id), cantidad in conteo_devueltos.items():
        servicio_stock.aplicar_movimiento(
            db,
            autor,
            tipo=TipoMovimiento.DEVOLUCION_VENTA,
            variante_id=variante_id,
            cantidad=cantidad,
            punto_venta_destino_id=cambio.punto_de_venta_id,
            referencia_venta_id=venta_id,
            notas=f"Cambio #{cambio.id}: devolución",
            ip_origen=ip_origen,
        )

    # ── Stock: descontar ítems nuevos que se lleva el cliente ───────────────
    # Con `permitir_faltante`, igual que la venta: si la vendedora tiene el
    # producto en la mano y el sistema dice 0, el que está mal es el
    # sistema. El negativo queda como señal para auditar ese artículo; la
    # pantalla ya avisó y pidió confirmación al agregarlo.
    conteo_nuevos: dict[int, int] = {}
    for item in cambio.items_nuevos:
        conteo_nuevos[item.variante_id] = conteo_nuevos.get(item.variante_id, 0) + 1

    for variante_id, cantidad in conteo_nuevos.items():
        servicio_stock.aplicar_movimiento(
            db,
            autor,
            tipo=TipoMovimiento.VENTA,
            variante_id=variante_id,
            cantidad=cantidad,
            punto_venta_origen_id=cambio.punto_de_venta_id,
            referencia_venta_id=None,
            permitir_faltante=True,
            notas=f"Cambio #{cambio.id}: productos nuevos",
            ip_origen=ip_origen,
        )

    # ── Puntos: restar los de lo devuelto, sumar los de lo nuevo ────────────
    # Por la regla de mismo cliente, todos los tickets con cliente son del
    # mismo: se le restan los puntos de lo devuelto de cada venta (referidos
    # a esa venta) y se le suman los de lo nuevo.
    from app.models.cliente import TipoPunto

    # Con tickets de cambios, las ventas son las raíz de cada cadena. Lo
    # devuelto en cadena resta contra la venta que recibió los puntos de lo
    # nuevo en ese cambio anterior (`_venta_de_puntos`).
    # Un canje de gift card nunca suma puntos: se sumaron al venderla.
    ventas_origen = [] if cambio.es_canje_gift_card else raices
    cliente_id = _cliente_de_ventas(ventas_origen)
    if cliente_id is not None:
        devuelto_por_venta: dict[int, Decimal] = {}
        for item in cambio.items_devueltos:
            vid = None
            if item.venta_item is not None:
                vid = item.venta_item.venta_id
            elif item.cambio_item_nuevo is not None:
                venta_puntos = _venta_de_puntos(_ventas_raiz(db, item.cambio_item_nuevo.cambio_id))
                vid = venta_puntos.id if venta_puntos else None
            if vid is not None:
                devuelto_por_venta[vid] = devuelto_por_venta.get(vid, Decimal("0")) + item.precio_reconocido
        for venta in ventas_origen:
            if venta.cliente_id is None:
                continue
            puntos_a_restar = servicio_clientes.puntos_por_venta(
                db, devuelto_por_venta.get(venta.id, Decimal("0"))
            )
            if puntos_a_restar > 0:
                servicio_clientes.registrar_movimiento_puntos(
                    db,
                    autor,
                    cliente_id=cliente_id,
                    tipo=TipoPunto.AJUSTE,
                    cantidad=-puntos_a_restar,
                    venta_id=venta.id,
                    descripcion=f"Cambio #{cambio.id}: ítems devueltos",
                    ip_origen=ip_origen,
                )
        puntos_nuevos = servicio_clientes.puntos_por_venta(db, calculo["total_nuevo"])
        if puntos_nuevos > 0:
            primera = _venta_de_puntos(ventas_origen)
            servicio_clientes.registrar_movimiento_puntos(
                db,
                autor,
                cliente_id=cliente_id,
                tipo=TipoPunto.ACUMULACION,
                cantidad=puntos_nuevos,
                venta_id=primera.id,
                descripcion=f"Cambio #{cambio.id}: ítems nuevos",
                ip_origen=ip_origen,
            )

    # ── Generar nuevo código de cambio para los ítems nuevos ────────────────
    # El mismo generador que la venta y el retiro de mercadería: un solo
    # largo, un solo alfabeto y la unicidad contra los tres orígenes.
    codigo_nuevo = generar_codigo_cambio(db)

    # ── Contador de cambios previos ─────────────────────────────────────────
    # Cambios confirmados que comparten alguno de los tickets de este, más
    # los anteriores de las cadenas de sus tickets de cambio.
    previos_ids: set[int] = set()
    for columna, ids in (
        (CambioOrigen.venta_id, _ids_ventas_origen(db, cambio)),
        (CambioOrigen.retiro_mercaderia_id, _ids_retiros_origen(db, cambio)),
        (CambioOrigen.cambio_previo_id, _ids_cambios_previos_origen(db, cambio)),
    ):
        if ids:
            previos_ids |= set(db.execute(
                select(Cambio.id)
                .join(CambioOrigen, CambioOrigen.cambio_id == Cambio.id)
                .where(columna.in_(ids), Cambio.estado == EstadoCambio.CONFIRMADO,
                       Cambio.id != cambio.id)
            ).scalars())
    for previo_id in _ids_cambios_previos_origen(db, cambio):
        previos_ids |= {c.id for c in cadena_de(db, previo_id)}
    previos = len(previos_ids)
    cambio.contador_cambios_previos = previos

    # ── Cerrar el cambio ────────────────────────────────────────────────────
    cambio.diferencia = diferencia
    cambio.medio_pago_diferencia_id = medio_pago_diferencia_id if diferencia > 0 else None
    cambio.plan_cuotas_diferencia_id = plan_cuotas_diferencia_id if diferencia > 0 else None
    cambio.turno_id = turno.id if turno else None
    cambio.codigo_cambio_nuevo = codigo_nuevo
    cambio.notas = notas
    cambio.estado = EstadoCambio.CONFIRMADO
    cambio.updated_at = ahora_db()
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="cambio.confirmado",
        entidad="cambios",
        entidad_id=cambio.id,
        estado_anterior=antes,
        estado_nuevo=snapshot(cambio),
        ip_origen=ip_origen,
    )

    return cambio


def cancelar_cambio(
    db: Session,
    autor: Usuario,
    cambio: Cambio,
    ip_origen: str | None = None,
) -> Cambio:
    """Cancela un cambio pendiente sin efectos en stock ni puntos."""
    if cambio.estado != EstadoCambio.PENDIENTE:
        raise ReglaDeNegocio("Solo se pueden cancelar cambios en estado pendiente")

    antes = snapshot(cambio)
    cambio.estado = EstadoCambio.CANCELADO
    cambio.updated_at = ahora_db()
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="cambio.cancelado",
        entidad="cambios",
        entidad_id=cambio.id,
        estado_anterior=antes,
        estado_nuevo=snapshot(cambio),
        ip_origen=ip_origen,
    )
    return cambio


def listar_cambios(
    db: Session,
    punto_de_venta_id: int | None = None,
    tipo: TipoCambio | None = None,
    estado: EstadoCambio | None = None,
    pagina: int = 1,
    tamano: int = 20,
) -> tuple[list[Cambio], int]:
    from sqlalchemy import func as sqlfunc

    consulta = (
        select(Cambio)
        .options(
            joinedload(Cambio.punto_de_venta),
            joinedload(Cambio.usuario),
            joinedload(Cambio.origenes).joinedload(CambioOrigen.venta),
            joinedload(Cambio.origenes).joinedload(CambioOrigen.retiro_mercaderia),
        )
        .order_by(Cambio.created_at.desc())
    )

    if punto_de_venta_id:
        consulta = consulta.where(Cambio.punto_de_venta_id == punto_de_venta_id)
    if tipo:
        consulta = consulta.where(Cambio.tipo == tipo)
    if estado:
        consulta = consulta.where(Cambio.estado == estado)

    total = db.execute(
        select(sqlfunc.count()).select_from(consulta.subquery())
    ).scalar_one()

    filas = (
        db.execute(consulta.offset((pagina - 1) * tamano).limit(tamano))
        .unique().scalars().all()
    )
    return filas, total
