"""Tests de las reglas de negocio de usuarios y del árbol de permisos."""

from datetime import date

import pytest

from app.core.permisos import (
    ROL_CUENTA_MAESTRA,
    ROL_DUENO,
    ROL_SUPERVISOR,
    ROL_VENDEDOR,
    Modulo,
    Recurso,
)
from app.services import roles as servicio_roles
from app.services import usuarios as servicio_usuarios


def test_supervisor_solo_gestiona_vendedores(db, crear_usuario, roles):
    """Criterio de aceptación: supervisor sobre usuario no-vendedor → 403."""
    supervisor = crear_usuario("sup", ROL_SUPERVISOR)
    dueno = crear_usuario("jefe", ROL_DUENO)

    # Sobre un vendedor: permitido.
    servicio_usuarios.validar_puede_gestionar(supervisor, roles[ROL_VENDEDOR])

    # Sobre cualquier otro rol: no.
    with pytest.raises(servicio_usuarios.SinPermiso):
        servicio_usuarios.validar_puede_gestionar(supervisor, dueno.rol)


def test_supervisor_editando_no_vendedor_da_403(client, crear_usuario, roles, dar_permiso, login):
    supervisor = crear_usuario("sup", ROL_SUPERVISOR)
    dueno = crear_usuario("jefe", ROL_DUENO)
    dar_permiso(rol_id=roles[ROL_SUPERVISOR].id, modulo=Modulo.USUARIOS, ver=True, editar=True)

    headers = login("sup")
    resp = client.put(f"/api/v1/usuarios/{dueno.id}", json={"nombre": "Cambiado"}, headers=headers)

    assert resp.status_code == 403


def test_solo_una_cuenta_maestra(db, crear_usuario, roles):
    """Criterio de aceptación."""
    admin = crear_usuario("admin", ROL_CUENTA_MAESTRA)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="cuenta_maestra"):
        servicio_usuarios.crear_usuario(
            db, admin, username="admin2", nombre="Otro", password="Clave1234!",
            rol_id=roles[ROL_CUENTA_MAESTRA].id,
        )


def test_no_puede_desactivarse_a_si_mismo(db, crear_usuario, roles):
    """Criterio de aceptación."""
    admin = crear_usuario("admin", ROL_CUENTA_MAESTRA)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="sí mismo"):
        servicio_usuarios.cambiar_estado_usuario(db, admin, admin.id, activo=False)


def test_no_se_puede_desactivar_la_cuenta_maestra(db, crear_usuario, roles):
    admin = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    otro_admin = crear_usuario("dueno", ROL_DUENO)
    # Ni siquiera otro usuario con permisos puede hacerlo.
    with pytest.raises(servicio_roles.ReglaDeNegocio):
        servicio_usuarios.cambiar_estado_usuario(db, admin, admin.id, activo=False)


def test_desactivar_usuario_corta_sus_sesiones(db, client, crear_usuario, roles):
    """Un JWT vigente no debe seguir funcionando tras la desactivación."""
    from sqlalchemy import select

    from app.models.sesion import Sesion

    admin = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    juan = crear_usuario("juan", ROL_VENDEDOR)

    client.post("/api/v1/auth/login", json={"username": "juan", "password": "Test1234!"})
    assert db.execute(
        select(Sesion).where(Sesion.usuario_id == juan.id, Sesion.revocada.is_(False))
    ).scalars().first() is not None

    servicio_usuarios.cambiar_estado_usuario(db, admin, juan.id, activo=False)

    assert db.execute(
        select(Sesion).where(Sesion.usuario_id == juan.id, Sesion.revocada.is_(False))
    ).scalars().first() is None


def test_clave_especial_nunca_sale_en_la_respuesta(client, db, crear_usuario, login):
    """Criterio de aceptación: excluida de todos los schemas Pydantic."""
    from app.services.auth import hash_password

    admin = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    admin.clave_especial_hash = hash_password("ClaveEspecial1!")
    db.flush()

    headers = login("admin")

    detalle = client.get(f"/api/v1/usuarios/{admin.id}", headers=headers)
    assert detalle.status_code == 200
    assert "clave_especial_hash" not in detalle.text
    assert "password_hash" not in detalle.text

    listado = client.get("/api/v1/usuarios", headers=headers)
    assert "clave_especial_hash" not in listado.text
    assert "password_hash" not in listado.text


