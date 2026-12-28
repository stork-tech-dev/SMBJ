"""
Modelos de la venta: `ventas`, `venta_items`, `venta_pagos` y el catálogo
`motivos_descuento`.

La venta arranca en `en_curso` y ahí ya es una fila con sus ítems. No es un
detalle de implementación: el carrito vive en la base desde el primer
producto escaneado, y eso es lo que hace que una vendedora a la que se le
cierra la app encuentre su venta donde la dejó. Recién al confirmar se
descuenta el stock, se suman los puntos y se toca la seña — todo en la
misma transacción.

Un ítem es UNA unidad. No hay campo `cantidad` y no es un olvido: la lógica
de promociones necesita ordenar unidad por unidad para saber cuál es la más
barata de cada grupo, y con un contador esa unidad no existiría como fila.
"""

import enum
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.cliente import Cliente
    from app.models.gift_card import GiftCard
    from app.models.medio_pago import MedioDePago, PlanCuotas
    from app.models.producto import Variante
    from app.models.promocion import Promocion
    from app.models.punto_de_venta import PuntoDeVenta
    from app.models.sena import Sena
    from app.models.usuario import Usuario


class EstadoVenta(str, enum.Enum):
    """
    Dónde está la venta.

    `en_curso` es un carrito: todavía no tocó el stock ni los puntos.
    `confirmada` ya movió todo. `anulada` lo revirtió con movimientos
    contrarios — la fila no se borra ni cambia sus importes, porque la venta
    ocurrió y hay que poder explicarla.
    """

    EN_CURSO = "en_curso"
    CONFIRMADA = "confirmada"
    ANULADA = "anulada"


class TipoVenta(str, enum.Enum):
    """
    Una venta de gift card es una venta propia, sin productos y con una sola
    gift card: anularla es anular la gift card, sin revertir productos, y sus
    totales no se mezclan con los de mercadería.
    """

    PRODUCTOS = "productos"
    GIFT_CARD = "gift_card"


def _enum(tipo, nombre):
    """Enum de PostgreSQL que persiste el .value, no el nombre del miembro."""
    return Enum(tipo, name=nombre, values_callable=lambda e: [i.value for i in e])


