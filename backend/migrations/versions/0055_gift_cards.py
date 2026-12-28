"""Gift cards virtuales propias.

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-14

- `ventas.tipo`: una venta de gift card es una venta propia, sin productos.
- `gift_cards`: la gift card (vendida o de regalo de la empresa) y su ciclo
  pendiente → activa → usada / anulada. Vencida no se persiste.
- `gift_card_credenciales`: código + clave. Corregir el mail da de baja la
  credencial y crea otra; nunca hay dos vigentes (índice único parcial).
- `gift_card_envios`: cada mail con el PDF y su estado de entrega.
- `gift_card_claves_fallidas`: append-only, para el límite de intentos y el
  reporte de claves mal puestas.
- Configuración de gift cards en `configuracion_sistema`.
- `cambios`: la gift card canjeada, lo que reconoce y la plataforma.
- `gift_cards_virtuales_uso` (sesión 07) no se usó nunca: el canje de
  plataforma pasa a ser un tipo de cambio. Se elimina.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def _enum(nombre: str, *valores: str) -> postgresql.ENUM:
    return postgresql.ENUM(*valores, name=nombre, create_type=False)


ENUMS = {
    "tipo_venta": ("productos", "gift_card"),
    "origen_gift_card": ("venta", "cortesia"),
    "estado_gift_card": ("pendiente", "activa", "usada", "anulada"),
    "motivo_envio_mail": ("venta", "cortesia", "reenvio", "correccion_mail"),
    "estado_envio_mail": ("pendiente", "enviado", "entregado", "rebotado", "error"),
}

SQL_FUNCIONES = """
CREATE OR REPLACE FUNCTION gift_card_bloquear_valor()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.estado <> 'pendiente' AND NEW.valor IS DISTINCT FROM OLD.valor THEN
        RAISE EXCEPTION 'El valor de una gift card emitida no se puede cambiar'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION gift_card_estado_final()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.estado IN ('usada', 'anulada') AND NEW.estado IS DISTINCT FROM OLD.estado THEN
        RAISE EXCEPTION 'Una gift card % no cambia de estado', OLD.estado
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION gift_card_claves_bloquear_modificacion()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION
        '% es de solo inserción (append-only): % no permitido',
        TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$;
