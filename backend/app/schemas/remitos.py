"""Schemas de remitos: el traslado de mercadería entre ubicaciones."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.stock import PuntoResumen, VarianteEnStock

_ESTADO = "^(pendiente|en_camino|confirmado|con_diferencia)$"


class RemitoItemCrear(BaseModel):
    variante_id: int
    cantidad: int = Field(gt=0)


class RemitoCrear(BaseModel):
    """
    El envío que se arma. Descuenta el stock del origen en el acto: la
    mercadería se baja de la estantería ahora, no cuando llegue.
    """

    punto_venta_origen_id: int
    punto_venta_destino_id: int
    items: list[RemitoItemCrear] = Field(min_length=1)
    notas: str | None = None


class RemitoRecepcionItem(BaseModel):
    variante_id: int
    cantidad_recibida: int = Field(ge=0)


class RemitoConfirmar(BaseModel):
    """
    La recepción.

    `numero_confirmacion` es el número del remito, el que viene impreso en el
    papel que viaja con la carga, completo ("R-000011") o sus últimos 4
    dígitos ("0011"): tenerlo es la prueba de que la mercadería llegó a
    destino. Si no coincide, 403.

    `items` es opcional: las variantes que no vengan se toman como recibidas
    completas. Lo normal es que todo llegue, y obligar a tipear cada línea
    para el caso habitual invita a equivocarse.
    """

    numero_confirmacion: str = Field(min_length=1, max_length=12)
    items: list[RemitoRecepcionItem] = []
    notas: str | None = None


class RemitoItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    cantidad_enviada: int
    # NULL hasta que alguien cuente. NULL y 0 no son lo mismo: NULL es
    # "todavía no se contó", 0 es "se contó y no llegó nada".
    cantidad_recibida: int | None
    # Lo que falta (negativo) o sobra (positivo). Lo resuelve el backend.
    diferencia: int | None
    variante: VarianteEnStock


class RemitoCerrar(BaseModel):
    """Cancelar o rechazar un envío: el motivo es obligatorio, queda registrado."""

    motivo: str = Field(..., min_length=1, max_length=500)


class RemitoRevisar(BaseModel):
    """Marcar revisado un remito con diferencia: la nota de qué pasó es obligatoria."""

    nota: str = Field(..., min_length=1, max_length=1000)


class RemitoResumen(BaseModel):
    """Una fila del listado: sin los ítems, que son del detalle."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    numero: str
    estado: str
    fecha_envio: datetime
    fecha_recepcion: datetime | None
    origen: PuntoResumen
    destino: PuntoResumen
    pdf_url: str | None
    # Nombres resueltos en el router (no son columnas: vienen de la relación).
    usuario_envio_nombre: str | None = None
    usuario_recepcion_nombre: str | None = None
    # Quién recibió: la pantalla oculta "Revisar" a esa persona, que no
    # revisa su propia diferencia (salvo Cuenta Maestra y dueños).
    usuario_recepcion_id: int | None = None
    # Solo en un envío cancelado o rechazado: quién, cuándo y por qué.
    fecha_cierre: datetime | None = None
    motivo_cierre: str | None = None
    usuario_cierre_nombre: str | None = None
    # Recibido con diferencia: queda "a revisar" hasta que el stock central
    # lo marca revisado, con la nota de qué pasó.
    a_revisar: bool = False
    fecha_revision: datetime | None = None
    nota_revision: str | None = None
    usuario_revision_nombre: str | None = None


class RemitoResponse(RemitoResumen):
    """El detalle, con sus ítems y quién intervino."""

    model_config = ConfigDict(from_attributes=True)

    usuario_envio_id: int
    notas: str | None
    created_at: datetime
    updated_at: datetime
    items: list[RemitoItemResponse]
