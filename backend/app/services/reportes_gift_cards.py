"""
Reportes de Gift Cards (sesión 12): emitidas, sin usar, claves mal puestas
y mails repetidos. Datos crudos para la API; el Excel los baja a filas en
`reports/reportes_gift_cards_excel.py`.

Del código de una gift card solo se muestran los últimos 4 caracteres, y
nunca la clave.
"""

from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core import giftcards as gc_core
from app.core.utils import ahora, enmascarar_email
from app.models.gift_card import (
    ESTADO_VENCIDA,
    EstadoGiftCard,
    GiftCard,
    GiftCardClaveFallida,
    OrigenGiftCard,
)
from app.models.usuario import Usuario
from app.services.gift_cards import estado_efectivo_sql

CERO = Decimal("0")
ORIGENES = {"venta": "Venta", "cortesia": "Regalo de la empresa"}
ESTADOS = ("pendiente", "activa", "usada", "vencida", "anulada")


def _rango(desde: date, hasta: date) -> tuple[datetime, datetime]:
    return datetime.combine(desde, time.min), datetime.combine(hasta, time.max)


def movimientos(
    db: Session,
    desde: date,
    hasta: date,
    punto_de_venta_id: int | None = None,
    usuario_id: int | None = None,
    estado: str | None = None,
    origen: str | None = None,
) -> dict:
    """
    Una fila por gift card emitida en el rango (vendidas y de regalo), con su
    estado efectivo y subtotales de valor y cobrado por estado y por origen.
    Las pendientes (venta sin confirmar) no se emitieron: no aparecen.
    """
    hoy = ahora().date()
    consulta = (
        select(GiftCard)
        .options(
            joinedload(GiftCard.punto_de_venta), joinedload(GiftCard.usuario),
            joinedload(GiftCard.punto_de_venta_uso), selectinload(GiftCard.envios),
        )
        .where(GiftCard.fecha_emision.between(desde, hasta))
        .order_by(GiftCard.fecha_emision, GiftCard.id)
    )
    if punto_de_venta_id is not None:
        consulta = consulta.where(GiftCard.punto_de_venta_id == punto_de_venta_id)
    if usuario_id is not None:
        consulta = consulta.where(GiftCard.usuario_id == usuario_id)
    if origen:
        consulta = consulta.where(GiftCard.origen == OrigenGiftCard(origen))
    if estado:
        consulta = consulta.where(estado_efectivo_sql(hoy) == estado)

    filas = []
    por_estado: dict[str, dict] = defaultdict(lambda: {"cantidad": 0, "valor": CERO, "cobrado": CERO})
    por_origen: dict[str, dict] = defaultdict(lambda: {"cantidad": 0, "valor": CERO, "cobrado": CERO})
    for gc in db.execute(consulta).unique().scalars():
        estado_gc = ESTADO_VENCIDA if gc.vencida_el(hoy) else gc.estado.value
        filas.append({
            "id": gc.id,
            "fecha_emision": gc.fecha_emision,
            "origen": gc.origen.value,
            "punto_de_venta": gc.punto_de_venta.nombre if gc.punto_de_venta else None,
            "usuario": gc.usuario.nombre,
            "motivo_emision": gc.motivo_emision,
            "valor": gc.valor,
            "cobrado": gc.precio_final,
            "estado": estado_gc,
            "fecha_vencimiento": gc.fecha_vencimiento,
            "fecha_uso": gc.fecha_uso,
            "punto_de_venta_uso": gc.punto_de_venta_uso.nombre if gc.punto_de_venta_uso else None,
            "fecha_anulacion": gc.fecha_anulacion,
        })
        for grupo in (por_estado[estado_gc], por_origen[gc.origen.value]):
            grupo["cantidad"] += 1
            grupo["valor"] += gc.valor
            grupo["cobrado"] += gc.precio_final

    return {
        "fecha_desde": desde,
        "fecha_hasta": hasta,
        "filas": filas,
        "por_estado": [{"estado": e, **por_estado[e]} for e in ESTADOS if e in por_estado],
        "por_origen": [{"origen": o, **por_origen[o]} for o in ORIGENES if o in por_origen],
        "total_valor": sum((f["valor"] for f in filas), CERO),
        "total_cobrado": sum((f["cobrado"] for f in filas), CERO),
    }


