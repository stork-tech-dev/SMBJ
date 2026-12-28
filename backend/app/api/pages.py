"""
Rutas HTML servidas con Jinja2.

Estas rutas NO son la API: solo renderizan las plantillas. Los datos los
piden los templates a /api/v1 (Principio 1: la API es el contrato, el
frontend es un consumidor más).

El control de acceso de las páginas es solo de navegación (redirige al
login si no hay sesión). La barrera real está en la API: cada endpoint
valida con `resolver_permiso`, así que no alcanza con adivinar una URL.
"""

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.device_scope import es_dispositivo_de_local
from app.core.permisos import (
    ROL_CUENTA_MAESTRA,
    ROL_VENDEDOR,
    Modulo,
    Recurso,
    get_current_user,
    resolver_permiso,
)
from app.core.templates import templates
from app.models.categoria import NIVEL_MAXIMO
from app.services import configuracion as servicio_configuracion
from app.services import remitos as servicio_remitos
from app.services import roles as servicio_roles
from app.services import usuarios as servicio_usuarios
from app.core.permisos import ROLES_CON_CAMPANA
from app.services.auth import debe_cambiar_password
from config import settings

router = APIRouter(include_in_schema=False)

# Estructura del sidebar. Vive acá y no en el template para que agregar
# un módulo sea una línea de Python y no tocar HTML (Principio 2).
# `modulo` es el permiso que se necesita para ver el ítem; None = siempre.
# `solo_maestra` lo restringe a la Cuenta Maestra.
# `hub_configuracion` marca el ítem que agrupa CONFIGURACION_SECCIONES: se
# muestra si el usuario puede ver al menos una de esas secciones.
# `oculto` lo esconde de TODOS los perfiles, sin importar sus permisos: es
# para módulos cuya pantalla todavía no existe.
# La página de menú del módulo de stock. Es la que marca el sidebar mientras
# se está en cualquiera de sus pantallas, así que vive en una constante: si
# cambiara la URL, cambiaría en un solo lugar.
RUTA_HUB_STOCK = "/gestion-de-stock"

MENU_SIDEBAR = [
    {"nombre": "Home", "url": "/", "icono": "home", "modulo": None},
    {"nombre": "Productos", "url": "/productos", "icono": "box", "modulo": Modulo.PRODUCTOS},
    # El control de stock entra por su propia página de menú, no por una de
    # sus pantallas: con las tres sueltas en el sidebar el módulo se leía como
    # tres cosas separadas. Va después de Productos porque sigue el orden real
    # de uso: primero el catálogo, después la mercadería.
    {
        "nombre": "Gestión de Stock",
        "url": RUTA_HUB_STOCK,
        "icono": "almacen",
        "modulo": Modulo.STOCK,
    },
    {"nombre": "Clientes", "url": "/clientes", "icono": "users", "modulo": Modulo.CLIENTES},
    # Sin "Ventas": en escritorio sus reportes viven en Reportes → Reportes de
    # Ventas. `/ventas` sigue siendo el home de la vendedora en el celular.
    {
        "nombre": "Reportes",
        "url": "/reportes",
        "icono": "chart",
        "modulo": None,
        # Visible si el usuario ve alguna tarjeta del hub: los reportes de
        # ventas piden el permiso de Ventas, no el de Reportes, y quien solo
        # tiene ese no puede quedarse sin la puerta de entrada.
        "hub_reportes": True,
    },
    # Oculto hasta que exista su pantalla: hoy /auditoria no tiene ruta HTML
    # y el ítem llevaba a un 404. El endpoint GET /api/v1/auditoria sigue
    # funcionando; lo que se esconde es la entrada del menú. Para reactivarlo
    # alcanza con borrar la línea `"oculto": True`.
    {
        "nombre": "Auditoría",
        "url": "/auditoria",
        "icono": "list",
        "modulo": Modulo.AUDITORIA,
        "oculto": True,
    },
    {
        "nombre": "Configuraciones",
        "url": "/configuracion",
        "icono": "settings",
        "modulo": None,
        # Hub de secciones: visible si el usuario puede ver alguna de las
        # de CONFIGURACION_SECCIONES. Se deriva de esa lista en vez de
        # repetir acá los módulos, para que agregar una sección no obligue
        # a acordarse de tocar también el sidebar (Principio 2).
        "hub_configuracion": True,
    },
]

MENU_SIDEBAR_PIE = [
    # Parámetros globales del negocio: solo la Cuenta Maestra.
    {"nombre": "Ajustes", "url": "/ajustes", "icono": "sliders", "modulo": None,
     "solo_maestra": True},
]

# Tarjetas del hub de Ajustes. Todas de la Cuenta Maestra, como el ítem del
# sidebar: son parámetros que cambian el comportamiento de todo el sistema.
RUTA_HUB_AJUSTES = "/ajustes"
AJUSTES_SECCIONES = [
    {
        "nombre": "Parámetros generales",
        "descripcion": "Precios, descuentos, señas, puntos y plazos de cambio",
        "url": "/ajustes/parametros",
        "modulo": None,
        "solo_maestra": True,
    },
    {
        "nombre": "Impresoras",
        "descripcion": "Impresoras de etiquetas Zebra: qué rollo imprime cada una y sus ajustes",
        "url": "/ajustes/impresoras",
        "modulo": None,
        "solo_maestra": True,
    },
    {
        "nombre": "Gestión de la base de datos",
        "descripcion": "Importar proveedores, categorías y productos desde Excel. Pide una segunda clave",
        "url": "/ajustes/base-de-datos",
        "modulo": None,
        "solo_maestra": True,
    },
]

# Secciones que se muestran como tarjetas dentro de la página de
# Configuraciones (diseño "Configuraciones CM"). Agregar una sección nueva
# es una línea acá; cada una se muestra solo si el usuario tiene su permiso.
CONFIGURACION_SECCIONES = [
    {
        "nombre": "Proveedores",
        "descripcion": "Datos de proveedores nacionales e internacionales",
        "url": "/proveedores",
        "modulo": Modulo.PROVEEDORES,
    },
    {
        "nombre": "Usuarios",
        "descripcion": "Altas, permisos e historial de accesos",
        "url": "/usuarios",
        "modulo": Modulo.USUARIOS,
    },
    {
        "nombre": "Roles",
        "descripcion": "Perfiles de permisos y su alcance por módulo",
        "url": "/roles",
        "modulo": None,
        "solo_maestra": True,
    },
    {
        "nombre": "Puntos de venta",
        "descripcion": "Locales, Centro de Distribución y tiendas online",
        "url": "/puntos-de-venta",
        "modulo": Modulo.CONFIGURACION,
    },
    {
        "nombre": "Dispositivos",
        "descripcion": "Celulares corporativos y su asignación a locales",
        "url": "/dispositivos",
        "modulo": Modulo.DISPOSITIVOS,
    },
    {
        "nombre": "Medios de pago",
        "descripcion": "Con qué se cobra y los planes de cuotas de cada uno",
        "url": "/medios-de-pago",
        "modulo": Modulo.CONFIGURACION,
    },
    {
        "nombre": "Motivos de descuento",
        "descripcion": "Por qué se descuenta y qué porcentaje se sugiere",
        "url": "/motivos-descuento",
        "modulo": Modulo.CONFIGURACION,
    },
    {
        "nombre": "Promociones",
        "descripcion": "2x1 y 3x2, sobre qué productos y hasta cuándo",
        "url": "/promociones",
        "modulo": Modulo.CONFIGURACION,
        # Recurso propio: el Supervisor las administra sin tener el permiso
        # general de Configuración.
        "recurso": Recurso.PROMOCIONES,
    },
    {
        "nombre": "Gift cards",
        "descripcion": "Vencimiento, montos, gift card física y plataformas",
        "url": "/configuracion-gift-cards",
        "modulo": None,
        "solo_maestra": True,
    },
    {
        "nombre": "Conceptos de novedad",
        "descripcion": "Gastos y ajustes de caja: si suman o restan al efectivo",
        "url": "/conceptos-novedad",
        "modulo": Modulo.CONFIGURACION,
    },
]


# Reportes que agrupa la tarjeta "Reportes de Ventas" del hub de Reportes
# (página RUTA_REPORTES_VENTAS). Piden el permiso de Ventas, como sus endpoints.
SECCIONES_VENTAS = [
    {
        "nombre": "Resumen de Ventas Netas",
        "descripcion": "Ventas del período con descuento, recargo, importe final y medio de pago",
        "url": "/ventas/resumen-ventas",
        "modulo": Modulo.VENTAS,
        "title": (
            "Listado de ventas del período filtrado, con total de lista, "
            "descuento, subtotal, recargo por cuotas, importe final y el medio "
            "de pago con que se cobró cada una. Incluye las "
            "anuladas (se muestran tachadas, no se excluyen del listado)."
        ),
    },
    {
        "nombre": "Gift cards",
        "descripcion": "Vendidas, de regalo, usadas y pendientes; reenvío y corrección de mail",
        "url": "/gift-cards",
        "modulo": Modulo.VENTAS,
        "title": (
            "Las gift cards virtuales vendidas en los locales y las de regalo de "
            "la empresa, con su estado. Quien las administra reenvía el PDF, "
            "corrige el mail o las anula."
        ),
    },
    {
        "nombre": "Resumen por Punto de Venta",
        "descripcion": "Total por local y porcentaje cobrado con cada medio de pago",
        "url": "/ventas/resumen-por-punto",
        "modulo": Modulo.VENTAS,
        "title": (
            "Una fila por local, con el total vendido y el porcentaje del total "
            "cobrado con cada medio de pago. Solo cuenta ventas confirmadas."
        ),
    },
    {
        "nombre": "Resumen diario consolidado",
        "descripcion": "Todos los turnos del día, con su cantidad de ventas y total",
        "url": "/ventas/resumen-diario",
        "modulo": Modulo.VENTAS,
        "title": (
            "Un turno por fila, con su local, franja horaria, cantidad de "
            "ventas confirmadas y total. Para controlar los cierres de caja."
        ),
    },
]

# Tarjetas de la página de Gestión de Stock (diseño "CDGStock"). Mismo formato
# y mismo filtro de visibilidad que las de Configuraciones: agregar una
# pantalla al módulo es una línea acá.
SECCIONES_STOCK = [
    {
        "nombre": "Carga de Compras",
        "descripcion": "Registro de compras a proveedores con carga de productos",
        "url": "/compras",
        "modulo": Modulo.COMPRAS,
    },
    {
        "nombre": "Stock mínimo y descuentos de stock",
        "descripcion": "Lo que hay en cada ubicación, minimos y bajas",
        "url": "/stock",
        "modulo": Modulo.STOCK,
    },
    {
        "nombre": "Stock por Local",
        "descripcion": "Stock de todos los productos en todos los locales",
        "url": "/consulta-stock",
        # Permiso de Reportes y no de Stock: es el mismo que exige
        # GET /api/v1/stock/consulta (app/api/v1/stock.py). Mostrar la
        # tarjeta acá y validar con otro módulo la dejaría visible para
        # quien igual se choca con un 403 al abrirla.
        "modulo": Modulo.REPORTES,
    },
    {
        "nombre": "Remitos",
        "descripcion": "Traslados de mercadería entre locales",
        "url": "/remitos",
        "modulo": Modulo.STOCK,
    },
    {
        "nombre": "Auditorías de Stock",
        "descripcion": "Conteos de inventario y sus diferencias",
        "url": "/auditorias-inventario",
        "modulo": Modulo.STOCK,
    },
]


