"""
Tests de `resolver_permiso`: la única barrera de acceso del sistema.

Son los tests más importantes del módulo: si esta función se equivoca,
todo el control de acceso del ERP se equivoca con ella.
"""

from app.core.permisos import (
    ROL_CUENTA_MAESTRA,
    ROL_VENDEDOR,
    Modulo,
    Recurso,
    resolver_permiso,
)


def test_sin_permisos_no_puede_nada(db, crear_usuario):
    usuario = crear_usuario("juan", ROL_VENDEDOR)
    assert resolver_permiso(db, usuario.id, Modulo.VENTAS, "ver") is False


def test_permiso_del_rol_habilita(db, crear_usuario, roles, dar_permiso):
    usuario = crear_usuario("juan", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.VENTAS, ver=True, crear=True)

    assert resolver_permiso(db, usuario.id, Modulo.VENTAS, "ver") is True
    assert resolver_permiso(db, usuario.id, Modulo.VENTAS, "crear") is True
    # Lo que no se otorgó sigue denegado.
    assert resolver_permiso(db, usuario.id, Modulo.VENTAS, "eliminar") is False


def test_recurso_especifico_sin_acceso_general(db, crear_usuario, roles, dar_permiso):
    """
    El override de un recurso puntual habilita ese recurso aunque el rol no
    tenga acceso general al módulo, y NO habilita el módulo completo.
    """
    usuario = crear_usuario("juan", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.STOCK, crear=False)
    dar_permiso(
        usuario_id=usuario.id, modulo=Modulo.STOCK, recurso=Recurso.STOCK_BAJA, crear=True,
    )

    assert resolver_permiso(db, usuario.id, Modulo.STOCK, "crear", Recurso.STOCK_BAJA) is True
    # Sin acceso general al módulo.
    assert resolver_permiso(db, usuario.id, Modulo.STOCK, "crear") is False
    # Ni a otro recurso del mismo módulo.
    assert (
        resolver_permiso(db, usuario.id, Modulo.STOCK, "crear", Recurso.STOCK_AUDITORIA)
        is False
    )


def test_el_permiso_general_no_habilita_un_recurso(db, crear_usuario, roles, dar_permiso):
    """
    El caso real: la vendedora tiene "Stock: crear" (para mandar remitos) y
    "Baja de stock: crear = No". Antes el general habilitaba el recurso y
    podía dar de baja; cada recurso lo decide su propia casilla.
    """
    usuario = crear_usuario("juan", ROL_VENDEDOR)
    rol = roles[ROL_VENDEDOR].id
    dar_permiso(rol_id=rol, modulo=Modulo.STOCK, ver=True, crear=True)
    dar_permiso(rol_id=rol, modulo=Modulo.STOCK, recurso=Recurso.STOCK_BAJA, crear=False)

    assert resolver_permiso(db, usuario.id, Modulo.STOCK, "crear") is True
    assert resolver_permiso(db, usuario.id, Modulo.STOCK, "crear", Recurso.STOCK_BAJA) is False
    # Sin la fila del recurso, tampoco: la pantalla de roles la muestra en No.
    assert (
        resolver_permiso(db, usuario.id, Modulo.STOCK, "crear", Recurso.STOCK_AUDITORIA)
        is False
    )


def test_api_la_baja_sin_el_permiso_responde_403(client, db, crear_usuario, roles, dar_permiso):
    """Esconder el botón no alcanza: el servidor rechaza la baja."""
    crear_usuario("vende", ROL_VENDEDOR)
    rol = roles[ROL_VENDEDOR].id
    dar_permiso(rol_id=rol, modulo=Modulo.STOCK, ver=True, crear=True)
    dar_permiso(rol_id=rol, modulo=Modulo.STOCK, recurso=Recurso.STOCK_BAJA, crear=False)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    resp = client.post("/api/v1/stock/bajas", json={
        "variante_id": 1, "punto_de_venta_id": 1, "cantidad": 1, "motivo_baja_id": 1,
    })
    assert resp.status_code == 403, resp.text
    # Tampoco puede ingresar mercadería sin una compra.
    resp = client.post("/api/v1/stock/ingresos", json={
        "variante_id": 1, "punto_de_venta_id": 1, "cantidad": 1,
    })
    assert resp.status_code == 403, resp.text


