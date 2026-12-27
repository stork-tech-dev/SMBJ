"""Anular un cambio confirmado, y de qué caja sale la devolución.

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-27

- `estado_cambio` suma `anulado`: un cambio confirmado se puede deshacer
  (vuelve el stock, los puntos y la diferencia cobrada).
- `cambios` suma quién lo anuló, cuándo, por qué y el turno de cuya caja
  salió la devolución de la diferencia (`turno_anulacion_id`).
- `ventas` suma `turno_anulacion_id`: lo que entró en un turno queda en ese
  turno, y la devolución resta en la caja abierta al anular. Así un turno ya
  cerrado no cambia.

Las ventas anuladas de antes toman `turno_anulacion_id = turno_id`: hasta
ahora la anulación se descontaba del mismo turno del cobro, y así cada caja
sigue dando lo mismo.

El valor nuevo del enum va en `autocommit_block()`, como en la 0063. El
downgrade borra las columnas pero no puede sacar el valor del enum
(Postgres no lo permite); antes de bajar, no tiene que haber cambios
anulados.
"""

import sqlalchemy as sa
from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def _fk(tabla: str) -> sa.ForeignKey:
    return sa.ForeignKey(f"{tabla}.id", ondelete="RESTRICT")


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(sa.text("ALTER TYPE estado_cambio ADD VALUE IF NOT EXISTS 'anulado'"))

    op.add_column("cambios", sa.Column("usuario_anulacion_id", sa.BigInteger(), _fk("usuarios"), nullable=True))
    op.add_column("cambios", sa.Column("fecha_anulacion", sa.DateTime(timezone=False), nullable=True))
    op.add_column("cambios", sa.Column("motivo_anulacion", sa.Text(), nullable=True))
    op.add_column("cambios", sa.Column("turno_anulacion_id", sa.BigInteger(), _fk("turnos"), nullable=True))
    op.create_index("ix_cambios_turno_anulacion_id", "cambios", ["turno_anulacion_id"])

    op.add_column("ventas", sa.Column("turno_anulacion_id", sa.BigInteger(), _fk("turnos"), nullable=True))
    op.create_index("ix_ventas_turno_anulacion_id", "ventas", ["turno_anulacion_id"])
    op.execute(
        "UPDATE ventas SET turno_anulacion_id = turno_id "
        "WHERE estado = 'anulada' AND turno_id IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_ventas_turno_anulacion_id", table_name="ventas")
    op.drop_column("ventas", "turno_anulacion_id")
    op.drop_index("ix_cambios_turno_anulacion_id", table_name="cambios")
    for columna in ("turno_anulacion_id", "motivo_anulacion", "fecha_anulacion", "usuario_anulacion_id"):
        op.drop_column("cambios", columna)