RUTA_HUB_REPORTES = "/reportes"
RUTA_REPORTES_PRODUCTO = "/reportes/productos"
RUTA_REPORTES_CAJA = "/reportes/caja"
RUTA_REPORTES_VENTAS = "/reportes/ventas"
RUTA_REPORTES_PRODUCTIVIDAD = "/reportes/productividad"
RUTA_REPORTES_GIFT_CARDS = "/reportes/gift-cards"

_CRITERIO_BAJO_MINIMO = (
    "Combinaciones de producto y ubicación cuyo stock actual es igual o "
    "menor a su mínimo definido (mínimo de depósito o de local, según "
    "corresponda). Los productos sin mínimo configurado no aparecen acá."
)

_CRITERIO_ANALISIS_VENTAS = (
    "Productos con al menos una venta confirmada en los últimos 90 días, "
    "con cuánto vendieron en 30 y 90 días y su primera y última venta de "
    "todo el historial."
)


_CRITERIO_HISTORIAL_PRODUCTO = (
    "Toda la vida de un producto y sus variantes, de lo más reciente a lo más "
    "viejo: cuándo y cuánto se cargó, cada movimiento de stock, las ventas "
    "confirmadas por local, las fallas (cambios por falla y bajas) y los "
    "cambios de precio, incluidos los del dólar de su proveedor."
)


# Reportes que agrupa la tarjeta "Reportes de Producto" (página
# RUTA_REPORTES_PRODUCTO, que es otro hub con estas tarjetas).
SECCIONES_REPORTES_PRODUCTO = [
    {
        "nombre": "Productos bajo stock mínimo",
        "descripcion": "Stock actual por debajo del mínimo definido, por ubicación",
        "url": "/reportes/stock-bajo-minimo",
        "modulo": Modulo.REPORTES,
        "title": _CRITERIO_BAJO_MINIMO,
    },
    {
        "nombre": "Análisis de ventas por producto",
        "descripcion": "Cantidad vendida en 30/90 días y primera/última venta, por producto",
        "url": "/reportes/analisis-ventas",
        "modulo": Modulo.REPORTES,
        "title": _CRITERIO_ANALISIS_VENTAS,
    },
    {
        "nombre": "Historial del Producto",
        "descripcion": "Carga, movimientos de stock, ventas, fallas y cambios de precio de un producto",
        "url": "/reportes/historial-producto",
        "modulo": Modulo.REPORTES,
        "title": _CRITERIO_HISTORIAL_PRODUCTO,
    },
]

# Reportes de Caja: todos de un día, filtrados por local (salvo Señas), menos
# Novedades, que va por rango (del inicio del mes a hoy por defecto). Cada
# uno tiene su plantilla en `pages/reportes/caja/{plantilla}.html` y su
# endpoint en `/api/v1/reportes/caja/{slug}`; `criterio` se muestra en la
# página y como tooltip de la tarjeta.
_REPORTES_CAJA = [
    ("novedades", "novedades", "Novedades de caja",
     "Lista de novedades por turno con concepto, monto y subtotales.",
     "Las novedades de caja de los turnos abiertos entre las dos fechas "
     "(por defecto, del inicio del mes a hoy), agrupadas por turno, con el "
     "subtotal de entradas, salidas y neto de cada uno y del período."),
    ("arqueos", "arqueos", "Arqueos de caja",
     "Comparativa sistema vs contado. Efectivo, Débito+Crédito, Mercado Pago. "
     "Diferencias resaltadas.",
     "Un arqueo por fila: por cada medio de pago lo que decía el sistema, lo "
     "que se contó y la diferencia, en rojo si no da cero. Los medios que se "
     "arquean juntos en la terminal (p. ej. Débito + Crédito) son una sola columna."),
    ("movimientos", "movimientos", "Movimientos de caja por turno",
     "Todos los ingresos y egresos cronológicos de un turno.",
     "Apertura, cobros de ventas, cobros de joyero, novedades y retiros de "
     "efectivo de cada turno, en orden de hora, con el efectivo que debería "
     "quedar en la caja según el mismo cálculo del arqueo."),
    ("retiros-efectivo", "retiros_efectivo", "Retiros de efectivo",
     "Historial con persona, monto, local y fecha.",
     "Los retiros de efectivo de los turnos abiertos ese día: quién retiró, "
     "quién lo registró, de qué local y cuánto."),
    ("cobros-joyero", "cobros_joyero", "Cobros de joyero",
     "Historial con vendedora y medio de pago.",
     "Los cobros de joyero de los turnos abiertos ese día, con la vendedora "
     "que los registró, el medio de pago y el total por medio."),
    ("senas", "senas", "Señas",
     "Lista con estado (activa/usada/vencida), saldo restante y fecha vencimiento.",
     "Señas dadas de alta ese día. Usada: no le queda saldo. Vencida: le queda "
     "saldo y pasó su vigencia. Las señas no son de un local: no se filtran por local."),
    ("retiros-mercaderia", "retiros_mercaderia", "Retiros de mercadería",
     "Por vendedora con subtotal para descontar del sueldo.",
     "Productos que se llevaron las empleadas en los turnos de ese día, "
     "agrupados por empleada con el subtotal a descontar del sueldo. Primero "
     "las de esta empresa y después las de la otra, para pasarle el dato."),
]

REPORTES_CAJA = {
    slug: {"plantilla": plantilla, "nombre": nombre, "criterio": criterio,
           "con_local": slug != "senas", "con_rango": slug == "novedades"}
    for slug, plantilla, nombre, _descripcion, criterio in _REPORTES_CAJA
}

SECCIONES_REPORTES_CAJA = [
    {
        "nombre": nombre,
        "descripcion": descripcion,
        "url": f"{RUTA_REPORTES_CAJA}/{slug}",
        "modulo": Modulo.REPORTES,
        "title": criterio,
    }
    for slug, _plantilla, nombre, descripcion, criterio in _REPORTES_CAJA
]


# Reportes de Productividad: cuánto hizo cada usuario, por rango de fechas
# (del inicio del mes a hoy por defecto). Plantilla en
# `pages/reportes/productividad/{plantilla}.html`, endpoint en
# `/api/v1/reportes/productividad/{slug}`.
_REPORTES_PRODUCTIVIDAD = [
    ("centro-distribucion", "centro_distribucion", "Centro de Distribución",
     "Productos cargados y remitos enviados por cada usuario del CD.",
     "Por usuario: las variantes que dio de alta (un producto sin talles "
     "cuenta 1, uno con 3 talles cuenta 3) y los remitos que mandó desde el "
     "Centro de Distribución, con las unidades que llevaban. Los envíos "
     "entre locales no cuentan."),
    ("vendedores", "vendedores", "Vendedores",
     "Ventas en unidades e importe, señas y cambios por vendedor.",
     "Por usuario: ventas confirmadas (cantidad, unidades e importe), señas "
     "(cantidad e importe) y cambios confirmados. No cuentan las ventas "
     "anuladas ni las que quedaron en curso."),
]

REPORTES_PRODUCTIVIDAD = {
    slug: {"plantilla": plantilla, "nombre": nombre, "criterio": criterio,
           "con_local": slug == "vendedores"}
    for slug, plantilla, nombre, _descripcion, criterio in _REPORTES_PRODUCTIVIDAD
}

SECCIONES_REPORTES_PRODUCTIVIDAD = [
    {
        "nombre": nombre,
        "descripcion": descripcion,
        "url": f"{RUTA_REPORTES_PRODUCTIVIDAD}/{slug}",
        "modulo": Modulo.REPORTES,
        "title": criterio,
    }
    for slug, _plantilla, nombre, descripcion, criterio in _REPORTES_PRODUCTIVIDAD
]


# Reportes de Gift Cards (sesión 12): por rango de fechas salvo "sin usar",
# que es a hoy. Plantilla en `pages/reportes/gift_cards/{plantilla}.html`,
# endpoint en `/api/v1/reportes/gift-cards/{slug}`.
# slug, plantilla, nombre, descripción, criterio, filtros que lleva
_REPORTES_GIFT_CARDS = [
    ("movimientos", "movimientos", "Gift cards emitidas",
     "Vendidas y de regalo; usadas, vencidas y anuladas, con valor y cobrado, por local y vendedora.",
     "Una fila por gift card emitida en esas fechas (las de una venta sin "
     "cobrar todavía no se emitieron). Valor es el monto de la gift card; "
     "cobrado, lo que se cobró (con descuentos; $0 en las de regalo).",
     {"rango", "local", "usuario", "estado", "origen"}),
    ("pendientes", "pendientes", "Gift cards sin usar",
     "Cantidad y valor de las que siguen vigentes: lo que todavía se debe.",
     "Las activas que no vencieron a hoy, agrupadas por mes de vencimiento: "
     "es mercadería que todavía se debe.",
     {"local"}),
    ("claves-fallidas", "claves_fallidas", "Claves mal puestas",
     "Cuándo, en qué local y con qué usuario.",
     "Cada clave incorrecta al canjear una gift card, con el local y el "
     "usuario. De la gift card se muestran solo los últimos 4 del código.",
     {"rango", "local", "usuario"}),
    ("mails-repetidos", "mails_repetidos", "Mails repetidos",
     "El mismo mail en varias gift cards.",
     "Los mails que recibieron más de una gift card en esas fechas, "
     "vendidas o de regalo.",
     {"rango"}),
]

REPORTES_GIFT_CARDS = {
    slug: {"plantilla": plantilla, "nombre": nombre, "criterio": criterio, "filtros": filtros}
    for slug, plantilla, nombre, _descripcion, criterio, filtros in _REPORTES_GIFT_CARDS
}

SECCIONES_REPORTES_GIFT_CARDS = [
    {
        "nombre": nombre,
        "descripcion": descripcion,
        "url": f"{RUTA_REPORTES_GIFT_CARDS}/{slug}",
        "modulo": Modulo.REPORTES,
        "title": criterio,
    }
    for slug, _plantilla, nombre, descripcion, criterio, _filtros in _REPORTES_GIFT_CARDS
]


def _grupo_de_reportes(nombre: str, url: str, secciones: list[dict]) -> dict:
    """
    Tarjeta que agrupa otras: se ve si alguna de las suyas se ve (ver
    `_visible`) y su descripción enumera los reportes que contiene, sacados
    de la misma lista para que no se desactualice.
    """
    return {
        "nombre": nombre,
        "descripcion": ", ".join(s["nombre"] for s in secciones),
        "url": url,
        "title": "Contiene:\n" + "\n".join(f"• {s['nombre']}" for s in secciones),
        "secciones": secciones,
    }

