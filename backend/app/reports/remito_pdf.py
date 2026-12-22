"""
PDF del remito, el papel que viaja con la mercadería.

Se arma EN EL MOMENTO en que se pide, con los datos del remito en la base,
y no se guarda en disco. Antes se escribía en `app/static/remitos` al
despachar, y eso tenía dos problemas:
  - En Railway el disco del servidor se rehace en cada deploy (solo
    sobrevive el volumen, que es el de las fotos): los PDF de los remitos
    anteriores desaparecían y no se podían reimprimir.
  - `/static` se sirve sin sesión: cualquiera que probara números leía el
    remito, salteando el permiso y el aislamiento por local del endpoint.

Lo que muestra sale del remito: números, códigos, cantidades enviadas y
recibidas, notas, locales y quién envió y recibió. No hay precios. Los
nombres (descripción del producto, del local, del usuario) se leen como
están hoy: un producto renombrado sale con el nombre nuevo, con el mismo
código y las mismas cantidades.

El HTML se arma con el mismo Jinja2 que las pantallas —una plantilla en
`templates/reports/`— y WeasyPrint lo convierte (`reports/pdf.py`).
"""

from sqlalchemy.orm import Session

from app.reports.pdf import imprimir
from app.services import configuracion as servicio_configuracion

def pdf_del_remito(db: Session, remito) -> bytes:
    """El PDF del remito, armado ahora con los datos de la base."""
    return imprimir(
        "reports/remito.html",
        remito=remito,
        # La letra de la empresa decide el logotipo, igual que en las
        # pantallas: el mismo sistema atiende a Soleil y a Mallorca.
        letra_empresa=servicio_configuracion.letra_empresa(db),
    )


def url_del_pdf(remito) -> str:
    """
    Lo que se guarda en `remitos.pdf_url` al despachar: el endpoint que lo
    arma (con permiso y aislamiento por local), no un archivo.
    """
    return f"/api/v1/remitos/{remito.id}/pdf"
