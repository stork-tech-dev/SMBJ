"""Quién anuló cada venta y quién confirmó cada cambio.

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-23

La caja y sus reportes muestran el nombre de quien hizo cada movimiento. La
venta guardaba quién la vendió pero no quién la anuló, y el cambio quién lo
empezó pero no quién cobró la diferencia al confirmarlo: eso estaba solo en la
auditoría.

- `ventas.usuario_anulacion_id` y `ventas.fecha_anulacion`.
- `cambios.usuario_confirmacion_id`.

Las ventas anuladas y los cambios confirmados de antes se completan desde la
auditoría (`venta.anular` / `cambio.confirmado`), que guarda quién y cuándo.
"""

import sqlalchemy as sa
from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ventas",
        sa.Column("usuario_anulacion_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True),
    )
    op.add_column("ventas", sa.Column("fecha_anulacion", sa.DateTime(timezone=False), nullable=True))
    op.add_column(
        "cambios",
        sa.Column("usuario_confirmacion_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True),
    )

    # Lo de antes, desde la auditoría: el último registro de cada acción.
    op.execute(
        """
        UPDATE ventas v
        SET usuario_anulacion_id = a.usuario_id, fecha_anulacion = a.timestamp
        FROM (
            SELECT DISTINCT ON (entidad_id) entidad_id, usuario_id, timestamp
            FROM auditoria
            WHERE accion = 'venta.anular' AND entidad = 'ventas' AND usuario_id IS NOT NULL
            ORDER BY entidad_id, timestamp DESC
        ) a
        WHERE v.id = a.entidad_id AND v.estado = 'anulada'
          AND EXISTS (SELECT 1 FROM usuarios u WHERE u.id = a.usuario_id)
        """
    )
    op.execute(
        """
        UPDATE cambios c
        SET usuario_confirmacion_id = a.usuario_id
        FROM (
            SELECT DISTINCT ON (entidad_id) entidad_id, usuario_id
            FROM auditoria
            WHERE accion = 'cambio.confirmado' AND entidad = 'cambios' AND usuario_id IS NOT NULL
            ORDER BY entidad_id, timestamp DESC
        ) a
        WHERE c.id = a.entidad_id AND c.estado = 'confirmado'
          AND EXISTS (SELECT 1 FROM usuarios u WHERE u.id = a.usuario_id)
        """
    )


def downgrade() -> None:
    op.drop_column("cambios", "usuario_confirmacion_id")
    op.drop_column("ventas", "fecha_anulacion")
    op.drop_column("ventas", "usuario_anulacion_id")
