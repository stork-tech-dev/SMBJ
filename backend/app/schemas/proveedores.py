"""Schemas del módulo de proveedores."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class ProveedorCrear(BaseModel):
    nombre: str = Field(min_length=1, max_length=200)
    dolar_actual: Decimal = Field(gt=0, description="Valor del dólar, mayor a cero")
    pais: str | None = Field(default=None, max_length=200)
    provincia: str | None = Field(default=None, max_length=255)
    telefono: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=255)
    notas: str | None = None


class ProveedorEditar(BaseModel):
    """Todo opcional. El dólar NO se toca acá: tiene su propio endpoint."""

    nombre: str | None = Field(default=None, min_length=1, max_length=200)
    pais: str | None = Field(default=None, max_length=200)
    provincia: str | None = Field(default=None, max_length=255)
    telefono: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=255)
    notas: str | None = None


class ProveedorEstado(BaseModel):
    estado: str = Field(pattern="^(activo|desactivado|inhabilitado)$")
    # Confirma la baja aunque el proveedor tenga productos activos.
    confirmar_con_productos: bool = False


class ProveedorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    pais: str | None
    provincia: str | None
    telefono: str | None
    email: str | None
    notas: str | None
    estado: str
    dolar_actual: Decimal
    created_at: datetime
    updated_at: datetime


class CambioDolarRequest(BaseModel):
    # Sin `gt=0` a propósito: el 0 y los negativos los rechaza el service con
    # un 409 en castellano ("El dólar tiene que ser mayor a 0"), el mismo
    # mensaje que el masivo y su preview.
    valor_nuevo: Decimal = Field(description="Nuevo valor del dólar, mayor a cero")
    # Un cambio de más de un 30% devuelve 409 `salto_dolar` hasta confirmarlo.
    confirmar_salto: bool = False


class DolarHistorialResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    proveedor_id: int
    valor_anterior: Decimal
    valor_nuevo: Decimal
    usuario_id: int
    # Quién hizo el cambio: el nombre, para no depender de otro catálogo.
    usuario_nombre: str | None = None
    origen: str
    timestamp: datetime


class CambioMasivoProveedor(BaseModel):
    """Un proveedor al que se aplicó un cambio masivo."""

    proveedor_id: int
    nombre: str
    valor_anterior: Decimal
    valor_nuevo: Decimal


class CambioMasivoHistorialResponse(BaseModel):
    """Una operación de cambio masivo del dólar."""

    id: int
    timestamp: datetime
    modalidad: str  # 'valor' | 'porcentaje'
    valor: Decimal
    usuario_id: int
    usuario_nombre: str
    # Armado desde el historial en un masivo anterior a este registro: el
    # porcentaje es aproximado.
    reconstruido: bool
    proveedores: list[CambioMasivoProveedor]


class CambioMasivoRequest(BaseModel):
    # None = todos los proveedores activos.
    proveedor_ids: list[int] | None = None
    modalidad: str = Field(pattern="^(valor|porcentaje)$")
    valor: Decimal = Field(description="Valor absoluto o porcentaje según la modalidad")
    # Si algún proveedor cambia más de un 30%, 409 `salto_dolar` hasta confirmarlo.
    confirmar_salto: bool = False


class CambioMasivoPreviewItem(BaseModel):
    proveedor_id: int
    nombre: str
    valor_actual: Decimal
    valor_nuevo: Decimal
    # Fracción del valor actual (0.5 = +50%).
    variacion: Decimal | None = None
    # Cambia más de un 30%: al aplicar va a pedir confirmación.
    salto_grande: bool = False
    # Ya tiene ese valor: queda afuera del cambio.
    sin_cambio: bool = False


class CambioMasivoResultItem(BaseModel):
    proveedor_id: int
    nombre: str
    valor_nuevo: Decimal
    # Ya tenía ese valor: quedó afuera (no hay historial ni auditoría).
    sin_cambio: bool = False


class ImportarErrorItem(BaseModel):
    fila: int
    error: str


class ImportarResultado(BaseModel):
    aplicados: int
    # Filas correctas cuyo valor ya era el mismo: se leyeron bien y se
    # saltearon. Se informan para que no parezcan filas perdidas.
    sin_cambios: int = 0
    errores: list[ImportarErrorItem]