def test_override_es_aditivo_nunca_resta(db, crear_usuario, roles, dar_permiso):
    """Un override en FALSE no puede quitar lo que el rol ya concede."""
    usuario = crear_usuario("juan", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.VENTAS, ver=True)
    dar_permiso(usuario_id=usuario.id, modulo=Modulo.VENTAS, ver=False)

    assert resolver_permiso(db, usuario.id, Modulo.VENTAS, "ver") is True


def test_cuenta_maestra_puede_todo(db, crear_usuario):
    """Sin una sola fila de permisos cargada."""
    usuario = crear_usuario("admin", ROL_CUENTA_MAESTRA)

    for modulo in Modulo:
        for accion in ("ver", "crear", "editar", "eliminar"):
            assert resolver_permiso(db, usuario.id, modulo, accion) is True


def test_usuario_inactivo_no_puede_nada(db, crear_usuario, roles, dar_permiso):
    usuario = crear_usuario("juan", ROL_VENDEDOR, activo=False)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.VENTAS, ver=True)

    assert resolver_permiso(db, usuario.id, Modulo.VENTAS, "ver") is False


def test_rol_inactivo_no_habilita(db, crear_usuario, roles, dar_permiso):
    usuario = crear_usuario("juan", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.VENTAS, ver=True)
    roles[ROL_VENDEDOR].activo = False
    db.flush()

    assert resolver_permiso(db, usuario.id, Modulo.VENTAS, "ver") is False


def test_usuario_inexistente(db):
    assert resolver_permiso(db, 999999, Modulo.VENTAS, "ver") is False


def test_accion_invalida_falla_fuerte(db, crear_usuario):
    """Un typo en el nombre de la acción tiene que romper, no devolver False."""
    import pytest

    usuario = crear_usuario("juan", ROL_VENDEDOR)
    with pytest.raises(ValueError):
        resolver_permiso(db, usuario.id, Modulo.VENTAS, "borrar")


def test_todo_recurso_esta_en_los_tres_mapas():
    """
    `Recurso` no se puede ampliar solo: `recursos_de_modulo()` y
    `catalogo_accesos()` hacen acceso DIRECTO a `MODULO_DE_RECURSO`,
    `ACCIONES_DE_RECURSO` y `LABEL_RECURSO`. Un valor nuevo sin su entrada
    en los tres revienta con KeyError y se lleva puesto el árbol de
    permisos entero, no solo su propia fila.

    Este test hace que ese olvido se note acá y no en la pantalla.
    """
    from app.core.permisos import (
        ACCIONES_DE_RECURSO,
        LABEL_RECURSO,
        MODULO_DE_RECURSO,
        Recurso,
    )

    for recurso in Recurso:
        assert recurso in MODULO_DE_RECURSO, f"{recurso} no tiene módulo"
        assert recurso in ACCIONES_DE_RECURSO, f"{recurso} no tiene acciones"
        assert recurso in LABEL_RECURSO, f"{recurso} no tiene etiqueta"


def test_ya_no_existe_el_recurso_de_autorizar_cambio_por_falla():
    """
    `CAMBIO_FALLA_AUTORIZAR` nunca se llegó a validar en
    `services/cambios.py` — era un permiso "de mentira" en el árbol.

    Se reemplazó por `usuario.es_autorizador` (mismo mecanismo que va a
    reusar Novedades de Caja, sesión 09): una lista administrada por Cuenta
    Maestra, no un permiso de rol. Ver `test_usuarios.py` para su
    cobertura.
    """
    from app.core.permisos import Recurso

    assert not hasattr(Recurso, "CAMBIO_FALLA_AUTORIZAR")


# ============================================================================
# ESTRUCTURA: cada permiso se controla en el servidor
# ============================================================================
#
# Estos tests miran las rutas registradas en la app, no un listado a mano:
# un endpoint o una pantalla nueva sin permiso los hace fallar.

import inspect

from fastapi.routing import APIRoute

# Rutas de la API que no piden permiso, a propósito: entrar, salir, la
# salud del sistema y los datos propios de la sesión o del equipo.
_API_SIN_PERMISO = {
    "/api/v1/health",
    "/api/v1/health/db",
    "/api/v1/auth/login",
    "/api/v1/auth/refresh",
    "/api/v1/auth/logout",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/cambiar-password",
    "/api/v1/auth/me",
    "/api/v1/dispositivos/me",
    # De qué marca es un código no encontrado: se deduce del texto y de la
    # marca del sistema, sin datos de la base. Lo usan pantallas con permisos
    # distintos (venta, cambio, consulta de stock, remito).
    "/api/v1/productos/codigo-no-encontrado",
    # Entregas y rebotes de Postmark: sin sesión, los autentica el token
    # secreto de la URL (comparado en tiempo constante).
    "/api/v1/webhooks/email",
}

