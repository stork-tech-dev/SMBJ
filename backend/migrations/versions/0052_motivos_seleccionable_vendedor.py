"""Motivos de descuento: marca de si el Vendedor lo puede elegir.

Revision ID: 0052
Revises: 0051
Create Date: 2026-11-27

`seleccionable_por_vendedor` en FALSE saca el motivo de la lista del "%"
para el rol Vendedor (Supervisor y dueños lo siguen viendo). Los motivos
existentes quedan en TRUE: hasta hoy todos los veía cualquiera.
"""

import sqlalchemy as sa
from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "motivos_descuento",
        sa.Column(
            "seleccionable_por_vendedor",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("motivos_descuento", "seleccionable_por_vendedor")