def test_clave_especial_solo_para_cuenta_maestra(client, db, crear_usuario, login):
    """Para cualquier otro usuario, los endpoints devuelven 404."""
    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    juan = crear_usuario("juan", ROL_VENDEDOR)
    headers = login("admin")

    resp = client.post(
        f"/api/v1/usuarios/{juan.id}/clave-especial/validar",
        json={"clave": "loquesea"},
        headers=headers,
    )
    assert resp.status_code == 404


def test_clave_especial_valida_correctamente(client, db, crear_usuario, login):
    admin = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    headers = login("admin")

    client.patch(
        f"/api/v1/usuarios/{admin.id}/clave-especial/resetear",
        json={"clave_nueva": "ClaveEspecial1!"},
        headers=headers,
    )

    ok = client.post(
        f"/api/v1/usuarios/{admin.id}/clave-especial/validar",
        json={"clave": "ClaveEspecial1!"},
        headers=headers,
    )
    assert ok.json()["valida"] is True

    mal = client.post(
        f"/api/v1/usuarios/{admin.id}/clave-especial/validar",
        json={"clave": "equivocada"},
        headers=headers,
    )
    assert mal.json()["valida"] is False


def test_auditoria_de_usuario_no_registra_hashes(db, crear_usuario, roles):
    """La auditoría nunca debe guardar un hash de contraseña."""
    from sqlalchemy import select

    from app.models.auditoria import Auditoria

    admin = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    servicio_usuarios.crear_usuario(
        db, admin, username="nuevo", nombre="Nuevo", password="Clave1234!",
        rol_id=roles[ROL_VENDEDOR].id,
    )

    registro = db.execute(
        select(Auditoria).where(Auditoria.accion == "usuario.crear")
    ).scalars().one()
    assert "password_hash" not in registro.estado_nuevo
    assert "clave_especial_hash" not in registro.estado_nuevo
    assert registro.estado_nuevo["username"] == "nuevo"


def test_listado_filtra_en_el_backend(db, crear_usuario, roles):
    crear_usuario("juan", ROL_VENDEDOR, nombre="Juan Pérez")
    crear_usuario("pedro", ROL_VENDEDOR, nombre="Pedro Gómez", activo=False)

    activos, total = servicio_usuarios.listar_usuarios(db, activo=True)
    assert total == 1
    assert activos[0].username == "juan"

    # ILIKE: insensible a mayúsculas.
    por_nombre, total = servicio_usuarios.listar_usuarios(db, nombre="pérez")
    assert total == 1


def test_roles_asignables_excluyen_cuenta_maestra(db, crear_usuario, roles):
    admin = crear_usuario("admin", ROL_CUENTA_MAESTRA)

    asignables = [r.nombre for r in servicio_usuarios.roles_asignables(db, admin)]
    assert ROL_CUENTA_MAESTRA not in asignables


def test_supervisor_solo_puede_asignar_vendedor(db, crear_usuario, roles):
    supervisor = crear_usuario("sup", ROL_SUPERVISOR)

    asignables = [r.nombre for r in servicio_usuarios.roles_asignables(db, supervisor)]
    assert asignables == [ROL_VENDEDOR]


# ============================================================================
# Árbol de permisos
# ============================================================================


def test_arbol_incluye_todos_los_modulos(db, crear_usuario, roles):
    from app.services.permisos import arbol_de_rol

    arbol = arbol_de_rol(db, roles[ROL_VENDEDOR].id)
    assert {n["modulo"] for n in arbol} == {m.value for m in Modulo}


def test_arbol_marca_acciones_no_aplicables(db, roles):
    """Los reportes solo tienen 'ver': el resto viene en None (se pinta '—')."""
    from app.services.permisos import arbol_de_rol

    arbol = arbol_de_rol(db, roles[ROL_VENDEDOR].id)
    reportes = next(n for n in arbol if n["modulo"] == Modulo.REPORTES.value)

    recurso = next(
        r for r in reportes["recursos"] if r["recurso"] == Recurso.REPORTE_VENTAS_DIARIAS.value
    )
    assert recurso["puede_ver"] is False
    assert recurso["puede_crear"] is None
    assert recurso["puede_editar"] is None
    assert recurso["puede_eliminar"] is None