# Pantallas sin permiso propio: el login, el cambio de contraseña, el inicio
# y dos direcciones viejas que solo redirigen a otra pantalla.
_PAGINAS_SIN_PERMISO = {
    "/login",
    "/cambiar-password",
    "/",
    "/ventas/nueva",
    "/reportes/retiros-mercaderia",
}


def _dependencias(dependant) -> list:
    """Todas las dependencias de una ruta, también las anidadas."""
    todas = []
    for sub in dependant.dependencies:
        todas.append(sub.call)
        todas.extend(_dependencias(sub))
    return todas


def _rutas(prefijo_api: bool):
    from main import app

    return [
        r for r in app.routes
        if isinstance(r, APIRoute) and r.path.startswith("/api/") == prefijo_api
    ]


def test_todo_endpoint_de_la_api_pide_permiso():
    sin_permiso = sorted(
        r.path for r in _rutas(True)
        if r.path not in _API_SIN_PERMISO
        and not any(
            getattr(d, "__qualname__", "").startswith("requiere_")
            for d in _dependencias(r.dependant)
        )
    )
    assert sin_permiso == [], f"Endpoints sin requiere_permiso: {sin_permiso}"


def test_toda_pantalla_pide_permiso():
    sin_permiso = sorted(
        r.path for r in _rutas(False)
        if r.path not in _PAGINAS_SIN_PERMISO
        and not any(
            getattr(d, "__qualname__", "") == "requiere_pagina.dependencia"
            for d in _dependencias(r.dependant)
        )
    )
    assert sin_permiso == [], f"Pantallas sin requiere_pagina: {sin_permiso}"


def _recursos_exigidos() -> set[tuple]:
    """(recurso, acción) que exige algún endpoint de la API."""
    exigidos = set()
    for ruta in _rutas(True):
        for dep in _dependencias(ruta.dependant):
            if getattr(dep, "__qualname__", "") != "requiere_permiso.<locals>.dependencia":
                continue
            variables = inspect.getclosurevars(dep).nonlocals
            if variables.get("recurso") is not None:
                exigidos.add((variables["recurso"], variables["accion"]))
    return exigidos


def test_cada_recurso_lo_exige_algun_endpoint_con_una_accion_que_se_puede_marcar():
    """
    La pantalla de roles muestra cada recurso con sus acciones
    (`ACCIONES_DE_RECURSO`). Un recurso que ningún endpoint exige es una
    casilla que no hace nada; un endpoint que pide una acción que la
    pantalla no deja marcar es un permiso que nadie puede dar.
    """
    from app.core.permisos import ACCIONES_DE_RECURSO

    exigidos = _recursos_exigidos()
    assert {r for r, _ in exigidos} == set(Recurso), "Hay recursos que no exige ningún endpoint"
    no_marcables = sorted(
        (r.value, a) for r, a in exigidos if a not in ACCIONES_DE_RECURSO[r]
    )
    assert no_marcables == [], f"Acciones que la pantalla de roles no deja marcar: {no_marcables}"


