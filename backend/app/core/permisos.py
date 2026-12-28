"""
Sistema de permisos — fuente de verdad de todo el control de acceso.

Este archivo define:
  - Los Enums `Modulo` y `Recurso`: los únicos strings válidos de módulos
    y recursos en todo el sistema. Nunca escribir esos literales fuera de acá.
  - `resolver_permiso()`: la ÚNICA función que decide si un usuario puede
    hacer algo. Ningún endpoint valida acceso por su cuenta.
  - `requiere_permiso()`: la dependency de FastAPI que envuelve a la anterior.
"""

from enum import Enum

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db

# ============================================================================
# CONSTANTES DE DOMINIO
# ============================================================================


class Modulo(str, Enum):
    CLIENTES = "clientes"
    PROVEEDORES = "proveedores"
    PRODUCTOS = "productos"
    STOCK = "stock"
    COMPRAS = "compras"
    VENTAS = "ventas"
    FACTURACION = "facturacion"
    TESORERIA = "tesoreria"
    REPORTES = "reportes"
    CONFIGURACION = "configuracion"
    AUDITORIA = "auditoria"
    USUARIOS = "usuarios"
    DISPOSITIVOS = "dispositivos"
    CAJA = "caja"


class Recurso(str, Enum):
    # Operaciones específicas dentro de un módulo. Cada recurso existe
    # porque un endpoint lo exige: uno que nadie exige mostraría en la
    # pantalla de roles una casilla que no hace nada (así estaban los
    # reportes sueltos y el cambio masivo de precios, que se sacaron en la
    # migración 0058). Los reportes se controlan con "Reportes: ver".
    DOLAR_CAMBIO_MASIVO = "dolar.cambio_masivo"
    CAJA_ARQUEO = "caja.arqueo"
    CAJA_RETIRO = "caja.retiro"
    VENTA_DESCUENTO = "venta.descuento"
    VENTA_ANULAR = "venta.anular"
    # Anular, corregir el mail y reenviar gift cards (sesión 12). Lo tienen
    # Supervisor, Dueño y Cuenta Maestra (la 0069 les creó la fila a quienes
    # tenían "Ventas: editar"); el Vendedor no.
    GIFTCARD_ADMINISTRAR = "giftcard.administrar"
    STOCK_BAJA = "stock.baja"
    STOCK_AUDITORIA = "stock.auditoria"
    # Aprobar o rechazar un conteo es de otro orden que hacerlo: el que
    # cuenta no puede validar su propio conteo. Por eso es un recurso
    # aparte y no la acción "editar" del anterior.
    STOCK_AUDITORIA_APROBAR = "stock.auditoria_aprobar"
    # Confirmar la recepción de un remito. Suelto porque lo hace el local
    # —Vendedor— y no puede venir con el permiso general de editar stock,
    # que habilitaría también a aprobar auditorías.
    STOCK_REMITO_RECEPCION = "stock.remito_recepcion"
    # Marcar como revisado un remito recibido con diferencia, con la nota de
    # qué pasó. Es del stock central: el que recibió no se revisa a sí mismo
    # (services/remitos.revisar_diferencia), salvo ROLES_REVISAN_LO_QUE_RECIBIERON.
    STOCK_REMITO_REVISAR = "stock.remito_revisar"
    STOCK_MOTIVOS_BAJA = "stock.motivos_baja"
    # Las promociones las administra el Supervisor además de la Cuenta
    # Maestra. Va como recurso suelto y no con el permiso general de
    # CONFIGURACION porque ese habilitaría también los medios de pago y
    # los motivos de descuento, que son solo de la Cuenta Maestra.
    PROMOCIONES = "configuracion.promociones"

    # recurso=NULL (ausencia de Recurso) = acceso general al módulo completo


# Acciones posibles sobre un módulo o recurso.
ACCIONES = ("ver", "crear", "editar", "eliminar")