def pendientes(db: Session, punto_de_venta_id: int | None = None) -> dict:
    """
    Activas y sin vencer a hoy: la mercadería que todavía se debe. Por mes de
    vencimiento, separando vendidas y de regalo.
    """
    hoy = ahora().date()
    consulta = (
        select(GiftCard.fecha_vencimiento, GiftCard.origen, GiftCard.valor)
        .where(GiftCard.estado == EstadoGiftCard.ACTIVA, GiftCard.fecha_vencimiento >= hoy)
    )
    if punto_de_venta_id is not None:
        consulta = consulta.where(GiftCard.punto_de_venta_id == punto_de_venta_id)

    meses: dict[str, dict] = {}
    for vence, origen, valor in db.execute(consulta):
        clave = f"{vence.year:04d}-{vence.month:02d}"
        mes = meses.setdefault(clave, {
            "mes": clave, "vendidas": 0, "valor_vendidas": CERO,
            "regalo": 0, "valor_regalo": CERO,
        })
        if origen == OrigenGiftCard.CORTESIA:
            mes["regalo"] += 1
            mes["valor_regalo"] += valor
        else:
            mes["vendidas"] += 1
            mes["valor_vendidas"] += valor
    filas = [meses[k] for k in sorted(meses)]
    return {
        "filas": filas,
        "cantidad": sum(f["vendidas"] + f["regalo"] for f in filas),
        "total": sum((f["valor_vendidas"] + f["valor_regalo"] for f in filas), CERO),
    }


def claves_fallidas(
    db: Session,
    desde: date,
    hasta: date,
    punto_de_venta_id: int | None = None,
    usuario_id: int | None = None,
) -> dict:
    """Cada clave mal puesta, con local y usuario; total por usuario."""
    inicio, fin = _rango(desde, hasta)
    consulta = (
        select(GiftCardClaveFallida)
        .options(
            joinedload(GiftCardClaveFallida.usuario),
            joinedload(GiftCardClaveFallida.punto_de_venta),
            joinedload(GiftCardClaveFallida.credencial),
        )
        .where(GiftCardClaveFallida.timestamp.between(inicio, fin))
        .order_by(GiftCardClaveFallida.timestamp)
    )
    if punto_de_venta_id is not None:
        consulta = consulta.where(GiftCardClaveFallida.punto_de_venta_id == punto_de_venta_id)
    if usuario_id is not None:
        consulta = consulta.where(GiftCardClaveFallida.usuario_id == usuario_id)

    filas = [
        {
            "timestamp": f.timestamp,
            "punto_de_venta": f.punto_de_venta.nombre,
            "usuario": f.usuario.nombre,
            "gift_card_id": f.gift_card_id,
            "codigo_ultimos": gc_core.ultimos(f.credencial.codigo),
        }
        for f in db.execute(consulta).unique().scalars()
    ]
    por_usuario: dict[str, int] = defaultdict(int)
    for f in filas:
        por_usuario[f["usuario"]] += 1
    return {
        "fecha_desde": desde,
        "fecha_hasta": hasta,
        "filas": filas,
        "por_usuario": [{"usuario": u, "cantidad": c}
                        for u, c in sorted(por_usuario.items(), key=lambda x: -x[1])],
        "total": len(filas),
    }


def mails_repetidos(db: Session, desde: date, hasta: date, enmascarar: bool = True) -> dict:
    """
    Mails con más de una gift card emitida en el rango (vendidas y de regalo).
    El mail va enmascarado salvo para quien administra gift cards.
    """
    repetidos = (
        select(GiftCard.mail_comprador)
        .where(GiftCard.fecha_emision.between(desde, hasta))
        .group_by(GiftCard.mail_comprador)
        .having(func.count() > 1)
    )
    filas: dict[str, dict] = {}
    for gc in db.execute(
        select(GiftCard).options(joinedload(GiftCard.punto_de_venta))
        .where(GiftCard.fecha_emision.between(desde, hasta),
               GiftCard.mail_comprador.in_(repetidos))
        .order_by(GiftCard.mail_comprador, GiftCard.fecha_emision)
    ).scalars():
        fila = filas.setdefault(gc.mail_comprador, {
            "mail": enmascarar_email(gc.mail_comprador) if enmascarar else gc.mail_comprador,
            "cantidad": 0, "valor": CERO, "locales": [],
        })
        fila["cantidad"] += 1
        fila["valor"] += gc.valor
        lugar = gc.punto_de_venta.nombre if gc.punto_de_venta else ORIGENES["cortesia"]
        if lugar not in fila["locales"]:
            fila["locales"].append(lugar)
    ordenadas = sorted(filas.values(), key=lambda f: (-f["cantidad"], f["mail"]))
    return {"fecha_desde": desde, "fecha_hasta": hasta, "filas": ordenadas}


def opciones_usuarios(db: Session) -> list[Usuario]:
    """Quiénes emitieron gift cards: para el filtro Vendedora."""
    return list(db.execute(
        select(Usuario).where(Usuario.id.in_(select(GiftCard.usuario_id)))
        .order_by(func.lower(Usuario.nombre))
    ).scalars())

