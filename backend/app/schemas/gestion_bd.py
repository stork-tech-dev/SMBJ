"""Esquemas de la gestión de la base de datos (Ajustes)."""

from datetime import datetime

from pydantic import BaseModel, Field


class AccesoSolicitud(BaseModel):
    clave: str = Field(min_length=1, max_length=200)


class AccesoEstado(BaseModel):
    # Si el servidor tiene `CLAVE_GESTION_BD` definida.
    configurada: bool
    # Si el usuario tiene un permiso vigente.
    habilitado: bool
    # Vencimiento del permiso (UTC-03:00); None si no está habilitado.
    expira_en: datetime | None = None


class AccesoOtorgado(BaseModel):
    # Para clientes de API: se manda en el header `X-Gestion-BD-Token`.
    # El navegador usa la cookie HttpOnly que se setea en la misma respuesta.
    token: str
    expira_en: datetime


class ErrorImportacion(BaseModel):
    fila: int
    error: str


class ResultadoImportacion(BaseModel):
    creados: int = 0
    actualizados: int = 0
    # Filas correctas cuyo valor ya era el mismo: se leyeron bien y se
    # saltearon. Se informan para que no parezcan filas perdidas.
    sin_cambios: int = 0
    # Proveedores existentes pero dados de baja: se les actualizó el dólar
    # y siguen inactivos.
    inactivos: list[str] = []
    # Si hay alguno, no se aplicó nada.
    errores: list[ErrorImportacion] = []