def test_la_pantalla_de_stock_no_se_abre_sin_permiso(client, db, crear_usuario, roles, dar_permiso):
    """
    Con "Stock: ver" y "crear" (remitos) pero sin baja ni mínimos: vuelve al
    inicio con el aviso. (Supervisor y no Vendedor: un Vendedor sin equipo
    asignado vuelve al inicio antes, por otra regla.)
    """
    from app.core.permisos import ROL_SUPERVISOR

    crear_usuario("vende", ROL_SUPERVISOR)
    rol = roles[ROL_SUPERVISOR].id
    dar_permiso(rol_id=rol, modulo=Modulo.STOCK, ver=True, crear=True)
    dar_permiso(rol_id=rol, modulo=Modulo.STOCK, recurso=Recurso.STOCK_BAJA, crear=False)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    resp = client.get("/stock", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/?sin_permiso=1"

    # Con el permiso de baja sí entra.
    dar_permiso(usuario_id=_usuario(db, "vende").id, modulo=Modulo.STOCK,
                recurso=Recurso.STOCK_BAJA, crear=True)
    db.commit()
    assert client.get("/stock", follow_redirects=False).status_code == 200


def _usuario(db, username):
    from sqlalchemy import select

    from app.models.usuario import Usuario

    return db.execute(select(Usuario).where(Usuario.username == username)).scalar_one()


# El rol Vendedor solo usa los endpoints del celular (`movil=True`). Esta es
# la lista: marcar o desmarcar uno tiene que ser una decisión, no un descuido.
_ENDPOINTS_DEL_CELULAR = {
    "ventas": {"en_curso", "opciones_descuento", "producto_escaneado", "anular", "asociar_cliente",
               "confirmar", "descuento_cumpleanos", "aplicar_descuento", "quitar_item",
               "agregar_item", "medios_de_pago", "registrar_pagos", "descartar", "detalle",
               "iniciar", "listar", "opciones_anulacion", "iniciar_gift_card", "editar_gift_card",
               "descuento_gift_card"},
    "turnos": {"turno_activo", "efectivo_cierre_anterior", "abrir_turno", "unirse_a_turno",
               "arqueo_esperado", "registrar_arqueo"},
    "senas": {"medios_de_pago", "registrar", "comprobante"},
    "cambios": {"ticket", "iniciar", "obtener", "agregar_item_devuelto", "agregar_item_nuevo",
                "quitar_item_devuelto", "quitar_item_nuevo", "buscar_productos",
                "diferencia", "medios_de_pago", "confirmar", "stock_en_cambio", "anular",
                "opciones_gift_card"},
    "gift_cards": {"interpretar"},
    "remitos": {"listar", "crear", "despachar", "confirmar", "detalle", "pdf", "cancelar",
                "rechazar"},
    "operaciones_caja": {"efectivo_disponible", "registrar_retiro", "conceptos_activos",
                         "registrar_novedad", "buscar_empleada", "empleadas_activas", "cotizar",
                         "registrar_retiro_mercaderia", "medios_de_pago", "registrar_cobro",
                         "movimientos_del_local"},
    "usuarios": {"autorizadores"},
    "clientes": {"buscar", "senas_del_cliente"},
    "stock": {"listar", "ubicaciones"},
    "productos": {"listar_variantes"},
    "categorias": {"listar"},
}


def test_los_endpoints_del_celular_son_los_de_la_lista():
    marcados: dict[str, set[str]] = {}
    for ruta in _rutas(True):
        for dep in _dependencias(ruta.dependant):
            if getattr(dep, "__qualname__", "") != "requiere_permiso.<locals>.dependencia":
                continue
            if inspect.getclosurevars(dep).nonlocals.get("movil"):
                modulo = ruta.endpoint.__module__.rsplit(".", 1)[-1]
                marcados.setdefault(modulo, set()).add(ruta.endpoint.__name__)
    assert marcados == _ENDPOINTS_DEL_CELULAR


def test_el_vendedor_no_baja_el_listado_de_clientes_por_la_api(
    client, db, crear_usuario, roles, dar_permiso,
):
    """
    Con "Clientes: ver" (para buscar al cliente al cobrar) igual no puede
    pedir el listado ni la ficha del escritorio: solo lo que usa el celular.
    """
    crear_usuario("vende", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.CLIENTES, ver=True, crear=True)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "vende", "password": "Test1234!"})

    resp = client.get("/api/v1/clientes", params={"tamano": 100})
    assert resp.status_code == 403
    assert "solo usa las funciones del celular" in resp.json()["detail"]
    assert client.get("/api/v1/clientes/1").status_code == 403
    assert client.get("/api/v1/clientes/buscar", params={"q": "gar"}).status_code == 200


def test_otro_rol_con_el_mismo_permiso_si_ve_el_listado(client, db, crear_usuario, roles, dar_permiso):
    from app.core.permisos import ROL_SUPERVISOR

    crear_usuario("super", ROL_SUPERVISOR)
    dar_permiso(rol_id=roles[ROL_SUPERVISOR].id, modulo=Modulo.CLIENTES, ver=True)
    db.commit()
    client.post("/api/v1/auth/login", json={"username": "super", "password": "Test1234!"})
    assert client.get("/api/v1/clientes", params={"tamano": 100}).status_code == 200
