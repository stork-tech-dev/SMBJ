"""Los cambios de ventas anuladas antes de la 0067 pasan a anulados.

Revision ID: 0068
Revises: 0067
Create Date: 2026-12-28

Antes de la 0067, anular una venta devolvía al stock lo que la clienta tenía
en su poder (lo del cambio incluido), pero el cambio quedaba "confirmado": su
diferencia seguía sumando en los reportes de ventas y su ticket parecía
vigente.

Pasan a `anulado` los cambios confirmados cuyas ventas raíz (siguiendo la
cadena de tickets) están TODAS anuladas y que no salen de un retiro de
mercadería. Uno que juntó también el ticket de una venta vigente no se toca:
esa venta sigue y lo que devolvió con ese ticket sigue devuelto.

Quién, cuándo y por qué: los de la anulación de la venta, con un motivo que
lo identifica (y que usa el downgrade).

Sin `turno_anulacion_id`: la devolución de la diferencia nunca pasó por una
caja, así que lo cobrado queda en el turno donde entró
(`arqueo.condiciones_cambio`) y ningún turno, cerrado o abierto, cambia. El
stock tampoco se mueve: ya volvió al anular la venta.

Es un cambio de datos de una sola vez, por migración: no deja registro en la
auditoría, como los backfills anteriores.
"""

from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None

MOTIVO = "Anulado con la venta, antes de que se pudieran anular los cambios"

_RAICES = """
WITH RECURSIVE raiz(cambio_id, venta_id, retiro_id) AS (
    SELECT o.cambio_id, o.venta_id, o.retiro_mercaderia_id
    FROM cambio_origenes o
    WHERE o.cambio_previo_id IS NULL
    UNION
    SELECT o.cambio_id, r.venta_id, r.retiro_id
    FROM cambio_origenes o
    JOIN raiz r ON r.cambio_id = o.cambio_previo_id
),
afectados AS (
    SELECT r.cambio_id,
           -- La anulación de venta más reciente del árbol: la que devolvió lo del cambio.
           (array_agg(v.usuario_anulacion_id ORDER BY v.fecha_anulacion DESC NULLS LAST))[1] AS usuario,
           max(v.fecha_anulacion) AS fecha
    FROM raiz r
    LEFT JOIN ventas v ON v.id = r.venta_id
    GROUP BY r.cambio_id
    HAVING bool_and(r.venta_id IS NOT NULL AND v.estado = 'anulada')
)
"""


# El UPDATE aparte, para que los tests lo corran sobre su base.
SQL_UPGRADE = (
    _RAICES
    + f"""
        UPDATE cambios c
        SET estado = 'anulado',
            usuario_anulacion_id = a.usuario,
            fecha_anulacion = COALESCE(a.fecha, c.updated_at),
            motivo_anulacion = '{MOTIVO}',
            turno_anulacion_id = NULL
        FROM afectados a
        WHERE a.cambio_id = c.id AND c.estado = 'confirmado'
        """
)


def upgrade() -> None:
    op.execute(SQL_UPGRADE)


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE cambios
        SET estado = 'confirmado', usuario_anulacion_id = NULL, fecha_anulacion = NULL,
            motivo_anulacion = NULL
        WHERE estado = 'anulado' AND motivo_anulacion = '{MOTIVO}'
        """
    )