# Nombres de los roles del sistema. Se referencian SIEMPRE por nombre,
# nunca por id (el id depende del orden de carga del seed).
ROL_CUENTA_MAESTRA = "cuenta_maestra"
ROL_DUENO = "dueno"
ROL_SUPERVISOR = "supervisor"
ROL_VENDEDOR = "vendedor"
ROL_DISTRIBUCION = "distribucion"
ROL_AUDITOR = "auditor"

# Quiénes reciben cada aviso de la campanita del header.
# - Diferencias de caja (arqueo, apertura de turno): Dueño y Cuenta Maestra.
# - Remitos recibidos con diferencia: el stock central (Distribución) y la
#   Cuenta Maestra.
ROLES_AVISO_CAJA = (ROL_DUENO, ROL_CUENTA_MAESTRA)
ROLES_AVISO_REMITOS = (ROL_DISTRIBUCION, ROL_CUENTA_MAESTRA)
# Los que tienen la campanita: los que reciben algún aviso.
ROLES_CON_CAMPANA = tuple(dict.fromkeys(ROLES_AVISO_CAJA + ROLES_AVISO_REMITOS))
# Pueden marcar revisada la diferencia de un remito que recibieron ellos
# mismos. Para el resto, la revisión la hace otra persona del stock central.
ROLES_REVISAN_LO_QUE_RECIBIERON = (ROL_CUENTA_MAESTRA, ROL_DUENO)

ROLES_SISTEMA = (
    ROL_CUENTA_MAESTRA,
    ROL_DUENO,
    ROL_SUPERVISOR,
    ROL_VENDEDOR,
    ROL_DISTRIBUCION,
    ROL_AUDITOR,
)

# Etiquetas legibles para la UI. Viven acá y no en los templates para que
# el árbol de permisos y la API digan exactamente lo mismo (Principio 2).
LABEL_MODULO: dict[Modulo, str] = {
    Modulo.CLIENTES: "Clientes",
    Modulo.PROVEEDORES: "Proveedores",
    Modulo.PRODUCTOS: "Productos",
    Modulo.STOCK: "Stock",
    Modulo.COMPRAS: "Compras",
    Modulo.VENTAS: "Ventas",
    Modulo.FACTURACION: "Facturación",
    Modulo.TESORERIA: "Tesorería",
    Modulo.REPORTES: "Reportes",
    Modulo.CONFIGURACION: "Configuración",
    Modulo.AUDITORIA: "Auditoría",
    Modulo.USUARIOS: "Usuarios",
    Modulo.DISPOSITIVOS: "Dispositivos",
    Modulo.CAJA: "Caja",
}

LABEL_RECURSO: dict[Recurso, str] = {
    Recurso.DOLAR_CAMBIO_MASIVO: "Cambio masivo del dólar",
    Recurso.CAJA_ARQUEO: "Arqueo de caja",
    Recurso.CAJA_RETIRO: "Retiro de efectivo",
    Recurso.VENTA_DESCUENTO: "Aplicar descuento",
    Recurso.VENTA_ANULAR: "Anular venta",
    Recurso.GIFTCARD_ADMINISTRAR: "Gift cards: anular, corregir mail y reenviar",
    Recurso.STOCK_BAJA: "Baja de stock",
    Recurso.STOCK_AUDITORIA_APROBAR: "Aprobación de auditoría de inventario",
    Recurso.STOCK_REMITO_RECEPCION: "Recepción de remitos",
    Recurso.STOCK_REMITO_REVISAR: "Revisión de diferencias de remitos",
    Recurso.STOCK_MOTIVOS_BAJA: "Motivos de baja",
    Recurso.STOCK_AUDITORIA: "Auditoría de inventario",
    Recurso.PROMOCIONES: "Promociones",
}

