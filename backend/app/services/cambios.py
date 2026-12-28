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
- La diferencia a pagar es en UN pago: nunca en cuotas (ver
  `medios_pago.medios_para_cobrar_en_un_pago`).
- Cambio por el MISMO producto (mismo código u otra variante: talle o
  color): esa unidad no paga diferencia aunque el precio haya subido. Ver
  `_valuar_mismo_producto`.
- Todo el efecto (stock, puntos, nuevo código) va en una sola transacción.
"""

from datetime import date, timedelta
from decimal import Decimal, ROUND_FLOOR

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
from app.models.promocion import TipoPromocion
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


# ── Productos comprados en promoción ────────────────────────────────────────

# Lo que vale una unidad de un 2x1 / 3x2 cuando lo que se lleva NO estaba en
# esa promoción: la parte de su lista que en promedio se pagó (1 de 2, 2 de
# 3). 66% exacto, como lo definió el negocio, no dos tercios.
_VALOR_SIN_PROMO: dict[TipoPromocion, Decimal] = {
    TipoPromocion.DOS_X_UNO: Decimal("0.50"),
    TipoPromocion.TRES_X_DOS: Decimal("0.66"),
}


def _repartir(devueltos: list[CambioItemDevuelto], total: Decimal) -> None:
    """
    Reparte `total` entre los devueltos en proporción a su precio de lista.
    El último lleva el resto del redondeo, para que la suma cierre exacta.
    """
    listas = [Decimal(d.venta_item.precio_lista) for d in devueltos]
    suma_listas = sum(listas, Decimal("0"))
    asignado = Decimal("0")
    for k, d in enumerate(devueltos):
        if k == len(devueltos) - 1:
            parte = total - asignado
        elif suma_listas > 0:
            parte = (total * listas[k] / suma_listas).quantize(
                Decimal("0.01"), rounding=ROUND_FLOOR
            )
        else:
            parte = Decimal("0")
        d.precio_reconocido = parte
        asignado += parte


def _promo_de(d: CambioItemDevuelto):
    """
    (foto de la promoción, valor fuera de la promo) si la unidad devuelta
    viene de una promoción; None si no.

    - De una venta: si entró en la promoción (`en_grupo_promocion`). Fuera
      de la promo vale el 50% de su lista en un 2x1, el 66% en un 3x2, y lo
      que pagó en una de porcentaje.
    - De un cambio anterior (en cadena): si esa unidad heredó la promoción
      de la que se devolvió entonces (`CambioItemNuevo.promocion_aplicada`).
    """
    vi = d.venta_item
    if vi is not None and vi.en_grupo_promocion and vi.venta.promocion_aplicada is not None:
        foto = vi.venta.promocion_aplicada
        if foto.tipo == TipoPromocion.PORCENTAJE:
            return foto, Decimal(vi.precio_final)
        lista = Decimal(vi.precio_lista)
        return foto, (lista * _VALOR_SIN_PROMO[foto.tipo]).quantize(
            Decimal("0.01"), rounding=ROUND_FLOOR
        )
    unidad = d.cambio_item_nuevo
    if unidad is not None and unidad.promocion_aplicada is not None:
        return unidad.promocion_aplicada, Decimal(unidad.valor_fuera_de_promo)
    return None


def _pasar_promo(d: CambioItemDevuelto, nueva: CambioItemNuevo, completo: Decimal) -> None:
    """
    La nueva que tomó el lugar de una devuelta de promo HEREDA la promoción:
    se lleva el mismo descuento (lo que la devuelta vale completa menos lo
    que vale fuera de la promo). Así, si mañana la cambia por otra cosa, vale
    lo mismo que habría valido la devuelta original, y no se puede pasar por
    un cambio intermedio para cobrar la promo completa.
    """
    promo = _promo_de(d)
    if promo is None:
        return
    foto, fuera = promo
    descuento = max(completo - fuera, Decimal("0"))
    nueva.promocion_aplicada = foto
    nueva.valor_fuera_de_promo = max(_valor_de_unidad(nueva) - descuento, Decimal("0"))


def _valuar_promociones(
    db: Session,
    cambio: Cambio,
    excluir_devueltos: set[int] = frozenset(),
    excluir_nuevos: set[int] = frozenset(),
) -> None:
    """
    Fija el precio reconocido de las unidades devueltas que ENTRARON en una
    promoción en su venta (`VentaItem.en_grupo_promocion`). El resto de lo
    devuelto no se toca: vale su precio de lista, como cualquier compra.

    La regla mira si lo que se lleva estaba en la MISMA promoción, tal como
    era en el momento de la compra (la foto `Venta.promocion_aplicada`, no la
    promo de hoy; un producto de sus categorías cargado después también
    cuenta):
      - Si estaba: la unidad vale el 100% de su lista del día de la compra.
      - Si no estaba: en un 2x1 vale el 50% de su lista y en un 3x2 el 66%;
        en una de porcentaje, lo que pagó por ella.

    Con varias unidades se empareja uno a uno: las devueltas, de la más cara
    a la más barata, toman cada una la nueva más cara todavía libre que
    estaba en su promoción. Cada nueva sirve para una sola devuelta.

    Tope: si de un ticket se devuelven TODAS las unidades de la promoción y
    el cliente se lleva menos joyas de las que devolvió, por ellas no se
    reconoce más de lo que pagó. (Pagó $40.000 por un 2x1 de $40.000 +
    $12.000 y se lleva una sola de $52.000: se le reconocen $40.000.)

    Lo ya emparejado por mismo producto (`_valuar_mismo_producto`) queda
    afuera: esas devueltas no se tocan, esas nuevas no se usan, y el tope
    mira solo las unidades de la promo que quedaron libres.

    Una unidad que el cliente se llevó en un cambio anterior en lugar de
    una de promo hereda esa promoción (`_promo_de`) y se valúa igual; la
    nueva que la reemplaza la hereda a su vez (`_pasar_promo`). El tope por
    ticket es solo de las unidades de una venta.

    LÍMITE CONOCIDO (decisión de Sergio, 2026-12-23: documentarlo por ahora):
    una unidad que viene de un cambio anterior no apunta a la venta de su
    promo ni guarda cuánto se pagó por ella, así que el tope no la cuenta.
    En un 2x1 de $40.000 + $12.000 (pagó $40.000), devolver las dos y
    llevarse una sola de $52.000 de la promo reconoce $40.000 (tope); pero
    cambiar primero las dos por las mismas y después esas dos por la de
    $52.000 reconoce $46.000 (100% + 50%). Cerrarlo: guardar en
    `CambioItemNuevo` la venta de origen de la promo y lo pagado, y agrupar
    el tope por esa venta contando también las unidades heredadas.
    """
    de_promo = [
        d for d in cambio.items_devueltos
        if d.id not in excluir_devueltos and _promo_de(d) is not None
    ]
    if not de_promo:
        return

    # ---- Uno a uno -------------------------------------------------------
    nuevos_libres = [n for n in cambio.items_nuevos if n.id not in excluir_nuevos]
    libres = sorted(nuevos_libres, key=lambda n: (-Decimal(n.precio_actual), n.id))
    for d in sorted(de_promo, key=lambda d: (-Decimal(d.precio_reconocido), d.id)):
        foto, fuera = _promo_de(d)
        completo = Decimal(d.precio_reconocido)  # su valor normal, recién puesto
        pareja = next(
            (
                n for n in libres
                if servicio_promociones.foto_alcanza(db, foto, n.variante.producto)
            ),
            None,
        )
        if pareja is not None:
            libres.remove(pareja)
            d.precio_reconocido = completo
            _pasar_promo(d, pareja, completo)
        else:
            d.precio_reconocido = fuera

    # ---- Tope por ticket -------------------------------------------------
    ya_devueltos = set(db.execute(
        _venta_items_ya_devueltos(excepto_cambio_id=cambio.id)
    ).scalars())
    por_venta: dict[int, list[CambioItemDevuelto]] = {}
    for d in de_promo:
        if d.venta_item is None:
            continue
        por_venta.setdefault(d.venta_item.venta_id, []).append(d)
    emparejados = {
        d.venta_item_id for d in cambio.items_devueltos if d.id in excluir_devueltos
    }
    for venta_id, devueltos in por_venta.items():
        venta = devueltos[0].venta_item.venta
        de_la_promo = {
            i.id for i in venta.items
            if i.en_grupo_promocion and i.id not in ya_devueltos and i.id not in emparejados
        }
        if {d.venta_item_id for d in devueltos} != de_la_promo:
            continue
        if len(nuevos_libres) >= len(devueltos):
            continue
        pagado = sum((Decimal(d.venta_item.precio_final) for d in devueltos), Decimal("0"))
        reconocido = sum((Decimal(d.precio_reconocido) for d in devueltos), Decimal("0"))
        if reconocido > pagado:
            _repartir(devueltos, pagado)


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
    Es el valor NORMAL. Si se lleva el mismo producto, `_valuar_mismo_producto`
    lo sube a lo que vale hoy la que se lleva (no paga aumento).

    CAMBIO COMÚN (comun):
      precio_lista del venta_item — el valor de lista al momento de la compra,
      SIN descuentos. Nunca precio_final. Si la unidad entró en una promoción
      de su venta, `_valuar_promociones` lo ajusta con la regla de promos
      cuando se calcula la diferencia.

    CAMBIO POR FALLA (falla):
      Precio de venta ACTUAL de la variante devuelta (sin historial).
      Siempre 100%.

    `promocion` ya no se crea (ver `iniciar_cambio`); queda en la enum por los
    cambios confirmados antes de la regla nueva. Los canjes de gift card no
    devuelven productos (ver `iniciar_cambio`).
    """
    if tipo == TipoCambio.COMUN:
        if venta_item is None:
            raise ReglaDeNegocio("El cambio común requiere el ítem de venta original")
        return Decimal(venta_item.precio_lista)

    if tipo == TipoCambio.FALLA:
        return Decimal(variante_devuelta.precio_venta_efectivo)

    raise ReglaDeNegocio(f"Tipo de cambio desconocido: {tipo}")


