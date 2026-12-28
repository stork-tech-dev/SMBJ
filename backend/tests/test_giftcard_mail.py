"""Mail de la gift card: envío, reintentos, webhook de entregas y rebotes, PDF."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core import email as core_email
from app.core import giftcards as gc_core
from app.core.permisos import ROL_SUPERVISOR
from app.core.templates import templates
from app.models.gift_card import EstadoEnvioMail
from app.models.turno import Notificacion, TipoNotificacion
from app.reports.giftcard_pdf import generar_pdf_giftcard, terminos
from app.services import gift_cards as servicio
from app.services import giftcard_mail
from tests.test_arqueo import (  # noqa: F401
    LIBRE,
    autor,
    catalogo,
    con_stock,
    config,
    crear_variante,
    dispositivo,
    local,
)
from tests.test_gift_cards import gc_config, supervisora, vender  # noqa: F401


def _envio(gc):
    return gc.envios[-1]


def test_enviar_al_log_queda_enviado(db, vender):
    gc = vender().gift_card
    envio = giftcard_mail.enviar_en(db, _envio(gc).id)
    assert envio.estado == EstadoEnvioMail.ENVIADO
    assert envio.intentos == 1 and envio.enviado_en is not None
    # Un envío ya enviado no se vuelve a mandar.
    assert giftcard_mail.enviar_en(db, envio.id).intentos == 1


def test_el_mail_lleva_el_pdf_adjunto(db, vender, monkeypatch):
    enviados = []

    def _falso(destinatario, asunto, html, texto, adjuntos, nombre, remitente=None):
        enviados.append(SimpleNamespace(destinatario=destinatario, asunto=asunto, adjuntos=adjuntos))
        return "msg-1"

    monkeypatch.setattr(giftcard_mail, "enviar_transaccional", _falso)
    gc = vender().gift_card
    envio = giftcard_mail.enviar_en(db, _envio(gc).id)
    assert envio.proveedor_message_id == "msg-1"
    (mail,) = enviados
    assert mail.destinatario == "maria@gmail.com"
    assert mail.asunto == "Tu gift card de Soleil Bijouterie"
    (adjunto,) = mail.adjuntos
    assert adjunto.nombre == f"giftcard-GCS-{gc.credencial_vigente.codigo[-4:]}.pdf"
    assert adjunto.contenido.startswith(b"%PDF")


def test_cinco_errores_notifican(db, autor, vender, monkeypatch):
    def _falla(*a, **k):
        raise core_email.ErrorDeEnvio("rechazado")

    monkeypatch.setattr(giftcard_mail, "enviar_transaccional", _falla)
    gc = vender().gift_card
    envio = _envio(gc)
    for _ in range(giftcard_mail.MAX_INTENTOS):
        giftcard_mail.enviar_en(db, envio.id)
    assert envio.estado == EstadoEnvioMail.ERROR and envio.intentos == 5
    avisos = db.execute(select(Notificacion).where(Notificacion.tipo == TipoNotificacion.MAIL_ERROR)).scalars().all()
    assert {a.usuario_id for a in avisos} >= {autor.id}
    assert avisos[0].metadata_["url"] == f"/gift-cards?id={gc.id}"


def test_reintento_toma_los_viejos(db, vender):
    from datetime import timedelta

    gc = vender().gift_card
    envio = _envio(gc)
    assert envio.id not in giftcard_mail.pendientes_de_reintento(db)
    envio.actualizado_en -= timedelta(minutes=5)
    db.flush()
    assert envio.id in giftcard_mail.pendientes_de_reintento(db)


# ── Webhook ─────────────────────────────────────────────────────────────────


@pytest.fixture
def webhook(monkeypatch, client):
    """El webhook con el secreto en su header, como lo manda Postmark."""
    from config import settings

    monkeypatch.setattr(settings, "EMAIL_WEBHOOK_TOKEN", "secreto")
    client.headers["X-Webhook-Token"] = "secreto"
    return "/api/v1/webhooks/email"


def test_webhook_con_token_mal_no_existe(client, webhook):
    client.headers["X-Webhook-Token"] = "otro"
    assert client.post(webhook, json={}).status_code == 404


def test_webhook_no_acepta_el_token_en_la_url(client, webhook):
    """En la URL quedaría en los logs: solo vale el header."""
    del client.headers["X-Webhook-Token"]
    assert client.post(f"{webhook}?token=secreto", json={}).status_code == 404


def test_rebote_marca_y_avisa_a_vendedora_supervisoras_y_maestra(client, db, autor, supervisora, vender, webhook):
    gc = vender().gift_card
    envio = _envio(gc)
    envio.proveedor_message_id = "abc-123"
    db.commit()

    resp = client.post(webhook, json={"RecordType": "Bounce", "MessageID": "abc-123",
                                      "Description": "Mailbox not found"})
    assert resp.status_code == 200
    db.refresh(envio)
    assert envio.estado == EstadoEnvioMail.REBOTADO
    avisos = db.execute(select(Notificacion).where(Notificacion.tipo == TipoNotificacion.MAIL_REBOTADO)).scalars().all()
    assert {a.usuario_id for a in avisos} == {autor.id, supervisora.id}
    assert "ma***@gmail.com" in avisos[0].titulo


def test_rebote_de_una_cortesia_avisa_solo_a_la_maestra(client, db, autor, supervisora, config, webhook):
    gc, envio = servicio.emitir_cortesia(db, autor, 5000, "regalo@x.com", "Sorteo")
    envio.proveedor_message_id = "cortesia-1"
    db.commit()
    client.post(webhook, json={"RecordType": "SpamComplaint", "MessageID": "cortesia-1"})
    avisos = db.execute(select(Notificacion).where(Notificacion.tipo == TipoNotificacion.MAIL_REBOTADO)).scalars().all()
    assert {a.usuario_id for a in avisos} == {autor.id}


def test_entrega_marca_entregado(client, db, vender, webhook):
    envio = _envio(vender().gift_card)
    envio.proveedor_message_id = "ok-1"
    db.commit()
    assert client.post(webhook, json={"RecordType": "Delivery", "MessageID": "ok-1"}).json()["mensaje"] == "procesado"
    db.refresh(envio)
    assert envio.estado == EstadoEnvioMail.ENTREGADO
    assert client.post(webhook, json={"RecordType": "Delivery", "MessageID": "nada"}).json()["mensaje"] == "ignorado"


# ── PDF ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("letra", ["S", "M"])
def test_pdf_de_dos_paginas(db, vender, letra):
    gc = vender().gift_card
    credencial = gc.credencial_vigente
    pdf = generar_pdf_giftcard(letra, gc, credencial, "482917")
    assert pdf.startswith(b"%PDF")

    # Las páginas, del documento ya maquetado (el PDF va comprimido).
    from weasyprint import CSS, HTML

    from app.reports.pdf import _PALETA

    marca = gc_core.marca(letra)
    html = templates.get_template(marca.plantilla).render(
        marca=marca, letra_empresa=letra, gc=gc, codigo="GCS 4TR8 2MWA", clave="482 917",
        datamatrix="<svg></svg>", qr="<svg></svg>", terminos=terminos(marca),
    )
    documento = HTML(string=html).render(stylesheets=[CSS(filename=str(_PALETA))])
    assert len(documento.pages) == 2


def test_la_plantilla_lleva_valor_codigo_clave_y_terminos(db, vender):
    gc = vender(monto=35000).gift_card
    marca = gc_core.marca("S")
    html = templates.get_template(marca.plantilla).render(
        marca=marca, letra_empresa="S", gc=gc, codigo="GCS 4TR8 2MWA", clave="482 917",
        datamatrix="<svg></svg>", qr="<svg></svg>", terminos=terminos(marca),
    )
    assert "$ 35.000" in html
    assert "GCS 4TR8 2MWA" in html and "482 917" in html
    assert "Aceptación." in html and "MUESTRA" not in html
    assert len(terminos(marca)) == 12


def test_el_datamatrix_lleva_el_payload():
    from ppf.datamatrix import DataMatrix

    from app.core.codigos import grilla_datamatrix, svg_datamatrix

    contenido = gc_core.payload("S", "4TR82MWA")
    assert grilla_datamatrix(contenido) == DataMatrix(contenido).matrix
    svg = svg_datamatrix(contenido, 1.5, margen_modulos=2)
    assert svg.startswith("<svg") and 'fill="#fff"' in svg
