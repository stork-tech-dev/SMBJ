"""Etapa del movimiento de un remito: salida, recepción o vuelta.

Revision ID: 0065
Revises: 0064
Create Date: 2026-12-26

Un remito graba un movimiento de stock al salir (solo el origen) y otro al
recibirse (solo el destino), con el mismo tipo: en el Historial del Producto
se veían dos "Envío" iguales. `movimientos_stock.etapa` dice cuál es:
`salida`, `recepcion` o `vuelta` (cancelado o rechazado: vuelve al origen).

Los movimientos de antes se completan por sus notas, que el service de
remitos escribe siempre igual ("Salida por remito…", "Recepción del
remito…", "Vuelve por remito…").
"""

import sqlalchemy as sa
from alembic import op

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("movimientos_stock", sa.Column("etapa", sa.String(20), nullable=True))
    op.execute(
        """
        UPDATE movimientos_stock SET etapa = CASE
            WHEN notas LIKE 'Salida por remito%' THEN 'salida'
            WHEN notas LIKE 'Recepción del remito%' THEN 'recepcion'
            WHEN notas LIKE 'Vuelve por remito%' THEN 'vuelta'
        END
        WHERE remito_id IS NOT NULL
          AND (notas LIKE 'Salida por remito%'
               OR notas LIKE 'Recepción del remito%'
               OR notas LIKE 'Vuelve por remito%')
        """
    )


def downgrade() -> None:
    op.drop_column("movimientos_stock", "etapa")