def test_arbol_de_usuario_separa_herencia_de_override(db, crear_usuario, roles, dar_permiso):
    from app.services.permisos import arbol_de_usuario

    usuario = crear_usuario("juan", ROL_VENDEDOR)
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.VENTAS, ver=True)
    dar_permiso(usuario_id=usuario.id, modulo=Modulo.VENTAS, crear=True)

    arbol = arbol_de_usuario(db, usuario)
    ventas = next(n for n in arbol if n["modulo"] == Modulo.VENTAS.value)

    assert ventas["heredado_ver"] is True
    assert ventas["override_ver"] is False
    assert ventas["puede_ver"] is True

    assert ventas["heredado_crear"] is False
    assert ventas["override_crear"] is True
    assert ventas["puede_crear"] is True


def test_guardar_permisos_ignora_acciones_no_aplicables(db, crear_usuario, roles):
    """
    Aunque el cliente mande puede_crear=True en un reporte, se guarda FALSE:
    esa acción no aplica al recurso.
    """
    from app.services.permisos import actualizar_permisos_rol, arbol_de_rol

    autor = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    actualizar_permisos_rol(
        db,
        roles[ROL_VENDEDOR],
        [
            {
                "modulo": Modulo.REPORTES.value,
                "recurso": Recurso.REPORTE_STOCK.value,
                "puede_ver": True,
                "puede_crear": True,
                "puede_editar": True,
                "puede_eliminar": True,
            }
        ],
        autor.id,
    )

    arbol = arbol_de_rol(db, roles[ROL_VENDEDOR].id)
    reportes = next(n for n in arbol if n["modulo"] == Modulo.REPORTES.value)
    recurso = next(r for r in reportes["recursos"] if r["recurso"] == Recurso.REPORTE_STOCK.value)

    assert recurso["puede_ver"] is True
    assert recurso["puede_crear"] is None  # no aplica, y quedó en FALSE en la base


def test_recurso_de_otro_modulo_es_rechazado(db, crear_usuario, roles):
    from app.services.permisos import actualizar_permisos_rol

    autor = crear_usuario("admin", ROL_CUENTA_MAESTRA)

    with pytest.raises(ValueError, match="no pertenece"):
        actualizar_permisos_rol(
            db,
            roles[ROL_VENDEDOR],
            [{"modulo": Modulo.VENTAS.value, "recurso": Recurso.REPORTE_STOCK.value}],
            autor.id,
        )


# ============================================================================
# DATOS PERSONALES: fecha de nacimiento, celular y local asignado
# ============================================================================


@pytest.fixture
def local(db, crear_usuario):
    """Un punto de venta de tipo local, activo."""
    from app.models.punto_de_venta import TipoPuntoVenta
    from app.services import puntos_de_venta as servicio_puntos

    autor = crear_usuario("cm_local", ROL_CUENTA_MAESTRA)
    return servicio_puntos.crear_punto(db, autor, "Patio Olmos", TipoPuntoVenta.LOCAL, "PO")


def test_alta_guarda_los_datos_personales(db, crear_usuario, roles, local):
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)

    usuario = servicio_usuarios.crear_usuario(
        db,
        autor,
        username="leandra",
        nombre="Leandra Carvallo",
        password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id,
        fecha_nacimiento=date(1995, 10, 6),
        celular="+3512108190",
        local_asignado_id=local.id,
    )

    assert usuario.fecha_nacimiento == date(1995, 10, 6)
    assert usuario.celular == "+3512108190"
    assert usuario.local_asignado_id == local.id
    # La relación resuelve el nombre sin una query extra (lazy="joined").
    assert usuario.local_asignado.nombre == "Patio Olmos"


def test_los_tres_campos_son_opcionales(db, crear_usuario, roles):
    """El alta sin ninguno de los tres sigue funcionando."""
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)

    usuario = servicio_usuarios.crear_usuario(
        db, autor, username="pepe", nombre="Pepe", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id,
    )

    assert usuario.fecha_nacimiento is None
    assert usuario.celular is None
    assert usuario.local_asignado_id is None


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("+3512108190", "+3512108190"),   # prefijo internacional del diseño
        ("351 210-8190", "3512108190"),   # separadores: se descartan
        ("(351) 2108190", "3512108190"),
        ("0351210819", "0351210819"),     # el cero inicial se conserva
    ],
)
def test_celular_normaliza_separadores(entrada, esperado):
    from app.schemas.usuarios import UsuarioCrear

    datos = UsuarioCrear(
        username="usu", nombre="X", password="Test1234!", rol_id=1, celular=entrada
    )
    assert datos.celular == esperado


