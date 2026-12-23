"""Envíos: se pueden cancelar y rechazar.

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-23

- `cancelado`: el que armó el envío lo da de baja antes de que se reciba.
- `rechazado`: el depósito no acepta lo que le mandó un local.

En los dos el stock vuelve al origen y queda quién, cuándo y por qué.

Los valores nuevos del enum van en `autocommit_block()`, como en la 0035:
Postgres no deja usar un valor de enum en la misma transacción que lo crea, y
el CHECK de abajo los nombra.
"""

import sqlalchemy as sa
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(sa.text("ALTER TYPE estado_remito ADD VALUE IF NOT EXISTS 'cancelado'"))
        op.execute(sa.text("ALTER TYPE estado_remito ADD VALUE IF NOT EXISTS 'rechazado'"))

    op.add_column(
        "remitos",
        sa.Column(
            "usuario_cierre_id", sa.BigInteger(),
            sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True,
        ),
    )
    op.add_column("remitos", sa.Column("fecha_cierre", sa.DateTime(timezone=False), nullable=True))
    op.add_column("remitos", sa.Column("motivo_cierre", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_remitos_cierre_completo",
        "remitos",
        "estado NOT IN ('cancelado', 'rechazado') OR (usuario_cierre_id IS NOT NULL "
        "AND fecha_cierre IS NOT NULL AND motivo_cierre IS NOT NULL)",
    )


def downgrade() -> None:
    # Postgres no permite sacar valores de un enum: 'cancelado' y 'rechazado'
    # quedan en `estado_remito`, sin uso. Un remito en esos estados impediría
    # volver atrás con sentido, así que el downgrade corta si hay alguno.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM remitos WHERE estado::text IN ('cancelado', 'rechazado')) THEN
                RAISE EXCEPTION 'Hay remitos cancelados o rechazados: no se puede bajar la 0062';
            END IF;
        END $$;
        """
    )
    op.drop_constraint("ck_remitos_cierre_completo", "remitos", type_="check")
    op.drop_column("remitos", "motivo_cierre")
    op.drop_column("remitos", "fecha_cierre")
    op.drop_column("remitos", "usuario_cierre_id")
