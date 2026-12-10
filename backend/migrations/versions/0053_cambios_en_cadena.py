"""Cambios en cadena: el ticket de un cambio sirve para volver a cambiar.

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-10

Hasta ahora el código que se imprime para lo que se lleva el cliente en un
cambio (`cambios.codigo_cambio_nuevo`) no servía de ticket. Desde acá sí:

- `cambio_origenes.cambio_previo_id`: el cambio cuyo código trajo el
  cliente. El CHECK pasa a "exactamente uno de venta / retiro / cambio".
- `cambio_items_devueltos.cambio_item_nuevo_id`: la unidad que se había
  llevado en ese cambio y ahora devuelve. Es lo que impide devolverla dos
  veces y lo que permite seguir la cadena hacia atrás.
"""

import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cambio_origenes",
        sa.Column(
            "cambio_previo_id",
            sa.BigInteger(),
            sa.ForeignKey("cambios.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_cambio_origenes_cambio_previo_id", "cambio_origenes", ["cambio_previo_id"]
    )
    op.drop_constraint("ck_cambio_origenes_un_origen", "cambio_origenes", type_="check")
    op.create_check_constraint(
        "ck_cambio_origenes_un_origen",
        "cambio_origenes",
        "(venta_id IS NOT NULL)::int + (retiro_mercaderia_id IS NOT NULL)::int"
        " + (cambio_previo_id IS NOT NULL)::int = 1",
    )
    op.create_unique_constraint(
        "uq_cambio_origenes_cambio_previo", "cambio_origenes", ["cambio_id", "cambio_previo_id"]
    )

    op.add_column(
        "cambio_items_devueltos",
        sa.Column(
            "cambio_item_nuevo_id",
            sa.BigInteger(),
            sa.ForeignKey("cambio_items_nuevos.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_cambio_items_devueltos_cambio_item_nuevo_id",
        "cambio_items_devueltos",
        ["cambio_item_nuevo_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_cambio_items_devueltos_cambio_item_nuevo_id", "cambio_items_devueltos")
    op.drop_column("cambio_items_devueltos", "cambio_item_nuevo_id")

    op.drop_constraint("uq_cambio_origenes_cambio_previo", "cambio_origenes", type_="unique")
    op.drop_constraint("ck_cambio_origenes_un_origen", "cambio_origenes", type_="check")
    # Los orígenes de cambios en cadena no tienen lugar en el esquema viejo.
    op.execute("DELETE FROM cambio_origenes WHERE cambio_previo_id IS NOT NULL")
    op.create_check_constraint(
        "ck_cambio_origenes_un_origen",
        "cambio_origenes",
        "(venta_id IS NULL) <> (retiro_mercaderia_id IS NULL)",
    )
    op.drop_index("ix_cambio_origenes_cambio_previo_id", "cambio_origenes")
    op.drop_column("cambio_origenes", "cambio_previo_id")
