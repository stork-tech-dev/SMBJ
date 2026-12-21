"""La venta guarda la promoción tal como era al comprar, y qué unidades entraron.

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-21

Regla nueva de cambios: ya no hay "cambio de promoción". En un cambio común,
cada unidad que entró en la promoción de su venta se valúa según lo que el
cliente se lleve estuviera o no en ESA promoción en el momento de la compra.
Para eso:

- `promociones_aplicadas`: la foto inmutable de la promoción (tipo,
  porcentaje y alcance: categorías y productos sueltos), compartida por
  huella. Se guarda la definición y no la lista de productos: un producto de
  una categoría de la promo cargado después de la compra también cuenta.
- `ventas.promocion_aplicada_id`: la foto que usó la venta.
- `venta_items.en_grupo_promocion`: la unidad entró en la promoción. En un
  2x1/3x2, todas las de los grupos completos (no solo la gratis, que es lo
  único que marcaba `en_promocion`).

Backfill (decisión del negocio): las ventas viejas se reconstruyen con la
definición ACTUAL de su promoción. Los grupos se rearman con el mismo
criterio que la venta: candidatas = alcanzadas sin descuento manual, de la
más cara a la más barata (desempate por orden de carga), y entran las de los
grupos completos. Los cambios de promoción PENDIENTES pasan a común; los
confirmados quedan como estaban.

La huella se calcula igual que `promociones.foto_de_promocion`, así las
ventas nuevas reutilizan la foto si la promo no cambió.
"""

import hashlib
import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None

_TAMANO = {"dos_x_uno": 2, "tres_x_dos": 3}
_PAGAS = {"dos_x_uno": 1, "tres_x_dos": 2}