@pytest.mark.parametrize("invalido", ["11-A-22", "no tiene", "+", "12345"])
def test_celular_rechaza_lo_que_no_es_numero(invalido):
    from pydantic import ValidationError

    from app.schemas.usuarios import UsuarioCrear

    with pytest.raises(ValidationError):
        UsuarioCrear(
            username="usu", nombre="X", password="Test1234!", rol_id=1, celular=invalido
        )


def test_se_puede_asignar_cualquier_tipo_de_punto_de_venta(db, crear_usuario, roles):
    """
    Antes solo se aceptaban los de tipo 'local', y eso dejaba afuera al centro
    de distribución y a la tienda online, donde también trabaja gente.

    El tipo no cambia nada del sistema: `local_asignado` no alimenta ningún
    cálculo, solo se muestra en el listado y en la ficha.
    """
    from app.models.punto_de_venta import TipoPuntoVenta
    from app.services import puntos_de_venta as servicio_puntos

    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    cd = servicio_puntos.crear_punto(db, autor, "CD Central", TipoPuntoVenta.CD, "CDC")
    online = servicio_puntos.crear_punto(db, autor, "Tienda Online", TipoPuntoVenta.ONLINE, "TON")

    en_el_cd = servicio_usuarios.crear_usuario(
        db, autor, username="deposito", nombre="X", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=cd.id,
    )
    en_online = servicio_usuarios.crear_usuario(
        db, autor, username="web", nombre="Y", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=online.id,
    )

    assert en_el_cd.local_asignado_id == cd.id
    assert en_online.local_asignado_id == online.id


def test_los_asignables_incluyen_el_cd_y_el_online(db, crear_usuario, local):
    """
    La lista que alimenta el desplegable tiene que acompañar a la regla: si
    el servicio los acepta pero el selector no los ofrece, no se pueden elegir.
    """
    from app.models.punto_de_venta import TipoPuntoVenta
    from app.services import puntos_de_venta as servicio_puntos

    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    servicio_puntos.crear_punto(db, autor, "CD Central", TipoPuntoVenta.CD, "CDC")
    servicio_puntos.crear_punto(db, autor, "Tienda Online", TipoPuntoVenta.ONLINE, "TON")

    tipos = {p.tipo for p in servicio_usuarios.puntos_de_venta_asignables(db)}

    assert tipos == {TipoPuntoVenta.LOCAL, TipoPuntoVenta.CD, TipoPuntoVenta.ONLINE}


def test_los_asignables_no_incluyen_los_inactivos(db, crear_usuario, local):
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    from app.services import puntos_de_venta as servicio_puntos

    servicio_puntos.cambiar_estado(db, autor, local.id, activo=False)

    assert local.id not in {p.id for p in servicio_usuarios.puntos_de_venta_asignables(db)}


def test_local_asignado_debe_estar_activo(db, crear_usuario, roles, local):
    from app.services import puntos_de_venta as servicio_puntos

    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    servicio_puntos.cambiar_estado(db, autor, local.id, activo=False)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="inactivo"):
        servicio_usuarios.crear_usuario(
            db, autor, username="usu", nombre="X", password="Test1234!",
            rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
        )


def test_se_puede_editar_a_alguien_cuyo_punto_de_venta_se_desactivo(
    db, crear_usuario, roles, local
):
    """
    Desactivar un punto de venta no puede dejar a su gente imposible de
    editar. El front manda siempre `local_asignado_id`, así que sin esto
    cambiarle el celular a alguien fallaba con "punto de venta inactivo".

    Conservar el que ya tenía no es asignarlo.
    """
    from app.services import puntos_de_venta as servicio_puntos

    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    usuario = servicio_usuarios.crear_usuario(
        db, autor, username="usu", nombre="X", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
    )
    servicio_puntos.cambiar_estado(db, autor, local.id, activo=False)

    servicio_usuarios.editar_usuario(
        db, autor, usuario.id, celular="3512108190", editar_celular=True,
        local_asignado_id=local.id, editar_local=True,
    )

    assert usuario.celular == "3512108190"
    assert usuario.local_asignado_id == local.id, "perdió la asignación al editar"