# Tarjetas del hub de Reportes: un grupo por tema.
SECCIONES_REPORTES = [
    _grupo_de_reportes("Reportes de Ventas", RUTA_REPORTES_VENTAS, SECCIONES_VENTAS),
    _grupo_de_reportes("Reportes de Producto", RUTA_REPORTES_PRODUCTO, SECCIONES_REPORTES_PRODUCTO),
    _grupo_de_reportes("Reportes de Caja", RUTA_REPORTES_CAJA, SECCIONES_REPORTES_CAJA),
    _grupo_de_reportes("Reportes de Gift Cards", RUTA_REPORTES_GIFT_CARDS,
                       SECCIONES_REPORTES_GIFT_CARDS),
    _grupo_de_reportes("Reportes de Productividad", RUTA_REPORTES_PRODUCTIVIDAD,
                       SECCIONES_REPORTES_PRODUCTIVIDAD),
]


def usuario_de_pagina(request: Request, db: Session = Depends(get_db)):
    """
    Como `get_current_user`, pero para páginas HTML: en lugar de 401
    devuelve None, para poder redirigir al login en vez de mostrar un JSON.
    """
    try:
        return get_current_user(request, db)
    except HTTPException:
        return None


def _redirigir(destino: str) -> HTTPException:
    """Redirección 303 desde una dependency."""
    return HTTPException(status_code=303, headers={"Location": destino})


def requiere_sesion(
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(usuario_de_pagina),
):
    """
    Dependency de todas las páginas del sistema.

    Concentra las redirecciones de navegación —sin sesión al login, con
    cambio de contraseña pendiente a esa pantalla, y un Vendedor desde un
    equipo sin local asignado al home, que es lo único que ve— para que
    ninguna página se olvide de alguna (Principio 2: DRY).

    No es la barrera de seguridad: esa es `resolver_permiso` en la API, y
    el scope por dispositivo (`DeviceScope`) en los datos de cada local.
    """
    if usuario is None:
        raise _redirigir("/login")
    if debe_cambiar_password(usuario):
        raise _redirigir("/cambiar-password")
    if request.url.path != "/" and vendedor_sin_dispositivo(request, db, usuario):
        raise _redirigir("/")
    return usuario


# Destino de quien entra a una pantalla sin permiso. El home lo lee y avisa
# ("No tenés permiso para entrar a esta pantalla", en app.js).
DESTINO_SIN_PERMISO = "/?sin_permiso=1"

# Condición de `requiere_pagina` para las pantallas de la Cuenta Maestra.
SOLO_MAESTRA = "solo_maestra"


def _cumple(db: Session, usuario, condicion) -> bool:
    """
    Una condición de `requiere_pagina`:
      - `(Modulo, accion)` o `(Modulo, accion, Recurso)`: `resolver_permiso`,
        la misma barrera que la API;
      - `SOLO_MAESTRA`: la Cuenta Maestra;
      - una función `(db, usuario) -> bool`: para los hubs, que se abren si
        el usuario ve al menos una de sus tarjetas.
    """
    if condicion == SOLO_MAESTRA:
        return _es_maestra(usuario)
    if callable(condicion):
        return condicion(db, usuario)
    modulo, accion, *recurso = condicion
    return resolver_permiso(db, usuario.id, modulo, accion, recurso[0] if recurso else None)


def requiere_pagina(*condiciones, movil: bool = False):
    """
    Dependency de una pantalla: además de la sesión (`requiere_sesion`),
    exige el permiso de lo que la pantalla hace. Pasa si cumple ALGUNA de
    las condiciones (ver `_cumple`); si no, vuelve al inicio con el aviso.

    `movil=True` marca las pantallas del celular del local. El rol Vendedor
    SOLO entra a esas, tenga el permiso que tenga: sus permisos de "ver"
    (ventas, productos) existen para que el celular funcione, no para abrirle
    el escritorio (reportes, listado de productos, resúmenes de ventas).

    La barrera real sigue siendo la API (cada endpoint valida su permiso),
    pero una pantalla que se abre escribiendo la dirección y ofrece botones
    que la API después rechaza es una puerta mal cerrada: quien no tiene el
    permiso no tiene por qué ver la pantalla. Cada página usa el permiso de
    lo que consume; `tests/test_permisos.py` falla si una página nueva no
    declara el suyo.
    """
    if not condiciones:
        raise ValueError("requiere_pagina necesita al menos una condición")

    def dependencia(
        db: Session = Depends(get_db),
        usuario=Depends(requiere_sesion),
    ):
        es_vendedor = usuario.rol is not None and usuario.rol.nombre == ROL_VENDEDOR
        if es_vendedor and not movil:
            raise _redirigir(DESTINO_SIN_PERMISO)
        if not any(_cumple(db, usuario, c) for c in condiciones):
            raise _redirigir(DESTINO_SIN_PERMISO)
        return usuario

    dependencia.__qualname__ = "requiere_pagina.dependencia"
    return dependencia


def vendedor_sin_dispositivo(request: Request, db: Session, usuario) -> bool:
    """
    TRUE si es un Vendedor en un equipo sin local asignado (sin registrar,
    desactivado o sin punto de venta). La misma regla que el scope por
    dispositivo (`get_punto_de_venta_scope`): una sola tabla de verdades.
    Ese Vendedor no ve menú ni pantallas, solo el aviso en el home.
    """
    from app.core.device_scope import get_punto_de_venta_scope

    return get_punto_de_venta_scope(usuario, _dispositivo_de_request(request, db)).sin_asignacion


def _es_maestra(usuario) -> bool:
    return usuario.rol is not None and usuario.rol.nombre == ROL_CUENTA_MAESTRA


def _visible(db: Session, usuario, item: dict, es_maestra: bool) -> bool:
    """
    Regla de visibilidad única para los ítems del sidebar y para las
    tarjetas de Configuraciones (Principio 2: una sola tabla de verdades).

    Sin esto, mover un ítem al hub le cambiaría silenciosamente las reglas
    de acceso: las tarjetas se filtraban solo por módulo e ignoraban
    `solo_maestra`, que es lo que protege a Roles.
    """
    # Se evalúa primero: un ítem oculto no se muestra a nadie, ni siquiera
    # a la Cuenta Maestra.
    if item.get("oculto"):
        return False

    if item.get("solo_maestra"):
        return es_maestra
    # Hub de Configuraciones: visible si alguna de sus secciones lo es.
    if item.get("hub_configuracion"):
        return any(
            _visible(db, usuario, s, es_maestra) for s in CONFIGURACION_SECCIONES  # type: ignore[arg-type]
        )
    # Hub de Reportes: mismo criterio, sobre sus grupos.
    if item.get("hub_reportes"):
        return any(_visible(db, usuario, s, es_maestra) for s in SECCIONES_REPORTES)
    # Tarjeta que agrupa otras (p. ej. "Reportes de Producto"): mismo criterio.
    if item.get("secciones"):
        return any(_visible(db, usuario, s, es_maestra) for s in item["secciones"])
    if item.get("modulo") is None:
        return True
    # `recurso` acota el ítem a un permiso puntual dentro del módulo. Lo usa
    # Promociones: el Supervisor las administra sin tener el permiso general
    # de Configuración, que le abriría también los medios de pago.
    return resolver_permiso(
        db, usuario.id, item["modulo"], "ver", item.get("recurso")
    )


def menu_visible(db: Session, usuario) -> tuple[list, list]:
    """
    Filtra el sidebar según lo que el usuario puede ver. Usa la misma
    `resolver_permiso` que la API: no hay una segunda tabla de verdades.
    """
    es_maestra = _es_maestra(usuario)
    return (
        [i for i in MENU_SIDEBAR if _visible(db, usuario, i, es_maestra)],  # type: ignore[arg-type]
        [i for i in MENU_SIDEBAR_PIE if _visible(db, usuario, i, es_maestra)],  # type: ignore[arg-type]
    )


def secciones_configuracion(db: Session, usuario) -> list[dict]:
    """Tarjetas de la página de Configuraciones visibles para el usuario."""
    es_maestra = _es_maestra(usuario)
    return [s for s in CONFIGURACION_SECCIONES if _visible(db, usuario, s, es_maestra)]  # type: ignore[arg-type, misc]


def secciones_stock(db: Session, usuario) -> list[dict]:
    """Tarjetas de la página de Gestión de Stock visibles para el usuario."""
    es_maestra = _es_maestra(usuario)
    return [s for s in SECCIONES_STOCK if _visible(db, usuario, s, es_maestra)]


def secciones_reportes(
    db: Session, usuario, secciones: list[dict] = SECCIONES_REPORTES
) -> list[dict]:
    """Tarjetas visibles del hub de Reportes (o de uno de sus grupos)."""
    es_maestra = _es_maestra(usuario)
    return [s for s in secciones if _visible(db, usuario, s, es_maestra)]


# Condiciones de `requiere_pagina` para los hubs: se abren si el usuario ve
# al menos una de sus tarjetas (la misma regla `_visible` que las dibuja).
def _ve_configuracion(db: Session, usuario) -> bool:
    return bool(secciones_configuracion(db, usuario))


def _ve_reportes(db: Session, usuario) -> bool:
    return bool(secciones_reportes(db, usuario))


def _ve_gestion_stock(db: Session, usuario) -> bool:
    return bool(secciones_stock(db, usuario))


def _tarjeta_visible(url: str):
    """
    Condición de `requiere_pagina` para una página que es una tarjeta del
    hub de Reportes (un grupo como "Reportes de Caja"): se abre si esa
    tarjeta se ve.
    """
    def _buscar(secciones):
        for item in secciones:
            if item.get("url") == url:
                return item
            encontrado = _buscar(item.get("secciones", []))
            if encontrado is not None:
                return encontrado
        return None

    tarjeta = _buscar(SECCIONES_REPORTES)
    if tarjeta is None:
        raise ValueError(f"No hay una tarjeta de reportes con la URL {url}")

    def _condicion(db: Session, usuario) -> bool:
        return _visible(db, usuario, tarjeta, _es_maestra(usuario))

    return _condicion


