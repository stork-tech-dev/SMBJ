"""
Canje de gift cards como tipo de cambio: virtual (código + clave), física
(valor fijo) y de plataforma (monto consumido). Código de cambio del canje
y su línea en el arqueo.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core import giftcards as gc_core
from app.core.utils import ahora
from app.models.cambio import EstadoCambio, TipoCambio
from app.models.cliente import PuntoCliente
from app.models.gift_card import EstadoGiftCard, GiftCardClaveFallida
from app.models.turno import PlataformaGiftCard
from app.services import arqueo as servicio_arqueo
from app.services import cambios as servicio_cambios
from app.services import gift_cards as servicio
from app.services import ventas as servicio_ventas
from app.services.roles import NoEncontrado, ReglaDeNegocio
from app.services.turnos import obtener_turno_activo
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
from tests.test_gift_cards import gc_config, vender  # noqa: F401


@pytest.fixture
def con_clave(monkeypatch):
    """Fija la clave que genera la próxima credencial (para poder canjearla)."""
    monkeypatch.setattr(gc_core, "generar_clave", lambda: "482917")
    return "482917"


@pytest.fixture
def anillo(crear_variante, con_stock):
    variante = crear_variante("Anillo", "8000")
    con_stock(variante, 5)
    return variante


def _codigo(gc):
    return gc_core.payload("S", gc.credencial_vigente.codigo)


def _canje(db, autor, local, gc, clave="482917"):
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, TipoCambio.GIFT_CARD_VIRTUAL, local.id,
        codigo_gift_card=_codigo(gc), clave=clave,
    )
    return cambio


def _confirmar(db, autor, cambio, **kw):
    servicio_cambios.confirmar_cambio(db, autor, cambio, **kw)
    db.flush()
    return cambio


# ── Validación ──────────────────────────────────────────────────────────────


def test_clave_incorrecta_registra_el_intento_y_no_traba(db, autor, local, vender, con_clave, anillo):
    gc = vender().gift_card
    with pytest.raises(servicio.ClaveIncorrecta):
        _canje(db, autor, local, gc, clave="000000")
    assert db.execute(select(GiftCardClaveFallida)).scalars().all()
    cambio = _canje(db, autor, local, gc)  # con la buena, sigue sirviendo
    assert cambio.valor_gift_card == Decimal("10000")


def test_cinco_claves_mal_seguidas_hacen_esperar(db, autor, local, vender, con_clave):
    gc = vender().gift_card
    for _ in range(servicio.MAX_CLAVES_FALLIDAS):
        with pytest.raises(servicio.ClaveIncorrecta):
            _canje(db, autor, local, gc, clave="111111")
    with pytest.raises(servicio.DemasiadosIntentos):
        _canje(db, autor, local, gc)


def test_codigo_desconocido_y_de_la_otra_empresa(db, autor, local, vender, con_clave):
    vender()
    with pytest.raises(NoEncontrado):
        servicio_cambios.iniciar_cambio(db, autor, TipoCambio.GIFT_CARD_VIRTUAL, local.id,
                                        codigo_gift_card="GC1:S:ZZZZZZZZ", clave="1")
    with pytest.raises(ReglaDeNegocio, match="Mallorca"):
        servicio_cambios.iniciar_cambio(db, autor, TipoCambio.GIFT_CARD_VIRTUAL, local.id,
                                        codigo_gift_card="GC1:M:ZZZZZZZZ", clave="1")


def test_el_codigo_tipeado_con_prefijo_sirve(db, autor, local, vender, con_clave):
    gc = vender().gift_card
    tipeado = gc_core.formatear_codigo("GCS", gc.credencial_vigente.codigo).lower()
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, TipoCambio.GIFT_CARD_VIRTUAL, local.id, codigo_gift_card=tipeado, clave="482 917")
    assert cambio.gift_card_id == gc.id


def test_anulada_vencida_y_reemplazada(db, autor, local, vender, con_clave):
    gc = vender().gift_card
    gc.fecha_vencimiento = ahora().date()  # sirve todo el día del vencimiento
    db.flush()
    _canje(db, autor, local, gc)
    gc.fecha_vencimiento = ahora().date() - timedelta(days=1)
    db.flush()
    with pytest.raises(ReglaDeNegocio, match="venció"):
        _canje(db, autor, local, gc)

    gc2 = vender(mail="otra@x.com").gift_card
    codigo_viejo = _codigo(gc2)
    servicio.corregir_mail(db, autor, gc2, "bien@x.com")
    with pytest.raises(ReglaDeNegocio, match="reemplazado"):
        servicio_cambios.iniciar_cambio(db, autor, TipoCambio.GIFT_CARD_VIRTUAL, local.id,
                                        codigo_gift_card=codigo_viejo, clave="482917")

    venta3 = vender(mail="tres@x.com")
    servicio_ventas.anular_venta(db, autor, venta3, None)
    with pytest.raises(ReglaDeNegocio, match="anulada"):
        # La credencial anulada no es "reemplazada": se informa el estado.
        servicio.validar_para_canje(
            db, autor, local.id, None,
            gc_core.payload("S", venta3.gift_card.credenciales[0].codigo), "482917")


# ── Canje ───────────────────────────────────────────────────────────────────


def test_canje_virtual_sin_devueltos_con_sobrante(db, autor, local, vender, con_clave, crear_variante, con_stock):
    gc = vender().gift_card
    cambio = _canje(db, autor, local, gc)
    with pytest.raises(ReglaDeNegocio, match="no se devuelven"):
        servicio_cambios.agregar_item_devuelto(db, cambio, crear_variante("Dije", "100").id)
    aro = crear_variante("Aro", "7000")
    con_stock(aro, 1)
    servicio_cambios.agregar_item_nuevo(db, cambio, aro.id)
    calculo = servicio_cambios.calcular_diferencia(db, cambio)
    assert calculo["total_devuelto"] == Decimal("10000")
    assert calculo["sobrante"] == Decimal("3000")
    assert "se pierden" in calculo["mensaje"]

    _confirmar(db, autor, cambio)
    assert cambio.estado == EstadoCambio.CONFIRMADO
    assert cambio.codigo_cambio_nuevo
    db.refresh(gc)
    assert gc.estado == EstadoGiftCard.USADA and gc.cambio_uso_id == cambio.id
    with pytest.raises(ReglaDeNegocio, match="ya se usó"):
        _canje(db, autor, local, gc)


def test_un_solo_uso_aunque_se_confirmen_dos(db, autor, local, vender, con_clave, anillo):
    """El UPDATE condicional: el segundo canje de la misma gift card no pasa."""
    gc = vender().gift_card
    primero = _canje(db, autor, local, gc)
    servicio_cambios.agregar_item_nuevo(db, primero, anillo.id)
    _confirmar(db, autor, primero)
    with pytest.raises(ReglaDeNegocio, match="ya no está disponible"):
        servicio.marcar_usada(db, gc, primero, autor)


def test_un_canje_abandonado_se_cancela_solo(db, autor, local, vender, con_clave):
    gc = vender().gift_card
    abandonado = _canje(db, autor, local, gc)
    nuevo = _canje(db, autor, local, gc)
    assert abandonado.estado == EstadoCambio.CANCELADO
    assert nuevo.estado == EstadoCambio.PENDIENTE


def test_la_diferencia_se_paga_y_no_suma_puntos(db, autor, local, vender, con_clave, crear_variante, con_stock):
    from app.services import clientes as servicio_clientes

    cliente = servicio_clientes.crear_cliente(db, autor, apellido="P", nombre="A", dni="1", email="1@x.com")
    gc = vender(cliente=cliente).gift_card
    antes = db.execute(select(PuntoCliente)).scalars().all()
    caro = crear_variante("Collar", "15000")
    con_stock(caro, 1)
    cambio = _canje(db, autor, local, gc)
    servicio_cambios.agregar_item_nuevo(db, cambio, caro.id)
    _confirmar(db, autor, cambio, medio_pago_diferencia_id=_medio(db, "Efectivo").id)
    assert cambio.diferencia == Decimal("5000")
    assert db.execute(select(PuntoCliente)).scalars().all() == antes


def test_fisica_sin_codigo_toma_el_valor_configurado(db, autor, local, config, anillo):
    with pytest.raises(ReglaDeNegocio, match="Falta cargar"):
        servicio_cambios.iniciar_cambio(db, autor, TipoCambio.GIFT_CARD_FISICA, local.id)
    config.giftcard_fisica_valor = Decimal("12000")
    db.flush()
    cambio, _ = servicio_cambios.iniciar_cambio(db, autor, TipoCambio.GIFT_CARD_FISICA, local.id)
    assert cambio.valor_gift_card == Decimal("12000")
    with pytest.raises(ReglaDeNegocio, match="no lleva código"):
        servicio_cambios.iniciar_cambio(db, autor, TipoCambio.GIFT_CARD_FISICA, local.id,
                                        codigos_cambio=["ABCD"])
    config.giftcard_fisica_habilitada = False
    db.flush()
    with pytest.raises(ReglaDeNegocio, match="deshabilitada"):
        servicio_cambios.iniciar_cambio(db, autor, TipoCambio.GIFT_CARD_FISICA, local.id)


def test_plataforma_registra_plataforma_y_monto(db, autor, local, config, anillo, asegurar_turno):
    asegurar_turno(local.id, autor.id)  # el canje va al turno (línea informativa)
    plataforma = PlataformaGiftCard(nombre="Naranja X", activo=True)
    db.add(plataforma)
    db.flush()
    cambio, _ = servicio_cambios.iniciar_cambio(
        db, autor, TipoCambio.GIFT_CARD_PLATAFORMA, local.id,
        plataforma_id=plataforma.id, monto_consumido=Decimal("8000"))
    assert cambio.plataforma_id == plataforma.id
    assert cambio.valor_gift_card == Decimal("8000")
    servicio_cambios.agregar_item_nuevo(db, cambio, anillo.id)
    _confirmar(db, autor, cambio)
    assert cambio.diferencia == 0 and cambio.codigo_cambio_nuevo


# ── El código del canje es un ticket ────────────────────────────────────────


def test_lo_que_se_llevo_en_el_canje_se_cambia_con_su_codigo(
    db, autor, local, vender, con_clave, anillo, crear_variante, con_stock,
):
    gc = vender().gift_card
    canje = _canje(db, autor, local, gc)
    servicio_cambios.agregar_item_nuevo(db, canje, anillo.id)
    _confirmar(db, autor, canje)

    ticket = servicio_cambios.items_del_ticket(db, canje.codigo_cambio_nuevo)
    assert ticket["origen"] == "cambio"
    assert [i["precio"] for i in ticket["items"]] == [Decimal("8000")]

    with pytest.raises(ReglaDeNegocio, match="común"):
        servicio_cambios.iniciar_cambio(db, autor, TipoCambio.PROMOCION, local.id,
                                        codigos_cambio=[canje.codigo_cambio_nuevo])

    otro = crear_variante("Pulsera", "8000")
    con_stock(otro, 1)
    cambio, _ = servicio_cambios.iniciar_cambio(db, autor, TipoCambio.COMUN, local.id,
                                                codigos_cambio=[canje.codigo_cambio_nuevo])
    item = ticket["items"][0]
    devuelto, _ = servicio_cambios.agregar_item_devuelto(
        db, cambio, item["variante_id"], cambio_item_nuevo_id=item["cambio_item_nuevo_id"])
    assert devuelto.precio_reconocido == Decimal("8000")
    servicio_cambios.agregar_item_nuevo(db, cambio, otro.id)
    _confirmar(db, autor, cambio)
    assert cambio.diferencia == 0

    # Ya devuelto: no se puede devolver otra vez.
    segundo, _ = servicio_cambios.iniciar_cambio(db, autor, TipoCambio.COMUN, local.id,
                                                 codigos_cambio=[canje.codigo_cambio_nuevo])
    with pytest.raises(ReglaDeNegocio):
        servicio_cambios.agregar_item_devuelto(
            db, segundo, item["variante_id"], cambio_item_nuevo_id=item["cambio_item_nuevo_id"])


# ── Arqueo ──────────────────────────────────────────────────────────────────


def _esperado(db, local):
    turno = obtener_turno_activo(local.id, db)
    return servicio_arqueo.calcular_esperado(turno.id, db)


def _linea(esperado, nombre):
    return next((i for i in esperado["items"] if i["medio_nombre"] == nombre), None)


def test_arqueo_venta_por_lo_cobrado_canje_informativo_y_diferencia_en_su_medio(
    db, autor, local, vender, con_clave, crear_variante, con_stock,
):
    efectivo = _medio(db, "Efectivo")
    gc = vender(monto=10000).gift_card
    base = _esperado(db, local)
    assert _linea(base, "Efectivo")["monto_esperado"] == Decimal("10000")
    assert _linea(base, servicio_arqueo.GRUPO_GIFT_CARDS) is None

    caro = crear_variante("Collar", "12000")
    con_stock(caro, 1)
    cambio = _canje(db, autor, local, gc)
    servicio_cambios.agregar_item_nuevo(db, cambio, caro.id)
    _confirmar(db, autor, cambio, medio_pago_diferencia_id=efectivo.id)

    despues = _esperado(db, local)
    assert _linea(despues, "Efectivo")["monto_esperado"] == Decimal("12000")
    canjeadas = _linea(despues, servicio_arqueo.GRUPO_GIFT_CARDS)
    assert canjeadas["monto_esperado"] == Decimal("10000") and canjeadas["es_informativo"]
    assert despues["total_esperado"] == base["total_esperado"] + Decimal("2000")


def test_la_cortesia_no_entra_al_arqueo_hasta_que_se_canjea(db, autor, local, config, con_clave,
                                                            anillo, asegurar_turno):
    asegurar_turno(local.id, autor.id)
    base = _esperado(db, local)
    gc, _ = servicio.emitir_cortesia(db, autor, 8000, "a@b.com", "Sorteo")
    assert _esperado(db, local)["total_esperado"] == base["total_esperado"]
    cambio = _canje(db, autor, local, gc)
    servicio_cambios.agregar_item_nuevo(db, cambio, anillo.id)
    _confirmar(db, autor, cambio)
    despues = _esperado(db, local)
    assert despues["total_esperado"] == base["total_esperado"]
    assert _linea(despues, servicio_arqueo.GRUPO_GIFT_CARDS)["monto_esperado"] == Decimal("8000")


# ── API ─────────────────────────────────────────────────────────────────────


def test_api_canje_errores(client, db, autor, local, dispositivo, vender, con_clave):
    gc = vender().gift_card
    db.commit()
    client.cookies.set("device_uuid", str(dispositivo.uuid))
    client.post("/api/v1/auth/login", json={"username": "admin", "password": "Test1234!"})

    base = {"tipo": "gift_card_virtual", "punto_de_venta_id": local.id}
    assert client.post("/api/v1/cambios", json={**base, "codigo_gift_card": "GC1:S:ZZZZZZZZ",
                                                 "clave": "1"}).status_code == 404
    resp = client.post("/api/v1/cambios", json={**base, "codigo_gift_card": _codigo(gc), "clave": "999999"})
    assert resp.status_code == 403
    # El intento quedó aunque la respuesta fue un error.
    assert db.execute(select(GiftCardClaveFallida)).scalars().first() is not None
    resp = client.post("/api/v1/cambios", json={**base, "codigo_gift_card": _codigo(gc), "clave": "482917"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["valor_gift_card"] == "10000.00"
    assert resp.json()["gift_card_vencimiento"]

    interpretado = client.post("/api/v1/gift-cards/interpretar",
                               json={"lectura": "https://soleilbijouterie.com/sucursales"}).json()
    assert interpretado == {"tipo": "url", "valido": False, "mensaje": "Esto no es una gift card."}
    assert client.post("/api/v1/gift-cards/interpretar",
                       json={"lectura": _codigo(gc)}).json()["valido"] is True

    opciones = client.get("/api/v1/cambios/opciones-gift-card").json()
    assert opciones["virtual"] is True and opciones["fisica"]["habilitada"] is True