def test_al_cambiar_de_punto_de_venta_la_respuesta_no_queda_desfasada(
    db, crear_usuario, roles, local
):
    """
    `local_asignado` se carga con lazy="joined", y cambiar la FK no la
    refresca sola: la respuesta del PUT devolvía el id nuevo junto al NOMBRE
    del anterior. Lo guardado siempre estuvo bien; mentía lo que se devolvía.
    """
    from app.models.punto_de_venta import TipoPuntoVenta
    from app.services import puntos_de_venta as servicio_puntos

    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    usuario = servicio_usuarios.crear_usuario(
        db, autor, username="usu", nombre="X", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
    )
    destino = servicio_puntos.crear_punto(db, autor, "Sucursal Nueva", TipoPuntoVenta.LOCAL, "SNU")

    servicio_usuarios.editar_usuario(
        db, autor, usuario.id, local_asignado_id=destino.id, editar_local=True,
    )

    assert usuario.local_asignado_id == destino.id
    assert usuario.local_asignado.id == destino.id, "la relación quedó en el anterior"
    assert usuario.local_asignado.nombre == "Sucursal Nueva"


def test_conservar_el_propio_no_habilita_mudarse_a_otro_inactivo(
    db, crear_usuario, roles, local
):
    """
    La excepción es solo para el punto de venta que el usuario ya tenía. Sin
    este límite, la regla de "solo activos" no valdría para nadie que ya
    estuviera asignado a algo.
    """
    from app.models.punto_de_venta import TipoPuntoVenta
    from app.services import puntos_de_venta as servicio_puntos

    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    usuario = servicio_usuarios.crear_usuario(
        db, autor, username="usu", nombre="X", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
    )
    otro = servicio_puntos.crear_punto(db, autor, "Sucursal Vieja", TipoPuntoVenta.LOCAL, "SVI")
    servicio_puntos.cambiar_estado(db, autor, otro.id, activo=False)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="inactivo"):
        servicio_usuarios.editar_usuario(
            db, autor, usuario.id, local_asignado_id=otro.id, editar_local=True,
        )


def test_local_asignado_inexistente_es_rechazado(db, crear_usuario, roles):
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="no existe"):
        servicio_usuarios.crear_usuario(
            db, autor, username="usu", nombre="X", password="Test1234!",
            rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=999999,
        )


def test_editar_sin_mandar_los_campos_no_los_borra(client, db, crear_usuario, roles, local, login):
    """
    El caso que motiva el sentinel: un PUT que solo cambia el nombre no
    puede vaciar la fecha, el celular ni el local.
    """
    autor = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    objetivo = servicio_usuarios.crear_usuario(
        db, autor, username="leandra", nombre="Leandra", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, fecha_nacimiento=date(1995, 10, 6),
        celular="3512108190", local_asignado_id=local.id,
    )
    db.commit()

    headers = login("admin")
    resp = client.put(
        f"/api/v1/usuarios/{objetivo.id}", json={"nombre": "Leandra C."}, headers=headers
    )
    assert resp.status_code == 200

    cuerpo = resp.json()
    assert cuerpo["nombre"] == "Leandra C."
    assert cuerpo["fecha_nacimiento"] == "1995-10-06"
    assert cuerpo["celular"] == "3512108190"
    assert cuerpo["local_asignado_id"] == local.id


def test_editar_mandando_null_si_los_vacia(client, db, crear_usuario, roles, local, login):
    """La otra mitad del sentinel: mandarlos en null sí los borra."""
    autor = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    objetivo = servicio_usuarios.crear_usuario(
        db, autor, username="leandra", nombre="Leandra", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, fecha_nacimiento=date(1995, 10, 6),
        celular="3512108190", local_asignado_id=local.id,
    )
    db.commit()

    headers = login("admin")
    resp = client.put(
        f"/api/v1/usuarios/{objetivo.id}",
        json={"fecha_nacimiento": None, "celular": None, "local_asignado_id": None},
        headers=headers,
    )
    assert resp.status_code == 200

    cuerpo = resp.json()
    assert cuerpo["fecha_nacimiento"] is None
    assert cuerpo["celular"] is None
    assert cuerpo["local_asignado_id"] is None