def contexto_base(request: Request, db: Session, actual, **extra) -> dict:
    """
    Contexto común a todas las páginas: evita repetirlo en cada ruta.

    El parámetro se llama `actual` y no `usuario` a propósito: varias
    páginas pasan en `extra` un `usuario` distinto (el que se está
    editando), y el nombre chocaría.
    """
    # Un Vendedor desde un equipo sin local no tiene nada que abrir: sin
    # menú, y el home muestra el aviso (`dispositivo_no_asignado`).
    sin_dispositivo = vendedor_sin_dispositivo(request, db, actual)
    menu, menu_pie = ([], []) if sin_dispositivo else menu_visible(db, actual)
    return {
        "request": request,
        "menu": menu,
        "menu_pie": menu_pie,
        "dispositivo_no_asignado": sin_dispositivo,
        "usuario_actual": actual,
        # Para los campos que solo decide la Cuenta Maestra (hoy el stock
        # infinito del producto). Va acá y no en cada ruta para que la
        # pregunta se escriba una sola vez (Principio 2), y sale de la misma
        # `_es_maestra()` que filtra el sidebar: una sola tabla de verdades.
        #
        # No es la barrera de seguridad —esconder un campo no impide mandarlo
        # por la API—: esa vive en el service, que es por donde pasan todos
        # los clientes.
        "es_maestra": _es_maestra(actual),
        # La campanita del header se activa para quienes reciben algún aviso:
        # diferencias de caja (Dueño, Cuenta Maestra), remitos recibidos con
        # diferencia (Distribución, Cuenta Maestra) y mails de gift card
        # rebotados (todo usuario con Caja ver: vendedoras y supervisoras).
        "recibe_notificaciones": (
            (actual.rol is not None and actual.rol.nombre in ROLES_CON_CAMPANA)
            or resolver_permiso(db, actual.id, Modulo.CAJA, "ver")
        ),
        # El ícono "Caja" de la barra inferior mobile (movimientos de caja
        # del local). La barra está en TODAS las pantallas mobile —ventas,
        # cambios, remitos—, que arman su contexto por caminos distintos:
        # por eso va acá y no en cada uno.
        "puede_ver_caja": (
            not sin_dispositivo and resolver_permiso(db, actual.id, Modulo.CAJA, "ver")
        ),
        # El botón "Nueva venta" de la misma barra: sin turno abierto en el
        # local se dibuja apagado. Mismo motivo que `puede_ver_caja` para
        # vivir acá.
        "hay_turno": _hay_turno_para_vender(request, db),
        # Define qué logotipo se muestra ('S' Soleil / 'M' Mallorca).
        "letra_empresa": servicio_configuracion.letra_empresa(db),
        # Cuánto se tolera sin actividad. Lo necesita el JavaScript para
        # avisar antes de que la sesión se caiga, y sale de la MISMA constante
        # que aplica el backend: dos números que puedan separarse terminarían
        # avisando a destiempo o no avisando nunca.
        "inactividad_minutos": settings.SESION_INACTIVIDAD_MINUTOS,
        **extra,
    }


# ============================================================================
# Autenticación
# ============================================================================


@router.get("/login", response_class=HTMLResponse)
async def login(
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(usuario_de_pagina),
):
    """Si ya hay sesión activa, va derecho al dashboard."""
    if usuario is not None:
        return RedirectResponse("/", status_code=303)

    # Saludo del local: solo en dispositivos activos y asignados. Se
    # resuelve desde la cookie, en modo lectura — renderizar el login no
    # crea ni modifica ningún dispositivo.
    from app.services.device_service import local_a_saludar
    from config import settings as configuracion

    return templates.TemplateResponse(
        request,
        "auth/login.html",
        {
            "request": request,
            "letra_empresa": servicio_configuracion.letra_empresa(db),
            "local_dispositivo": local_a_saludar(
                db, request.cookies.get(configuracion.DEVICE_COOKIE_NAME)
            ),
        },
    )


@router.get("/cambiar-password", response_class=HTMLResponse)
async def cambiar_password(
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(usuario_de_pagina),
):
    if usuario is None:
        return RedirectResponse("/login", status_code=303)

    return templates.TemplateResponse(
        request,
        "auth/cambiar_password.html",
        {"request": request, "letra_empresa": servicio_configuracion.letra_empresa(db)},
    )


# ============================================================================
# Páginas del sistema
# ============================================================================


@router.get("/", response_class=HTMLResponse)
async def index(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_sesion)
):
    """Dashboard. Dispositivos de local redirigen a /ventas."""

    # Solo si puede entrar a /ventas: si no, esa página lo devolvería acá
    # y quedaría rebotando entre las dos.
    if _es_dispositivo_de_local(_dispositivo_de_request(request, db)) and resolver_permiso(
        db, usuario.id, Modulo.VENTAS, "ver"
    ):
        # El aviso de "sin permiso" viaja con la redirección: lo muestra
        # la pantalla a la que llega.
        destino = "/ventas" + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(destino, status_code=303)

    from app.core.device_scope import MENSAJE_PERFIL_SIN_DISPOSITIVO

    return templates.TemplateResponse(
        request,
        "pages/index.html",
        contexto_base(
            request, db, usuario, titulo="Inicio", ruta_activa="/",
            mensaje_sin_dispositivo=MENSAJE_PERFIL_SIN_DISPOSITIVO,
        ),
    )


@router.get("/usuarios", response_class=HTMLResponse)
async def usuarios(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.USUARIOS, "ver")))
):
    return templates.TemplateResponse(
        request,
        "pages/usuarios/listado.html",
        contexto_base(request, db, usuario, titulo="Usuarios", ruta_activa="/configuracion"),
    )


@router.get("/usuarios/{usuario_id}/permisos", response_class=HTMLResponse)
async def usuario_permisos(
    usuario_id: int,
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.USUARIOS, "ver"))),
):
    try:
        objetivo = servicio_usuarios.obtener_usuario(db, usuario_id)
    except servicio_roles.NoEncontrado as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return templates.TemplateResponse(
        request,
        "pages/usuarios/permisos.html",
        contexto_base(
            request, db, usuario,
            titulo=f"Permisos de {objetivo.nombre}",
            ruta_activa="/configuracion",
            usuario=objetivo,
        ),
    )


@router.get("/usuarios/{usuario_id}/historial", response_class=HTMLResponse)
async def usuario_historial(
    usuario_id: int,
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.USUARIOS, "ver"))),
):
    try:
        objetivo = servicio_usuarios.obtener_usuario(db, usuario_id)
    except servicio_roles.NoEncontrado as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return templates.TemplateResponse(
        request,
        "pages/usuarios/historial.html",
        contexto_base(
            request, db, usuario,
            titulo=f"Historial de {objetivo.nombre}",
            ruta_activa="/configuracion",
            usuario=objetivo,
        ),
    )


@router.get("/roles", response_class=HTMLResponse)
async def roles(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(SOLO_MAESTRA))
):
    return templates.TemplateResponse(
        request,
        "pages/roles/listado.html",
        contexto_base(request, db, usuario, titulo="Roles", ruta_activa="/configuracion"),
    )


@router.get("/roles/{rol_id}/permisos", response_class=HTMLResponse)
async def rol_permisos(
    rol_id: int,
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina(SOLO_MAESTRA)),
):
    try:
        rol = servicio_roles.obtener_rol(db, rol_id)
    except servicio_roles.NoEncontrado as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return templates.TemplateResponse(
        request,
        "pages/roles/permisos.html",
        contexto_base(
            request, db, usuario,
            titulo=f"Permisos de {rol.nombre}",
            ruta_activa="/configuracion",
            rol=rol,
        ),
    )


@router.get("/proveedores", response_class=HTMLResponse)
async def proveedores(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.PROVEEDORES, "ver")))
):
    return templates.TemplateResponse(
        request,
        "pages/proveedores/listado.html",
        contexto_base(request, db, usuario, titulo="Proveedores", ruta_activa="/configuracion"),
    )


@router.get("/proveedores/dolar-masivo", response_class=HTMLResponse)
async def proveedores_dolar_masivo(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.PROVEEDORES, "editar", Recurso.DOLAR_CAMBIO_MASIVO)))
):
    return templates.TemplateResponse(
        request,
        "pages/proveedores/dolar_masivo.html",
        contexto_base(
            request, db, usuario, titulo="Cambio masivo del dólar", ruta_activa="/configuracion"
        ),
    )


@router.get("/configuracion", response_class=HTMLResponse)
async def configuracion(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(_ve_configuracion))
):
    """Hub de Configuraciones: tarjetas hacia cada sección (diseño CM)."""
    return templates.TemplateResponse(
        request,
        "pages/configuracion/index.html",
        contexto_base(
            request, db, usuario,
            titulo="Configuraciones",
            ruta_activa="/configuracion",
            secciones=secciones_configuracion(db, usuario),
        ),
    )


# Módulos que todavía no se construyeron. Su ítem sigue en el sidebar —el
# usuario quiere verlos— y estas rutas existen solo para que resuelvan en
# vez de dar 404. Cuando cada módulo se implemente, su entrada sale de acá
# y pasa a tener su propia ruta.
MODULOS_PENDIENTES: dict[str, str] = {}


def _registrar_pendientes() -> None:
    """
    Da de alta las rutas de los módulos pendientes.

    En un bucle y no una por una: son idénticas salvo el título y la ruta
    activa, así que escribirlas a mano sería copiar el mismo handler una
    vez por módulo.
    """
    for ruta, titulo in MODULOS_PENDIENTES.items():

        def _pagina(
            request: Request,
            db: Session = Depends(get_db),
            usuario=Depends(requiere_sesion),
            # Se capturan por defecto: sin esto las tres closures leerían
            # el valor de la última vuelta del bucle.
            _ruta: str = ruta,
            _titulo: str = titulo,
        ):
            return templates.TemplateResponse(
                request,
                "pages/pendiente.html",
                contexto_base(request, db, usuario, titulo=_titulo, ruta_activa=_ruta),
            )

        router.get(ruta, response_class=HTMLResponse, name=f"pendiente{ruta}")(_pagina)


_registrar_pendientes()


def _pagina_de_maestra(request: Request, db: Session, usuario, plantilla: str, titulo: str, ruta_activa: str, **extra):
    """
    Página exclusiva de la Cuenta Maestra: a cualquier otro rol lo manda al
    inicio (la API igual le responde 403, que es la barrera real).
    """
    if not _es_maestra(usuario):
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(
        request, plantilla,
        contexto_base(request, db, usuario, titulo=titulo, ruta_activa=ruta_activa, **extra),
    )


@router.get(RUTA_HUB_AJUSTES, response_class=HTMLResponse)
async def ajustes(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(SOLO_MAESTRA))
):
    """Hub de Ajustes: parámetros generales e impresoras de etiquetas."""
    return _pagina_de_maestra(
        request, db, usuario, "pages/ajustes/hub.html", "Ajustes", RUTA_HUB_AJUSTES,
        secciones=AJUSTES_SECCIONES,
    )


@router.get("/ajustes/parametros", response_class=HTMLResponse)
async def ajustes_parametros(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(SOLO_MAESTRA))
):
    """Parámetros globales del negocio (precios, descuentos, señas, puntos, plazos)."""
    return _pagina_de_maestra(
        request, db, usuario, "pages/ajustes/index.html", "Parámetros generales", RUTA_HUB_AJUSTES
    )


@router.get("/ajustes/impresoras", response_class=HTMLResponse)
async def ajustes_impresoras(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(SOLO_MAESTRA))
):
    """Fichas de las impresoras Zebra y qué rollo imprime cada una."""
    return _pagina_de_maestra(
        request, db, usuario, "pages/ajustes/impresoras.html", "Impresoras", RUTA_HUB_AJUSTES
    )


@router.get("/ajustes/base-de-datos", response_class=HTMLResponse)
async def ajustes_base_de_datos(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(SOLO_MAESTRA))
):
    """
    Importaciones masivas. La segunda clave la pide la pantalla contra la
    API (`/api/v1/gestion-bd/acceso`), que es la que la exige de verdad.
    """
    return _pagina_de_maestra(
        request, db, usuario, "pages/ajustes/base_datos.html",
        "Gestión de la base de datos", RUTA_HUB_AJUSTES,
    )