def _valor_de_unidad(unidad: CambioItemNuevo) -> Decimal:
    """
    Lo que vale, devuelta en un cambio en cadena, una unidad que el cliente
    se llevó en un cambio anterior: el precio de ese día, salvo que se la
    haya llevado por el mismo producto sin pagar el aumento (entonces lo que
    de verdad pagó, `valor_reconocible`).
    """
    if unidad.valor_reconocible is not None:
        return Decimal(unidad.valor_reconocible)
    return Decimal(unidad.precio_actual)


def _valor_normal(db: Session, cambio: Cambio, d: CambioItemDevuelto) -> Decimal:
    """
    Lo que vale la unidad devuelta sin la regla de mismo producto ni la de
    promociones, según de dónde viene. Se recalcula cada vez que se calcula
    la diferencia: así, si la pareja de mismo producto se va, el valor vuelve
    a ser el de siempre.
    """
    if d.cambio_item_nuevo is not None:
        return _valor_de_unidad(d.cambio_item_nuevo)
    if d.retiro_mercaderia_id is not None:
        return Decimal(db.get(RetiroMercaderia, d.retiro_mercaderia_id).precio_lista)
    return calcular_precio_reconocido(
        cambio.tipo, d.venta_item, d.variante, d.variante, None, None
    )


