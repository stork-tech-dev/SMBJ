"""
Borra los productos y todo lo que depende de ellos, para volver a una primera
carga en una base de PRUEBA. Conserva usuarios, clientes, proveedores,
dispositivos, categorías y configuración.

Se corre desde el directorio del backend:

    python -m scripts.reset_productos                  # solo muestra qué borraría
    python -m scripts.reset_productos --ejecutar       # borra, previa confirmación

Vacía también `auditoria`, que por el Principio 3 es de solo inserción. Es una
excepción para bases de prueba, y por eso el script se niega a correr en
producción salvo pedido explícito.
"""

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

from app.core.auditoria import registrar_auditoria
from app.services.producto_fotos import _DIRECTORIO as DIRECTORIO_FOTOS
from config import settings

TABLAS_A_VACIAR = (
    # Catálogo
    "productos", "producto_variantes", "producto_fotos", "stock", "movimientos_stock",
    # Ventas
    "ventas", "venta_items", "venta_pagos",
    # Las fotos de las promos de esas ventas (guardan ids de productos).
    "promociones_aplicadas",
    # Gift cards (sesión 12): vendidas y de regalo, con sus credenciales y mails.
    "gift_cards", "gift_card_credenciales", "gift_card_envios", "gift_card_claves_fallidas",
    # Compras y remitos
    "compras", "compra_items", "remitos", "remito_items",
    # Cambios y retiros de mercadería
    "cambios", "cambio_origenes", "cambio_items_devueltos", "cambio_items_nuevos",
    "retiros_mercaderia",
    # Auditorías de inventario
    "auditorias_inventario", "auditoria_items",
    # Caja
    "turnos", "turno_vendedoras", "arqueos", "arqueo_items", "retiros_efectivo",
    "novedades_caja", "cobros_joyero", "senas",
    # Hoy las notificaciones solo avisan diferencias de los turnos borrados.
    "puntos_cliente", "notificaciones", "auditoria",
)

# `promocion_alcance` se conserva salvo los alcances por producto (ver `vaciar`).
TABLAS_A_CONSERVAR = (
    "alembic_version", "cambio_masivo_dolar_items", "cambios_masivos_dolar", "categorias", "categorias_fidelizacion", "cliente_promociones",
    "clientes", "conceptos_novedad", "configuracion_sistema", "dispositivos",
    "etiqueta_disenos", "etiqueta_disenos_versiones", "etiqueta_formatos",
    "etiqueta_impresoras", "historial_accesos", "medios_de_pago",
    "medios_pago_arqueo_config", "motivo_restriccion", "motivos_baja",
    "motivos_descuento", "planes_cuotas", "plataformas_gift_card", "promocion_alcance",
    "promociones", "proveedor_dolar_historial", "proveedores", "puntos_de_venta",
    "rol_permisos", "roles", "sesiones", "usuario_permisos", "usuarios",
)

# No pertenecen a ninguna tabla, así que RESTART IDENTITY no las reinicia.
SECUENCIAS_DE_NEGOCIO = (
    "productos_codigo_seq", "productos_sku_seq", "ventas_numero_seq", "remitos_numero_seq",
)


def motivo_de_rechazo(entorno_railway: str | None, app_env: str | None) -> str | None:
    """Por qué no se puede correr en este entorno, o None si se puede."""
    if entorno_railway:
        if entorno_railway.lower() == "production":
            return "el entorno de Railway se llama 'production'"
        return None
    if (app_env or "").lower() == "production":
        return "APP_ENV es 'production'"
    return None


def tablas_sin_clasificar(db: Session) -> list[str]:
    """Tablas nuevas sobre las que nadie decidió todavía si se borran o no."""
    existentes = db.execute(
        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    ).scalars()
    return sorted(set(existentes) - set(TABLAS_A_VACIAR) - set(TABLAS_A_CONSERVAR))


def contar_filas(db: Session) -> dict[str, int]:
    return {
        tabla: db.execute(text(f"SELECT count(*) FROM {tabla}")).scalar_one()
        for tabla in TABLAS_A_VACIAR
    }


def nombres_de_fotos(db: Session) -> list[str]:
    """Nombres de archivo de las fotos. `Path.name` descarta cualquier directorio."""
    urls = db.execute(text("SELECT url FROM producto_fotos")).scalars()
    return [Path(url).name for url in urls]


