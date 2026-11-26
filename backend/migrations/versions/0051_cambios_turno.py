"""Cambios: turno en que se cobró la diferencia (cambios.turno_id).

Revision ID: 0051
Revises: 0050
Create Date: 2026-11-26

La diferencia que paga el cliente en un cambio es plata que entra a la caja,
pero el cambio no estaba atado a ningún turno: no aparecía en Movimientos de
caja ni en el arqueo. `turno_id` lo ata al turno abierto del local al
confirmar, igual que las señas y los cobros de joyero.

Se completa solo en los cambios confirmados con diferencia cobrada cuya
confirmación cae en un turno TODAVÍA ABIERTO del mismo local: ese turno aún
no se arqueó, así que el arqueo de cierre los va a contar. Los de turnos ya
cerrados quedan en NULL: su arqueo quedó guardado con lo esperado de ese
momento, y sumarles ahora el cambio haría que Movimientos de caja dijera
otra cosa que el arqueo ya cerrado.
"""

import sqlalchemy as sa
from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cambios",
        sa.Column(
            "turno_id",
            sa.BigInteger(),
            sa.ForeignKey("turnos.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.create_index("ix_cambios_turno_id", "cambios", ["turno_id"])

    # Un cambio confirmado no se vuelve a tocar (solo se cancelan los
    # pendientes), así que su `updated_at` es la hora de la confirmación.
    op.execute(
        """
        UPDATE cambios c
           SET turno_id = t.id
          FROM turnos t
         WHERE c.estado = 'confirmado'
           AND c.diferencia > 0
           AND c.medio_pago_diferencia_id IS NOT NULL
           AND t.punto_de_venta_id = c.punto_de_venta_id
           AND t.fecha_cierre IS NULL
           AND t.estado = 'abierto'
           AND c.updated_at >= t.fecha_apertura
        """
    )


def downgrade() -> None:
    op.drop_index("ix_cambios_turno_id", table_name="cambios")
    op.drop_column("cambios", "turno_id")