# A qué módulo pertenece cada recurso. Define la jerarquía del árbol de
# permisos: un recurso solo aparece dentro de su módulo.
MODULO_DE_RECURSO: dict[Recurso, Modulo] = {
    Recurso.DOLAR_CAMBIO_MASIVO: Modulo.PROVEEDORES,
    Recurso.CAJA_ARQUEO: Modulo.CAJA,
    Recurso.CAJA_RETIRO: Modulo.CAJA,
    Recurso.VENTA_DESCUENTO: Modulo.VENTAS,
    Recurso.VENTA_ANULAR: Modulo.VENTAS,
    Recurso.GIFTCARD_ADMINISTRAR: Modulo.VENTAS,
    Recurso.STOCK_BAJA: Modulo.STOCK,
    Recurso.STOCK_AUDITORIA: Modulo.STOCK,
    Recurso.STOCK_AUDITORIA_APROBAR: Modulo.STOCK,
    Recurso.STOCK_REMITO_RECEPCION: Modulo.STOCK,
    Recurso.STOCK_REMITO_REVISAR: Modulo.STOCK,
    Recurso.STOCK_MOTIVOS_BAJA: Modulo.STOCK,
    Recurso.PROMOCIONES: Modulo.CONFIGURACION,
}

# Qué acciones tienen sentido en cada recurso. Las que no están listadas
# se muestran como "—" en el árbol y se guardan siempre en FALSE.
#
# Los reportes solo se consultan: únicamente 'ver'. Las operaciones se
# mapean a la acción que mejor las describe, para no inventar una quinta
# acción fuera del modelo de datos.
ACCIONES_DE_RECURSO: dict[Recurso, tuple[str, ...]] = {
    Recurso.DOLAR_CAMBIO_MASIVO: ("editar",),
    Recurso.CAJA_ARQUEO: ("crear",),
    Recurso.CAJA_RETIRO: ("crear",),
    Recurso.VENTA_DESCUENTO: ("crear",),
    Recurso.VENTA_ANULAR: ("eliminar",),
    Recurso.GIFTCARD_ADMINISTRAR: ("editar",),
    Recurso.STOCK_BAJA: ("crear",),
    Recurso.STOCK_AUDITORIA: ("crear",),
    Recurso.STOCK_AUDITORIA_APROBAR: ("editar",),
    Recurso.STOCK_REMITO_RECEPCION: ("editar",),
    Recurso.STOCK_REMITO_REVISAR: ("editar",),
    Recurso.STOCK_MOTIVOS_BAJA: ("editar",),
    # Ver el listado y administrarlas son dos casillas: el listado lo exige
    # GET /configuracion/promociones con "ver" sobre este recurso.
    Recurso.PROMOCIONES: ("ver", "editar"),
}


def recursos_de_modulo(modulo: Modulo) -> list[Recurso]:
    """Recursos específicos que cuelgan de un módulo, en orden de Enum."""
    return [r for r in Recurso if MODULO_DE_RECURSO[r] == modulo]


# ============================================================================
# ACCESOS INDIVIDUALES
# ============================================================================
#
# La sección "Accesos permitidos" del formulario de usuario es una vista
# simplificada de los permisos: una lista plana de casilleros, sin el árbol
# de módulos. Cada casillero es una terna (módulo, recurso, acción).
#
# Se arma desde los mismos Enums, así que agregar un Recurso lo suma a la
# pantalla sin tocar nada más (Principio 2: DRY).

# Permisos de módulo completo que tienen sentido como acceso suelto.
ACCESOS_DE_MODULO: tuple[tuple[Modulo, str, str], ...] = (
    (Modulo.CONFIGURACION, "ver", "Acceso a tablas y configuración"),
    (Modulo.USUARIOS, "crear", "Crear usuarios"),
    (Modulo.AUDITORIA, "ver", "Consultar la auditoría"),
)

# Verbo con el que se lee cada acción en la lista de accesos.
_VERBO = {"ver": "Consultar", "crear": "Registrar", "editar": "Modificar", "eliminar": "Anular"}


def _clave(modulo: Modulo, recurso: Recurso | None, accion: str) -> str:
    """Identificador estable de un acceso, el que viaja por la API."""
    return f"{modulo.value}:{recurso.value if recurso else ''}:{accion}"


