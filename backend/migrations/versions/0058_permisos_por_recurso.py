"""Cada recurso lo decide su propia casilla; la vendedora no da de baja.

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-22

Hasta acá `resolver_permiso` dejaba que el permiso GENERAL de un módulo
habilitara también sus recursos. Una vendedora con "Stock: crear" (para mandar
remitos) podía dar de baja aunque "Baja de stock" dijera No. Desde esta
versión cada recurso lo decide solo su fila, que es lo que muestra la
pantalla de roles.

Para que el cambio de regla no le saque a nadie algo que hoy usa:

1. Se MATERIALIZA lo heredado: si a un rol (o a un override de usuario) le
   falta la fila de un recurso y su fila general tenía TRUE la acción de ese
   recurso, se crea la fila del recurso con esa acción en TRUE. Las filas de
   recurso que ya existían no se tocan: su "No" explícito pasa a valer.
2. Reglas de negocio:
   - El Vendedor nunca da de baja: `stock.baja` crear = FALSE.
   - Cerrar una auditoría de inventario (ajusta el stock) exige
     `stock.auditoria_aprobar`. La tienen Dueño y Distribución (el depósito
     decide); la Cuenta Maestra tiene todo por definición.
3. Se borran los recursos que ningún endpoint exigía (los reportes sueltos y
   el cambio masivo de precios): eran casillas que no hacían nada.
"""

from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None

# Recurso → (módulo, acciones). Copia de `ACCIONES_DE_RECURSO` y
# `MODULO_DE_RECURSO` en este momento: una migración no importa el código de
# la app, que mañana puede ser otro.
_RECURSOS = {
    "dolar.cambio_masivo": ("proveedores", ("editar",)),
    "caja.arqueo": ("caja", ("crear",)),
    "caja.retiro": ("caja", ("crear",)),
    "venta.descuento": ("ventas", ("crear",)),
    "venta.anular": ("ventas", ("eliminar",)),
    "stock.baja": ("stock", ("crear",)),
    "stock.auditoria": ("stock", ("crear",)),
    "stock.auditoria_aprobar": ("stock", ("editar",)),
    "stock.remito_recepcion": ("stock", ("editar",)),
    "stock.motivos_baja": ("stock", ("editar",)),
    "configuracion.promociones": ("configuracion", ("ver", "editar")),
}

_BORRADOS = (
    "reporte.ventas_diarias",
    "reporte.ventas_por_periodo",
    "reporte.stock",
    "reporte.stock_pventa",
    "reporte.ranking_clientes",
    "reporte.ranking_productos",
    "reporte.deuda_clientes",
    "reporte.deuda_proveedores",
    "precio.cambio_masivo",
)

_TABLAS = (("rol_permisos", "rol_id"), ("usuario_permisos", "usuario_id"))


def _poner(tabla: str, dueno: str, recurso: str, modulo: str, accion: str, valor: bool,
           where_dueno: str) -> None:
    """Upsert de una acción de un recurso para los dueños que elige `where_dueno`."""
    op.execute(
        f"""
        INSERT INTO {tabla} ({dueno}, modulo, recurso, puede_{accion})
        SELECT id, '{modulo}', '{recurso}', {str(valor).upper()} FROM {where_dueno}
        ON CONFLICT ({dueno}, modulo, recurso) DO UPDATE SET puede_{accion} = EXCLUDED.puede_{accion}
        """
    )


def upgrade() -> None:
    # 1. Materializar lo que hoy se hereda del general: la fila del recurso
    #    se crea si falta, y cada acción del recurso que el general tenía en
    #    TRUE se prende SOLO en las filas recién creadas.
    for tabla, dueno in _TABLAS:
        for recurso, (modulo, acciones) in _RECURSOS.items():
            columnas = ", ".join(f"puede_{a}" for a in acciones)
            valores = ", ".join(f"g.puede_{a}" for a in acciones)
            algun = " OR ".join(f"g.puede_{a}" for a in acciones)
            op.execute(
                f"""
                INSERT INTO {tabla} ({dueno}, modulo, recurso, {columnas})
                SELECT g.{dueno}, g.modulo, '{recurso}', {valores}
                FROM {tabla} g
                WHERE g.modulo = '{modulo}' AND g.recurso IS NULL AND ({algun})
                  AND NOT EXISTS (
                      SELECT 1 FROM {tabla} r
                      WHERE r.{dueno} = g.{dueno} AND r.modulo = g.modulo
                        AND r.recurso = '{recurso}'
                  )
                """
            )

    # 2. Reglas de negocio.
    _poner("rol_permisos", "rol_id", "stock.baja", "stock", "crear", False,
           "roles WHERE nombre = 'vendedor'")
    _poner("rol_permisos", "rol_id", "stock.auditoria_aprobar", "stock", "editar", True,
           "roles WHERE nombre IN ('dueno', 'distribucion')")

    # 3. Recursos que nadie exigía.
    lista = ", ".join(f"'{r}'" for r in _BORRADOS)
    for tabla, _ in _TABLAS:
        op.execute(f"DELETE FROM {tabla} WHERE recurso IN ({lista})")


def downgrade() -> None:
    # Con la regla vieja lo materializado da lo mismo: queda. Se deshacen las
    # dos reglas de negocio (la baja del vendedor vuelve a como la sembró la
    # 0022) y los recursos borrados vuelven como filas vacías.
    _poner("rol_permisos", "rol_id", "stock.baja", "stock", "crear", True,
           "roles WHERE nombre = 'vendedor'")
    _poner("rol_permisos", "rol_id", "stock.auditoria_aprobar", "stock", "editar", False,
           "roles WHERE nombre IN ('dueno', 'distribucion')")
    for recurso in _BORRADOS:
        modulo = "productos" if recurso.startswith("precio.") else "reportes"
        op.execute(
            f"""
            INSERT INTO rol_permisos (rol_id, modulo, recurso)
            SELECT id, '{modulo}', '{recurso}' FROM roles
            ON CONFLICT (rol_id, modulo, recurso) DO NOTHING
            """
        )