@router.get("/configuracion-gift-cards", response_class=HTMLResponse)
async def configuracion_gift_cards(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(SOLO_MAESTRA))
):
    """Vencimiento, montos, gift card física y plataformas (solo Cuenta Maestra)."""
    return _pagina_de_maestra(
        request, db, usuario, "pages/configuracion/gift_cards.html", "Gift cards", "/configuracion",
    )


# ============================================================================
# ETIQUETAS
# ============================================================================


@router.get("/etiquetas", response_class=HTMLResponse)
async def etiquetas(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.PRODUCTOS, "ver")))
):
    """
    Imprimir etiquetas. Se llega desde un producto (`?variante_id=&copias=`)
    o desde una compra cerrada (`?compra_id=`); los datos los pide la
    pantalla a /api/v1/etiquetas, que valida el permiso.
    """
    return templates.TemplateResponse(
        request,
        "pages/etiquetas/imprimir.html",
        contexto_base(request, db, usuario, titulo="Imprimir etiquetas", ruta_activa="/productos"),
    )


@router.get("/etiquetas/disenos", response_class=HTMLResponse)
async def etiquetas_disenos(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(SOLO_MAESTRA))
):
    """Diseños de etiqueta: editar, versiones, bajar y subir. Solo la Cuenta Maestra."""
    from app.schemas.etiquetas import campos_de_diseno

    return _pagina_de_maestra(
        request, db, usuario, "pages/etiquetas/disenos.html", "Diseños de etiqueta", "/productos",
        # El formulario se arma desde el esquema: títulos, ayudas y rangos
        # están escritos una sola vez, en `ParametrosDiseno`.
        grupos=campos_de_diseno(),
    )


@router.get("/productos", response_class=HTMLResponse)
async def productos(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.PRODUCTOS, "ver")))
):
    return templates.TemplateResponse(
        request,
        "pages/productos/listado.html",
        contexto_base(
            request,
            db,
            usuario,
            titulo="Productos",
            ruta_activa="/productos",
            # Cuántos selects de categoría dibuja el formulario: uno por nivel
            # posible del árbol. Sale del modelo y no de un 5 escrito en la
            # plantilla, que quedaría corto el día que el árbol admita más.
            nivel_maximo=NIVEL_MAXIMO,
        ),
    )


@router.get("/categorias", response_class=HTMLResponse)
async def categorias(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.PRODUCTOS, "ver")))
):
    """Árbol de categorías. Cuelga de Productos, no de Configuraciones."""
    return templates.TemplateResponse(
        request,
        "pages/categorias/arbol.html",
        contexto_base(request, db, usuario, titulo="Categorías", ruta_activa="/productos"),
    )


@router.get("/puntos-de-venta", response_class=HTMLResponse)
async def puntos_de_venta(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.CONFIGURACION, "ver")))
):
    # ruta_activa apunta a /configuracion: la sección vive dentro del hub,
    # así el sidebar mantiene "Configuraciones" marcado.
    return templates.TemplateResponse(
        request,
        "pages/puntos_de_venta/listado.html",
        contexto_base(
            request, db, usuario, titulo="Puntos de venta", ruta_activa="/configuracion",
            # Solo la Cuenta Maestra puede crear una Ubicación Especial —
            # esconder la opción no es la barrera (el service la valida
            # igual), pero ofrecerla a quien siempre va a chocar con un 403
            # es peor que no ofrecerla.
            es_maestra=_es_maestra(usuario),
        ),
    )


@router.get("/dispositivos", response_class=HTMLResponse)
async def dispositivos(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.DISPOSITIVOS, "ver")))
):
    return templates.TemplateResponse(
        request,
        "pages/dispositivos/listado.html",
        contexto_base(request, db, usuario, titulo="Dispositivos", ruta_activa="/configuracion"),
    )


# ============================================================================
# REPORTES
# ============================================================================


@router.get(RUTA_HUB_REPORTES, response_class=HTMLResponse)
async def reportes(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(_ve_reportes))
):
    return templates.TemplateResponse(
        request,
        "pages/reportes/hub.html",
        contexto_base(
            request, db, usuario,
            titulo="Reportes",
            ruta_activa=RUTA_HUB_REPORTES,
            secciones=secciones_reportes(db, usuario),
        ),
    )


def _sub_hub_reportes(request: Request, db: Session, usuario, titulo: str, secciones: list[dict]):
    """Página de un grupo de reportes: otro hub, con sus tarjetas."""
    return templates.TemplateResponse(
        request,
        "pages/reportes/hub.html",
        contexto_base(
            request, db, usuario,
            titulo=titulo,
            ruta_activa=RUTA_HUB_REPORTES,
            secciones=secciones_reportes(db, usuario, secciones),
            volver_url=RUTA_HUB_REPORTES,
            volver_texto="Reportes",
        ),
    )


@router.get(RUTA_REPORTES_PRODUCTO, response_class=HTMLResponse)
async def reportes_de_producto(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(_tarjeta_visible(RUTA_REPORTES_PRODUCTO)))
):
    return _sub_hub_reportes(request, db, usuario, "Reportes de Producto", SECCIONES_REPORTES_PRODUCTO)


@router.get(RUTA_REPORTES_VENTAS, response_class=HTMLResponse)
async def reportes_de_ventas(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(_tarjeta_visible(RUTA_REPORTES_VENTAS)))
):
    return _sub_hub_reportes(request, db, usuario, "Reportes de Ventas", SECCIONES_VENTAS)


@router.get(RUTA_REPORTES_CAJA, response_class=HTMLResponse)
async def reportes_de_caja(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(_tarjeta_visible(RUTA_REPORTES_CAJA)))
):
    return _sub_hub_reportes(request, db, usuario, "Reportes de Caja", SECCIONES_REPORTES_CAJA)


@router.get(RUTA_REPORTES_GIFT_CARDS, response_class=HTMLResponse)
async def reportes_de_gift_cards(
    request: Request, db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina(_tarjeta_visible(RUTA_REPORTES_GIFT_CARDS))),
):
    return _sub_hub_reportes(
        request, db, usuario, "Reportes de Gift Cards", SECCIONES_REPORTES_GIFT_CARDS
    )


@router.get(RUTA_REPORTES_GIFT_CARDS + "/{slug}", response_class=HTMLResponse)
async def reporte_de_gift_cards(
    slug: str,
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.REPORTES, "ver"))),
):
    """Los cuatro comparten molde (`pages/reportes/gift_cards/_base.html`)."""
    reporte = REPORTES_GIFT_CARDS.get(slug)
    if reporte is None:
        raise HTTPException(status_code=404, detail="Reporte inexistente")
    return templates.TemplateResponse(
        request,
        f"pages/reportes/gift_cards/{reporte['plantilla']}.html",
        contexto_base(
            request, db, usuario,
            titulo=reporte["nombre"],
            ruta_activa=RUTA_HUB_REPORTES,
            slug=slug,
            criterio=reporte["criterio"],
            filtros=sorted(reporte["filtros"]),
        ),
    )


@router.get("/gift-cards", response_class=HTMLResponse)
async def gift_cards(
    request: Request, db: Session = Depends(get_db),
    # Lo que consume: el listado de la API (Ventas ver).
    usuario=Depends(requiere_pagina((Modulo.VENTAS, "ver"))),
):
    """
    Vendidas y de regalo, con su administración. Los combos de local y
    vendedora salen del servidor: el listado no expone una API de opciones.
    """
    from app.services import reportes_gift_cards as servicio_reportes_gc
    from app.services import stock as servicio_stock

    return templates.TemplateResponse(
        request,
        "pages/gift_cards/listado.html",
        _contexto_ventas(
            request, db, usuario, "Gift cards", ruta_activa="/ventas",
            locales=[{"id": l.id, "nombre": l.nombre} for l in servicio_stock.opciones_locales(db)],
            usuarios=[{"id": u.id, "nombre": u.nombre}
                      for u in servicio_reportes_gc.opciones_usuarios(db)],
        ),
    )


@router.get(RUTA_REPORTES_PRODUCTIVIDAD, response_class=HTMLResponse)
async def reportes_de_productividad(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(_tarjeta_visible(RUTA_REPORTES_PRODUCTIVIDAD)))
):
    return _sub_hub_reportes(
        request, db, usuario, "Reportes de Productividad", SECCIONES_REPORTES_PRODUCTIVIDAD
    )


@router.get(RUTA_REPORTES_PRODUCTIVIDAD + "/{slug}", response_class=HTMLResponse)
async def reporte_de_productividad(
    slug: str,
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.REPORTES, "ver"))),
):
    """Los Reportes de Productividad comparten molde (`.../productividad/_base.html`)."""
    reporte = REPORTES_PRODUCTIVIDAD.get(slug)
    if reporte is None:
        raise HTTPException(status_code=404, detail="Reporte inexistente")
    return templates.TemplateResponse(
        request,
        f"pages/reportes/productividad/{reporte['plantilla']}.html",
        contexto_base(
            request, db, usuario,
            titulo=reporte["nombre"],
            ruta_activa=RUTA_HUB_REPORTES,
            slug=slug,
            criterio=reporte["criterio"],
            con_local=reporte["con_local"],
        ),
    )


@router.get("/reportes/retiros-mercaderia")
async def reporte_retiros_mercaderia_anterior():
    """El reporte se mudó a Reportes de Caja: la URL vieja sigue andando."""
    return RedirectResponse(f"{RUTA_REPORTES_CAJA}/retiros-mercaderia", status_code=301)


@router.get(RUTA_REPORTES_CAJA + "/{slug}", response_class=HTMLResponse)
async def reporte_de_caja(
    slug: str,
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.REPORTES, "ver"))),
):
    """Los siete Reportes de Caja comparten molde (`pages/reportes/caja/_base.html`)."""
    reporte = REPORTES_CAJA.get(slug)
    if reporte is None:
        raise HTTPException(status_code=404, detail="Reporte inexistente")
    return templates.TemplateResponse(
        request,
        f"pages/reportes/caja/{reporte['plantilla']}.html",
        contexto_base(
            request, db, usuario,
            titulo=reporte["nombre"],
            ruta_activa=RUTA_HUB_REPORTES,
            slug=slug,
            criterio=reporte["criterio"],
            con_local=reporte["con_local"],
            con_rango=reporte["con_rango"],
        ),
    )


@router.get("/reportes/stock-bajo-minimo", response_class=HTMLResponse)
async def reporte_stock_bajo_minimo(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.REPORTES, "ver")))
):
    """
    Productos por debajo de su stock mínimo, por ubicación. Sin
    aislamiento por dispositivo: es un reporte global, igual que "Stock por
    Local" (`consulta_stock`, más abajo).
    """
    return templates.TemplateResponse(
        request,
        "pages/reportes/stock_bajo_minimo.html",
        contexto_base(
            request, db, usuario,
            titulo="Productos bajo stock mínimo",
            ruta_activa=RUTA_HUB_REPORTES,
        ),
    )


