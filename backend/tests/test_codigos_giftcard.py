"""Funciones puras de las gift cards: código, clave, lectura del escáner, vencimiento."""

from datetime import date

import pytest

from app.core import giftcards as gc
from app.core.codigos import armar_codigo_completo, digito_verificador
from app.core.utils import enmascarar_email


def test_codigo_tiene_8_caracteres_del_alfabeto():
    for _ in range(200):
        codigo = gc.generar_codigo()
        assert len(codigo) == 8
        assert set(codigo) <= set(gc.ALFABETO_CODIGO)
    assert not set("0O1I") & set(gc.ALFABETO_CODIGO)


def test_formatos():
    assert gc.formatear_codigo("GCS", "4TR82MWA") == "GCS 4TR8 2MWA"
    assert gc.payload("S", "4TR82MWA") == "GC1:S:4TR82MWA"
    assert gc.formatear_clave("482917") == "482 917"
    clave = gc.generar_clave()
    assert len(clave) == 6 and clave.isdigit()


@pytest.mark.parametrize("texto, esperado", [
    ("gcs 4tr8-2mwa", ("S", "4TR82MWA")),
    ("GCM4TR82MWA", ("M", "4TR82MWA")),
    ("4TR8 2MWA", (None, "4TR82MWA")),
    ("4TR82MW", None),
    ("4TR82MW0", None),
])
def test_normalizar_codigo_tipeado(texto, esperado):
    assert gc.normalizar_codigo_tipeado(texto) == esperado


def test_interpretar_lectura_en_orden():
    assert gc.interpretar_lectura("GC1:S:4TR82MWA") == {"tipo": "gift_card", "letra": "S", "codigo": "4TR82MWA"}
    assert gc.interpretar_lectura("GC1:X:4TR82MWA")["tipo"] == "desconocido"
    assert gc.interpretar_lectura("GC1:S:corto")["tipo"] == "desconocido"
    assert gc.interpretar_lectura("https://soleilbijouterie.com/sucursales")["tipo"] == "url"
    assert gc.interpretar_lectura("GCM 4TR8 2MWA")["letra"] == "M"
    assert gc.interpretar_lectura("???")["tipo"] == "desconocido"


def test_una_etiqueta_de_producto_nunca_es_gift_card():
    """`SAB123R` + verificador: lleva un 1, fuera del alfabeto de gift cards."""
    etiqueta = armar_codigo_completo("S", "AB123", "R")
    etiqueta += digito_verificador(etiqueta)
    assert gc.interpretar_lectura(etiqueta) == {"tipo": "producto"}


def test_un_payload_gc1_nunca_es_producto():
    assert gc.interpretar_lectura("GC1:S:4TR82MWA")["tipo"] == "gift_card"


def test_codigo_sin_prefijo_que_tambien_es_etiqueta_valida_se_marca():
    # 7 caracteres del alfabeto + su verificador, si el verificador también es del alfabeto.
    for cuerpo in ("AAB2RPQ", "SAB234R", "ZZZ9TUV", "HJKM234", "QRST567"):
        v = digito_verificador(cuerpo)
        if v in gc.ALFABETO_CODIGO:
            lectura = gc.interpretar_lectura(cuerpo + v)
            assert lectura["tipo"] == "gift_card" and lectura.get("tambien_producto")
            return
    pytest.skip("ningún cuerpo de prueba dio un verificador del alfabeto")


@pytest.mark.parametrize("emision, meses, vence", [
    (date(2026, 11, 25), 12, date(2027, 11, 25)),
    (date(2028, 2, 29), 12, date(2029, 2, 28)),
    (date(2027, 1, 31), 1, date(2027, 2, 28)),
    (date(2026, 12, 14), 12, date(2027, 12, 14)),
])
def test_calcular_vencimiento(emision, meses, vence):
    assert gc.calcular_vencimiento(emision, meses) == vence


@pytest.mark.parametrize("mail, enmascarado", [
    ("maria@gmail.com", "ma***@gmail.com"),
    ("jo@x.com", "j***@x.com"),
    ("a@x.com", "a***@x.com"),
])
def test_enmascarar_email(mail, enmascarado):
    assert enmascarar_email(mail) == enmascarado


def test_cifrado_de_la_clave(monkeypatch):
    from cryptography.fernet import Fernet

    from config import settings

    monkeypatch.setattr(settings, "GIFTCARD_CLAVE_KEY", Fernet.generate_key().decode())
    cifrada = gc.cifrar_clave("482917")
    assert cifrada != "482917"
    assert gc.descifrar_clave(cifrada) == "482917"


def test_sin_clave_configurada_no_cifra(monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "GIFTCARD_CLAVE_KEY", None)
    with pytest.raises(gc.ClaveNoConfigurada):
        gc.cifrar_clave("1")
