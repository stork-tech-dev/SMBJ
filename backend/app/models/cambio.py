"""
Modelos del módulo de cambios de producto.

Un cambio registra la devolución de uno o más ítems de una venta y la entrega
de productos nuevos al cliente. Hay cuatro tipos con reglas de valuación
distintas — ver services/cambios.py.

`cambio_origenes` son los tickets que trae el cliente: uno o varios códigos
de cambio (ventas, retiros de mercadería o cambios anteriores) cuyo valor se
suma. Que el ticket de un cambio sirva para otro es lo que arma las cadenas:
venta → cambio 1 → cambio 2…
`cambio_items_devueltos` y `cambio_items_nuevos` son los dos lados del
intercambio. La diferencia entre sus totales determina si el cliente paga
(diferencia > 0) o si queda a favor (diferencia < 0, que no se devuelve
en dinero).
"""

import enum
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    and_,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.categoria import Categoria
    from app.models.gift_card import GiftCard
    from app.models.operaciones_caja import RetiroMercaderia
    from app.models.medio_pago import MedioDePago, PlanCuotas
    from app.models.producto import Variante
    from app.models.punto_de_venta import PuntoDeVenta
    from app.models.turno import PlataformaGiftCard, Turno
    from app.models.usuario import Usuario
    from app.models.venta import Venta, VentaItem


class TipoCambio(str, enum.Enum):
    COMUN = "comun"
    PROMOCION = "promocion"
    FALLA = "falla"
    GIFT_CARD_FISICA = "gift_card_fisica"
    # Canje de una gift card propia (código + clave) o de una plataforma
    # externa (monto consumido). Ninguno de los canjes devuelve productos.
    GIFT_CARD_VIRTUAL = "gift_card_virtual"
    GIFT_CARD_PLATAFORMA = "gift_card_plataforma"


# Los canjes: lo que entrega la clienta es una gift card, no productos.
TIPOS_GIFT_CARD = (
    TipoCambio.GIFT_CARD_VIRTUAL,
    TipoCambio.GIFT_CARD_FISICA,
    TipoCambio.GIFT_CARD_PLATAFORMA,
)


class EstadoCambio(str, enum.Enum):
    PENDIENTE = "pendiente"
    CONFIRMADO = "confirmado"
    CANCELADO = "cancelado"
    # Confirmado y después deshecho: volvió el stock, los puntos y la
    # diferencia cobrada (`anular_cambio`). La fila queda, como la venta anulada.
    ANULADO = "anulado"


class TipoPromo(str, enum.Enum):
    DOS_X_UNO = "dos_x_uno"
    TRES_X_DOS = "tres_x_dos"
    PORCENTAJE = "porcentaje"


def diferencia_cobrada():
    """
    La condición de los cambios cuya diferencia es plata cobrada: confirmados
    y con `diferencia > 0`. La que queda a favor del cliente no se devuelve y
    no suma en ningún lado. Un cambio que deja de estar confirmado (por
    ejemplo, anulado) sale solo de los reportes.

    Una sola definición para los reportes de ventas y de productividad, que
    así suman lo mismo que entró en la caja.
    """
    return and_(Cambio.estado == EstadoCambio.CONFIRMADO, Cambio.diferencia > 0)