def upgrade() -> None:
    op.create_table(
        "promociones_aplicadas",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "promocion_id",
            sa.BigInteger(),
            sa.ForeignKey("promociones.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("nombre", sa.String(100), nullable=False),
        sa.Column(
            "tipo",
            postgresql.ENUM(name="tipo_promocion", create_type=False),
            nullable=False,
        ),
        sa.Column("porcentaje_descuento", sa.Integer(), nullable=True),
        sa.Column("tamano_grupo", sa.Integer(), nullable=True),
        sa.Column("pagas_por_grupo", sa.Integer(), nullable=True),
        sa.Column("todo_el_catalogo", sa.Boolean(), nullable=False),
        sa.Column(
            "producto_ids",
            postgresql.ARRAY(sa.BigInteger()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "categoria_ids",
            postgresql.ARRAY(sa.BigInteger()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("huella", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.add_column(
        "ventas",
        sa.Column(
            "promocion_aplicada_id",
            sa.BigInteger(),
            sa.ForeignKey("promociones_aplicadas.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.create_index("ix_ventas_promocion_aplicada_id", "ventas", ["promocion_aplicada_id"])
    op.add_column(
        "venta_items",
        sa.Column(
            "en_grupo_promocion", sa.Boolean(), nullable=False, server_default="false"
        ),
    )

    _backfill(op.get_bind())

    op.execute("UPDATE cambios SET tipo = 'comun' WHERE tipo = 'promocion' AND estado = 'pendiente'")


def _alcance_de(con, promocion_id: int) -> tuple[bool, list[int], list[int]]:
    """(todo el catálogo, productos sueltos, categorías), como `foto_de_promocion`."""
    alcances = con.execute(
        sa.text(
            "SELECT tipo_alcance::text, referencia_id FROM promocion_alcance "
            "WHERE promocion_id = :p"
        ),
        {"p": promocion_id},
    ).all()
    if any(t in ("todos_productos", "todos_categorias") for t, _ in alcances):
        return True, [], []
    return (
        False,
        sorted(r for t, r in alcances if t == "producto"),
        sorted(r for t, r in alcances if t == "categoria"),
    )


def _productos_de(con, todo: bool, productos: list[int], categorias: list[int]) -> set[int] | None:
    """Mismo criterio que `promociones.productos_alcanzados`: None = todo el catálogo."""
    if todo:
        return None
    productos = set(productos)
    if categorias:
        filas = con.execute(
            sa.text(
                """
                WITH RECURSIVE rama AS (
                    SELECT id FROM categorias WHERE id = ANY(:ids)
                    UNION
                    SELECT c.id FROM categorias c JOIN rama ON c.parent_id = rama.id
                )
                SELECT p.id FROM productos p WHERE p.categoria_id IN (SELECT id FROM rama)
                """
            ),
            {"ids": categorias},
        ).scalars()
        productos.update(filas)
    return productos


def _backfill(con) -> None:
    promos = con.execute(
        sa.text(
            """
            SELECT DISTINCT p.id, p.nombre, p.tipo::text, p.porcentaje_descuento
            FROM promociones p JOIN ventas v ON v.promocion_id = p.id
            """
        )
    ).all()
    for promo_id, nombre, tipo, porcentaje in promos:
        todo, sueltos, categorias = _alcance_de(con, promo_id)
        productos = _productos_de(con, todo, sueltos, categorias)
        contenido = {
            "promocion_id": promo_id,
            "nombre": nombre,
            "tipo": tipo,
            "porcentaje": porcentaje,
            "todo": todo,
            "productos": sueltos,
            "categorias": categorias,
        }
        huella = hashlib.sha256(
            json.dumps(contenido, separators=(",", ":")).encode()
        ).hexdigest()
        foto_id = con.execute(
            sa.text(
                """
                INSERT INTO promociones_aplicadas
                    (promocion_id, nombre, tipo, porcentaje_descuento, tamano_grupo,
                     pagas_por_grupo, todo_el_catalogo, producto_ids, categoria_ids, huella)
                VALUES (:p, :n, CAST(:t AS tipo_promocion), :pct, :tam, :pag, :todo,
                        :ids, :cats, :h)
                RETURNING id
                """
            ),
            {
                "p": promo_id, "n": nombre, "t": tipo, "pct": porcentaje,
                "tam": _TAMANO.get(tipo), "pag": _PAGAS.get(tipo),
                "todo": todo, "ids": sueltos, "cats": categorias, "h": huella,
            },
        ).scalar_one()
        # La foto, solo en las ventas cerradas: una en curso la toma al confirmar.
        con.execute(
            sa.text(
                "UPDATE ventas SET promocion_aplicada_id = :f "
                "WHERE promocion_id = :p AND estado IN ('confirmada', 'anulada')"
            ),
            {"f": foto_id, "p": promo_id},
        )

        ventas = con.execute(
            sa.text("SELECT id FROM ventas WHERE promocion_id = :p"), {"p": promo_id}
        ).scalars().all()
        for venta_id in ventas:
            items = con.execute(
                sa.text(
                    """
                    SELECT i.id, i.precio_unitario, i.orden, i.en_promocion,
                           v.producto_id,
                           (i.descuento_item = 0 OR i.descuento_automatico) AS sin_manual
                    FROM venta_items i JOIN producto_variantes v ON v.id = i.variante_id
                    WHERE i.venta_id = :v
                    """
                ),
                {"v": venta_id},
            ).all()
            if tipo == "porcentaje":
                marcados = [i.id for i in items if i.en_promocion]
            else:
                tamano = _TAMANO[tipo]
                candidatos = sorted(
                    (
                        i for i in items
                        if i.sin_manual and (productos is None or i.producto_id in productos)
                    ),
                    key=lambda i: (-i.precio_unitario, i.orden),
                )
                marcados = [i.id for i in candidatos[: (len(candidatos) // tamano) * tamano]]
            if marcados:
                con.execute(
                    sa.text("UPDATE venta_items SET en_grupo_promocion = TRUE WHERE id = ANY(:ids)"),
                    {"ids": marcados},
                )


def downgrade() -> None:
    op.drop_column("venta_items", "en_grupo_promocion")
    op.drop_index("ix_ventas_promocion_aplicada_id", table_name="ventas")
    op.drop_column("ventas", "promocion_aplicada_id")
    op.drop_table("promociones_aplicadas")
