"""Une la rama de gift cards (0054-0055) con la de main (0056-0068).

Revision ID: 0069
Revises: 0055, 0068
Create Date: 2026-12-28

Las dos salieron de la 0053. En una base que ya tiene la 0068 (sin gift
cards), `alembic upgrade head` aplica la 0054 y la 0055 y después esta.

Además materializa el recurso `giftcard.administrar` (anular, corregir el
mail y reenviar gift cards), como hizo la 0058 con los demás: la rama de gift
cards lo pensó heredado del permiso general "Ventas: editar", y desde la 0058
cada recurso lo decide su propia fila. Lo reciben, con `editar` en TRUE, los
roles y usuarios que tienen hoy "Ventas: editar" y todavía no tienen la fila
del recurso (Supervisor y Dueño en el seed; el Vendedor no). Las filas que ya
existen no se tocan.
"""

from alembic import op

revision = "0069"
down_revision = ("0055", "0068")
branch_labels = None
depends_on = None

_TABLAS = (("rol_permisos", "rol_id"), ("usuario_permisos", "usuario_id"))
_RECURSO = "giftcard.administrar"


def upgrade() -> None:
    for tabla, dueno in _TABLAS:
        op.execute(
            f"""
            INSERT INTO {tabla} ({dueno}, modulo, recurso, puede_editar)
            SELECT g.{dueno}, g.modulo, '{_RECURSO}', TRUE
            FROM {tabla} g
            WHERE g.modulo = 'ventas' AND g.recurso IS NULL AND g.puede_editar
              AND NOT EXISTS (
                  SELECT 1 FROM {tabla} r
                  WHERE r.{dueno} = g.{dueno} AND r.modulo = g.modulo
                    AND r.recurso = '{_RECURSO}'
              )
            """
        )


def downgrade() -> None:
    # Con la rama de gift cards sola, la fila del recurso no hace falta: se
    # borra junto con las de esa rama al bajar la 0055.
    for tabla, _ in _TABLAS:
        op.execute(f"DELETE FROM {tabla} WHERE recurso = '{_RECURSO}'")
