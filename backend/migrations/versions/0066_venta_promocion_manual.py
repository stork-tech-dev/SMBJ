"""Si la promoción de la venta en curso se eligió a mano.

Revision ID: 0066
Revises: 0065
Create Date: 2026-12-26

El carrito elige solo la mejor promoción cada vez que cambia. Si una
promoción empieza (o se activa) con el carrito ya armado, no se aplicaba
hasta tocar el carrito. Para refrescarla al abrir el carrito o al cobrar sin
pisar una que la vendedora eligió a mano, la venta guarda si fue a mano.

Las ventas existentes quedan en false: automática, como venían.
"""

import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ventas",
        sa.Column("promocion_manual", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("ventas", "promocion_manual")
