"""La venta guarda el turno en que se cobró.

Revision ID: 0056
Revises: 0053 (en la rama gifCards, 0054 y 0055 son de gift cards: al unirla hace falta una migración de merge)
Create Date: 2026-12-21

Hasta ahora la pertenencia de una venta a un turno se deducía por la franja
horaria de `ventas.created_at`, que es cuándo se ABRIÓ el carrito. Un carrito
que quedaba abierto al cerrar la caja y se cobraba en el turno siguiente
terminaba sumando en el turno ya cerrado. Desde acá `ventas.turno_id` se fija
al confirmar.

Backfill: las ventas ya confirmadas o anuladas toman el turno con el criterio
de siempre (franja de `created_at`), para que los turnos cerrados sigan
cuadrando con el arqueo que se guardó. Las que no caen en ningún turno quedan
en NULL.
"""

import sqlalchemy as sa
from alembic import op

revision = "0056"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ventas",
        sa.Column(
            "turno_id",
            sa.BigInteger(),
            sa.ForeignKey("turnos.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.create_index("ix_ventas_turno_id", "ventas", ["turno_id"])
    op.execute(
        """
        UPDATE ventas v
        SET turno_id = t.id
        FROM turnos t
        WHERE v.estado IN ('confirmada', 'anulada')
          AND t.punto_de_venta_id = v.punto_de_venta_id
          AND v.created_at >= t.fecha_apertura
          AND (t.fecha_cierre IS NULL OR v.created_at <= t.fecha_cierre)
        """
    )


def downgrade() -> None:
    op.drop_index("ix_ventas_turno_id", table_name="ventas")
    op.drop_column("ventas", "turno_id")