@router.get("/reportes/historial-producto", response_class=HTMLResponse)
async def reporte_historial_producto(
    request: Request,
    producto_id: int | None = None,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.REPORTES, "ver"))),
):
    """
    Historial de un producto. `?producto_id=` lo abre con ese producto ya
    elegido (volver a la página o compartir el link). Los datos salen de
    /api/v1/reportes/historial-producto: esta página no consulta la base.
    """
    from app.reports.historial_producto_pdf import NOMBRES

    return templates.TemplateResponse(
        request,
        "pages/reportes/historial_producto.html",
        contexto_base(
            request, db, usuario,
            titulo="Historial del Producto",
            ruta_activa=RUTA_HUB_REPORTES,
            criterio=_CRITERIO_HISTORIAL_PRODUCTO,
            producto_id=producto_id,
            nombres=NOMBRES,
        ),
    )


@router.get("/reportes/analisis-ventas", response_class=HTMLResponse)
async def reporte_analisis_ventas(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.REPORTES, "ver")))
):
    """
    Cuánto vendió cada producto en 30/90 días y su primera y última venta.
    Sin aislamiento por dispositivo: es un reporte global.
    """
    return templates.TemplateResponse(
        request,
        "pages/reportes/analisis_ventas.html",
        contexto_base(
            request, db, usuario,
            titulo="Análisis de ventas por producto",
            ruta_activa=RUTA_HUB_REPORTES,
        ),
    )


# ============================================================================
# CONTROL DE STOCK
# ============================================================================
#
# Las tres pantallas resuelven el aislamiento por dispositivo del lado del
# servidor: la plantilla necesita saber si este equipo tiene local asignado
# para mostrar la pantalla o el cartel de "pendiente de asignación". Pedirlo
# por API obligaría a dibujar la pantalla entera y vaciarla después.


@router.get(RUTA_HUB_STOCK, response_class=HTMLResponse)
async def gestion_de_stock(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina(_ve_gestion_stock))
):
    """
    Página de menú del módulo: las tres pantallas cuelgan de acá.

    No usa `_contexto_stock` porque no muestra mercadería: el aislamiento por
    dispositivo lo resuelve cada pantalla, y el menú es el mismo para todos.
    """
    return templates.TemplateResponse(
        request,
        "pages/stock/hub.html",
        contexto_base(
            request, db, usuario,
            titulo="Gestión de Stock",
            ruta_activa=RUTA_HUB_STOCK,
            secciones=secciones_stock(db, usuario),
        ),
    )


@router.get("/consulta-stock", response_class=HTMLResponse)
async def consulta_stock(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.REPORTES, "ver")))
):
    """Tabla cruzada de stock (todos los productos x todos los locales).

    Vive con permiso de Reportes (ver `SECCIONES_STOCK`) aunque cuelga del
    hub de Gestión de Stock: es donde tiene más sentido para quien la usa.
    """
    return templates.TemplateResponse(
        request,
        "pages/stock/consulta_stock.html",
        contexto_base(
            request, db, usuario,
            titulo="Stock por Local",
            ruta_activa=RUTA_HUB_STOCK,
        ),
    )


def _contexto_stock(request, db, usuario, titulo, ruta):
    """
    Contexto común de las tres pantallas de stock.

    `scope` es el mismo objeto que usan los endpoints (`get_device_scope`),
    resuelto acá con el dispositivo de la request: así la pantalla y la API
    coinciden siempre en qué puede ver este equipo.
    """
    from app.core.device_scope import MENSAJE_SIN_ASIGNACION, get_punto_de_venta_scope
    from app.services.device_service import DeviceService
    from config import settings

    # El equipo sale de la COOKIE y no de `request.state.device`: ese lo
    # completa el middleware, que se puede apagar por configuración, y con él
    # apagado la pantalla trataría a cualquier vendedor como si su equipo no
    # tuviera local. Es solo lectura: dar de alta un dispositivo es del login.
    uuid_cookie = request.cookies.get(settings.DEVICE_COOKIE_NAME)
    dispositivo = DeviceService(db).repo.get_by_uuid(uuid_cookie) if uuid_cookie else None
    scope = get_punto_de_venta_scope(usuario, dispositivo)

    # Qué puede hacer este usuario, resuelto con la misma `resolver_permiso`
    # de la API: no hay una segunda tabla de verdades.
    #
    # Esconder un botón NO es la barrera —el endpoint valida igual— pero
    # ofrecer una acción que siempre termina en 403 es peor que no ofrecerla:
    # el usuario no tiene forma de saber que nunca le iba a funcionar.
    puede = lambda accion, recurso=None: resolver_permiso(  # noqa: E731
        db, usuario.id, Modulo.STOCK, accion, recurso
    )

    return contexto_base(
        request,
        db,
        usuario,
        titulo=titulo,
        ruta_activa=ruta,
        sin_asignacion=scope.sin_asignacion,
        mensaje_sin_asignacion=MENSAJE_SIN_ASIGNACION,
        # Con un solo local a la vista, los filtros por punto de venta sobran:
        # la pantalla ya está acotada a ese local.
        punto_fijo=scope.punto_de_venta_id if scope.restringido else None,
        puede_minimos=puede("editar"),
        puede_baja=puede("crear", Recurso.STOCK_BAJA),
        # Abre la puerta al catálogo de motivos. Es el mismo permiso que exige
        # el endpoint que los da de alta, así que el botón aparece exactamente
        # para quien puede usarlo.
        puede_motivos=puede("editar", Recurso.STOCK_MOTIVOS_BAJA),
        puede_remitir=puede("crear"),
        puede_recibir=puede("editar", Recurso.STOCK_REMITO_RECEPCION),
        puede_revisar=puede("editar", Recurso.STOCK_REMITO_REVISAR),
        # Para ocultar "Revisar" en lo que recibió quien mira (la API igual lo frena).
        usuario_id=usuario.id,
        revisa_lo_que_recibio=servicio_remitos.puede_revisar_lo_que_recibio(usuario),
        puede_auditar=puede("crear", Recurso.STOCK_AUDITORIA),
        puede_aprobar_auditoria=puede("editar", Recurso.STOCK_AUDITORIA_APROBAR),
    )


# ---- Compras a proveedores -------------------------------------------------

@router.get("/compras", response_class=HTMLResponse)
async def compras(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.COMPRAS, "ver")))
):
    puede_crear = resolver_permiso(db, usuario.id, Modulo.COMPRAS, "crear")
    return templates.TemplateResponse(
        request,
        "pages/compras/listado.html",
        contexto_base(
            request, db, usuario,
            titulo="Carga de Compras",
            ruta_activa=RUTA_HUB_STOCK,
            puede_crear=puede_crear,
        ),
    )


@router.get("/compras/nueva", response_class=HTMLResponse)
async def compra_nueva(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.COMPRAS, "crear")))
):
    return templates.TemplateResponse(
        request,
        "pages/compras/compra.html",
        contexto_base(
            request, db, usuario,
            titulo="Nuevo Ingreso de Mercadería",
            ruta_activa=RUTA_HUB_STOCK,
            compra_id="null",
            estado_compra="borrador",
            nivel_maximo=NIVEL_MAXIMO,
        ),
    )


@router.get("/compras/{compra_id}", response_class=HTMLResponse)
async def compra_detalle_pagina(
    compra_id: int,
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.COMPRAS, "ver"))),
):
    from app.models.compra import Compra

    compra = db.query(Compra).filter_by(id=compra_id).first()
    if not compra:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(
        request,
        "pages/compras/compra.html",
        contexto_base(
            request, db, usuario,
            titulo="Ingreso de Mercadería",
            ruta_activa=RUTA_HUB_STOCK,
            compra_id=compra_id,
            estado_compra=compra.estado.value,
            nivel_maximo=NIVEL_MAXIMO,
        ),
    )


# ---- Stock -----------------------------------------------------------------

@router.get("/stock", response_class=HTMLResponse)
async def stock(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.STOCK, "editar"), (Modulo.STOCK, "crear", Recurso.STOCK_BAJA), (Modulo.STOCK, "editar", Recurso.STOCK_MOTIVOS_BAJA)))
):
    return templates.TemplateResponse(
        request,
        "pages/stock/listado.html",
        _contexto_stock(request, db, usuario, "Stock mínimo y descuentos de stock", RUTA_HUB_STOCK),
    )


@router.get("/remitos", response_class=HTMLResponse)
async def remitos(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.STOCK, "ver"), movil=True))
):
    dispositivo = _dispositivo_de_request(request, db)
    contexto = _contexto_stock(request, db, usuario, "Remitos", RUTA_HUB_STOCK)
    if _es_dispositivo_de_local(dispositivo):
        return templates.TemplateResponse(
            request,
            "pages/remitos/mobile/listado.html",
            {**contexto, "activa_mobile": "stock"},
        )
    return templates.TemplateResponse(
        request,
        "pages/remitos/listado.html",
        contexto,
    )


@router.get("/motivos-baja", response_class=HTMLResponse)
async def motivos_baja(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.STOCK, "ver")))
):
    """
    Catálogo de motivos de baja. Cuelga de /stock, igual que Categorías
    cuelga de Productos: es un catálogo de apoyo de esa pantalla, no un
    módulo propio, y ahí es donde se lo va a buscar.

    `ruta_activa` apunta al hub del módulo para que el sidebar mantenga
    marcada "Gestión de Stock" mientras se está acá adentro.

    No usa `_contexto_stock`: esta pantalla no muestra mercadería, así que el
    aislamiento por dispositivo no le aplica —los motivos son los mismos para
    todos los locales—.
    """
    return templates.TemplateResponse(
        request,
        "pages/motivos_baja/listado.html",
        contexto_base(
            request, db, usuario,
            titulo="Motivos de baja",
            ruta_activa=RUTA_HUB_STOCK,
            # Esconder los botones no es la barrera —la API valida igual—, pero
            # ofrecer acciones que siempre terminan en 403 es peor que no
            # ofrecerlas.
            puede_editar=resolver_permiso(
                db, usuario.id, Modulo.STOCK, "editar", Recurso.STOCK_MOTIVOS_BAJA
            ),
        ),
    )


@router.get("/auditorias-inventario", response_class=HTMLResponse)
async def auditorias_inventario(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.STOCK, "ver")))
):
    return templates.TemplateResponse(
        request,
        "pages/auditorias/listado.html",
        _contexto_stock(request, db, usuario, "Auditorías de Stock", RUTA_HUB_STOCK),
    )


# ============================================================================
# CLIENTES
# ============================================================================


@router.get("/clientes", response_class=HTMLResponse)
async def clientes(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.CLIENTES, "ver")))
):
    """
    ABM de clientes, con su ficha, sus puntos y sus señas.

    Es módulo propio y no una sección de Configuración: el cliente se carga
    en el día a día de la venta, no cuando se configura el sistema.
    """
    puede = lambda accion: resolver_permiso(  # noqa: E731
        db, usuario.id, Modulo.CLIENTES, accion
    )
    return templates.TemplateResponse(
        request,
        "pages/clientes/listado.html",
        contexto_base(
            request, db, usuario,
            titulo="Clientes",
            ruta_activa="/clientes",
            puede_crear=puede("crear"),
            puede_editar=puede("editar"),
        ),
    )


