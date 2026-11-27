"""
Schemas de clientes y de su cuenta de puntos.

El saldo de puntos viaja como entero crudo, no como texto armado: el
formato es del frontend (Principio 1).
"""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ClienteAltaRapida(BaseModel):
    """
    Lo que se pide para dar de alta un cliente en el momento, desde el
    mostrador: al dejar una seña o al cobrar una venta. Apellido, nombre,
    email y DNI son obligatorios en toda alta; el resto es opcional.

    Una sola definición para los dos lugares: si cambia lo que se exige,
    cambia en los dos.
    """

    apellido: str = Field(min_length=1, max_length=100)
    nombre: str = Field(min_length=1, max_length=150)
    email: EmailStr
    fecha_nacimiento: date | None = None
    dni: str = Field(min_length=1, max_length=15)
    telefono: str | None = Field(default=None, max_length=30)


class ClienteCrear(ClienteAltaRapida):
    """
    Alta de cliente desde /clientes: lo de la alta rápida más el domicilio.

    El DNI es obligatorio, igual que en la alta rápida: es lo que identifica
    al cliente para sus puntos y sus señas.
    """

    domicilio: str | None = Field(default=None, max_length=200)
    codigo_postal: str | None = Field(default=None, max_length=10)
    localidad: str | None = Field(default=None, max_length=100)


class ClienteEditar(BaseModel):
    """
    Edición. Todo opcional: se manda solo lo que cambia.

    `dni` en NULL significa algo concreto —sacarle el documento cargado— y no
    "no lo mandes". Esa diferencia la resuelve el router mirando qué campos
    vinieron en el JSON (`model_fields_set`), que es lo único que distingue
    un NULL explícito de una ausencia.
    """

    nombre: str | None = Field(default=None, min_length=1, max_length=150)
    # Ni el apellido, ni el email, ni el DNI se exigen al editar: los clientes
    # cargados antes de que fueran obligatorios no los tienen. Lo que no se
    # puede es BORRAR un DNI cargado (lo controla el servicio).
    apellido: str | None = Field(default=None, max_length=100)
    dni: str | None = Field(default=None, max_length=15)
    domicilio: str | None = Field(default=None, max_length=200)
    codigo_postal: str | None = Field(default=None, max_length=10)
    localidad: str | None = Field(default=None, max_length=100)
    telefono: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=150)
    fecha_nacimiento: date | None = None


class ClienteEstado(BaseModel):
    activo: bool


class ClienteResumen(BaseModel):
    """
    Lo mínimo para identificar un cliente: lo que devuelve la búsqueda del
    punto de venta y lo que viaja dentro de una venta.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    apellido: str | None = None
    # "Apellido, Nombre" (`Cliente.nombre_completo`): cómo se lo nombra en
    # todas las pantallas.
    nombre_completo: str
    dni: str | None
    activo: bool


class ClienteResponse(ClienteResumen):
    """La fila del listado, con el saldo de puntos ya resuelto."""

    domicilio: str | None
    codigo_postal: str | None
    localidad: str | None
    telefono: str | None
    email: str | None
    fecha_nacimiento: date | None = None
    created_at: datetime
    updated_at: datetime

    # Calculado en el service sumando `puntos_cliente`; no es una columna
    # (Principio 4). Lo completa el router.
    puntos: int = 0


class PromocionDeCliente(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nombre: str
    tipo: str
    activo: bool


class SenaDeCliente(BaseModel):
    """Las señas vigentes del cliente, para ofrecerlas al cobrar."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    monto: Decimal
    saldo: Decimal
    descripcion: str | None
    created_at: datetime
    vence_el: date


class ClienteFicha(ClienteResponse):
    """
    La ficha completa: el cliente más todo lo que cuelga de él.

    Va en una sola respuesta y no en cuatro endpoints porque la pantalla los
    muestra juntos: pedirlos por separado sería dibujar la ficha cuatro
    veces mientras llegan.
    """

    saldo_senas: Decimal = Decimal("0")
    senas: list[SenaDeCliente] = []
    # Fidelización: calculados, no guardados (Principio 4).
    puntos_historicos: int = 0
    categoria: str | None = None
    promociones: list[PromocionDeCliente] = []


class PuntoMovimientoResponse(BaseModel):
    """Una línea del historial de puntos."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    tipo: str
    cantidad: int
    descripcion: str | None
    venta_id: int | None
    usuario_id: int
    timestamp: datetime


class PuntosAjuste(BaseModel):
    """
    Corrección manual del saldo.

    `cantidad` va con signo: positivo suma, negativo resta. El motivo es
    obligatorio — un ajuste sin explicación es un número que nadie puede
    justificar después.
    """

    cantidad: int = Field(description="Positivo suma puntos, negativo los resta")
    descripcion: str = Field(min_length=1, description="Por qué se ajusta")


class PuntosCanje(BaseModel):
    """Canje de puntos. La cantidad va en positivo: el signo lo pone el service."""

    cantidad: int = Field(gt=0)
    descripcion: str | None = None
