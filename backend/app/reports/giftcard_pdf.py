"""
PDF de la gift card virtual (A4, 2 páginas): la tarjeta y los términos.

Se arma en el momento de cada envío y **no se guarda en disco**: lleva la
clave en claro. Al reenviar se regenera el mismo PDF con la clave descifrada
de la credencial.
"""

import segno

from app.core import giftcards as gc_core
from app.core.codigos import svg_datamatrix
from app.models.gift_card import GiftCard, GiftCardCredencial
from app.reports.pdf import imprimir

# ~3 cm de lado: 0,75 mm por módulo para los 16×16 de `GC1:S:XXXXXXXX` + zona de silencio.
MODULO_DATAMATRIX_MM = 1.5
MARGEN_DATAMATRIX = 2


def terminos(marca: gc_core.Marca) -> list[tuple[str, str]]:
    """Los 12 términos y condiciones (versión `TYC_VERSION`)."""
    m = marca.nombre
    return [
        ("Qué es.", f"Es un vale de compra al portador emitido por {m}, por el monto que figura "
         "en la tarjeta. Vale el monto registrado en nuestro sistema al momento de la emisión: "
         "si este PDF fue modificado, rige lo registrado."),
        ("Dónde se usa.", f"En los locales y en la tienda online de {m}, en la República "
         f"Argentina. Los locales están en {marca.url_sucursales}."),
        ("Cómo se usa.", "Se presenta este PDF, en el celular o impreso, y se dice la clave. "
         "Sin la clave no se puede usar."),
        ("Un solo uso.", "Se usa una sola vez, en una sola compra, y no admite gastos parciales. "
         "Si la compra es menor que el monto, la diferencia no se devuelve ni queda como saldo. "
         "Si es mayor, la diferencia se paga con cualquier medio de pago aceptado."),
        ("Sin efectivo.", "La gift card y su diferencia no se cambian por dinero en efectivo "
         "ni se reintegran."),
        ("Vencimiento.", "Vence en la fecha que figura en la tarjeta, sin excepción. Vencida no "
         "se puede usar ni extender."),
        ("Al portador.", f"Quien tenga este PDF y la clave puede usarla. Una vez enviada al mail "
         f"indicado, {m} no se responsabiliza por su pérdida, robo o uso por otra persona, y no "
         "la reemplaza."),
        ("Promociones.", "No se combina con las promociones vigentes de la marca."),
        ("Anulación.", f"Si se anula la compra con la que se pagó la gift card, o {m} anula la "
         "gift card, deja de ser válida. Si hubo que corregir el mail, se envía una nueva y la "
         "anterior deja de ser válida."),
        ("Cambios.", "Al usarla se entrega un código de cambio, como en cualquier compra: con "
         "él, los productos se cambian como cualquier compra, pero nunca se devuelve dinero."),
        ("Datos.", "El mail indicado se usa solo para enviar la gift card y los avisos sobre ella."),
        ("Aceptación.", "Usar la gift card implica aceptar estos términos y condiciones."),
    ]


def _qr(url: str) -> str:
    """QR de sucursales en SVG inline (~18 mm), con su zona de silencio."""
    return segno.make(url, error="m").svg_inline(scale=0.6, unit="mm", border=2, omitsize=False)


def generar_pdf_giftcard(
    letra_empresa: str, gc: GiftCard, credencial: GiftCardCredencial, clave_en_claro: str
) -> bytes:
    marca = gc_core.marca(letra_empresa)
    return imprimir(
        marca.plantilla,
        marca=marca,
        letra_empresa=marca.letra,
        gc=gc,
        codigo=gc_core.formatear_codigo(marca.prefijo, credencial.codigo),
        clave=gc_core.formatear_clave(clave_en_claro),
        datamatrix=svg_datamatrix(
            gc_core.payload(marca.letra, credencial.codigo),
            MODULO_DATAMATRIX_MM,
            margen_modulos=MARGEN_DATAMATRIX,
        ),
        qr=_qr(marca.url_sucursales),
        terminos=terminos(marca),
    )