# ============================================================================
# VENTAS
# ============================================================================
#
# El módulo tiene DOS frentes y el usuario no elige entre ellos: desde un
# celular registrado en un local se sirve la UI mobile, y desde cualquier
# otro equipo la de escritorio. Lo decide `_es_dispositivo_de_local()` con el
# dispositivo de la request, no una preferencia ni el ancho de la pantalla —
# una vendedora que agranda el navegador sigue necesitando el punto de venta,
# y un supervisor en su notebook no quiere el flujo de caja.


def _dispositivo_de_request(request: Request, db: Session):
    """
    El equipo desde el que llega la request, leído de la COOKIE.

    De la cookie y no de `request.state.device`: ese lo completa el
    middleware, que se puede apagar por configuración, y con él apagado toda
    pantalla trataría a cualquier vendedora como si su equipo no tuviera
    local. Es solo lectura — dar de alta un dispositivo es cosa del login.
    """
    from app.services.device_service import DeviceService

    uuid_cookie = request.cookies.get(settings.DEVICE_COOKIE_NAME)
    return DeviceService(db).repo.get_by_uuid(uuid_cookie) if uuid_cookie else None


def _hay_turno_para_vender(request: Request, db: Session) -> bool:
    """
    TRUE si el local del equipo tiene un turno en el que se puede vender.

    Pregunta a `turno_para_operar`, la misma puerta que aplica
    `iniciar_venta`: un turno de ayer sin cerrar cuenta como "sin turno"
    acá también, porque la venta igual terminaría bloqueada. Desde un equipo
    sin local no hay barra mobile, así que ni se consulta.
    """
    from app.services.roles import ReglaDeNegocio
    from app.services.turnos import turno_para_operar

    dispositivo = _dispositivo_de_request(request, db)
    if not _es_dispositivo_de_local(dispositivo):
        return False
    try:
        turno_para_operar(dispositivo.punto_de_venta_id, db)
    except ReglaDeNegocio:
        return False
    return True


# Una sola definición, la que usa también la API (`local_de_la_operacion`).
_es_dispositivo_de_local = es_dispositivo_de_local


def _punto_consulta_stock(usuario, dispositivo, scope) -> int:
    """
    El local que `/ventas/consulta-stock` trata como "mi sucursal" (0 = ninguno).

    - Vendedor: el de su equipo, el mismo que le acota el scope.
    - Otro rol CON Punto de Venta asignado en /usuarios: la pantalla funciona
      igual que la del vendedor, con el local del CELULAR — es desde donde
      vende el carrito, aunque el asignado sea otro.
    - Otro rol sin local: 0. La pantalla muestra todos los locales, solo lo
      que tiene stock.
    """
    if scope.restringido:
        return scope.punto_de_venta_id or 0
    if usuario.local_asignado_id and _es_dispositivo_de_local(dispositivo):
        return dispositivo.punto_de_venta_id
    return 0


def _contexto_ventas(request, db, usuario, titulo, **extra):
    """
    Contexto común de todas las pantallas de ventas, mobile y escritorio.

    Los `puede_*` salen de la misma `resolver_permiso` que usa la API: no hay
    una segunda tabla de verdades. Esconder un botón no es la barrera —el
    endpoint valida igual—, pero ofrecer una acción que siempre termina en
    403 es peor que no ofrecerla.
    """
    from app.core.device_scope import MENSAJE_SIN_ASIGNACION, get_punto_de_venta_scope

    dispositivo = _dispositivo_de_request(request, db)
    scope = get_punto_de_venta_scope(usuario, dispositivo)

    puede = lambda accion, recurso=None: resolver_permiso(  # noqa: E731
        db, usuario.id, Modulo.VENTAS, accion, recurso
    )

    return contexto_base(
        request, db, usuario,
        titulo=titulo,
        # Las pantallas de escritorio que cuelgan de Reportes lo pisan.
        ruta_activa=extra.pop("ruta_activa", "/ventas"),
        sin_asignacion=scope.sin_asignacion,
        mensaje_sin_asignacion=MENSAJE_SIN_ASIGNACION,
        # Con un solo local a la vista el combobox de punto de venta sobra.
        punto_fijo=scope.punto_de_venta_id if scope.restringido else None,
        local_nombre=(
            dispositivo.punto_de_venta.nombre
            if _es_dispositivo_de_local(dispositivo)
            else None
        ),
        puede_vender=puede("crear"),
        puede_descontar=puede("crear", Recurso.VENTA_DESCUENTO),
        puede_anular=puede("eliminar", Recurso.VENTA_ANULAR),
        puede_administrar_gift_cards=puede("editar", Recurso.GIFTCARD_ADMINISTRAR),
        puede_ver_clientes=resolver_permiso(db, usuario.id, Modulo.CLIENTES, "ver"),
        puede_operar_caja=resolver_permiso(db, usuario.id, Modulo.CAJA, "crear"),
        # ID numérico del punto de venta para el componente cajaTurno() de caja.js.
        # Ninguna pantalla distinta al home mobile lo usa, pero agregarlo acá (en
        # vez de en el handler de /ventas) evita pasarlo como `extra` en cada ruta.
        punto_de_venta_id_num=scope.punto_de_venta_id or 0,
        punto_consulta_stock_id=_punto_consulta_stock(usuario, dispositivo, scope),
        **extra,
    )


@router.get("/ventas", response_class=HTMLResponse)
async def ventas(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.VENTAS, "ver"), movil=True))
):
    """
    La puerta del módulo. El equipo decide qué se sirve.

    Desde un celular de local: el home de la vendedora, con el acceso a la
    venta nueva y el aviso de venta sin concluir. Desde cualquier otro
    equipo: los reportes de ventas, que en escritorio viven en el hub de
    Reportes (la redirección mantiene vivos los enlaces viejos a `/ventas`).
    """
    dispositivo = _dispositivo_de_request(request, db)
    if _es_dispositivo_de_local(dispositivo):
        return templates.TemplateResponse(
            request,
            "pages/ventas/mobile/home.html",
            _contexto_ventas(request, db, usuario, "Ventas", activa_mobile="inicio"),
        )
    return RedirectResponse(RUTA_REPORTES_VENTAS, status_code=303)


@router.get("/ventas/resumen-ventas", response_class=HTMLResponse)
async def ventas_resumen(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.VENTAS, "ver")))
):
    """
    El listado de ventas con sus filtros — lo que antes se servía
    directamente en `/ventas` para escritorio. Mismo template, ahora colgado
    del menú de Ventas en vez de ser la puerta del módulo.
    """
    return templates.TemplateResponse(
        request,
        "pages/ventas/desktop/listado.html",
        _contexto_ventas(
            request, db, usuario, "Resumen de Ventas Netas", ruta_activa=RUTA_HUB_REPORTES
        ),
    )


@router.get("/ventas/resumen-por-punto", response_class=HTMLResponse)
async def ventas_resumen_por_punto(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.VENTAS, "ver")))
):
    """
    Total por local y porcentaje cobrado con cada medio de pago. Sin
    aislamiento por dispositivo: es un reporte global, igual que los del
    hub de Reportes.
    """
    return templates.TemplateResponse(
        request,
        "pages/ventas/desktop/resumen_por_punto.html",
        contexto_base(
            request, db, usuario,
            titulo="Resumen por Punto de Venta",
            ruta_activa=RUTA_HUB_REPORTES,
        ),
    )


@router.get("/ventas/resumen-diario", response_class=HTMLResponse)
async def ventas_resumen_diario(
    request: Request, db: Session = Depends(get_db), usuario=Depends(requiere_pagina((Modulo.VENTAS, "ver")))
):
    """
    Un turno por fila, con su cantidad de ventas y total — para controlar
    los cierres de caja. Sin aislamiento por dispositivo: es un reporte
    global, igual que los otros del hub de Ventas.
    """
    return templates.TemplateResponse(
        request,
        "pages/ventas/desktop/resumen_diario.html",
        contexto_base(
            request, db, usuario,
            titulo="Resumen diario consolidado",
            ruta_activa=RUTA_HUB_REPORTES,
        ),
    )


# Las pantallas del flujo de venta son SOLO mobile: se hacen desde el celular
# de la vendedora, parada en el local. Entrar desde una notebook manda al
# listado en vez de mostrar una pantalla de 390px estirada a 1440.
# `volver` es la flecha de retorno del encabezado; `activa` marca el ítem de
# la barra inferior. Van acá y no en cada plantilla porque el layout mobile
# los necesita ANTES de entrar a los bloques del hijo.
_PANTALLAS_MOBILE = {
    # Buscador y carrito en una sola pantalla: es "Nueva venta" y también
    # adonde lleva "Tenés una venta sin concluir" del home.
    "/ventas/carrito": {
        "permiso": (Modulo.VENTAS, "crear"),
        "plantilla": "pages/ventas/mobile/carrito.html",
        "titulo": "Venta",
        "volver": "/ventas",
        "activa": "venta",
    },
    "/ventas/finalizar": {
        "permiso": (Modulo.VENTAS, "crear"),
        "plantilla": "pages/ventas/mobile/finalizacion.html",
        "titulo": "Finalización de Compra",
        "volver": "/ventas/carrito",
        "activa": "venta",
    },
    "/ventas/consulta-stock": {
        "permiso": (Modulo.STOCK, "ver"),
        "plantilla": "pages/ventas/mobile/consulta_stock.html",
        "titulo": "Consulta de Stock",
        "volver": "/ventas",
        "activa": "stock",
        # Niveles del filtro de categoría en cascada.
        "extra": {"nivel_maximo": NIVEL_MAXIMO},
    },
    # Venta de gift card (sesión 12): monto y mail; el cobro sigue en
    # /ventas/finalizar, como cualquier venta.
    "/ventas/gift-card": {
        "permiso": (Modulo.VENTAS, "crear"),
        "plantilla": "pages/ventas/mobile/gift_card.html",
        "titulo": "Gift card",
        "volver": "/ventas",
        "activa": "inicio",
    },
    "/ventas/anular": {
        "permiso": (Modulo.VENTAS, "eliminar", Recurso.VENTA_ANULAR),
        "plantilla": "pages/ventas/mobile/anular.html",
        "titulo": "Anular Venta",
        "volver": "/ventas",
        "activa": "inicio",
    },
    # Operaciones de caja (sesión 09): mismo layout y misma regla de "solo
    # desde un celular de local" que el flujo de venta.
    "/caja/operaciones": {
        "permiso": (Modulo.CAJA, "ver"),
        "plantilla": "pages/caja/mobile/operaciones.html",
        "titulo": "Operaciones de Caja",
        "volver": "/ventas",
        "activa": "inicio",
    },
    "/caja/retiro-efectivo": {
        "permiso": (Modulo.CAJA, "crear", Recurso.CAJA_RETIRO),
        "plantilla": "pages/caja/mobile/retiro_efectivo.html",
        "titulo": "Retiro de efectivo",
        "volver": "/caja/operaciones",
        "activa": "inicio",
    },
    "/caja/novedad": {
        "permiso": (Modulo.CAJA, "crear"),
        "plantilla": "pages/caja/mobile/novedad.html",
        "titulo": "Novedad de caja",
        "volver": "/caja/operaciones",
        "activa": "inicio",
    },
    "/caja/retiro-mercaderia": {
        "permiso": (Modulo.CAJA, "crear"),
        "plantilla": "pages/caja/mobile/retiro_mercaderia.html",
        "titulo": "Retiro de mercadería",
        "volver": "/caja/operaciones",
        "activa": "inicio",
    },
    "/caja/cobro-joyero": {
        "permiso": (Modulo.CAJA, "crear"),
        "plantilla": "pages/caja/mobile/cobro_joyero.html",
        "titulo": "Cobro de joyero",
        "volver": "/caja/operaciones",
        "activa": "inicio",
    },
    # Reporte "Movimientos de caja por turno" del local, con permiso de caja.
    # Se entra desde la barra inferior.
    "/caja/movimientos": {
        "permiso": (Modulo.CAJA, "ver"),
        "plantilla": "pages/caja/mobile/movimientos.html",
        "titulo": "Movimientos de caja",
        "volver": "/ventas",
        "activa": "movimientos",
    },
    # Alta de señas: se cobra en el mostrador, con el turno del local abierto.
    "/senas": {
        "permiso": (Modulo.VENTAS, "crear"),
        "plantilla": "pages/senas/mobile/nueva.html",
        "titulo": "Señas",
        "volver": "/ventas",
        "activa": "inicio",
        "extra": {"dias_vigencia_sena": servicio_configuracion.dias_vigencia_sena},
    },
}


