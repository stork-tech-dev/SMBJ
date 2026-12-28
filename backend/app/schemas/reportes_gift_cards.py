"""Respuestas de los Reportes de Gift Cards: datos crudos (Principio 1)."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from app.schemas.stock import PuntoResumen


class OpcionUsuario(BaseModel):
    id: int
    nombre: str


class _ConOpciones(BaseModel):
    opciones_locales: list[PuntoResumen] = []
    opciones_usuarios: list[OpcionUsuario] = []


class FilaEmitida(BaseModel):
    id: int
    fecha_emision: date
    origen: str
    punto_de_venta: str | None
    usuario: str
    motivo_emision: str | None
    valor: Decimal
    cobrado: Decimal
    estado: str
    fecha_vencimiento: date | None
    fecha_uso: datetime | None
    punto_de_venta_uso: str | None
    fecha_anulacion: datetime | None


class Subtotal(BaseModel):
    cantidad: int
    valor: Decimal
    cobrado: Decimal


class SubtotalEstado(Subtotal):
    estado: str


class SubtotalOrigen(Subtotal):
    origen: str


class ReporteEmitidas(_ConOpciones):
    fecha_desde: date
    fecha_hasta: date
    filas: list[FilaEmitida]
    por_estado: list[SubtotalEstado]
    por_origen: list[SubtotalOrigen]
    total_valor: Decimal
    total_cobrado: Decimal


class FilaPendiente(BaseModel):
    mes: str  # AAAA-MM de vencimiento
    vendidas: int
    valor_vendidas: Decimal
    regalo: int
    valor_regalo: Decimal


class ReportePendientes(_ConOpciones):
    filas: list[FilaPendiente]
    cantidad: int
    total: Decimal


class FilaClaveFallida(BaseModel):
    timestamp: datetime
    punto_de_venta: str
    usuario: str
    gift_card_id: int
    codigo_ultimos: str


class ClavesPorUsuario(BaseModel):
    usuario: str
    cantidad: int


class ReporteClavesFallidas(_ConOpciones):
    fecha_desde: date
    fecha_hasta: date
    filas: list[FilaClaveFallida]
    por_usuario: list[ClavesPorUsuario]
    total: int


class FilaMailRepetido(BaseModel):
    mail: str
    cantidad: int
    valor: Decimal
    locales: list[str]


class ReporteMailsRepetidos(_ConOpciones):
    fecha_desde: date
    fecha_hasta: date
    filas: list[FilaMailRepetido]