class MotivoDescuento(Base):
    """
    Por qué se hace un descuento: "Cumpleaños", "Empleada", "Liquidación Plata".

    UN catálogo para todos los tipos de descuento del negocio —producto,
    venta, cliente, empleada— y no una tabla por tipo. Cada tipo sería la
    misma estructura con otro nombre, y los reportes tendrían que unirlas
    todas para responder "cuánto se descontó y por qué".

    `porcentaje_sugerido` en NULL significa "que la vendedora elija de la
    lista". Con valor, se preselecciona; si ella lo cambia, el ítem guarda
    `porcentaje_modificado = TRUE` y queda la trazabilidad.
    """

    __tablename__ = "motivos_descuento"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    nombre: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)

    # Texto libre con aclaraciones internas (no se muestra a clientes).
    nota: Mapped[str | None] = mapped_column(String(500), nullable=True)

    porcentaje_sugerido: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)

    # Habilita los planes sin interés aunque la venta no llegue al monto
    # mínimo del plan. Es una decisión comercial que viaja con el motivo
    # ("Empleada") y no con el plan, porque depende de a quién se le vende.
    habilita_cuotas_sin_interes: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # El motivo que se aplica en los retiros de mercadería de empleadas
    # (sesión 09). Uno solo, garantizado por un índice único parcial: se busca
    # por esta marca y no por el nombre, igual que `es_sena` en medios de pago.
    es_descuento_empleada: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # El motivo de los descuentos automáticos del mes del cumpleaños
    # (fidelización). Uno solo, mismo criterio que el de empleada.
    es_descuento_cumpleanos: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # FALSE: el rol Vendedor no lo ve en la lista del "%" ni lo puede aplicar
    # (Supervisor y dueños sí). Para descuentos que tiene que autorizar
    # alguien con más responsabilidad que la vendedora.
    seleccionable_por_vendedor: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )

    activo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true", index=True
    )

    # Vigencia opcional. NULL = sin límite de ese lado.
    fecha_inicio: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_fin: Mapped[date | None] = mapped_column(Date, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )

    restricciones: Mapped[list["MotivoRestriccion"]] = relationship(
        back_populates="motivo", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "porcentaje_sugerido IS NULL"
            " OR (porcentaje_sugerido > 0 AND porcentaje_sugerido <= 100)",
            name="ck_motivos_descuento_porcentaje_rango",
        ),
        CheckConstraint(
            "fecha_inicio IS NULL OR fecha_fin IS NULL OR fecha_inicio <= fecha_fin",
            name="ck_motivos_descuento_vigencia_coherente",
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - solo debug
        return f"<MotivoDescuento {self.id} {self.nombre}>"


class MotivoRestriccion(Base):
    """
    Restricción de sucursal o medio de pago para un motivo de descuento.

    Mismo patrón que PromocionAlcance. Vacío = aplica en todos lados.
    `tipo` es 'punto_de_venta' o 'medio_de_pago'. `referencia_id` apunta
    al PuntoDeVenta o MedioDePago correspondiente.
    """

    __tablename__ = "motivo_restriccion"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    motivo_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("motivos_descuento.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # 'punto_de_venta' | 'medio_de_pago'
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)

    referencia_id: Mapped[int] = mapped_column(BigInteger, nullable=False)

    motivo: Mapped["MotivoDescuento"] = relationship(back_populates="restricciones")

    __table_args__ = (
        UniqueConstraint("motivo_id", "tipo", "referencia_id", name="uq_motivo_restriccion"),
        CheckConstraint(
            "tipo IN ('punto_de_venta', 'medio_de_pago')",
            name="ck_motivo_restriccion_tipo",
        ),
    )


class Venta(Base):
    __tablename__ = "ventas"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    # Correlativo del sistema, formato V-000001. Campo de negocio único con
    # su propio índice (Principio 4). Sale de una SEQUENCE y no de
    # MAX(numero)+1: dos cajas vendiendo a la vez sacan números distintos sin
    # bloquearse.
    numero: Mapped[str] = mapped_column(String(12), nullable=False, unique=True, index=True)

    # NULL = venta sin cliente. Es el caso normal del mostrador: obligar a
    # identificarse frenaría la caja por un dato que casi nunca se usa.
    cliente_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("clientes.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    punto_de_venta_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("puntos_de_venta.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    usuario_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Quién la anuló y cuándo: la caja y los reportes muestran el nombre de
    # quien anuló, no solo de quien vendió. NULL mientras no se anule.
    usuario_anulacion_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True
    )
    fecha_anulacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    # El turno de cuya caja salió la devolución: el abierto al anular. Lo
    # cobrado queda en el turno del cobro (`turno_id`) y la devolución resta
    # en este, así un turno ya cerrado no cambia. Mismo turno: suma y resta 0.
    turno_anulacion_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("turnos.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    dispositivo_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("dispositivos.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # El turno en el que se COBRÓ, fijado al confirmar (NULL mientras está en
    # curso). No se deduce de `created_at`: un carrito que quedó abierto al
    # cerrar la caja y se cobra en el turno siguiente es plata de ESE turno,
    # no del que ya se arqueó.
    turno_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("turnos.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    tipo: Mapped[TipoVenta] = mapped_column(
        _enum(TipoVenta, "tipo_venta"),
        nullable=False,
        server_default=TipoVenta.PRODUCTOS.value,
        index=True,
    )

    estado: Mapped[EstadoVenta] = mapped_column(
        _enum(EstadoVenta, "estado_venta"),
        nullable=False,
        server_default=EstadoVenta.EN_CURSO.value,
        index=True,
    )

    # DESNORMALIZACIÓN JUSTIFICADA (Principio 4): los cuatro importes son la
    # foto del cierre. Se recalculan mientras la venta está `en_curso` y se
    # congelan al confirmar, porque a partir de ahí tienen que seguir dando
    # lo mismo aunque cambien los precios, el dólar o las promociones.
    # Recalcularlos después no reconstruiría lo que el cliente pagó.
    subtotal: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, server_default="0"
    )
    descuento_total: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, server_default="0"
    )
    recargo_total: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, server_default="0"
    )
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, server_default="0")

    # 4 caracteres alfanuméricos (los emitidos antes de oct-2026 tienen 8 y
    # siguen valiendo: la columna admite los dos), generados al CONFIRMAR. NULL mientras la
    # venta está en curso: un carrito abierto no tiene con qué cambiarse
    # nada, y darle código antes gastaría uno por cada venta abandonada.
    codigo_cambio: Mapped[str | None] = mapped_column(
        String(8), nullable=True, unique=True, index=True
    )

    # FALSE cuando la venta fue anulada: el código de cambio ya no sirve.
    codigo_cambio_activo: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )

    puntos_acumulados: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )

    promocion_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("promociones.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    # La foto de esa promoción al confirmar (ver `PromocionAplicada`): con
    # ella se valúa un cambio aunque la promo se haya editado o vencido.
    # NULL mientras está en curso y en las ventas sin promoción.
    promocion_aplicada_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("promociones_aplicadas.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    # La promoción (o "ninguna") la eligió la vendedora a mano: el refresco
    # automático (`ventas.refrescar_promocion`) no la pisa mientras siga
    # vigente. Vuelve a false con el próximo cambio del carrito.
    promocion_manual: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false", default=False
    )

    # La vendedora sacó el descuento de cumpleaños en esta venta. Sin esta
    # marca, el recálculo lo volvería a poner con el próximo producto.
    sin_descuento_cumpleanos: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )

    cliente: Mapped["Cliente"] = relationship()  # noqa: F821
    punto_de_venta: Mapped["PuntoDeVenta"] = relationship()  # noqa: F821
    usuario: Mapped["Usuario"] = relationship(foreign_keys=[usuario_id])  # noqa: F821
    usuario_anulacion: Mapped["Usuario | None"] = relationship(  # noqa: F821
        foreign_keys=[usuario_anulacion_id]
    )
    promocion: Mapped["Promocion"] = relationship()  # noqa: F821
    promocion_aplicada: Mapped["PromocionAplicada | None"] = relationship()  # noqa: F821

    # cascade: un ítem o un pago no significan nada sin su venta. `orden` en
    # los ítems no es cosmético: la lógica de promociones necesita un orden
    # estable para decidir qué unidad queda en $0.
    items: Mapped[list["VentaItem"]] = relationship(
        back_populates="venta", cascade="all, delete-orphan", order_by="VentaItem.orden"
    )
    pagos: Mapped[list["VentaPago"]] = relationship(
        back_populates="venta", cascade="all, delete-orphan", order_by="VentaPago.id"
    )
    # Solo en las ventas de tipo gift_card (una por venta).
    gift_card: Mapped["GiftCard | None"] = relationship(back_populates="venta", uselist=False)

    @property
    def es_gift_card(self) -> bool:
        return self.tipo == TipoVenta.GIFT_CARD

    @property
    def medios_pago(self) -> list[str]:
        """
        Nombres de los medios con los que se cobró, en el orden en que se
        registraron. Vacío si todavía no se cobró nada (una venta en curso).
        Para que el listado no haga un N+1 por fila, quien arma la consulta
        tiene que precargar `pagos` y `pagos.medio_de_pago` (ver
        `listar_ventas` en `services/ventas.py`).
        """
        return [p.medio_de_pago.nombre for p in self.pagos]

    __table_args__ = (
        CheckConstraint("subtotal >= 0", name="ck_ventas_subtotal_no_negativo"),
        CheckConstraint("descuento_total >= 0", name="ck_ventas_descuento_no_negativo"),
        CheckConstraint("recargo_total >= 0", name="ck_ventas_recargo_no_negativo"),
        CheckConstraint("total >= 0", name="ck_ventas_total_no_negativo"),
        CheckConstraint("puntos_acumulados >= 0", name="ck_ventas_puntos_no_negativos"),
        # El código de cambio nace al confirmar. Una venta cerrada sin código
        # no se podría cambiar nunca, y una en curso con código habría
        # gastado uno por nada.
        CheckConstraint(
            "(estado = 'en_curso' AND codigo_cambio IS NULL)"
            " OR (estado <> 'en_curso' AND codigo_cambio IS NOT NULL)",
            name="ck_ventas_codigo_cambio_al_confirmar",
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - solo debug
        return f"<Venta {self.id} {self.numero} {self.estado.value}>"


class VentaItem(Base):
    """
    UNA unidad vendida. Sin campo `cantidad`: dos anillos iguales son dos
    filas, porque la promoción 2x1 tiene que poder dejar una en $0 y cobrar
    la otra.
    """

    __tablename__ = "venta_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    venta_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ventas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    variante_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("producto_variantes.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # DESNORMALIZACIÓN JUSTIFICADA (Principio 4): el precio al momento de la
    # venta. El de la variante cambia con el dólar, y sin esta copia la
    # venta de ayer se reescribiría sola.
    precio_unitario: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    # DESNORMALIZACIÓN JUSTIFICADA: el precio de LISTA de la variante ese
    # día. No es lo que pagó el cliente —eso es `precio_final`— y la
    # diferencia importa: es el valor con el que se acredita un cambio. Sin
    # este dato, un cambio hecho meses después no se podría valuar.
    precio_lista: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    # El porcentaje aplicado a ESTA unidad, ya con el tope validado.
    descuento_item: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default="0"
    )
    motivo_descuento_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("motivos_descuento.id", ondelete="RESTRICT"), nullable=True
    )

    # TRUE si la vendedora se apartó del porcentaje sugerido por el motivo.
    # No bloquea nada: deja el rastro para el reporte de descuentos.
    porcentaje_modificado: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # El descuento lo puso el sistema (cumpleaños de fidelización), no la
    # vendedora. El recálculo solo toca estos: uno manual con el mismo motivo
    # "Cumpleaños" se respeta.
    descuento_automatico: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # Lo que efectivamente se cobra por esta unidad. $0 si es la unidad
    # gratis de una promoción.
    precio_final: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    en_promocion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # La unidad ENTRÓ en la promoción: en un 2x1 o 3x2, las de los grupos
    # completos —las que se pagan y las gratis—; en una de porcentaje, las
    # alcanzadas. Es distinto de `en_promocion` (precio tocado por la promo),
    # que en un grupo marca solo la gratis. Lo usa el cambio: las unidades de
    # la promo se valúan con su regla, el resto como compra común.
    en_grupo_promocion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )

    # Orden de carga. Lo necesita la lógica de promociones para desempatar
    # entre unidades del mismo precio de forma estable: sin él, dos corridas
    # sobre el mismo carrito podrían regalar unidades distintas.
    orden: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    venta: Mapped["Venta"] = relationship(back_populates="items")
    variante: Mapped["Variante"] = relationship()  # noqa: F821
    motivo_descuento: Mapped["MotivoDescuento"] = relationship()

    __table_args__ = (
        CheckConstraint("precio_unitario >= 0", name="ck_venta_items_precio_no_negativo"),
        CheckConstraint("precio_lista >= 0", name="ck_venta_items_lista_no_negativo"),
        CheckConstraint("precio_final >= 0", name="ck_venta_items_final_no_negativo"),
        CheckConstraint(
            "descuento_item >= 0 AND descuento_item <= 100",
            name="ck_venta_items_descuento_rango",
        ),
        # Un descuento sin motivo no se puede explicar en el reporte, y el
        # motivo es justamente lo primero que la vendedora elige.
        CheckConstraint(
            "descuento_item = 0 OR motivo_descuento_id IS NOT NULL",
            name="ck_venta_items_descuento_con_motivo",
        ),
        # Promoción y descuento sobre la misma unidad serían dos beneficios
        # apilados. La regla la valida el service con un mensaje entendible;
        # esto es la última barrera.
        CheckConstraint(
            "NOT (en_promocion AND descuento_item > 0)",
            name="ck_venta_items_promocion_sin_descuento",
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - solo debug
        return f"<VentaItem {self.id} venta={self.venta_id} ${self.precio_final}>"


class VentaPago(Base):
    """
    Con qué se pagó. Hasta dos filas por venta (lo valida el service).

    Los tres importes están separados a propósito: `monto` es la parte de la
    venta que cubre este medio, `recargo` es lo que suma financiarla y
    `monto_total` es lo que efectivamente se cobra por esta vía. El recargo
    se calcula SOLO sobre `monto`, nunca sobre el total de la venta: si el
    cliente paga mitad efectivo y mitad tarjeta en cuotas, el interés es de
    la mitad financiada.
    """

    __tablename__ = "venta_pagos"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    venta_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ventas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    medio_de_pago_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("medios_de_pago.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    # NULL cuando es un pago sin financiar (efectivo, débito, un pago).
    plan_cuotas_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("planes_cuotas.id", ondelete="RESTRICT"), nullable=True
    )

    monto: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    recargo: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, server_default="0"
    )
    monto_total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    # Solo cuando el medio es una seña: dice de cuál se descontó. Sin esto no
    # se podría reconstruir en qué se gastó una seña.
    sena_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("senas.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    # Cuánto se descontó del saldo de la seña. Con el uso total puede ser más
    # que `monto`: la seña se gasta entera aunque la venta sea por menos. La
    # anulación devuelve esto, no `monto`. NULL en pagos sin seña y en los
    # anteriores a la migración 0040 (ahí consumido = monto).
    sena_consumido: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)

    venta: Mapped["Venta"] = relationship(back_populates="pagos")
    medio_de_pago: Mapped["MedioDePago"] = relationship()  # noqa: F821
    plan_cuotas: Mapped["PlanCuotas"] = relationship()  # noqa: F821
    sena: Mapped["Sena"] = relationship()  # noqa: F821

    __table_args__ = (
        CheckConstraint("monto > 0", name="ck_venta_pagos_monto_positivo"),
        CheckConstraint("recargo >= 0", name="ck_venta_pagos_recargo_no_negativo"),
        # La suma tiene que cerrar: si `monto_total` pudiera ser cualquier
        # cosa, el arqueo de caja compararía contra un número inventado.
        CheckConstraint(
            "monto_total = monto + recargo", name="ck_venta_pagos_total_es_suma"
        ),
        CheckConstraint(
            "sena_consumido IS NULL OR (sena_id IS NOT NULL AND sena_consumido >= monto)",
            name="ck_venta_pagos_sena_consumido",
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - solo debug
        return f"<VentaPago {self.id} venta={self.venta_id} ${self.monto_total}>"
