"""Remitos recibidos con diferencia: aviso y revisión.

Revision ID: 0063
Revises: 0062
Create Date: 2026-12-23

- La notificación `diferencia_remito`: al recibir un remito con diferencia le
  llega al stock central (Distribución) y a la Cuenta Maestra.
- `remitos` suma la revisión: un remito con diferencia queda "a revisar" hasta
  que alguien del stock central lo marca revisado con una nota.
- El permiso nuevo `stock.remito_revisar` (editar), que tienen de entrada
  Dueño y Distribución. La Cuenta Maestra tiene todo por definición.

Los remitos con diferencia de antes quedan "a revisar": no hay registro de que
alguien los haya revisado.

El valor nuevo del enum va en `autocommit_block()`, como en la 0035 y la 0062.
"""

import sqlalchemy as sa
from alembic import op

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None

_CHECK = (
    "(usuario_revision_id IS NULL AND fecha_revision IS NULL AND nota_revision IS NULL)"
    " OR (estado = 'con_diferencia' AND usuario_revision_id IS NOT NULL"
    " AND fecha_revision IS NOT NULL AND nota_revision IS NOT NULL)"
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(sa.text(
            "ALTER TYPE tipo_notificacion ADD VALUE IF NOT EXISTS 'diferencia_remito'"
        ))

    op.add_column(
        "remitos",
        sa.Column(
            "usuario_revision_id", sa.BigInteger(),
            sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True,
        ),
    )
    op.add_column("remitos", sa.Column("fecha_revision", sa.DateTime(timezone=False), nullable=True))
    op.add_column("remitos", sa.Column("nota_revision", sa.Text(), nullable=True))
    op.create_check_constraint("ck_remitos_revision_completa", "remitos", _CHECK)

    op.execute(
        """
        INSERT INTO rol_permisos (rol_id, modulo, recurso, puede_editar)
        SELECT id, 'stock', 'stock.remito_revisar', TRUE FROM roles
        WHERE nombre IN ('dueno', 'distribucion')
        ON CONFLICT (rol_id, modulo, recurso) DO UPDATE SET puede_editar = TRUE
        """
    )


def downgrade() -> None:
    # 'diferencia_remito' queda en el enum (Postgres no saca valores); sus
    # notificaciones se borran para que nada lo use.
    op.execute("DELETE FROM notificaciones WHERE tipo::text = 'diferencia_remito'")
    op.execute("DELETE FROM rol_permisos WHERE recurso = 'stock.remito_revisar'")
    op.execute("DELETE FROM usuario_permisos WHERE recurso = 'stock.remito_revisar'")
    op.drop_constraint("ck_remitos_revision_completa", "remitos", type_="check")
    op.drop_column("remitos", "nota_revision")
    op.drop_column("remitos", "fecha_revision")
    op.drop_column("remitos", "usuario_revision_id")