def _registrar_pantallas_mobile() -> None:
    """
    Da de alta las pantallas del flujo de venta.

    En un bucle: las cuatro son el mismo handler con otra plantilla y otro
    título, y escribirlas a mano sería copiar cuatro veces la comprobación
    del dispositivo — que es justamente la que no puede faltar en ninguna.
    """
    for ruta, pantalla in _PANTALLAS_MOBILE.items():

        def _pagina(
            request: Request,
            db: Session = Depends(get_db),
            usuario=Depends(requiere_pagina(pantalla["permiso"], movil=True)),
            # Se captura por defecto: sin esto todas las closures leerían el
            # valor de la última vuelta del bucle.
            _p: dict = pantalla,
        ):
            if not _es_dispositivo_de_local(_dispositivo_de_request(request, db)):
                return RedirectResponse("/ventas", status_code=303)
            return templates.TemplateResponse(
                request,
                _p["plantilla"],
                _contexto_ventas(
                    request, db, usuario, _p["titulo"],
                    volver_url=_p["volver"],
                    activa_mobile=_p["activa"],
                    # Un `extra` puede ser una función de la sesión: los
                    # valores que salen de la base se leen en cada pedido.
                    **{
                        clave: valor(db) if callable(valor) else valor
                        for clave, valor in _p.get("extra", {}).items()
                    },
                ),
            )

        router.get(ruta, response_class=HTMLResponse, name=f"mobile{ruta}")(_pagina)


_registrar_pantallas_mobile()


@router.get("/ventas/nueva", include_in_schema=False)
async def ventas_nueva():
    """
    La vieja pantalla de búsqueda, hoy unificada con el carrito. Se redirige
    para que no se rompa un acceso guardado en el celular.
    """
    return RedirectResponse("/ventas/carrito", status_code=303)


# ============================================================================
# CONFIGURACIÓN DEL MÓDULO DE VENTAS
# ============================================================================
#
# Los tres catálogos cuelgan del hub de Configuraciones, así que `ruta_activa`
# apunta ahí para que el sidebar mantenga marcada esa entrada.

# El tercer valor es el recurso que habilita a EDITAR esa pantalla. None =
# alcanza con el permiso general de Configuración.
_CATALOGOS_VENTAS = {
    "/medios-de-pago": ("pages/medios_pago/listado.html", "Medios de pago", None),
    "/motivos-descuento": (
        "pages/motivos_descuento/listado.html", "Motivos de descuento", None,
    ),
    "/promociones": (
        "pages/promociones/listado.html", "Promociones", Recurso.PROMOCIONES,
    ),
    "/conceptos-novedad": (
        "pages/conceptos_novedad/listado.html", "Conceptos de novedad", None,
    ),
}


def _registrar_catalogos_ventas() -> None:
    """
    Las tres pantallas son el mismo handler con otra plantilla: cambia el
    título y el archivo, no la lógica.
    """
    for ruta, (plantilla, titulo, recurso) in _CATALOGOS_VENTAS.items():

        def _pagina(
            request: Request,
            db: Session = Depends(get_db),
            # Ver el catálogo pide el mismo permiso que su listado en la API.
            usuario=Depends(requiere_pagina(
                (Modulo.CONFIGURACION, "ver", recurso) if recurso else (Modulo.CONFIGURACION, "ver")
            )),
            _plantilla: str = plantilla,
            _titulo: str = titulo,
            _recurso=recurso,
        ):
            return templates.TemplateResponse(
                request,
                _plantilla,
                contexto_base(
                    request, db, usuario,
                    titulo=_titulo,
                    ruta_activa="/configuracion",
                    # Mismo permiso que exige el endpoint: el botón aparece
                    # exactamente para quien puede usarlo.
                    puede_editar=resolver_permiso(
                        db, usuario.id, Modulo.CONFIGURACION, "editar", _recurso
                    ),
                ),
            )

        router.get(ruta, response_class=HTMLResponse, name=f"catalogo{ruta}")(_pagina)


_registrar_catalogos_ventas()


# ============================================================================
# CAJA
# ============================================================================
#
# Solo mobile: desde un celular de local. El home de ventas ya muestra el
# estado del turno; esta ruta sirve exclusivamente la pantalla de arqueo y
# cierre, a la que se accede desde el link "Cerrar" de esa sección.


@router.get("/caja/cerrar/{turno_id}", response_class=HTMLResponse)
async def cerrar_turno_page(
    turno_id: int,
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.CAJA, "crear", Recurso.CAJA_ARQUEO), movil=True)),
):
    """
    Pantalla de arqueo y cierre de turno.

    Solo disponible desde un dispositivo asignado a un punto de venta.
    El arqueo se carga desde GET /api/v1/turnos/{turno_id}/arqueo/esperado.
    """
    dispositivo = _dispositivo_de_request(request, db)
    if not _es_dispositivo_de_local(dispositivo):
        return RedirectResponse("/ventas", status_code=303)
    return templates.TemplateResponse(
        request,
        "pages/caja/mobile/cerrar_turno.html",
        _contexto_ventas(
            request, db, usuario,
            "Cerrar Turno",
            turno_id=turno_id,
            volver_url="/ventas",
        ),
    )


# ============================================================================
# CAMBIOS DE PRODUCTO
# ============================================================================


@router.get("/cambios", response_class=HTMLResponse)
async def cambios_listado(
    request: Request,
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.VENTAS, "ver"))),
):
    """Historial de cambios de producto. Solo existe en escritorio."""
    return templates.TemplateResponse(
        request,
        "pages/cambios/desktop/listado.html",
        contexto_base(request, db, usuario, titulo="Cambios de Producto", ruta_activa="/ventas"),
    )


def _contexto_cambios(request, db, usuario, titulo, **extra):
    """
    Contexto de las pantallas de Cambios, mobile y escritorio.

    Cambios cuelga del mismo permiso que Ventas (no hay un módulo propio),
    así que reusa `_dispositivo_de_request`/`_es_dispositivo_de_local` en vez
    de duplicar esa lectura de cookie.
    """
    from app.core.device_scope import get_punto_de_venta_scope

    scope = get_punto_de_venta_scope(usuario, _dispositivo_de_request(request, db))
    return contexto_base(
        request, db, usuario,
        titulo=titulo,
        ruta_activa="/ventas",
        # El wizard mobile no pide el local a mano: lo toma de acá.
        punto_de_venta_id_num=scope.punto_de_venta_id or 0,
        **extra,
    )


@router.get("/cambios/nuevo", response_class=HTMLResponse)
async def cambios_nuevo(
    request: Request,
    codigo: str = "",
    db: Session = Depends(get_db),
    usuario=Depends(requiere_pagina((Modulo.VENTAS, "crear"), movil=True)),
):
    """
    Wizard de nuevo cambio, paso 0. Acepta ?codigo= para pre-llenar el
    código de cambio.

    Desde un celular de local sirve el paso 0 mobile; desde cualquier otro
    equipo, el wizard de una sola página de escritorio — mismo criterio que
    `/ventas`.

    El código viene de la URL: si no tiene forma de código de cambio (letras
    y números, hasta 8), la pantalla abre sin pre-llenar.
    """
    codigo = codigo.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{1,8}", codigo):
        codigo = ""
    dispositivo = _dispositivo_de_request(request, db)
    if _es_dispositivo_de_local(dispositivo):
        return templates.TemplateResponse(
            request,
            "pages/cambios/mobile/tipo.html",
            _contexto_cambios(
                request, db, usuario, "Nuevo Cambio",
                volver_url="/ventas", codigo_inicial=codigo,
            ),
        )
    return templates.TemplateResponse(
        request,
        "pages/cambios/desktop/nuevo.html",
        contexto_base(
            request, db, usuario,
            titulo="Nuevo Cambio",
            ruta_activa="/ventas",
            codigo_inicial=codigo,
        ),
    )


# Los cuatro pasos siguientes del wizard son SOLO mobile, mismo criterio que
# `_PANTALLAS_MOBILE` de ventas: el `id` del cambio viaja en la URL porque
# acá no hay un "cambio en curso" del que tirar como sí existe para ventas.
_PANTALLAS_MOBILE_CAMBIOS = {
    "/cambios/nuevo/devueltos": {
        "plantilla": "pages/cambios/mobile/devueltos.html",
        "titulo": "Ítems Devueltos",
        "volver": "/cambios/nuevo",
    },
    "/cambios/nuevo/nuevos": {
        "plantilla": "pages/cambios/mobile/nuevos.html",
        "titulo": "Ítems Nuevos",
        "volver": "/cambios/nuevo/devueltos",
    },
    "/cambios/nuevo/confirmar": {
        "plantilla": "pages/cambios/mobile/confirmar.html",
        "titulo": "Confirmar Cambio",
        "volver": "/cambios/nuevo/nuevos",
    },
    "/cambios/nuevo/listo": {
        "plantilla": "pages/cambios/mobile/listo.html",
        "titulo": "Cambio Confirmado",
        "volver": "/ventas",
    },
}


def _registrar_pantallas_mobile_cambios() -> None:
    for ruta, pantalla in _PANTALLAS_MOBILE_CAMBIOS.items():

        def _pagina(
            request: Request,
            db: Session = Depends(get_db),
            usuario=Depends(requiere_pagina((Modulo.VENTAS, "crear"), movil=True)),
            _p: dict = pantalla,
        ):
            if not _es_dispositivo_de_local(_dispositivo_de_request(request, db)):
                return RedirectResponse("/cambios/nuevo", status_code=303)
            return templates.TemplateResponse(
                request,
                _p["plantilla"],
                _contexto_cambios(request, db, usuario, _p["titulo"], volver_url=_p["volver"]),
            )

        router.get(ruta, response_class=HTMLResponse, name=f"mobile{ruta}")(_pagina)


_registrar_pantallas_mobile_cambios()