def catalogo_accesos() -> list[dict]:
    """
    Lista completa de accesos individuales, en el orden en que se muestran.

    Cada entrada: clave, label, modulo, recurso y accion. Los recursos
    aportan una sola acción cada uno (la de `ACCIONES_DE_RECURSO`), que es
    justo lo que hace que se puedan mostrar como un casillero simple.
    """
    accesos: list[dict] = []

    for modulo, accion, label in ACCESOS_DE_MODULO:
        accesos.append(
            {
                "clave": _clave(modulo, None, accion),
                "label": label,
                "modulo": modulo,
                "recurso": None,
                "accion": accion,
            }
        )

    for recurso in Recurso:
        modulo = MODULO_DE_RECURSO[recurso]
        for accion in ACCIONES_DE_RECURSO[recurso]:
            # Se antepone el verbo para que se entienda la acción.
            etiqueta = f"{_VERBO[accion]}: {LABEL_RECURSO[recurso].lower()}"
            accesos.append(
                {
                    "clave": _clave(modulo, recurso, accion),
                    "label": etiqueta,
                    "modulo": modulo,
                    "recurso": recurso,
                    "accion": accion,
                }
            )

    return accesos


def acceso_por_clave(clave: str) -> dict | None:
    """Busca un acceso del catálogo. Devuelve None si la clave no existe."""
    return next((a for a in catalogo_accesos() if a["clave"] == clave), None)


# ============================================================================
# RESOLUCIÓN DE PERMISOS
# ============================================================================


def resolver_permiso(
    db: Session,
    usuario_id: int,
    modulo: Modulo,
    accion: str,
    recurso: Recurso | None = None,
) -> bool:
    """
    Decide si un usuario puede ejecutar una acción. ÚNICA barrera de acceso
    del sistema: ningún otro punto del código valida permisos.

    Resolución:
      1. Override individual en usuario_permisos (la fila pedida)
      2. Permiso base en rol_permisos (la fila pedida)

    El resultado es el OR de los dos: los overrides solo agregan permisos,
    nunca los quitan.

    "La fila pedida" es la del módulo completo (recurso=NULL) si no se pidió
    recurso, y la de ESE recurso si se pidió. El permiso general del módulo
    NO habilita sus recursos: cada recurso lo decide su propia casilla, que
    es lo que muestra la pantalla de roles. Antes el general sí habilitaba,
    y una vendedora con "Stock: crear" (para mandar remitos) podía dar de
    baja aunque "Baja de stock" dijera No. Tampoco al revés: un recurso
    puntual no da acceso general al módulo.
    """
    if accion not in ACCIONES:
        raise ValueError(f"Acción inválida: {accion!r}. Válidas: {ACCIONES}")

    # Import local: evita un ciclo de imports entre models y core.
    from app.models.usuario import Usuario
    from app.models.permiso import RolPermiso, UsuarioPermiso

    usuario = db.get(Usuario, usuario_id)
    if usuario is None or not usuario.activo:
        return False

    # La Cuenta Maestra tiene acceso total por definición. Se resuelve acá
    # dentro para que siga siendo esta función la única que decide.
    if usuario.rol and usuario.rol.nombre == ROL_CUENTA_MAESTRA:
        return True

    # Un rol desactivado no habilita nada.
    if usuario.rol is None or not usuario.rol.activo:
        return False

    columna = f"puede_{accion}"
    valor_recurso = recurso.value if recurso is not None else None

    # La fila relevante: la del módulo completo si no se pidió recurso, o
    # solo la de ese recurso.
    def _condicion_recurso(modelo):
        if valor_recurso is None:
            return modelo.recurso.is_(None)
        return modelo.recurso == valor_recurso

    # Override del usuario (paso 1).
    override = db.execute(
        select(getattr(UsuarioPermiso, columna)).where(
            UsuarioPermiso.usuario_id == usuario_id,
            UsuarioPermiso.modulo == modulo.value,
            _condicion_recurso(UsuarioPermiso),
            getattr(UsuarioPermiso, columna).is_(True),
        )
    ).first()
    if override is not None:
        return True

    # Permiso del rol (paso 2).
    base = db.execute(
        select(getattr(RolPermiso, columna)).where(
            RolPermiso.rol_id == usuario.rol_id,
            RolPermiso.modulo == modulo.value,
            _condicion_recurso(RolPermiso),
            getattr(RolPermiso, columna).is_(True),
        )
    ).first()

    return base is not None


