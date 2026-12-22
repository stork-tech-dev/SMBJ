"""El PDF del remito se arma al pedirlo: `pdf_url` apunta al endpoint.

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-22

Antes el PDF se escribía en `app/static/remitos/<numero>.pdf` al despachar y
`remitos.pdf_url` guardaba esa ruta. En Railway ese disco se rehace en cada
deploy (solo sobrevive el volumen de las fotos), así que los remitos viejos
quedaban sin archivo: "El archivo del remito no está en el disco del
servidor". Además `/static` se sirve sin sesión.

Desde acá el PDF se arma en el momento (`reports/remito_pdf.py`) y
`pdf_url` es el endpoint que lo hace, con permiso y aislamiento por local.
Sigue marcando "este remito ya tiene PDF" (desde el despacho).
"""

from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE remitos SET pdf_url = '/api/v1/remitos/' || id || '/pdf' "
        "WHERE pdf_url IS NOT NULL"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE remitos SET pdf_url = '/static/remitos/' || numero || '.pdf' "
        "WHERE pdf_url IS NOT NULL"
    )