def _valuar_mismo_producto(
    db: Session, cambio: Cambio
) -> tuple[set[int], set[int]]:
    """
    Cambio por el MISMO producto (mismo código u otra variante del mismo
    producto: talle o color): esa unidad no paga diferencia aunque el precio
    haya subido. Se le reconoce lo que vale hoy la que se lleva; si bajó, se
    queda con su valor normal (no pierde lo que tenía a favor).

    Uno a uno: las devueltas, de la de más valor a la de menos, toman cada
    una la nueva más cara todavía libre del mismo producto. Lo demás es un
    cambio normal. Vale para todos los tipos y orígenes.

    La nueva emparejada guarda en `valor_reconocible` lo que de verdad
    está pagado, para el próximo cambio en cadena (ver `_valor_de_unidad`),
    y hereda la promoción de la devuelta si tenía (`_pasar_promo`).

    Devuelve (ids de devueltas emparejadas, ids de nuevas usadas).
    """
    for n in cambio.items_nuevos:
        n.valor_reconocible = None
        n.promocion_aplicada = None
        n.valor_fuera_de_promo = None
    libres = sorted(cambio.items_nuevos, key=lambda n: (-Decimal(n.precio_actual), n.id))
    devueltos_usados: set[int] = set()
    nuevos_usados: set[int] = set()
    for d in sorted(
        cambio.items_devueltos, key=lambda d: (-Decimal(d.precio_reconocido), d.id)
    ):
        pareja = next(
            (n for n in libres if n.variante.producto_id == d.variante.producto_id), None
        )
        if pareja is None:
            continue
        libres.remove(pareja)
        devueltos_usados.add(d.id)
        nuevos_usados.add(pareja.id)
        normal = Decimal(d.precio_reconocido)
        precio = Decimal(pareja.precio_actual)
        d.precio_reconocido = max(normal, precio)
        # El aumento no se cobró: la nueva queda pagada solo hasta `normal`.
        # Si mañana la cambia por otra cosa, vale eso y no su precio de hoy.
        pareja.valor_reconocible = normal if precio > normal else None
        # Si la devuelta era de una promoción, la nueva la hereda.
        _pasar_promo(d, pareja, normal)
    return devueltos_usados, nuevos_usados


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

    # Solo confirmado: el código se genera al confirmar, y un cambio anulado
    # después ya no tiene nada en poder del cliente (lo que se llevó volvió).
    previo = db.execute(
        select(Cambio).where(Cambio.codigo_cambio_nuevo == codigo_clean)
    ).scalar_one_or_none()
    if previo is not None and previo.estado == EstadoCambio.ANULADO:
        raise ReglaDeNegocio(
            f"El cambio #{previo.id} que dio el código '{codigo_clean}' se anuló: "
            "el ticket ya no sirve"
        )
    if previo is None or previo.estado != EstadoCambio.CONFIRMADO:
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