class Cambio(Base):
    __tablename__ = "cambios"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    tipo: Mapped[TipoCambio] = mapped_column(
        Enum(TipoCambio, name="tipo_cambio", values_callable=lambda e: [x.value for x in e]),
        nullable=False,
    )

    punto_de_venta_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("puntos_de_venta.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    usuario_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Solo para tipo='falla': quien autorizó el cambio
    autorizador_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=True,
    )

    estado: Mapped[EstadoCambio] = mapped_column(
        Enum(EstadoCambio, name="estado_cambio", values_callable=lambda e: [x.value for x in e]),
        nullable=False,
        server_default="pendiente",
    )

    # Quién lo confirmó (y cobró la diferencia, si la hubo). Puede no ser
    # quien lo empezó (`usuario_id`): la caja muestra a quien cobró.
    usuario_confirmacion_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True
    )

    # positivo: el cliente paga; negativo: a favor del cliente (se pierde)
    diferencia: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, server_default="0"
    )

    # Solo si diferencia > 0
    medio_pago_diferencia_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("medios_de_pago.id", ondelete="RESTRICT"),
        nullable=True,
    )
    plan_cuotas_diferencia_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("planes_cuotas.id", ondelete="RESTRICT"),
        nullable=True,
    )
    # Turno en cuya caja entró la diferencia cobrada: el abierto del local al
    # confirmar. Solo si diferencia > 0 (la diferencia a favor no se devuelve
    # en dinero y no mueve la caja). Lo suman el arqueo y Movimientos de caja.
    turno_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("turnos.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    # La anulación: quién, cuándo, por qué y el turno de cuya caja salió la
    # devolución de la diferencia (el abierto al anular, no el del cobro: un
    # turno cerrado no se modifica). NULL mientras no se anule.
    usuario_anulacion_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True
    )
    fecha_anulacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    motivo_anulacion: Mapped[str | None] = mapped_column(Text, nullable=True)
    turno_anulacion_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("turnos.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    # Código generado para los productos nuevos que se lleva el cliente
    codigo_cambio_nuevo: Mapped[str | None] = mapped_column(
        String(8), nullable=True, unique=True
    )

    # Cuántas veces los ítems devueltos ya habían sido cambiados antes
    contador_cambios_previos: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )

    notas: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Canjes de gift card ---
    # La gift card propia canjeada (solo gift_card_virtual).
    gift_card_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("gift_cards.id", ondelete="RESTRICT"), nullable=True
    )  # único entre los no cancelados (índice parcial uq_cambios_gift_card_id)
    # Lo que reconoce la gift card (virtual, física o plataforma). Ocupa el
    # lugar del total devuelto al calcular la diferencia.
    valor_gift_card: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    # Solo gift_card_plataforma.
    plataforma_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("plataformas_gift_card.id", ondelete="RESTRICT"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )

    # Los tickets que trae el cliente (ninguno en un cambio por falla).
    origenes: Mapped[list["CambioOrigen"]] = relationship(
        back_populates="cambio", cascade="all, delete-orphan", order_by="CambioOrigen.id",
        foreign_keys="CambioOrigen.cambio_id",
    )
    punto_de_venta: Mapped["PuntoDeVenta"] = relationship()
    usuario: Mapped["Usuario"] = relationship(foreign_keys=[usuario_id])
    usuario_confirmacion: Mapped["Usuario | None"] = relationship(
        foreign_keys=[usuario_confirmacion_id]
    )
    autorizador: Mapped["Usuario | None"] = relationship(foreign_keys=[autorizador_id])
    usuario_anulacion: Mapped["Usuario | None"] = relationship(foreign_keys=[usuario_anulacion_id])
    medio_pago_diferencia: Mapped["MedioDePago | None"] = relationship(
        foreign_keys=[medio_pago_diferencia_id]
    )
    plan_cuotas_diferencia: Mapped["PlanCuotas | None"] = relationship(
        foreign_keys=[plan_cuotas_diferencia_id]
    )
    turno: Mapped["Turno | None"] = relationship(foreign_keys=[turno_id])
    gift_card: Mapped["GiftCard | None"] = relationship(foreign_keys=[gift_card_id])
    plataforma: Mapped["PlataformaGiftCard | None"] = relationship()

    @property
    def es_canje_gift_card(self) -> bool:
        return self.tipo in TIPOS_GIFT_CARD

    items_devueltos: Mapped[list["CambioItemDevuelto"]] = relationship(
        back_populates="cambio", cascade="all, delete-orphan"
    )
    items_nuevos: Mapped[list["CambioItemNuevo"]] = relationship(
        back_populates="cambio", cascade="all, delete-orphan"
    )

    @property
    def ventas_origen(self) -> list["Venta"]:
        return [o.venta for o in self.origenes if o.venta is not None]

    @property
    def retiros_origen(self) -> list["RetiroMercaderia"]:
        return [o.retiro_mercaderia for o in self.origenes if o.retiro_mercaderia is not None]

    @property
    def cambios_previos_origen(self) -> list["Cambio"]:
        """Los cambios anteriores cuyo ticket trajo el cliente (cadena)."""
        return [o.cambio_previo for o in self.origenes if o.cambio_previo is not None]


