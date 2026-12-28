"""
Esquemas de las gift cards virtuales (sesión 12).

Ninguno lleva la clave. El código, solo sus últimos 4 caracteres y solo para
quien administra gift cards; el mail, completo solo para quien administra.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class InterpretarRequest(BaseModel):
    lectura: str = Field(min_length=1, max_length=200)


class InterpretarResponse(BaseModel):
    tipo: Literal["gift_card", "url", "producto", "desconocido"]
    valido: bool
    mensaje: str | None = None


class CortesiaRequest(BaseModel):
    monto: int = Field(gt=0)
    mail: str = Field(min_length=3, max_length=255)
    motivo: str = Field(min_length=3, max_length=500)


class MailNuevoRequest(BaseModel):
    mail_nuevo: str = Field(min_length=3, max_length=255)


class AnularGiftCardRequest(BaseModel):
    motivo: str | None = Field(default=None, max_length=500)


class EnvioResponse(BaseModel):
    id: int
    motivo: str
    mail: str
    estado: str
    intentos: int
    ultimo_error: str | None
    created_at: datetime
    enviado_en: datetime | None


class HistorialItem(BaseModel):
    timestamp: datetime
    accion: str
    usuario: str | None


class GiftCardResumen(BaseModel):
    id: int
    origen: Literal["venta", "cortesia"]
    venta_id: int | None
    venta_numero: str | None
    punto_de_venta_id: int | None
    punto_de_venta: str | None
    usuario_id: int
    usuario: str
    motivo_emision: str | None
    valor: Decimal
    precio_final: Decimal
    mail: str
    # pendiente | activa | usada | anulada | vencida (calculado)
    estado: str
    fecha_emision: date | None
    fecha_vencimiento: date | None
    fecha_uso: datetime | None
    punto_de_venta_uso: str | None
    fecha_anulacion: datetime | None
    motivo_anulacion: str | None
    # El estado del último mail (rebotado se marca en rojo en el listado).
    ultimo_envio: str | None
    # Solo para quien administra: los últimos 4 caracteres del código vigente.
    codigo_ultimos: str | None = None
    created_at: datetime


class GiftCardDetalle(GiftCardResumen):
    envios: list[EnvioResponse] = []
    historial: list[HistorialItem] = []
    cambio_uso_id: int | None = None


class ConfigGiftCards(BaseModel):
    meses_vencimiento: int = Field(ge=1, le=120)
    monto_minimo: int | None = Field(default=None, gt=0)
    monto_maximo: int | None = Field(default=None, gt=0)
    fisica_habilitada: bool
    fisica_valor: Decimal | None = Field(default=None, gt=0)
    plataforma_habilitada: bool


class PlataformaOpcion(BaseModel):
    id: int
    nombre: str


class OpcionFisica(BaseModel):
    habilitada: bool
    valor: Decimal | None


class OpcionPlataforma(BaseModel):
    habilitada: bool
    plataformas: list[PlataformaOpcion]


class OpcionesGiftCard(BaseModel):
    virtual: bool
    fisica: OpcionFisica
    plataforma: OpcionPlataforma