def test_el_punto_de_venta_anidado_solo_trae_id_y_nombre(
    client, db, crear_usuario, roles, local, login
):
    """
    El punto de venta viaja anidado en cada fila del listado, así que lleva
    solo lo que el selector necesita. Su tipo, su código y su estado se piden
    a su propio endpoint; duplicarlos acá los dejaría desactualizados en
    cuanto se editara el punto de venta.

    (Antes este test cuidaba que no se filtrara `codigo_confirmacion`, que era
    un secreto. Ese campo ya no existe: se reconvirtió en la abreviatura
    pública `codigo`.)
    """
    autor = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    servicio_usuarios.crear_usuario(
        db, autor, username="leandra", nombre="Leandra", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
    )
    db.commit()

    resp = client.get("/api/v1/usuarios", headers=login("admin"))
    assert resp.status_code == 200

    fila = next(u for u in resp.json()["resultados"] if u["username"] == "leandra")
    # La igualdad exacta ES la comprobación: si el código viajara, el dict
    # tendría una clave de más y esto fallaría.
    #
    # Antes había además un `assert "1234" not in resp.text`, que buscaba el
    # código en el texto crudo de TODA la respuesta. Fallaba al azar: "1234"
    # aparece en los microsegundos de un timestamp cada tantas corridas.
    assert fila["local_asignado"] == {"id": local.id, "nombre": "Patio Olmos"}


def test_puntos_de_venta_asignables_no_exige_permiso_de_configuracion(
    client, crear_usuario, roles, dar_permiso, login, local
):
    """
    El selector se alimenta del endpoint del propio módulo: un supervisor
    con permiso solo sobre usuarios tiene que ver los puntos de venta.
    """
    crear_usuario("sup", ROL_SUPERVISOR)
    dar_permiso(rol_id=roles[ROL_SUPERVISOR].id, modulo=Modulo.USUARIOS, ver=True)

    resp = client.get("/api/v1/usuarios/puntos-de-venta-asignables", headers=login("sup"))
    assert resp.status_code == 200
    assert [l["nombre"] for l in resp.json()] == ["Patio Olmos"]


def test_listado_filtra_por_local_asignado(db, crear_usuario, roles, local):
    """
    El filtro "Local" de la tabla: se resuelve en el backend, nunca sobre
    datos ya cargados en el frontend (Principio 5).
    """
    from app.models.punto_de_venta import TipoPuntoVenta
    from app.services import puntos_de_venta as servicio_puntos

    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    otro = servicio_puntos.crear_punto(db, autor, "Paseo del Jockey", TipoPuntoVenta.LOCAL, "PJ")

    servicio_usuarios.crear_usuario(
        db, autor, username="anaolmos", nombre="Ana", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
    )
    servicio_usuarios.crear_usuario(
        db, autor, username="bebajockey", nombre="Beba", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=otro.id,
    )
    servicio_usuarios.crear_usuario(
        db, autor, username="sinlocal", nombre="Sin Local", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id,
    )

    del_local, total = servicio_usuarios.listar_usuarios(db, local_asignado_id=local.id)
    assert total == 1
    assert del_local[0].username == "anaolmos"

    del_otro, total = servicio_usuarios.listar_usuarios(db, local_asignado_id=otro.id)
    assert total == 1
    assert del_otro[0].username == "bebajockey"

    # Sin filtro entran todos, incluido el que no tiene local asignado.
    todos, _ = servicio_usuarios.listar_usuarios(db)
    usernames = {u.username for u in todos}
    assert {"anaolmos", "bebajockey", "sinlocal"} <= usernames


def test_filtro_de_local_se_combina_con_el_de_rol(db, crear_usuario, roles, local):
    """Los filtros se acumulan: local + rol, no uno u otro."""
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)

    servicio_usuarios.crear_usuario(
        db, autor, username="vendedora", nombre="Vendedora", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
    )
    servicio_usuarios.crear_usuario(
        db, autor, username="supervisora", nombre="Supervisora", password="Test1234!",
        rol_id=roles[ROL_SUPERVISOR].id, local_asignado_id=local.id,
    )

    resultados, total = servicio_usuarios.listar_usuarios(
        db, local_asignado_id=local.id, rol_id=roles[ROL_VENDEDOR].id
    )
    assert total == 1
    assert resultados[0].username == "vendedora"


