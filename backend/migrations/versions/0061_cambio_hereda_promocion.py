"""La unidad que reemplaza a una de promoción hereda esa promoción.

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-23

Una unidad comprada en un 2x1 vale el 50% si se cambia por algo fuera de la
promo, pero el 100% si se cambia por algo de la promo (o por el mismo
producto). Pasando por un cambio intermedio, la unidad nueva quedaba sin
promoción y valía completa en el cambio siguiente. Ahora la nueva guarda la
promoción que heredó y lo que vale fuera de ella.

Ambas columnas NULL = sin promoción (todos los cambios de antes).
"""

import sqlalchemy as sa
from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cambio_items_nuevos",
        sa.Column(
            "promocion_aplicada_id",
            sa.BigInteger(),
            sa.ForeignKey("promociones_aplicadas.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "cambio_items_nuevos",
        sa.Column("valor_fuera_de_promo", sa.Numeric(10, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("cambio_items_nuevos", "valor_fuera_de_promo")
    op.drop_column("cambio_items_nuevos", "promocion_aplicada_id")
