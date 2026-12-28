"""
Gift cards virtuales: venta, puntos, regalo de la empresa y administración.

Los fixtures de acá (`gc_config`, `vender`, `supervisora`, `vendedora`) los
reusan los otros tests de gift cards.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from app.core.permisos import ROL_SUPERVISOR, ROL_VENDEDOR, Modulo, Recurso
from app.core.utils import ahora
from app.models.cliente import PuntoCliente, TipoPunto
from app.models.gift_card import (
    EstadoEnvioMail,
    EstadoGiftCard,
    GiftCard,
    GiftCardCredencial,
    MotivoEnvioMail,
    OrigenGiftCard,
)
from app.models.stock import MovimientoStock
from app.models.venta import EstadoVenta
from app.services import descuentos as servicio_descuentos
from app.services import gift_cards as servicio
from app.services import giftcard_mail
from app.services import ventas as servicio_ventas
from app.services.roles import ReglaDeNegocio
from tests.test_arqueo import (  # noqa: F401
    LIBRE,
    _medio,
    autor,
    catalogo,
    con_stock,
    config,
    crear_variante,
    dispositivo,
    local,
)


@pytest.fixture(autouse=True)
def gc_config(monkeypatch, db):
    """Clave de cifrado de prueba y el mail al log; el envío, con la sesión del test."""
    from cryptography.fernet import Fernet

    from config import settings

    monkeypatch.setattr(settings, "GIFTCARD_CLAVE_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "EMAIL_PROVEEDOR", "log")
    monkeypatch.setattr(giftcard_mail, "enviar", lambda envio_id, *_: giftcard_mail.enviar_en(db, envio_id))


@pytest.fixture
def supervisora(crear_usuario, roles, dar_permiso):
    """Con los permisos del seed: Ventas ver, crear y editar, y administrar gift cards (0069)."""
    dar_permiso(rol_id=roles[ROL_SUPERVISOR].id, modulo=Modulo.VENTAS,
                ver=True, crear=True, editar=True)
    dar_permiso(rol_id=roles[ROL_SUPERVISOR].id, modulo=Modulo.VENTAS,
                recurso=Recurso.GIFTCARD_ADMINISTRAR, editar=True)
    return crear_usuario("super", ROL_SUPERVISOR)


@pytest.fixture
def vendedora(crear_usuario, roles, dar_permiso):
    """Con los permisos del seed: Ventas ver y crear (no editar)."""
    dar_permiso(rol_id=roles[ROL_VENDEDOR].id, modulo=Modulo.VENTAS, ver=True, crear=True)
    return crear_usuario("vende", ROL_VENDEDOR)


@pytest.fixture
def vender(db, autor, dispositivo, config, asegurar_turno):
    """Fábrica: vende y confirma una gift card. Devuelve la venta."""
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)

    def _vender(monto=10000, mail="Maria@Gmail.com", cliente=None, motivo=None,
                porcentaje=None, confirmar=True, quien=None):
        quien = quien or autor
        venta = servicio.iniciar_venta_gift_card(db, quien, dispositivo, LIBRE, monto, mail)
        if cliente is not None:
            servicio_ventas.asociar_cliente(db, quien, venta, cliente.id)
        if motivo is not None:
            servicio.aplicar_descuento_gift_card(db, quien, venta, motivo.id, porcentaje)
        if confirmar:
            efectivo = _medio(db, "Efectivo")
            servicio_ventas.registrar_pagos(
                db, quien, venta,
                [{"medio_de_pago_id": efectivo.id, "monto": servicio_ventas.cobrable(venta)}],
            )
            servicio_ventas.confirmar_venta(db, quien, venta, LIBRE)
        db.flush()
        db.refresh(venta)
        return venta

    return _vender


def _motivo(db, autor, nombre="Promo gift card"):
    return servicio_descuentos.crear_motivo(db, autor, nombre=nombre)


def _cliente(db, autor, dni="30111222"):
    from app.services import clientes as servicio_clientes

    return servicio_clientes.crear_cliente(
        db, autor, apellido="Pérez", nombre="Ana", email=f"{dni}@prueba.com", dni=dni
    )


# ── Venta ───────────────────────────────────────────────────────────────────


def test_descuento_baja_lo_cobrado_y_no_el_valor(db, autor, vender):
    venta = vender(motivo=_motivo(db, autor), porcentaje=Decimal("10"), confirmar=False)
    gc = venta.gift_card
    assert gc.valor == Decimal("10000")
    assert gc.precio_final == Decimal("9000")
    assert venta.subtotal == Decimal("10000")
    assert venta.descuento_total == Decimal("1000")
    assert servicio_ventas.cobrable(venta) == Decimal("9000")


def test_el_mail_se_normaliza_y_el_monto_es_entero(db, autor, dispositivo, vender):
    venta = vender(confirmar=False)
    assert venta.gift_card.mail_comprador == "maria@gmail.com"
    with pytest.raises(ReglaDeNegocio):
        servicio.editar_venta_gift_card(db, autor, venta, "10.5", "a@b.com")
    with pytest.raises(ReglaDeNegocio, match="mail"):
        servicio.editar_venta_gift_card(db, autor, venta, 5000, "sin-arroba")


def test_montos_minimo_y_maximo_de_la_configuracion(db, autor, config, vender):
    config.giftcard_monto_minimo = 5000
    config.giftcard_monto_maximo = 50000
    db.flush()
    with pytest.raises(ReglaDeNegocio, match="mínimo"):
        vender(monto=4000)
    with pytest.raises(ReglaDeNegocio, match="máximo"):
        vender(monto=60000)
    assert vender(monto=5000).gift_card.valor == Decimal("5000")


def test_una_venta_en_curso_bloquea_la_otra(db, autor, dispositivo, vender, crear_variante, con_stock):
    variante = crear_variante("Anillo", "1000")
    con_stock(variante, 2)
    venta = servicio_ventas.iniciar_venta(db, autor, dispositivo, LIBRE)
    servicio_ventas.agregar_item(db, autor, venta, variante_id=variante.id)
    with pytest.raises(ReglaDeNegocio, match="sin concluir"):
        vender(confirmar=False)
    servicio_ventas.descartar_venta(db, autor, venta)

    vender(confirmar=False)
    with pytest.raises(ReglaDeNegocio, match="sin concluir"):
        servicio_ventas.iniciar_con_producto(db, autor, dispositivo, LIBRE, variante_id=variante.id)


def test_descartar_la_venta_se_lleva_la_gift_card_pendiente(db, autor, vender):
    venta = vender(confirmar=False)
    gc_id = venta.gift_card.id
    servicio_ventas.descartar_venta(db, autor, venta)
    assert db.get(GiftCard, gc_id) is None


def test_confirmar_activa_fija_fechas_y_deja_el_envio(db, autor, vender):
    venta = vender()
    gc = venta.gift_card
    hoy = ahora().date()
    assert venta.estado == EstadoVenta.CONFIRMADA
    assert gc.estado == EstadoGiftCard.ACTIVA
    assert gc.fecha_emision == hoy
    assert gc.fecha_vencimiento == date(hoy.year + 1, hoy.month, hoy.day) or hoy.month == 2
    vigentes = [c for c in gc.credenciales if c.vigente]
    assert len(vigentes) == 1
    assert len(gc.envios) == 1 and gc.envios[0].motivo == MotivoEnvioMail.VENTA
    # Sin movimientos de stock.
    assert db.execute(
        select(MovimientoStock).where(MovimientoStock.referencia_venta_id == venta.id)
    ).first() is None


def test_el_plazo_de_la_configuracion_cuenta_en_meses(db, autor, config, vender):
    config.giftcard_meses_vencimiento = 6
    db.flush()
    gc = vender().gift_card
    from app.core.giftcards import calcular_vencimiento

    assert gc.fecha_vencimiento == calcular_vencimiento(gc.fecha_emision, 6)


def test_la_venta_con_cliente_suma_puntos_sobre_lo_cobrado_y_anular_los_revierte(
    db, autor, vender,
):
    cliente = _cliente(db, autor)
    venta = vender(monto=20000, cliente=cliente, motivo=_motivo(db, autor), porcentaje=Decimal("10"))
    # 18.000 cobrados / 1.000 por punto
    assert venta.puntos_acumulados == 18

    servicio_ventas.anular_venta(db, autor, venta, "Se arrepintió")
    movimientos = db.execute(
        select(PuntoCliente).where(PuntoCliente.cliente_id == cliente.id).order_by(PuntoCliente.id)
    ).scalars().all()
    assert [(m.tipo, m.cantidad) for m in movimientos] == [
        (TipoPunto.ACUMULACION, 18), (TipoPunto.AJUSTE, -18),
    ]
    assert venta.gift_card.estado == EstadoGiftCard.ANULADA
    assert not any(c.vigente for c in venta.gift_card.credenciales)


def test_sin_cliente_no_suma_puntos(vender):
    assert vender().puntos_acumulados == 0


def test_el_valor_no_cambia_una_vez_activa(db, vender):
    gc = vender().gift_card
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(GiftCard.__table__.update().where(GiftCard.id == gc.id).values(valor=1))


def test_un_estado_final_no_cambia(db, autor, vender):
    venta = vender()
    servicio_ventas.anular_venta(db, autor, venta, None)
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(GiftCard.__table__.update()
                       .where(GiftCard.id == venta.gift_card.id).values(estado="activa"))


# ── Regalo de la empresa ────────────────────────────────────────────────────


def test_cortesia_solo_la_emite_la_cuenta_maestra(db, supervisora, config):
    with pytest.raises(servicio.SinPermiso):
        servicio.emitir_cortesia(db, supervisora, 10000, "a@b.com", "Sorteo")


def test_cortesia_pide_motivo(db, autor, config):
    with pytest.raises(ReglaDeNegocio, match="motivo"):
        servicio.emitir_cortesia(db, autor, 10000, "a@b.com", " x ")


def test_cortesia_nace_activa_sin_venta_ni_cobro(db, autor, config):
    gc, envio = servicio.emitir_cortesia(db, autor, 15000, "Regalo@X.com", "Sorteo Día de la Madre")
    assert gc.origen == OrigenGiftCard.CORTESIA
    assert gc.estado == EstadoGiftCard.ACTIVA
    assert gc.venta_id is None and gc.punto_de_venta_id is None
    assert gc.precio_final == 0
    assert gc.credencial_vigente is not None
    assert envio.motivo == MotivoEnvioMail.CORTESIA
    assert envio.mail_destino == "regalo@x.com"


def test_el_check_rechaza_una_cortesia_con_local(db, autor, config, local):
    gc, _ = servicio.emitir_cortesia(db, autor, 15000, "a@b.com", "Sorteo")
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.execute(GiftCard.__table__.update()
                       .where(GiftCard.id == gc.id).values(punto_de_venta_id=local.id))


def test_anular_una_cortesia_es_solo_de_la_cuenta_maestra(db, autor, supervisora, config):
    gc, _ = servicio.emitir_cortesia(db, autor, 15000, "a@b.com", "Sorteo")
    with pytest.raises(servicio.SinPermiso, match="Cuenta Maestra"):
        servicio.anular(db, supervisora, gc, "no")
    servicio.anular(db, autor, gc, "Error de carga")
    assert gc.estado == EstadoGiftCard.ANULADA


# ── Administración ──────────────────────────────────────────────────────────


def test_la_vendedora_no_administra(db, vendedora, vender):
    gc = vender().gift_card
    for accion in (
        lambda: servicio.anular(db, vendedora, gc, None),
        lambda: servicio.corregir_mail(db, vendedora, gc, "otro@x.com"),
        lambda: servicio.reenviar(db, vendedora, gc),
    ):
        with pytest.raises(servicio.SinPermiso):
            accion()


def test_la_supervisora_anula_la_venta(db, supervisora, vender):
    venta = vender()
    servicio.anular(db, supervisora, venta.gift_card, "Pidió la devolución")
    assert venta.estado == EstadoVenta.ANULADA
    assert venta.gift_card.estado == EstadoGiftCard.ANULADA


def test_corregir_el_mail_invalida_el_pdf_anterior(db, autor, vender):
    gc = vender().gift_card
    anterior = gc.credencial_vigente
    envio = servicio.corregir_mail(db, autor, gc, "Bien@Gmail.com")
    db.refresh(gc)
    assert not anterior.vigente and anterior.motivo_baja == "correccion_mail"
    nueva = gc.credencial_vigente
    assert nueva.id != anterior.id and nueva.codigo != anterior.codigo
    assert gc.mail_comprador == "bien@gmail.com"
    assert envio.motivo == MotivoEnvioMail.CORRECCION_MAIL and envio.credencial_id == nueva.id
    with pytest.raises(ReglaDeNegocio, match="mismo mail"):
        servicio.corregir_mail(db, autor, gc, "bien@gmail.com")


def test_reenviar_usa_la_misma_credencial(db, autor, vender):
    gc = vender().gift_card
    envio = servicio.reenviar(db, autor, gc)
    assert envio.credencial_id == gc.credencial_vigente.id
    assert envio.motivo == MotivoEnvioMail.REENVIO
    assert db.execute(select(GiftCardCredencial).where(GiftCardCredencial.gift_card_id == gc.id)).scalars().all() == [gc.credencial_vigente]


def test_nunca_hay_dos_credenciales_vigentes(db, autor, vender):
    gc = vender().gift_card
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.add(GiftCardCredencial(
                gift_card_id=gc.id, codigo="ZZZZZZZZ", clave_hash="x", clave_cifrada="x",
                vigente=True, mail_destino="a@b.com",
            ))
            db.flush()


# ── API ─────────────────────────────────────────────────────────────────────


def _login(client, dispositivo=None, usuario="admin"):
    if dispositivo is not None:
        client.cookies.set("device_uuid", str(dispositivo.uuid))
    resp = client.post("/api/v1/auth/login", json={"username": usuario, "password": "Test1234!"})
    assert resp.status_code == 200, resp.text


def test_api_venta_completa_sin_codigo_ni_clave(client, db, autor, dispositivo, config, asegurar_turno):
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    db.commit()
    _login(client, dispositivo)

    resp = client.post("/api/v1/ventas/gift-card", json={"monto": 25000, "mail": "maria@gmail.com"})
    assert resp.status_code == 201, resp.text
    venta = resp.json()
    assert venta["tipo"] == "gift_card"
    assert venta["gift_card"]["mail"] == "maria@gmail.com"
    assert venta["a_cobrar"] == "25000.00"

    efectivo = _medio(db, "Efectivo")
    resp = client.post(f"/api/v1/ventas/{venta['id']}/pagos",
                       json={"pagos": [{"medio_de_pago_id": efectivo.id, "monto": "25000"}]})
    assert resp.status_code == 200, resp.text
    resp = client.post(f"/api/v1/ventas/{venta['id']}/confirmar")
    assert resp.status_code == 200, resp.text
    confirmada = resp.json()
    assert confirmada["gift_card"]["estado"] == "activa"
    assert confirmada["gift_card"]["mail"] == "ma***@gmail.com"

    gc = db.execute(select(GiftCard).where(GiftCard.venta_id == venta["id"])).scalar_one()
    codigo = gc.credencial_vigente.codigo
    assert codigo not in resp.text
    # El mail salió (al log) después del commit.
    db.refresh(gc)
    assert gc.envios[0].estado == EstadoEnvioMail.ENVIADO

    listado = client.get("/api/v1/gift-cards").json()
    assert listado["total"] == 1
    assert codigo not in str(listado)
    assert listado["resultados"][0]["codigo_ultimos"] == codigo[-4:]  # admin


def test_api_quien_no_administra_ve_el_mail_enmascarado(
    client, db, crear_usuario, roles, dar_permiso, vender, dispositivo,
):
    """
    Alguien de escritorio con Ventas ver que no administra gift cards (el
    listado no es del celular: la vendedora no llega, ver test_permisos).
    """
    from app.core.permisos import ROL_AUDITOR

    dar_permiso(rol_id=roles[ROL_AUDITOR].id, modulo=Modulo.VENTAS, ver=True)
    crear_usuario("audi", ROL_AUDITOR)
    vender()
    db.commit()
    _login(client, usuario="audi")
    fila = client.get("/api/v1/gift-cards").json()["resultados"][0]
    assert fila["mail"] == "ma***@gmail.com"
    assert fila["codigo_ultimos"] is None
    assert client.post(f"/api/v1/gift-cards/{fila['id']}/reenviar").status_code == 403

    # Con el mail enmascarado, el filtro busca el mail completo: una parte no
    # sirve para adivinar mails ajenos.
    assert client.get("/api/v1/gift-cards?mail=maria").json()["total"] == 0
    assert client.get("/api/v1/gift-cards?mail=Maria@Gmail.com").json()["total"] == 1
    envios = client.get(f"/api/v1/gift-cards/{fila['id']}").json()["envios"]
    assert all(e["ultimo_error"] is None for e in envios)


def test_mails_repetidos_enmascarado_para_quien_no_administra(db, autor, config, vender):
    from app.services import reportes_gift_cards

    vender()
    vender()
    hoy = ahora().date()
    assert reportes_gift_cards.mails_repetidos(db, hoy, hoy)["filas"][0]["mail"] == "ma***@gmail.com"
    assert reportes_gift_cards.mails_repetidos(db, hoy, hoy, enmascarar=False)["filas"][0]["mail"] == "maria@gmail.com"


def test_api_cortesia_y_configuracion(client, db, autor, config):
    db.commit()
    _login(client)
    resp = client.post("/api/v1/gift-cards/cortesia",
                       json={"monto": 10000, "mail": "regalo@x.com", "motivo": "Sorteo"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["origen"] == "cortesia"

    resp = client.put("/api/v1/configuracion/gift-cards", json={
        "meses_vencimiento": 6, "monto_minimo": 1000, "monto_maximo": None,
        "fisica_habilitada": True, "fisica_valor": "15000", "plataforma_habilitada": False,
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["meses_vencimiento"] == 6
    assert client.get("/api/v1/configuracion/gift-cards").json()["fisica_valor"] == "15000.00"


def test_sin_clave_de_cifrado_la_venta_no_arranca(client, db, autor, dispositivo, config,
                                                 asegurar_turno, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "GIFTCARD_CLAVE_KEY", None)
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    db.commit()
    _login(client, dispositivo)
    resp = client.post("/api/v1/ventas/gift-card", json={"monto": 1000, "mail": "a@b.com"})
    assert resp.status_code == 503


# ── Pantallas y reportes ────────────────────────────────────────────────────


def test_pantallas_de_escritorio(client, db, autor, config, vender):
    vender()
    db.commit()
    _login(client)
    for url, texto in (
        ("/gift-cards", "Emitir gift card de regalo"),
        ("/configuracion-gift-cards", "Gift card física"),
        ("/reportes/gift-cards", "Gift cards emitidas"),
        ("/reportes/gift-cards/movimientos", "reporteGiftCards"),
        ("/reportes/gift-cards/pendientes", "Vencen en"),
        ("/reportes/gift-cards/claves-fallidas", "Fecha y hora"),
        ("/reportes/gift-cards/mails-repetidos", "Valor total"),
        ("/reportes", "Reportes de Gift Cards"),
        ("/configuracion", "/configuracion-gift-cards"),
        ("/reportes/ventas", "/gift-cards"),
    ):
        resp = client.get(url)
        assert resp.status_code == 200, (url, resp.status_code)
        assert texto in resp.text, url


def test_pantallas_del_celular(client, db, autor, dispositivo, config, asegurar_turno):
    asegurar_turno(dispositivo.punto_de_venta_id, autor.id)
    db.commit()
    _login(client, dispositivo)
    assert "ventaGiftCard()" in client.get("/ventas/gift-card").text
    assert "/ventas/gift-card" in client.get("/ventas").text
    tipo = client.get("/cambios/nuevo").text
    assert "gift_card_virtual" in tipo and "leerGiftCard" in tipo


def test_api_reportes(client, db, autor, config, vender):
    from tests.test_arqueo import _medio  # noqa: F401

    vender(mail="repe@x.com")
    vender(mail="repe@x.com")
    servicio.emitir_cortesia(db, autor, 5000, "repe@x.com", "Sorteo")
    db.commit()
    _login(client)

    emitidas = client.get("/api/v1/reportes/gift-cards/movimientos").json()
    assert len(emitidas["filas"]) == 3
    assert emitidas["total_valor"] == "25000.00" and emitidas["total_cobrado"] == "20000.00"
    assert {s["origen"] for s in emitidas["por_origen"]} == {"venta", "cortesia"}

    pendientes = client.get("/api/v1/reportes/gift-cards/pendientes").json()
    assert pendientes["cantidad"] == 3 and pendientes["total"] == "25000.00"

    repetidos = client.get("/api/v1/reportes/gift-cards/mails-repetidos").json()
    assert repetidos["filas"][0]["mail"] == "repe@x.com" and repetidos["filas"][0]["cantidad"] == 3

    assert client.get("/api/v1/reportes/gift-cards/claves-fallidas").json()["total"] == 0
    for slug in ("movimientos", "pendientes", "claves-fallidas", "mails-repetidos"):
        resp = client.get(f"/api/v1/reportes/gift-cards/{slug}/exportar")
        assert resp.status_code == 200, slug
        assert resp.content[:2] == b"PK"