class CambioOrigen(Base):
    """
    Un ticket que el cliente trae al cambio: el código de cambio de una venta,
    el de un retiro de mercadería de empleada o el de un cambio anterior (lo
    que se llevó en ese cambio, que ahora vuelve a cambiar). Un cambio puede
    juntar varios —lo devuelto de todos suma— para llevarse algo de más valor.

    Exactamente uno de los tres orígenes por fila, y el mismo ticket no entra
    dos veces en el mismo cambio.
    """

    __tablename__ = "cambio_origenes"
    __table_args__ = (
        CheckConstraint(
            "(venta_id IS NOT NULL)::int + (retiro_mercaderia_id IS NOT NULL)::int"
            " + (cambio_previo_id IS NOT NULL)::int = 1",
            name="ck_cambio_origenes_un_origen",
        ),
        UniqueConstraint("cambio_id", "venta_id", name="uq_cambio_origenes_venta"),
        UniqueConstraint(
            "cambio_id", "retiro_mercaderia_id", name="uq_cambio_origenes_retiro"
        ),
        UniqueConstraint(
            "cambio_id", "cambio_previo_id", name="uq_cambio_origenes_cambio_previo"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    cambio_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("cambios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    venta_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ventas.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    # Retiro de mercadería de empleada (sesión 09): se cambia como un cambio
    # común, al precio de lista.
    retiro_mercaderia_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("retiros_mercaderia.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    # Cambio anterior cuyo ticket (`codigo_cambio_nuevo`) trajo el cliente.
    cambio_previo_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("cambios.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )

    cambio: Mapped["Cambio"] = relationship(back_populates="origenes", foreign_keys=[cambio_id])
    venta: Mapped["Venta | None"] = relationship()
    retiro_mercaderia: Mapped["RetiroMercaderia | None"] = relationship()
    cambio_previo: Mapped["Cambio | None"] = relationship(foreign_keys=[cambio_previo_id])

    @property
    def tipo_origen(self) -> str:
        """"venta", "retiro" o "cambio"."""
        if self.venta_id is not None:
            return "venta"
        return "retiro" if self.retiro_mercaderia_id is not None else "cambio"

    @property
    def codigo(self) -> str | None:
        """El código de cambio del ticket."""
        if self.venta is not None:
            return self.venta.codigo_cambio
        if self.retiro_mercaderia is not None:
            return self.retiro_mercaderia.codigo_cambio
        return self.cambio_previo.codigo_cambio_nuevo if self.cambio_previo else None


class CambioItemDevuelto(Base):
    __tablename__ = "cambio_items_devueltos"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    cambio_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("cambios.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # NULL en tipo='falla' (no hay venta original) y en la unidad de un
    # retiro de mercadería, que va en `retiro_mercaderia_id`.
    venta_item_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("venta_items.id", ondelete="RESTRICT"),
        nullable=True,
    )

    # De qué retiro de mercadería es la unidad devuelta: con varios tickets
    # en el cambio, hace falta saber de cuál salió.
    retiro_mercaderia_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("retiros_mercaderia.id", ondelete="RESTRICT"),
        nullable=True,
    )

    # La unidad que el cliente se había llevado en un cambio anterior y ahora
    # devuelve (cambio en cadena). Impide devolverla dos veces y permite
    # seguir la cadena hacia atrás.
    cambio_item_nuevo_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("cambio_items_nuevos.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    variante_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("producto_variantes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Valor reconocido al cliente (calculado según tipo de cambio)
    precio_reconocido: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    en_promocion: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    tipo_promo: Mapped[TipoPromo | None] = mapped_column(
        # Persiste el .value (dos_x_uno), como el enum de la base: sin
        # values_callable mandaría el nombre del miembro y el INSERT falla.
        Enum(
            TipoPromo, name="tipo_promocion", create_type=False,
            values_callable=lambda e: [x.value for x in e],
        ),
        nullable=True,
    )

    # Nivel 1 del árbol de categorías (Material) del producto devuelto
    material_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("categorias.id", ondelete="SET NULL"),
        nullable=True,
    )

    cambio: Mapped["Cambio"] = relationship(back_populates="items_devueltos")
    variante: Mapped["Variante"] = relationship()
    venta_item: Mapped["VentaItem | None"] = relationship()
    cambio_item_nuevo: Mapped["CambioItemNuevo | None"] = relationship()
    material: Mapped["Categoria | None"] = relationship()


class CambioItemNuevo(Base):
    __tablename__ = "cambio_items_nuevos"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)

    cambio_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("cambios.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    variante_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("producto_variantes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Precio de venta actual al momento del cambio
    precio_actual: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    # Lo que vale la unidad si después se devuelve en otro cambio (en
    # cadena), cuando es MENOS que `precio_actual`: se la llevó por el mismo
    # producto sin pagar el aumento, así que está pagada solo hasta el valor
    # de la que devolvió. NULL = vale `precio_actual`. Sin esto, cambiar
    # primero por el mismo producto y después por otra cosa se saltearía el
    # aumento. Ver `services.cambios._valuar_mismo_producto`.
    valor_reconocible: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

    # La promoción que esta unidad HEREDA de la que devolvió, cuando la
    # devuelta había entrado en una promoción y se cambió por algo de esa
    # misma promo (o por el mismo producto). Si mañana se devuelve en otro
    # cambio, se valúa con la regla de esa promo: por algo de la promo vale
    # completa, por otra cosa vale `valor_fuera_de_promo`. Sin esto, pasar
    # por un cambio intermedio borraba el descuento de la promoción.
    promocion_aplicada_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("promociones_aplicadas.id", ondelete="RESTRICT"),
        nullable=True,
    )
    valor_fuera_de_promo: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

    # Nivel 1 del árbol de categorías (Material) del producto nuevo
    material_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("categorias.id", ondelete="SET NULL"),
        nullable=True,
    )

    cambio: Mapped["Cambio"] = relationship(back_populates="items_nuevos")
    promocion_aplicada: Mapped["PromocionAplicada | None"] = relationship()  # noqa: F821
    variante: Mapped["Variante"] = relationship()
    material: Mapped["Categoria | None"] = relationship()
