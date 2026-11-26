"""Historial de cambios masivos del dólar: tablas cambios_masivos_dolar e items.

Revision ID: 0050
Revises: 0049
Create Date: 2026-11-26

Hasta ahora un cambio masivo dejaba una fila de `proveedor_dolar_historial`
por proveedor, sin el valor ni el porcentaje aplicado. `cambios_masivos_dolar`
guarda la operación (quién, cuándo, modalidad y valor) y
`cambio_masivo_dolar_items` a qué filas del historial dio lugar.

Los masivos anteriores se reconstruyen agrupando el historial: filas
`masivo_*` del mismo usuario y modalidad, separadas por pocos segundos y sin
repetir proveedor. El valor fijo sale exacto (el valor nuevo); el porcentaje
se calcula de anterior → nuevo, redondeado a 2 decimales. Quedan con
`reconstruido = true`.

Las dos tablas son de solo inserción, como el historial.
"""

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

import sqlalchemy as sa
from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None

# Dos filas de un mismo masivo se escriben en la misma transacción, una tras
# otra: en la práctica, con milisegundos de diferencia (se vio un masivo de
# dos proveedores repartido entre dos segundos distintos). Más que esto ya
# es otra operación.
VENTANA = timedelta(seconds=10)

SQL_GUARDIA = """
CREATE OR REPLACE FUNCTION cambio_masivo_dolar_bloquear_modificacion()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION
        '% es de solo inserción (append-only): % no permitido',
        TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$;
"""

TABLAS = ("cambios_masivos_dolar", "cambio_masivo_dolar_items")


def upgrade() -> None:
    op.create_table(
        "cambios_masivos_dolar",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("usuario_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("modalidad", sa.String(10), nullable=False),
        sa.Column("valor", sa.Numeric(10, 2), nullable=False),
        sa.Column("reconstruido", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("timestamp", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("modalidad IN ('valor', 'porcentaje')",
                           name="ck_cambios_masivos_dolar_modalidad"),
    )
    op.create_index("ix_cambios_masivos_dolar_timestamp", "cambios_masivos_dolar", ["timestamp"])
    op.create_table(
        "cambio_masivo_dolar_items",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("cambio_masivo_id", sa.BigInteger(),
                  sa.ForeignKey("cambios_masivos_dolar.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("historial_id", sa.BigInteger(),
                  sa.ForeignKey("proveedor_dolar_historial.id", ondelete="RESTRICT"),
                  nullable=False, unique=True),
    )
    op.create_index("ix_cambio_masivo_dolar_items_cambio_masivo_id",
                    "cambio_masivo_dolar_items", ["cambio_masivo_id"])

    _reconstruir_masivos_anteriores()

    # La guardia va DESPUÉS de reconstruir: el backfill solo inserta, pero
    # así queda claro que de acá en más nada se toca.
    op.execute(SQL_GUARDIA)
    for tabla in TABLAS:
        op.execute(f"""
            CREATE TRIGGER trg_{tabla}_no_update BEFORE UPDATE ON {tabla}
                EXECUTE FUNCTION cambio_masivo_dolar_bloquear_modificacion();
            CREATE TRIGGER trg_{tabla}_no_delete BEFORE DELETE ON {tabla}
                EXECUTE FUNCTION cambio_masivo_dolar_bloquear_modificacion();
        """)


def _valor(origen: str, anterior: Decimal, nuevo: Decimal) -> Decimal:
    if origen == "masivo_valor":
        return Decimal(nuevo)
    # Porcentaje aplicado sobre el anterior, reconstruido del resultado.
    return ((Decimal(nuevo) / Decimal(anterior) - 1) * 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _reconstruir_masivos_anteriores() -> None:
    con = op.get_bind()
    filas = con.execute(sa.text("""
        SELECT id, proveedor_id, usuario_id, origen::text AS origen,
               valor_anterior, valor_nuevo, timestamp
        FROM proveedor_dolar_historial
        WHERE origen IN ('masivo_valor', 'masivo_porcentaje')
        ORDER BY usuario_id, origen, timestamp, id
    """)).mappings().all()

    grupos: list[list] = []
    for f in filas:
        actual = grupos[-1] if grupos else None
        if (
            actual is None
            or actual[0]["usuario_id"] != f["usuario_id"]
            or actual[0]["origen"] != f["origen"]
            or f["timestamp"] - actual[-1]["timestamp"] > VENTANA
            or any(x["proveedor_id"] == f["proveedor_id"] for x in actual)
        ):
            grupos.append([f])
        else:
            actual.append(f)

    for grupo in grupos:
        primera = grupo[0]
        cambio_id = con.execute(
            sa.text("""
                INSERT INTO cambios_masivos_dolar
                    (usuario_id, modalidad, valor, reconstruido, timestamp)
                VALUES (:usuario, :modalidad, :valor, true, :ts)
                RETURNING id
            """),
            {
                "usuario": primera["usuario_id"],
                "modalidad": "valor" if primera["origen"] == "masivo_valor" else "porcentaje",
                "valor": _valor(primera["origen"], primera["valor_anterior"], primera["valor_nuevo"]),
                "ts": primera["timestamp"],
            },
        ).scalar_one()
        for f in grupo:
            con.execute(
                sa.text("INSERT INTO cambio_masivo_dolar_items (cambio_masivo_id, historial_id) "
                        "VALUES (:c, :h)"),
                {"c": cambio_id, "h": f["id"]},
            )


def downgrade() -> None:
    op.drop_table("cambio_masivo_dolar_items")
    op.drop_table("cambios_masivos_dolar")
    op.execute("DROP FUNCTION IF EXISTS cambio_masivo_dolar_bloquear_modificacion()")
