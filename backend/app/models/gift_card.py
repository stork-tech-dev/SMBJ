"""
Gift cards virtuales propias (sesión 12).

La gift card se vende en el local (venta de tipo `gift_card`) o la regala la
empresa (cortesía, la emite la Cuenta Maestra). Al activarse se genera una
credencial —código + clave— y un PDF que se manda por mail. Se usa una sola
vez como un tipo de cambio (`gift_card_virtual`).

    (venta)     pendiente ──(venta confirmada)──▶ activa ──┬─(canje)──────▶ usada
    (cortesía)  ─────────────(emisión)──────────▶ activa   ├─(anulación)──▶ anulada
                                                            └─(fecha)──────▶ vencida (calculada)

Vencida no se persiste: es una `activa` con `fecha_vencimiento < hoy`, igual
que las señas. Sirve todo el día de su vencimiento.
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
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.utils import ahora

if TYPE_CHECKING:
    from app.models.cambio import Cambio
    from app.models.punto_de_venta import PuntoDeVenta
    from app.models.usuario import Usuario
    from app.models.venta import MotivoDescuento, Venta


def _enum(tipo, nombre):
    return Enum(tipo, name=nombre, values_callable=lambda e: [i.value for i in e])


class OrigenGiftCard(str, enum.Enum):
    VENTA = "venta"
    # Regalo de la empresa: sin venta, sin cobro, sin local.
    CORTESIA = "cortesia"


class EstadoGiftCard(str, enum.Enum):
    PENDIENTE = "pendiente"
    ACTIVA = "activa"
    USADA = "usada"
    ANULADA = "anulada"


# El estado que se muestra: `vencida` no existe en la base.
ESTADO_VENCIDA = "vencida"


class MotivoEnvioMail(str, enum.Enum):
    VENTA = "venta"
    CORTESIA = "cortesia"
    REENVIO = "reenvio"
    CORRECCION_MAIL = "correccion_mail"


class EstadoEnvioMail(str, enum.Enum):
    PENDIENTE = "pendiente"
    ENVIADO = "enviado"
    ENTREGADO = "entregado"
    REBOTADO = "rebotado"
    ERROR = "error"


class GiftCard(Base):
    __tablename__ = "gift_cards"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    origen: Mapped[OrigenGiftCard] = mapped_column(
        _enum(OrigenGiftCard, "origen_gift_card"), nullable=False,
        server_default=OrigenGiftCard.VENTA.value, index=True,
    )
    # Una gift card por venta. NULL en las de cortesía.
    venta_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ventas.id", ondelete="RESTRICT"), nullable=True, unique=True
    )
    # Local de la venta. NULL en las de cortesía.
    punto_de_venta_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("puntos_de_venta.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    # Vendedora o Cuenta Maestra que la emitió.
    usuario_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Solo cortesía (obligatorio): por qué la regala la empresa.
    motivo_emision: Mapped[str | None] = mapped_column(Text, nullable=True)

    # El monto elegido. Inmutable una vez activa (trigger). Un descuento o una
    # promoción bajan lo cobrado, nunca el valor.
    valor: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    descuento: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, server_default="0")
    motivo_descuento_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("motivos_descuento.id", ondelete="RESTRICT"), nullable=True
    )
    porcentaje_modificado: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    en_promocion: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # DESNORMALIZACIÓN JUSTIFICADA: lo cobrado antes del recargo de cuotas,
    # foto del momento de la venta (como `venta_items.precio_final`). 0 en cortesía.
    precio_final: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    # El mail vigente (al que se mandó la última credencial).
    mail_comprador: Mapped[str] = mapped_column(String(255), nullable=False)

    estado: Mapped[EstadoGiftCard] = mapped_column(
        _enum(EstadoGiftCard, "estado_gift_card"), nullable=False,
        server_default=EstadoGiftCard.PENDIENTE.value, index=True,
    )
    fecha_emision: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_vencimiento: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    tyc_version: Mapped[str | None] = mapped_column(String(20), nullable=True)

    cambio_uso_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("cambios.id", ondelete="RESTRICT"), nullable=True, unique=True
    )
    fecha_uso: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    usuario_uso_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True
    )
    punto_de_venta_uso_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("puntos_de_venta.id", ondelete="RESTRICT"), nullable=True
    )

    fecha_anulacion: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    usuario_anulacion_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True
    )
    motivo_anulacion: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )

    venta: Mapped["Venta | None"] = relationship(back_populates="gift_card")
    punto_de_venta: Mapped["PuntoDeVenta | None"] = relationship(foreign_keys=[punto_de_venta_id])
    punto_de_venta_uso: Mapped["PuntoDeVenta | None"] = relationship(
        foreign_keys=[punto_de_venta_uso_id]
    )
    usuario: Mapped["Usuario"] = relationship(foreign_keys=[usuario_id])
    usuario_uso: Mapped["Usuario | None"] = relationship(foreign_keys=[usuario_uso_id])
    usuario_anulacion: Mapped["Usuario | None"] = relationship(foreign_keys=[usuario_anulacion_id])
    motivo_descuento: Mapped["MotivoDescuento | None"] = relationship()
    cambio_uso: Mapped["Cambio | None"] = relationship(foreign_keys=[cambio_uso_id])

    credenciales: Mapped[list["GiftCardCredencial"]] = relationship(
        back_populates="gift_card", order_by="GiftCardCredencial.id"
    )
    envios: Mapped[list["GiftCardEnvio"]] = relationship(
        back_populates="gift_card", order_by="GiftCardEnvio.id"
    )

    __table_args__ = (
        CheckConstraint("valor > 0", name="ck_gift_cards_valor_positivo"),
        CheckConstraint("precio_final >= 0", name="ck_gift_cards_precio_final"),
    )

    @property
    def es_cortesia(self) -> bool:
        return self.origen == OrigenGiftCard.CORTESIA

    def vencida_el(self, hoy: date) -> bool:
        return (
            self.estado == EstadoGiftCard.ACTIVA
            and self.fecha_vencimiento is not None
            and self.fecha_vencimiento < hoy
        )

    @property
    def vencida(self) -> bool:
        return self.vencida_el(ahora().date())

    @property
    def estado_efectivo(self) -> str:
        return ESTADO_VENCIDA if self.vencida else self.estado.value

    @property
    def credencial_vigente(self) -> "GiftCardCredencial | None":
        return next((c for c in self.credenciales if c.vigente), None)

    @property
    def ultimo_envio(self) -> "GiftCardEnvio | None":
        return self.envios[-1] if self.envios else None

    def __repr__(self) -> str:  # pragma: no cover
        return f"<GiftCard {self.id} {self.estado.value} {self.valor}>"


class GiftCardCredencial(Base):
    """
    Código + clave de una gift card. La clave se guarda dos veces y no es un
    descuido: el hash (bcrypt) es lo único con lo que se VALIDA; la versión
    cifrada (Fernet) solo sirve para regenerar el mismo PDF al reenviarlo.
    """

    __tablename__ = "gift_card_credenciales"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    gift_card_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("gift_cards.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # Sin prefijo ni espacios: el prefijo (GCS/GCM) sale de la empresa.
    codigo: Mapped[str] = mapped_column(String(8), nullable=False, unique=True)
    clave_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    clave_cifrada: Mapped[str] = mapped_column(Text, nullable=False)
    vigente: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    mail_destino: Mapped[str] = mapped_column(String(255), nullable=False)
    # 'correccion_mail' | 'anulacion'
    motivo_baja: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )
    fecha_baja: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)

    gift_card: Mapped["GiftCard"] = relationship(back_populates="credenciales")


class GiftCardEnvio(Base):
    """Cada mail con el PDF: venta, cortesía, reenvío o corrección de mail."""

    __tablename__ = "gift_card_envios"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    gift_card_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("gift_cards.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    credencial_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("gift_card_credenciales.id", ondelete="RESTRICT"), nullable=False
    )
    motivo: Mapped[MotivoEnvioMail] = mapped_column(
        _enum(MotivoEnvioMail, "motivo_envio_mail"), nullable=False
    )
    mail_destino: Mapped[str] = mapped_column(String(255), nullable=False)
    estado: Mapped[EstadoEnvioMail] = mapped_column(
        _enum(EstadoEnvioMail, "estado_envio_mail"), nullable=False,
        server_default=EstadoEnvioMail.PENDIENTE.value, index=True,
    )
    proveedor_message_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    intentos: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    ultimo_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quién emitió, reenvió o corrigió. NULL = la venta (lo dispara el sistema).
    usuario_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )
    enviado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    actualizado_en: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now()
    )

    gift_card: Mapped["GiftCard"] = relationship(back_populates="envios")
    credencial: Mapped["GiftCardCredencial"] = relationship()


class GiftCardClaveFallida(Base):
    """Append-only (triggers): cada clave mal puesta en un canje."""

    __tablename__ = "gift_card_claves_fallidas"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    gift_card_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("gift_cards.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    credencial_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("gift_card_credenciales.id", ondelete="RESTRICT"), nullable=False
    )
    usuario_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    punto_de_venta_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("puntos_de_venta.id", ondelete="RESTRICT"), nullable=False
    )
    dispositivo_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("dispositivos.id", ondelete="RESTRICT"), nullable=True
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), nullable=False, server_default=func.now(), index=True
    )

    gift_card: Mapped["GiftCard"] = relationship()
    credencial: Mapped["GiftCardCredencial"] = relationship()
    usuario: Mapped["Usuario"] = relationship()
    punto_de_venta: Mapped["PuntoDeVenta"] = relationship()