# ============================================================================
# DEPENDENCIES DE FASTAPI
# ============================================================================


def get_current_user(request: Request, db: Session = Depends(get_db)):
    """
    Usuario autenticado a partir del JWT.

    El token se busca primero en el header Authorization (clientes de API,
    Swagger, curl) y, si no está, en la cookie HttpOnly, que es la que
    manda HTMX sola en cada request.

    El header tiene prioridad a propósito: si alguien lo envía de forma
    explícita, esa es la credencial que quiere usar, aunque el navegador
    arrastre una cookie de otra sesión.

    Lanza 401 si no hay token válido o el usuario está inactivo.
    """
    from app.models.usuario import Usuario
    from app.services.auth import TokenInvalido, verificar_token
    from config import settings

    token = None
    autorizacion = request.headers.get("authorization", "")
    if autorizacion.lower().startswith("bearer "):
        token = autorizacion[7:]

    if not token:
        # `access_renovado` lo deja `AuthRefreshMiddleware` cuando la cookie
        # venció y la pudo renovar con el refresh token. Va ANTES que la
        # cookie porque la del request sigue siendo la vieja: la nueva recién
        # existe en la response, así que si no se mirara acá el usuario se
        # comería un 401 con la sesión ya renovada.
        token = getattr(request.state, "access_renovado", None)

    if not token:
        token = request.cookies.get(settings.JWT_COOKIE_NAME)

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = verificar_token(token, tipo="access")
    except TokenInvalido as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    usuario = db.get(Usuario, int(payload["sub"]))
    if usuario is None or not usuario.activo:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Usuario inactivo o inexistente"
        )

    return usuario


def requiere_permiso(
    modulo: Modulo, accion: str, recurso: Recurso | None = None, *, movil: bool = False
):
    """
    Dependency que valida el JWT y consulta `resolver_permiso`. Devuelve 403
    si el usuario no tiene acceso.

    `movil=True` marca los endpoints que usan las pantallas del celular del
    local. El rol Vendedor SOLO puede usar esos, tenga el permiso que tenga:
    sus permisos de "ver" (clientes, ventas, productos) existen para que el
    celular funcione —buscar un cliente al cobrar—, no para bajarse por la
    API los listados del escritorio (`GET /clientes?tamano=100`). Es la
    misma regla que `requiere_pagina(..., movil=True)` para las pantallas.

    Uso:
        @router.post("/stock/bajas")
        async def baja(
            _=Depends(requiere_permiso(Modulo.STOCK, "crear", Recurso.STOCK_BAJA))
        ): ...
    """

    def dependencia(
        usuario=Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        destino = recurso.value if recurso else modulo.value
        es_vendedor = usuario.rol is not None and usuario.rol.nombre == ROL_VENDEDOR
        if es_vendedor and not movil:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Sin permiso para '{accion}' en '{destino}': el perfil "
                "Vendedor solo usa las funciones del celular",
            )
        if not resolver_permiso(db, usuario.id, modulo, accion, recurso):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Sin permiso para '{accion}' en '{destino}'",
            )
        return usuario

    return dependencia


def requiere_campana(usuario=Depends(get_current_user)):
    """
    Dependency de la campanita: las notificaciones son de cada usuario, y
    las tiene quien recibe algún aviso (`ROLES_CON_CAMPANA`).
    """
    if usuario.rol is None or usuario.rol.nombre not in ROLES_CON_CAMPANA:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tu perfil no recibe notificaciones",
        )
    return usuario


def requiere_cuenta_maestra(usuario=Depends(get_current_user)):
    """
    Dependency para operaciones exclusivas de la Cuenta Maestra
    (gestión de roles, reseteo de clave especial).
    """
    if usuario.rol is None or usuario.rol.nombre != ROL_CUENTA_MAESTRA:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operación exclusiva de la Cuenta Maestra",
        )
    return usuario