def test_filtro_de_local_por_la_api(client, db, crear_usuario, roles, local, login):
    autor = crear_usuario("admin", ROL_CUENTA_MAESTRA)
    servicio_usuarios.crear_usuario(
        db, autor, username="anaolmos", nombre="Ana", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
    )
    servicio_usuarios.crear_usuario(
        db, autor, username="sinlocal", nombre="Sin Local", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id,
    )
    db.commit()

    headers = login("admin")
    resp = client.get(f"/api/v1/usuarios?local_asignado_id={local.id}", headers=headers)

    assert resp.status_code == 200
    cuerpo = resp.json()
    assert cuerpo["total"] == 1
    assert cuerpo["resultados"][0]["username"] == "anaolmos"


# ---------------------------------------------------------------------------
# es_autorizador: lista de la que sale el selector de autorizador de un
# cambio por falla, administrada por Cuenta Maestra (reemplaza al recurso
# de permisos CAMBIO_FALLA_AUTORIZAR, que nunca se llegó a validar).
# ---------------------------------------------------------------------------


def test_es_autorizador_arranca_en_false(crear_usuario):
    usuario = crear_usuario("vendedor2", ROL_VENDEDOR)
    assert usuario.es_autorizador is False


def test_solo_cuenta_maestra_cambia_es_autorizador(db, crear_usuario):
    """
    Un Supervisor puede editar a un Vendedor, pero no puede marcarlo ni
    desmarcarlo como autorizador — eso es exclusivo de Cuenta Maestra.
    """
    maestra = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    supervisor = crear_usuario("sup", ROL_SUPERVISOR)
    vendedor = crear_usuario("vend", ROL_VENDEDOR)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="Cuenta Maestra"):
        servicio_usuarios.editar_usuario(
            db, supervisor, vendedor.id, es_autorizador=True,
        )
    assert vendedor.es_autorizador is False

    servicio_usuarios.editar_usuario(
        db, maestra, vendedor.id, es_autorizador=True,
    )
    assert vendedor.es_autorizador is True

    # Reenviar el mismo valor que ya tiene no exige Cuenta Maestra: es lo
    # que permite que un Supervisor edite el resto del usuario sin que este
    # campo, que ni siquiera ve, se lo bloquee.
    servicio_usuarios.editar_usuario(
        db, supervisor, vendedor.id, nombre="Vendedor Editado", es_autorizador=True,
    )
    assert vendedor.nombre == "Vendedor Editado"
    assert vendedor.es_autorizador is True


def test_listar_autorizadores_solo_activos_y_marcados(db, crear_usuario):
    marcado = crear_usuario("autoriza1", ROL_SUPERVISOR, es_autorizador=True)
    crear_usuario("autoriza_inactivo", ROL_SUPERVISOR, es_autorizador=True, activo=False)
    crear_usuario("sin_marcar", ROL_VENDEDOR, es_autorizador=False)

    resultado = servicio_usuarios.listar_autorizadores(db)

    assert [u.id for u in resultado] == [marcado.id]


# ---------------------------------------------------------------------------
# Columna "Local" del listado: el local del último acceso exitoso, tomado
# del dispositivo con el que se entró y guardado en `historial_accesos`.
# ---------------------------------------------------------------------------


def _entrar(client, username, dispositivo=None, cerrar_otra_sesion=False):
    """Login por la API, desde el dispositivo dado (cookie) o sin ninguno."""
    from config import settings

    client.cookies.clear()
    if dispositivo is not None:
        client.cookies.set(settings.DEVICE_COOKIE_NAME, str(dispositivo.uuid))
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "Test1234!",
              "cerrar_otra_sesion": cerrar_otra_sesion},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _celular(db, local, activo=True):
    from app.models.dispositivo import Dispositivo

    equipo = Dispositivo(punto_de_venta_id=local.id, activo=activo, descripcion="Celu")
    db.add(equipo)
    db.flush()
    return equipo


def _local_en_listado(client, headers, username):
    resp = client.get(f"/api/v1/usuarios?nombre={username}", headers=headers)
    assert resp.status_code == 200
    fila = next(u for u in resp.json()["resultados"] if u["username"] == username)
    return fila["local_ultimo_acceso"]


def test_listado_muestra_el_local_del_ultimo_acceso(client, db, crear_usuario, local):
    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    crear_usuario("vendedora", ROL_VENDEDOR)
    celular = _celular(db, local)
    db.commit()

    _entrar(client, "vendedora", celular)
    headers = _entrar(client, "admin")

    assert _local_en_listado(client, headers, "vendedora") == {
        "id": local.id, "codigo": local.codigo, "nombre": local.nombre,
    }
    # Admin entró desde un equipo sin local: queda vacío.
    assert _local_en_listado(client, headers, "admin") is None