"""


def upgrade() -> None:
    bind = op.get_bind()
    for nombre, valores in ENUMS.items():
        postgresql.ENUM(*valores, name=nombre).create(bind, checkfirst=True)

    # --- ventas.tipo ---
    op.add_column(
        "ventas",
        sa.Column("tipo", _enum("tipo_venta", *ENUMS["tipo_venta"]),
                  nullable=False, server_default="productos"),
    )
    op.create_index("ix_ventas_tipo", "ventas", ["tipo"])

    # --- gift_cards ---
    op.create_table(
        "gift_cards",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("origen", _enum("origen_gift_card", *ENUMS["origen_gift_card"]),
                  nullable=False, server_default="venta"),
        sa.Column("venta_id", sa.BigInteger(),
                  sa.ForeignKey("ventas.id", ondelete="RESTRICT"), nullable=True, unique=True),
        sa.Column("punto_de_venta_id", sa.BigInteger(),
                  sa.ForeignKey("puntos_de_venta.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("usuario_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("motivo_emision", sa.Text(), nullable=True),
        sa.Column("valor", sa.Numeric(10, 2), nullable=False),
        sa.Column("descuento", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column("motivo_descuento_id", sa.BigInteger(),
                  sa.ForeignKey("motivos_descuento.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("porcentaje_modificado", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("en_promocion", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("precio_final", sa.Numeric(10, 2), nullable=False),
        sa.Column("mail_comprador", sa.String(255), nullable=False),
        sa.Column("estado", _enum("estado_gift_card", *ENUMS["estado_gift_card"]),
                  nullable=False, server_default="pendiente"),
        sa.Column("fecha_emision", sa.Date(), nullable=True),
        sa.Column("fecha_vencimiento", sa.Date(), nullable=True),
        sa.Column("tyc_version", sa.String(20), nullable=True),
        sa.Column("cambio_uso_id", sa.BigInteger(),
                  sa.ForeignKey("cambios.id", ondelete="RESTRICT"), nullable=True, unique=True),
        sa.Column("fecha_uso", sa.DateTime(), nullable=True),
        sa.Column("usuario_uso_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("punto_de_venta_uso_id", sa.BigInteger(),
                  sa.ForeignKey("puntos_de_venta.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("fecha_anulacion", sa.DateTime(), nullable=True),
        sa.Column("usuario_anulacion_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("motivo_anulacion", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("valor > 0", name="ck_gift_cards_valor_positivo"),
        sa.CheckConstraint("descuento >= 0 AND descuento <= 100", name="ck_gift_cards_descuento_rango"),
        sa.CheckConstraint("precio_final >= 0", name="ck_gift_cards_precio_final"),
        sa.CheckConstraint("descuento = 0 OR motivo_descuento_id IS NOT NULL",
                           name="ck_gift_cards_descuento_con_motivo"),
        sa.CheckConstraint("NOT (en_promocion AND descuento > 0)",
                           name="ck_gift_cards_promocion_o_descuento"),
        sa.CheckConstraint("(estado = 'pendiente') = (fecha_emision IS NULL)",
                           name="ck_gift_cards_emision"),
        sa.CheckConstraint("(estado = 'pendiente') = (fecha_vencimiento IS NULL)",
                           name="ck_gift_cards_vencimiento"),
        sa.CheckConstraint("(estado = 'usada') = (cambio_uso_id IS NOT NULL)",
                           name="ck_gift_cards_uso"),
        sa.CheckConstraint("(estado = 'anulada') = (fecha_anulacion IS NOT NULL)",
                           name="ck_gift_cards_anulacion"),
        sa.CheckConstraint("(origen = 'venta') = (venta_id IS NOT NULL)",
                           name="ck_gift_cards_origen_venta"),
        sa.CheckConstraint(
            "origen <> 'venta' OR (punto_de_venta_id IS NOT NULL AND precio_final > 0)",
            name="ck_gift_cards_venta_con_local_y_cobro",
        ),
        sa.CheckConstraint(
            "origen <> 'cortesia' OR (punto_de_venta_id IS NULL AND precio_final = 0"
            " AND descuento = 0 AND NOT en_promocion AND estado <> 'pendiente'"
            " AND motivo_emision IS NOT NULL)",
            name="ck_gift_cards_cortesia",
        ),
    )
    for col in ("origen", "punto_de_venta_id", "usuario_id", "estado", "fecha_vencimiento"):
        op.create_index(f"ix_gift_cards_{col}", "gift_cards", [col])

    # --- credenciales ---
    op.create_table(
        "gift_card_credenciales",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("gift_card_id", sa.BigInteger(),
                  sa.ForeignKey("gift_cards.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("codigo", sa.String(8), nullable=False, unique=True),
        sa.Column("clave_hash", sa.String(255), nullable=False),
        sa.Column("clave_cifrada", sa.Text(), nullable=False),
        sa.Column("vigente", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("mail_destino", sa.String(255), nullable=False),
        sa.Column("motivo_baja", sa.String(20), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("fecha_baja", sa.DateTime(), nullable=True),
        sa.CheckConstraint("vigente = (fecha_baja IS NULL)", name="ck_gc_credenciales_baja"),
        sa.CheckConstraint("motivo_baja IS NULL OR motivo_baja IN ('correccion_mail', 'anulacion')",
                           name="ck_gc_credenciales_motivo_baja"),
    )
    op.create_index("ix_gift_card_credenciales_gift_card_id", "gift_card_credenciales", ["gift_card_id"])
    op.create_index("uq_gift_card_credencial_vigente", "gift_card_credenciales", ["gift_card_id"],
                    unique=True, postgresql_where=sa.text("vigente"))

    # --- envíos ---
    op.create_table(
        "gift_card_envios",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("gift_card_id", sa.BigInteger(),
                  sa.ForeignKey("gift_cards.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("credencial_id", sa.BigInteger(),
                  sa.ForeignKey("gift_card_credenciales.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("motivo", _enum("motivo_envio_mail", *ENUMS["motivo_envio_mail"]), nullable=False),
        sa.Column("mail_destino", sa.String(255), nullable=False),
        sa.Column("estado", _enum("estado_envio_mail", *ENUMS["estado_envio_mail"]),
                  nullable=False, server_default="pendiente"),
        sa.Column("proveedor_message_id", sa.String(100), nullable=True),
        sa.Column("intentos", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("ultimo_error", sa.Text(), nullable=True),
        sa.Column("usuario_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("enviado_en", sa.DateTime(), nullable=True),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    for col in ("gift_card_id", "estado", "proveedor_message_id"):
        op.create_index(f"ix_gift_card_envios_{col}", "gift_card_envios", [col])

    # --- claves fallidas (append-only) ---
    op.create_table(
        "gift_card_claves_fallidas",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("gift_card_id", sa.BigInteger(),
                  sa.ForeignKey("gift_cards.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("credencial_id", sa.BigInteger(),
                  sa.ForeignKey("gift_card_credenciales.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("usuario_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("punto_de_venta_id", sa.BigInteger(),
                  sa.ForeignKey("puntos_de_venta.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("dispositivo_id", sa.BigInteger(),
                  sa.ForeignKey("dispositivos.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("timestamp", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    for col in ("gift_card_id", "usuario_id", "timestamp"):
        op.create_index(f"ix_gift_card_claves_fallidas_{col}", "gift_card_claves_fallidas", [col])

    op.execute(SQL_FUNCIONES)
    op.execute("""
        CREATE TRIGGER trg_gift_card_valor_inmutable BEFORE UPDATE OF valor ON gift_cards
            FOR EACH ROW EXECUTE FUNCTION gift_card_bloquear_valor();
        CREATE TRIGGER trg_gift_card_estado_final BEFORE UPDATE ON gift_cards
            FOR EACH ROW EXECUTE FUNCTION gift_card_estado_final();
        CREATE TRIGGER trg_gc_claves_no_update BEFORE UPDATE ON gift_card_claves_fallidas
            EXECUTE FUNCTION gift_card_claves_bloquear_modificacion();
        CREATE TRIGGER trg_gc_claves_no_delete BEFORE DELETE ON gift_card_claves_fallidas
            EXECUTE FUNCTION gift_card_claves_bloquear_modificacion();
    """)

    # --- configuración ---
    op.add_column("configuracion_sistema", sa.Column(
        "giftcard_meses_vencimiento", sa.Integer(), nullable=False, server_default="12"))
    op.add_column("configuracion_sistema", sa.Column(
        "giftcard_fisica_habilitada", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("configuracion_sistema", sa.Column(
        "giftcard_fisica_valor", sa.Numeric(10, 2), nullable=True))
    op.add_column("configuracion_sistema", sa.Column(
        "giftcard_plataforma_habilitada", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("configuracion_sistema", sa.Column(
        "giftcard_monto_minimo", sa.Integer(), nullable=True))
    op.add_column("configuracion_sistema", sa.Column(
        "giftcard_monto_maximo", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_config_giftcard_meses", "configuracion_sistema",
                               "giftcard_meses_vencimiento > 0")
    op.create_check_constraint("ck_config_giftcard_fisica_valor", "configuracion_sistema",
                               "giftcard_fisica_valor IS NULL OR giftcard_fisica_valor > 0")
    op.create_check_constraint(
        "ck_config_giftcard_montos", "configuracion_sistema",
        "(giftcard_monto_minimo IS NULL OR giftcard_monto_minimo > 0)"
        " AND (giftcard_monto_maximo IS NULL OR giftcard_monto_maximo > 0)"
        " AND (giftcard_monto_minimo IS NULL OR giftcard_monto_maximo IS NULL"
        "      OR giftcard_monto_minimo <= giftcard_monto_maximo)",
    )

    # --- cambios ---
    op.add_column("cambios", sa.Column(
        "gift_card_id", sa.BigInteger(),
        sa.ForeignKey("gift_cards.id", ondelete="RESTRICT"), nullable=True))
    # Único entre los no cancelados: un canje abandonado (pendiente que se
    # cancela) no bloquea volver a intentarlo. El uso único de verdad lo
    # garantiza `gift_cards.cambio_uso_id` (UPDATE condicional al confirmar).
    op.create_index("uq_cambios_gift_card_id", "cambios", ["gift_card_id"], unique=True,
                    postgresql_where=sa.text("gift_card_id IS NOT NULL AND estado <> 'cancelado'"))
    op.add_column("cambios", sa.Column("valor_gift_card", sa.Numeric(10, 2), nullable=True))
    op.add_column("cambios", sa.Column(
        "plataforma_id", sa.BigInteger(),
        sa.ForeignKey("plataformas_gift_card.id", ondelete="RESTRICT"), nullable=True))
    op.create_check_constraint("ck_cambios_valor_gift_card_positivo", "cambios",
                               "valor_gift_card IS NULL OR valor_gift_card > 0")
    op.create_check_constraint(
        "ck_cambios_valor_gift_card", "cambios",
        "(tipo IN ('gift_card_virtual', 'gift_card_fisica', 'gift_card_plataforma'))"
        " = (valor_gift_card IS NOT NULL)",
    )
    op.create_check_constraint("ck_cambios_gift_card_virtual", "cambios",
                               "(tipo = 'gift_card_virtual') = (gift_card_id IS NOT NULL)")
    op.create_check_constraint("ck_cambios_plataforma", "cambios",
                               "(tipo = 'gift_card_plataforma') = (plataforma_id IS NOT NULL)")

    # --- se va gift_cards_virtuales_uso ---
    op.drop_table("gift_cards_virtuales_uso")


def downgrade() -> None:
    op.create_table(
        "gift_cards_virtuales_uso",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("plataforma_id", sa.BigInteger(),
                  sa.ForeignKey("plataformas_gift_card.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("venta_id", sa.BigInteger(),
                  sa.ForeignKey("ventas.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("monto_consumido", sa.Numeric(10, 2), nullable=False),
        sa.Column("timestamp", sa.DateTime(), nullable=False),
        sa.Column("usuario_id", sa.BigInteger(),
                  sa.ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False),
    )
    op.create_index("ix_gift_cards_virtuales_uso_plataforma_id", "gift_cards_virtuales_uso", ["plataforma_id"])
    op.create_index("ix_gift_cards_virtuales_uso_venta_id", "gift_cards_virtuales_uso", ["venta_id"])

    # Los cambios de canje y las ventas de gift card quedan como filas
    # históricas: pierden el dato de qué gift card fue, no los movimientos.
    op.drop_constraint("ck_cambios_plataforma", "cambios")
    op.drop_constraint("ck_cambios_gift_card_virtual", "cambios")
    op.drop_constraint("ck_cambios_valor_gift_card", "cambios")
    op.drop_constraint("ck_cambios_valor_gift_card_positivo", "cambios")
    op.drop_index("uq_cambios_gift_card_id", "cambios")
    op.drop_column("cambios", "plataforma_id")
    op.drop_column("cambios", "valor_gift_card")
    op.drop_column("cambios", "gift_card_id")

    op.drop_constraint("ck_config_giftcard_montos", "configuracion_sistema")
    op.drop_constraint("ck_config_giftcard_fisica_valor", "configuracion_sistema")
    op.drop_constraint("ck_config_giftcard_meses", "configuracion_sistema")
    for col in ("giftcard_monto_maximo", "giftcard_monto_minimo", "giftcard_plataforma_habilitada",
                "giftcard_fisica_valor", "giftcard_fisica_habilitada", "giftcard_meses_vencimiento"):
        op.drop_column("configuracion_sistema", col)

    op.drop_table("gift_card_claves_fallidas")
    op.drop_table("gift_card_envios")
    op.drop_table("gift_card_credenciales")
    op.drop_table("gift_cards")
    op.execute("DROP FUNCTION IF EXISTS gift_card_claves_bloquear_modificacion()")
    op.execute("DROP FUNCTION IF EXISTS gift_card_estado_final()")
    op.execute("DROP FUNCTION IF EXISTS gift_card_bloquear_valor()")

    op.drop_index("ix_ventas_tipo", "ventas")
    op.drop_column("ventas", "tipo")
    for nombre in ENUMS:
        op.execute(f"DROP TYPE IF EXISTS {nombre}")