def vaciar(db: Session) -> dict[str, int]:
    """
    Hace el borrado en la transacción de `db`, sin confirmarla.

    TRUNCATE no dispara los triggers por fila que protegen `auditoria` y
    `puntos_cliente`, pero `auditoria` tiene además uno propio contra TRUNCATE.
    Se desactiva solo ese y se reactiva en la misma transacción: si algo falla,
    el rollback también lo deja activo.

    Va SIN CASCADE: si una tabla futura apunta a una de estas y no está en la
    lista, falla en lugar de arrastrar datos sin avisar.
    """
    filas = contar_filas(db)

    # Sin esto, una transacción abierta por la aplicación lo dejaría colgado.
    db.execute(text("SET LOCAL lock_timeout = '15s'"))
    db.execute(text("ALTER TABLE auditoria DISABLE TRIGGER trg_auditoria_no_truncate"))
    db.execute(text(f"TRUNCATE {', '.join(TABLAS_A_VACIAR)} RESTART IDENTITY"))
    db.execute(text("ALTER TABLE auditoria ENABLE TRIGGER trg_auditoria_no_truncate"))
    for secuencia in SECUENCIAS_DE_NEGOCIO:
        db.execute(text(f"ALTER SEQUENCE {secuencia} RESTART WITH 1"))

    # `referencia_id` no tiene FK: apuntaría a productos que ya no existen.
    db.execute(text("DELETE FROM promocion_alcance WHERE tipo_alcance = 'producto'"))

    db.expire_all()
    registrar_auditoria(
        db,
        accion="sistema.reset_productos",
        entidad="productos",
        estado_nuevo={"filas_borradas": filas},
    )
    return filas


def borrar_archivos(nombres: list[str], directorio: Path) -> tuple[int, int, list[str]]:
    """
    Borra solo los archivos indicados y devuelve (borrados, inexistentes, errores).

    Corre después del commit: un error ya no puede deshacer el borrado de la
    base, así que se informa en lugar de cortar.
    """
    borrados = inexistentes = 0
    errores = []
    for nombre in nombres:
        try:
            (directorio / nombre).unlink()
            borrados += 1
        except FileNotFoundError:
            inexistentes += 1
        except OSError as exc:
            errores.append(f"{nombre}: {exc}")
    return borrados, inexistentes, errores


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.reset_productos",
        description="Borra los productos de una base de prueba para empezar de cero.",
    )
    parser.add_argument("--ejecutar", action="store_true", help="borra, previa confirmación")
    parser.add_argument(
        "--conservar-fotos", action="store_true", help="no borra los archivos de las fotos"
    )
    parser.add_argument(
        "--permitir-produccion",
        action="store_true",
        help="permite correr en una base de prueba cuyo entorno se llama 'production'",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    url = make_url(settings.DATABASE_URL)
    entorno_railway = os.environ.get("RAILWAY_ENVIRONMENT_NAME")

    # Motor propio y sin `echo`: el de la aplicación vuelca cada SQL con DEBUG.
    engine = create_engine(url)
    try:
        with Session(engine) as db:
            print(f"Servidor: {url.host}:{url.port or 5432}")
            print(f"Base:     {url.database}")
            print(f"Entorno:  APP_ENV={settings.APP_ENV}, Railway={entorno_railway or '-'}")

            sin_clasificar = tablas_sin_clasificar(db)
            if sin_clasificar:
                print(
                    "\nHay tablas sin clasificar en este script: "
                    f"{', '.join(sin_clasificar)}. No se borró nada."
                )
                return 1

            filas = contar_filas(db)
            print("\nFilas a borrar:")
            for tabla in sorted(filas):
                print(f"  {tabla:<30} {filas[tabla]:>8}")
            print(f"  {'TOTAL':<30} {sum(filas.values()):>8}")
            fotos = nombres_de_fotos(db)
            print(f"\nArchivos de fotos a borrar: {0 if args.conservar_fotos else len(fotos)}")

            if not args.ejecutar:
                print("\nNo se borró nada. Para borrar, agregá --ejecutar.")
                return 0

            motivo = motivo_de_rechazo(entorno_railway, settings.APP_ENV)
            if motivo and not args.permitir_produccion:
                print(f"\nRechazado: {motivo}. No se borró nada.")
                return 1

            if not sys.stdin.isatty():
                print("\nHace falta una terminal interactiva para confirmar. No se borró nada.")
                return 1

            esperado = f"BORRAR {url.database}"
            if input(f"\nEsto no se puede deshacer. Escribí '{esperado}' para confirmar: ") != esperado:
                print("La confirmación no coincide. No se borró nada.")
                return 1

            vaciar(db)
            db.commit()
            print("\nBase vaciada.")
    except Exception as exc:  # noqa: BLE001 - cualquier error revierte la transacción
        print(f"\nError: {exc}\nNo se borró nada.", file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    if args.conservar_fotos:
        return 0

    borrados, inexistentes, errores = borrar_archivos(fotos, DIRECTORIO_FOTOS)
    print(f"Fotos: {borrados} borradas, {inexistentes} ya no estaban.")
    for error in errores:
        print(f"No se pudo borrar {error}", file=sys.stderr)
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