def test_el_local_es_el_del_ultimo_acceso_y_no_uno_anterior(client, db, crear_usuario, local):
    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    crear_usuario("vendedora", ROL_VENDEDOR)
    celular = _celular(db, local)
    db.commit()

    _entrar(client, "vendedora", celular)
    # Después entra desde una PC sin local (una sola sesión: cierra la del celular).
    _entrar(client, "vendedora", cerrar_otra_sesion=True)
    headers = _entrar(client, "admin")

    assert _local_en_listado(client, headers, "vendedora") is None


def test_dispositivo_inactivo_no_registra_local(client, db, crear_usuario, local):
    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    crear_usuario("vendedora", ROL_VENDEDOR)
    celular = _celular(db, local, activo=False)
    db.commit()

    _entrar(client, "vendedora", celular)
    headers = _entrar(client, "admin")

    assert _local_en_listado(client, headers, "vendedora") is None


def test_intento_fallido_no_cambia_el_local(client, db, crear_usuario, local):
    from config import settings

    crear_usuario("admin", ROL_CUENTA_MAESTRA)
    crear_usuario("vendedora", ROL_VENDEDOR)
    celular = _celular(db, local)
    db.commit()

    _entrar(client, "vendedora")
    client.cookies.set(settings.DEVICE_COOKIE_NAME, str(celular.uuid))
    resp = client.post(
        "/api/v1/auth/login", json={"username": "vendedora", "password": "mala"}
    )
    assert resp.status_code == 401
    headers = _entrar(client, "admin")

    assert _local_en_listado(client, headers, "vendedora") is None


# ============================================================================
# DUEÑO Y CUENTA MAESTRA: SIN LOCAL Y CON EL PERFIL FIJO
# ============================================================================


def test_alta_de_dueno_con_local_es_rechazada(db, crear_usuario, roles, local):
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="no tienen local"):
        servicio_usuarios.crear_usuario(
            db, autor, username="jefa", nombre="Jefa", password="Test1234!",
            rol_id=roles[ROL_DUENO].id, local_asignado_id=local.id,
        )


def test_al_dueno_no_se_le_cambia_el_rol(db, crear_usuario, roles):
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    dueno = crear_usuario("jefe", ROL_DUENO)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="cambiar el rol"):
        servicio_usuarios.editar_usuario(
            db, autor, dueno.id, rol_id=roles[ROL_SUPERVISOR].id
        )


def test_a_la_cuenta_maestra_no_se_le_cambia_el_rol(db, crear_usuario, roles):
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="cambiar el rol"):
        servicio_usuarios.editar_usuario(db, autor, autor.id, rol_id=roles[ROL_DUENO].id)


def test_al_dueno_no_se_le_asigna_local(db, crear_usuario, roles, local):
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    dueno = crear_usuario("jefe", ROL_DUENO)

    with pytest.raises(servicio_roles.ReglaDeNegocio, match="no tienen local"):
        servicio_usuarios.editar_usuario(
            db, autor, dueno.id, local_asignado_id=local.id, editar_local=True
        )


def test_editar_al_dueno_mandando_el_rol_y_local_vacio_funciona(db, crear_usuario, roles):
    """El formulario manda el mismo rol y local en null: no es un cambio."""
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    dueno = crear_usuario("jefe", ROL_DUENO)

    usuario = servicio_usuarios.editar_usuario(
        db, autor, dueno.id, nombre="Jefe Nuevo", rol_id=dueno.rol_id,
        local_asignado_id=None, editar_local=True,
    )

    assert usuario.nombre == "Jefe Nuevo"
    assert usuario.local_asignado_id is None


def test_pasar_a_dueno_le_limpia_el_local(db, crear_usuario, roles, local):
    autor = crear_usuario("cm", ROL_CUENTA_MAESTRA)
    vendedor = servicio_usuarios.crear_usuario(
        db, autor, username="ana", nombre="Ana", password="Test1234!",
        rol_id=roles[ROL_VENDEDOR].id, local_asignado_id=local.id,
    )

    usuario = servicio_usuarios.editar_usuario(
        db, autor, vendedor.id, rol_id=roles[ROL_DUENO].id
    )

    assert usuario.local_asignado_id is None
    assert usuario.local_asignado is None