def producto_de(variante: Variante) -> dict:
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
    ticket, cambiados otro día). Por cada uno, cuándo, dónde, qué devolvió,
    qué se llevó y el código nuevo que dio.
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
            # El ticket que dio: con ese se sigue cambiando lo que se llevó.
            "codigo_cambio_nuevo": c.codigo_cambio_nuevo,
            "devueltos": [producto_de(i.variante) for i in sorted(c.items_devueltos, key=lambda i: i.id)],
            "nuevos": [producto_de(i.variante) for i in sorted(c.items_nuevos, key=lambda i: i.id)],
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
            **producto_de(variante),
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
            _item(i.variante, _valor_de_unidad(i), i.id not in usados, item_nuevo_id=i.id)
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
    _cliente_de_ventas([*_ventas_raiz(db, cambio.id), venta])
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

    Común lleva uno o más códigos de cambio: lo devuelto de todos suma, para
    que el cliente pueda llevarse algo de más valor. Falla no lleva ticket y
    sí un autorizador. Los canjes de gift card no llevan ticket (ver
    `_datos_del_canje`).

    No hay más "cambio de promoción": lo comprado en promoción se cambia como
    común y el sistema lo valúa solo (`_valuar_promociones`).

    Retorna (cambio, avisos): los avisos son mensajes informativos (plazo
    vencido) que el frontend debe mostrar pero no bloquean.
    """
    codigos = [c.strip().upper() for c in (codigos_cambio or []) if c and c.strip()]
    if len(set(codigos)) != len(codigos):
        raise ReglaDeNegocio("Hay un código de cambio repetido")

    if tipo == TipoCambio.PROMOCION:
        raise ReglaDeNegocio(
            "Ya no hace falta elegir cambio de promoción: hacé un cambio común, "
            "el sistema detecta solo lo que se compró en promoción"
        )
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

    if cambio.tipo == TipoCambio.COMUN:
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

    # Si la unidad entró en la promoción de su venta (pagada o gratis), queda
    # marcada con el tipo de esa promo: es lo que la pantalla muestra y lo que
    # `_valuar_promociones` usa para valuarla.
    tipo_promo = None
    en_promocion = False
    foto = venta_item.venta.promocion_aplicada if venta_item else None
    if venta_item and venta_item.en_grupo_promocion and foto is not None:
        en_promocion = True
        tipo_promo = TipoPromo(foto.tipo.value)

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
    —el de lista de ese día, o lo pagado si se la llevó por el mismo producto
    sin pagar el aumento (`_valor_de_unidad`)—, igual que un cambio común reconoce el de lista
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
        precio_reconocido=_valor_de_unidad(unidad),
        # Si heredó una promoción, se marca como cualquier unidad de promo.
        en_promocion=unidad.promocion_aplicada is not None,
        tipo_promo=(
            TipoPromo(unidad.promocion_aplicada.tipo.value)
            if unidad.promocion_aplicada is not None else None
        ),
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
    # Lo que se lleva tiene que estar a la venta, como en una venta. Lo que
    # devuelve no: vuelve aunque el producto se haya dado de baja.
    from app.services.productos import exigir_activo

    exigir_activo(variante, "cambiar")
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

    Lo reconocido depende de lo que se lleva, por eso se recalcula acá cada
    vez: primero la regla de mismo producto (`_valuar_mismo_producto`) y,
    en un cambio común, con lo que quedó libre, la de promociones
    (`_valuar_promociones`).
    """
    db.refresh(cambio)

    # Solo un pendiente se revalúa: en uno confirmado o cancelado lo
    # reconocido es historia y se lee tal como quedó. Si no, consultar la
    # diferencia (GET, con permiso de ver) reescribiría un cambio cerrado.
    mismo_producto = 0
    if cambio.estado == EstadoCambio.PENDIENTE:
        for d in cambio.items_devueltos:
            d.precio_reconocido = _valor_normal(db, cambio, d)
        devueltos, nuevos = _valuar_mismo_producto(db, cambio)
        mismo_producto = len(devueltos)
        if cambio.tipo == TipoCambio.COMUN:
            _valuar_promociones(db, cambio, devueltos, nuevos)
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
        "unidades_mismo_producto": mismo_producto,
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


