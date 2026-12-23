"""La unidad que se llevó por el mismo producto guarda lo que está pagado.

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-22

Un cambio por el mismo producto no paga el aumento. Si después esa unidad se
devuelve en otro cambio (en cadena) por otra cosa, tiene que valer lo que de
verdad se pagó, no su precio del día del cambio: si no, cambiar primero por el
mismo producto y después por otra cosa se salteaba el aumento.

`valor_reconocible` NULL = vale `precio_actual` (todos los cambios de antes).
"""

import sqlalchemy as sa
from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cambio_items_nuevos",
        sa.Column("valor_reconocible", sa.Numeric(10, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("cambio_items_nuevos", "valor_reconocible")
