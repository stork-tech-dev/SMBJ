"""Gift cards virtuales: valores nuevos de enums existentes.

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-14

Dos tipos de cambio nuevos (el canje de una gift card propia y el de una de
plataforma) y dos tipos de notificación (mail de gift card rebotado o que no
se pudo enviar). Va separada de 0055 porque un valor agregado a un enum no
se puede usar en la misma transacción en que se agrega.
"""

from alembic import op

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE tipo_cambio ADD VALUE IF NOT EXISTS 'gift_card_virtual'")
        op.execute("ALTER TYPE tipo_cambio ADD VALUE IF NOT EXISTS 'gift_card_plataforma'")
        op.execute("ALTER TYPE tipo_notificacion ADD VALUE IF NOT EXISTS 'mail_rebotado'")
        op.execute("ALTER TYPE tipo_notificacion ADD VALUE IF NOT EXISTS 'mail_error'")


def downgrade() -> None:
    # Postgres no quita valores de un enum: quedan sin usar.
    pass