_SOLO_UN_PAGO = "La diferencia de un cambio se paga en un pago, sin cuotas"


def _plan_en_un_pago(db: Session, medio, monto: Decimal, plan_id: int | None) -> int | None:
    """
    El plan con el que se guarda el pago de la diferencia, que es siempre en
    UN pago (misma regla que el listado, `medios_para_cobrar_en_un_pago`):
      - medio sin plan (efectivo, débito): no lleva plan;
      - medio con planes (tarjeta): su plan de 1 cuota; si no llega, el único;
      - medio que solo cobra en cuotas: no se puede usar.
    """
    from app.services import medios_pago as servicio_medios

    if not servicio_medios.requiere_plan(medio):
        if plan_id is not None:
            raise ReglaDeNegocio(_SOLO_UN_PAGO)
        return None
    planes = servicio_medios.planes_en_un_pago(db, medio, monto)
    if not planes:
        raise ReglaDeNegocio(
            f"'{medio.nombre}' solo cobra en cuotas: la diferencia de un cambio "
            "se paga en un pago"
        )
    if plan_id is None:
        if len(planes) > 1:
            raise ReglaDeNegocio(f"Elegí el plan de un pago de '{medio.nombre}'")
        return planes[0].id
    if plan_id not in {p.id for p in planes}:
        raise ReglaDeNegocio(_SOLO_UN_PAGO)
    return plan_id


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
    # Lo mismo con los tickets de cambios: si el cambio anterior se anuló
    # mientras este estaba pendiente, lo que se llevó ya volvió al stock.
    # `anular_cambio` toma el mismo lock de las ventas raíz, así que esto se
    # relee después de una anulación simultánea.
    for origen in cambio.origenes:
        if origen.cambio_previo_id is not None:
            previo = db.get(Cambio, origen.cambio_previo_id)
            db.refresh(previo, with_for_update=True)
            if previo.estado != EstadoCambio.CONFIRMADO:
                raise ReglaDeNegocio(
                    f"El cambio #{previo.id} del ticket se anuló: este cambio no se "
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
        plan_cuotas_diferencia_id = _plan_en_un_pago(
            db, medio, diferencia, plan_cuotas_diferencia_id
        )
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
    cambio.usuario_confirmacion_id = autor.id
    cambio.usuario_confirmacion = autor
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


def quitar_item_devuelto(db: Session, cambio: Cambio, item_id: int) -> None:
    """
    Saca de un cambio pendiente un producto que se cargó como devuelto por
    error. No mueve stock ni plata: un pendiente no reserva nada. La unidad
    vuelve a quedar disponible para devolverse.
    """
    _quitar(db, cambio, CambioItemDevuelto, item_id)


def quitar_item_nuevo(db: Session, cambio: Cambio, item_id: int) -> None:
    """Saca de un cambio pendiente un producto que se cargó por error como el que se lleva."""
    _quitar(db, cambio, CambioItemNuevo, item_id)


def _quitar(db: Session, cambio: Cambio, modelo, item_id: int) -> None:
    if cambio.estado != EstadoCambio.PENDIENTE:
        raise ReglaDeNegocio("Solo se pueden quitar productos de un cambio pendiente")
    item = db.get(modelo, item_id)
    if item is None or item.cambio_id != cambio.id:
        raise NoEncontrado("Ese producto no está en este cambio")
    db.delete(item)
    db.flush()
    db.expire(cambio)


def buscar_productos(
    db: Session, cambio: Cambio, busqueda: str | None, pagina: int = 1, tamano: int = 10
) -> tuple[list[dict], int]:
    """
    Lo que la pantalla del cambio ofrece al buscar un producto: cada variante
    con su descripción completa (producto + variante, para distinguir los
    "Solitario" entre sí), la foto, el precio y el stock en el LOCAL DEL
    CAMBIO, como la consulta de stock. Paginado: `total` dice si hay más.
    """
    from app.services import productos as servicio_productos

    variantes, total = servicio_productos.listar_variantes(
        db, busqueda=busqueda, activo=True, pagina=pagina, tamano=tamano
    )
    stock = servicio_stock.cantidades_en(
        db, [v.id for v in variantes], cambio.punto_de_venta_id
    )
    filas = [
        {
            "variante_id": v.id,
            "codigo": v.codigo_con_verificador,
            "descripcion": _descripcion(v),
            "foto_url": v.foto_url,
            "precio": Decimal(v.precio_venta_efectivo),
            "stock": stock[v.id],
            "stock_infinito": v.producto.stock_infinito,
        }
        for v in variantes
    ]
    return filas, total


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


# ── Anular un cambio confirmado ─────────────────────────────────────────────


def cambios_del_arbol(
    db: Session, ventas_ids: list[int], retiros_ids: list[int] | None = None,
) -> list[Cambio]:
    """
    Los cambios CONFIRMADOS que salen de estas ventas (o retiros): los que
    usaron su ticket y, en cadena, los que usaron el ticket de esos. Del más
    viejo al más nuevo (por id): se anulan al revés, del último al primero.
    """
    condiciones = []
    if ventas_ids:
        condiciones.append(CambioOrigen.venta_id.in_(ventas_ids))
    if retiros_ids:
        condiciones.append(CambioOrigen.retiro_mercaderia_id.in_(retiros_ids))
    if not condiciones:
        return []
    from sqlalchemy import or_

    def _confirmados_con(condicion) -> set[int]:
        return set(db.execute(
            select(CambioOrigen.cambio_id)
            .join(Cambio, CambioOrigen.cambio_id == Cambio.id)
            .where(condicion, Cambio.estado == EstadoCambio.CONFIRMADO)
        ).scalars())

    ids = _confirmados_con(or_(*condiciones))
    nuevos = set(ids)
    while nuevos:
        nuevos = _confirmados_con(CambioOrigen.cambio_previo_id.in_(nuevos)) - ids
        ids |= nuevos
    if not ids:
        return []
    return list(db.execute(
        select(Cambio).where(Cambio.id.in_(ids))
        .options(
            joinedload(Cambio.items_devueltos).joinedload(CambioItemDevuelto.variante)
            .joinedload(Variante.producto),
            joinedload(Cambio.items_nuevos).joinedload(CambioItemNuevo.variante)
            .joinedload(Variante.producto),
            joinedload(Cambio.origenes),
            joinedload(Cambio.medio_pago_diferencia),
        )
        .order_by(Cambio.id)
    ).unique().scalars())


def _arbol_del_cambio(db: Session, cambio: Cambio) -> list[Cambio]:
    """Todos los cambios del mismo árbol: los de sus ventas o retiros raíz."""
    ventas = [v.id for v in _ventas_raiz(db, cambio.id)]
    retiros = []
    pendientes, vistos = [cambio], set()
    while pendientes:
        actual = pendientes.pop()
        if actual.id in vistos:
            continue
        vistos.add(actual.id)
        for origen in actual.origenes:
            if origen.retiro_mercaderia_id is not None:
                retiros.append(origen.retiro_mercaderia_id)
            if origen.cambio_previo is not None:
                pendientes.append(origen.cambio_previo)
    return cambios_del_arbol(db, ventas, retiros) or [cambio]


def es_del_turno(cambio: Cambio, turno) -> bool:
    """
    Si el cambio se hizo en ese turno: el turno en que se cobró la diferencia
    o, sin diferencia (que no tiene turno), si se hizo desde que abrió.
    """
    if cambio.punto_de_venta_id != turno.punto_de_venta_id:
        return False
    if cambio.turno_id is not None:
        return cambio.turno_id == turno.id
    return cambio.created_at >= turno.fecha_apertura


def efectivo_a_devolver(db: Session, cambio: Cambio) -> Decimal:
    """La diferencia cobrada en efectivo que se devuelve al anular el cambio."""
    from app.services.arqueo import medio_efectivo

    medio = medio_efectivo(db)
    if medio is None or cambio.diferencia <= 0 or cambio.medio_pago_diferencia_id != medio.id:
        return Decimal("0")
    return Decimal(cambio.diferencia)


def anular_cambio(
    db: Session,
    autor: Usuario,
    cambio: Cambio,
    motivo: str | None = None,
    ip_origen: str | None = None,
    controlar_orden: bool = True,
    controlar_caja: bool = True,
) -> Cambio:
    """
    Deshace un cambio confirmado, como si no se hubiera hecho:

    - Stock: lo que la clienta se había llevado vuelve al local, y lo que
      había devuelto sale otra vez (vuelve a ella).
    - Puntos: se revierten los que movió el cambio (lo devuelto y lo nuevo).
    - Caja: la diferencia cobrada se devuelve de la caja abierta ahora en el
      local (`caja_para_devolver`), por el mismo medio con que se cobró. El
      turno del cobro, si ya cerró, no cambia.
    - Lo que había devuelto vuelve a estar disponible en su ticket, y el
      ticket del cambio deja de servir: todo eso ya mira solo los cambios
      CONFIRMADOS.

    Se anulan de a uno, del último al primero: un cambio posterior del mismo
    árbol (otro cambio con el mismo ticket, o con el ticket de este) se
    apoya en lo que este dejó. `controlar_orden=False` lo usa
    `anular_venta`, que ya los recorre en orden; `controlar_caja=False`
    también, porque controla de una vez el efectivo de la venta y sus cambios.

    Quién puede: como `anular_venta`, el Vendedor solo lo de su turno
    abierto; la supervisora o una cuenta autorizada, cualquiera.
    """
    from app.models.cliente import PuntoCliente, TipoPunto
    from app.services.ventas import caja_para_devolver, exigir_turno_abierto_si_es_vendedor

    raices = _ventas_raiz(db, cambio.id)
    bloquear_ventas(db, [v.id for v in raices])
    # Y la fila del cambio: uno que sale de un retiro de mercadería no tiene
    # ventas raíz, y dos anulaciones a la vez lo revertirían dos veces.
    db.refresh(cambio, with_for_update=True)
    if cambio.estado != EstadoCambio.CONFIRMADO:
        raise ReglaDeNegocio(
            f"El cambio #{cambio.id} está {cambio.estado.value}: solo se anulan los confirmados"
        )
    # Una venta ya anulada devolvió también lo de sus cambios (las anuladas
    # antes de la 0067 lo hacían sin anularlos): revertirlo de nuevo movería
    # el stock y la caja dos veces.
    for venta in raices:
        if venta.estado != EstadoVenta.CONFIRMADA:
            raise ReglaDeNegocio(
                f"La venta {venta.numero} del cambio #{cambio.id} está {venta.estado.value}: "
                "el cambio ya no se puede anular"
            )
    if controlar_orden:
        # El que se anula primero es el más nuevo del árbol.
        ultimo = _arbol_del_cambio(db, cambio)[-1]
        if ultimo.id != cambio.id:
            raise ReglaDeNegocio(
                f"Primero anulá el cambio #{ultimo.id}, que es posterior: los cambios "
                "se anulan de a uno, del último al primero"
            )
    # La dependencia real, también cuando `anular_venta` recorre en orden:
    # un cambio confirmado hecho con el ticket de este se apoya en lo que este
    # dejó, y se anula antes. (Uno pendiente no hace falta: al confirmarse,
    # `confirmar_cambio` ve que este se anuló y lo rechaza.)
    dependiente = db.execute(
        select(CambioOrigen.cambio_id)
        .join(Cambio, CambioOrigen.cambio_id == Cambio.id)
        .where(CambioOrigen.cambio_previo_id == cambio.id, Cambio.estado == EstadoCambio.CONFIRMADO)
        .limit(1)
    ).scalar_one_or_none()
    if dependiente is not None:
        raise ReglaDeNegocio(
            f"Primero anulá el cambio #{dependiente}, que se hizo con el ticket de este"
        )
    exigir_turno_abierto_si_es_vendedor(
        db, autor, cambio.punto_de_venta_id, lambda turno: es_del_turno(cambio, turno),
        f"El cambio #{cambio.id}",
    )
    cobrada = cambio.diferencia > 0 and cambio.medio_pago_diferencia_id is not None
    turno = (
        caja_para_devolver(
            db, cambio.punto_de_venta_id,
            efectivo_a_devolver(db, cambio) if controlar_caja else Decimal("0"),
        )
        if cobrada else None
    )

    antes = snapshot(cambio)
    notas = f"Anulación del cambio #{cambio.id}"

    # ── Stock: lo que se llevó vuelve al local ──────────────────────────────
    conteo_nuevos: dict[int, int] = {}
    for item in cambio.items_nuevos:
        conteo_nuevos[item.variante_id] = conteo_nuevos.get(item.variante_id, 0) + 1
    for variante_id, cantidad in conteo_nuevos.items():
        servicio_stock.aplicar_movimiento(
            db, autor, tipo=TipoMovimiento.DEVOLUCION_VENTA, variante_id=variante_id,
            cantidad=cantidad, punto_venta_destino_id=cambio.punto_de_venta_id,
            referencia_venta_id=None, notas=f"{notas}: vuelve lo que se llevó",
            ip_origen=ip_origen,
        )

    # ── Stock: lo que había devuelto vuelve a la clienta ────────────────────
    # Con `permitir_faltante`, como al confirmar: la unidad está en la mano.
    conteo_devueltos: dict[tuple[int, int | None], int] = {}
    for item in cambio.items_devueltos:
        clave = (item.variante_id, item.venta_item.venta_id if item.venta_item else None)
        conteo_devueltos[clave] = conteo_devueltos.get(clave, 0) + 1
    for (variante_id, venta_id), cantidad in conteo_devueltos.items():
        servicio_stock.aplicar_movimiento(
            db, autor, tipo=TipoMovimiento.VENTA, variante_id=variante_id, cantidad=cantidad,
            punto_venta_origen_id=cambio.punto_de_venta_id, referencia_venta_id=venta_id,
            permitir_faltante=True, notas=f"{notas}: se lleva lo que había devuelto",
            ip_origen=ip_origen,
        )

    # ── Puntos: el contrario de cada movimiento del cambio ──────────────────
    # `confirmar_cambio` los escribe como "Cambio #N: …" referidos a las
    # ventas raíz; `puntos_cliente` es de solo inserción, así que se revierten
    # con un ajuste de signo contrario, referido a la misma venta.
    if raices:
        movimientos_puntos = db.execute(
            select(PuntoCliente).where(
                PuntoCliente.venta_id.in_([v.id for v in raices]),
                PuntoCliente.descripcion.like(f"Cambio #{cambio.id}: %"),
            ).order_by(PuntoCliente.id)
        ).scalars().all()
        for movimiento in movimientos_puntos:
            servicio_clientes.registrar_movimiento_puntos(
                db, autor, cliente_id=movimiento.cliente_id, tipo=TipoPunto.AJUSTE,
                cantidad=-movimiento.cantidad, venta_id=movimiento.venta_id,
                descripcion=f"{notas}" + (f": {motivo}" if motivo else ""),
                ip_origen=ip_origen,
            )

    cambio.estado = EstadoCambio.ANULADO
    cambio.usuario_anulacion_id = autor.id
    cambio.usuario_anulacion = autor
    cambio.fecha_anulacion = ahora_db()
    cambio.motivo_anulacion = motivo
    cambio.turno_anulacion_id = turno.id if turno else None
    cambio.updated_at = ahora_db()
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="cambio.anular",
        entidad="cambios",
        entidad_id=cambio.id,
        estado_anterior=antes,
        estado_nuevo={**(snapshot(cambio) or {}), "motivo": motivo},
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
