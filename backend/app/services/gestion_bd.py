"""
Gestión de la base de datos: importaciones masivas desde Excel.

Es la operación más delicada del sistema (carga datos en bloque), así que
tiene dos barreras además de la sesión:

  1. Solo la Cuenta Maestra (lo exige la API con `requiere_cuenta_maestra`).
  2. Una segunda clave, `CLAVE_GESTION_BD`, que vive solo en el entorno.
     Al ingresarla se emite un permiso de corta duración (JWT de tipo
     `gestion_bd`, atado al usuario) que piden los endpoints de importación.

Cada intento de acceso —bueno o malo— queda auditado, y los fallidos
recientes bloquean nuevos intentos para frenar la fuerza bruta.

Importaciones: proveedores, categorías, productos y stock (desde Excel) y
las fotos de los productos (desde una carpeta).
"""

import hashlib
import hmac
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auditoria import registrar_auditoria
from app.core.codigos import CodigoInvalido, sku_migrado
from app.core.utils import ahora_db, normalizar_texto, sin_tildes
from app.models.auditoria import Auditoria
from app.models.categoria import NIVEL_MAXIMO, Categoria
from app.models.producto import Producto, Variante
from app.models.proveedor import EstadoProveedor, OrigenCambioDolar, Proveedor
from app.models.punto_de_venta import PuntoDeVenta
from app.models.usuario import Usuario
from app.services import stock as servicio_stock
from app.services.auth import TokenInvalido, _crear_token, verificar_token
from app.services.categorias import contar_productos, crear_categoria, editar_categoria
from app.services.productos import _validar_descripcion, crear_producto, editar_producto
from app.services.proveedores import _aplicar_cambio_dolar, crear_proveedor
from app.services.roles import ReglaDeNegocio
from config import settings

TIPO_TOKEN = "gestion_bd"
TIPOS_IMPORTACION = ("proveedores", "categorias", "productos", "stock")

ACCION_ACCESO = "gestion_bd.acceso"
ACCION_ACCESO_FALLIDO = "gestion_bd.acceso_fallido"

# Fuerza bruta: tantos fallidos en esa ventana bloquean hasta que venzan.
MAX_FALLIDOS = 5
VENTANA_FALLIDOS = timedelta(minutes=15)


class NoConfigurada(Exception):
    """Falta `CLAVE_GESTION_BD` en el entorno: la sección está deshabilitada."""


class ClaveIncorrecta(Exception):
    """La segunda clave no coincide."""


class Bloqueado(Exception):
    """Demasiados intentos fallidos recientes."""


def configurada() -> bool:
    return bool(settings.CLAVE_GESTION_BD)


def duracion() -> timedelta:
    return timedelta(minutes=settings.GESTION_BD_MINUTOS)


def _fallidos_recientes(db: Session, usuario_id: int) -> int:
    return db.execute(
        select(func.count(Auditoria.id)).where(
            Auditoria.usuario_id == usuario_id,
            Auditoria.accion == ACCION_ACCESO_FALLIDO,
            Auditoria.timestamp >= ahora_db() - VENTANA_FALLIDOS,
        )
    ).scalar_one()


def verificar_clave(
    db: Session, usuario_id: int, clave: str, ip_origen: str | None = None
) -> str:
    """
    Comprueba la segunda clave y devuelve el token de permiso.

    El intento fallido se audita ANTES de lanzar la excepción: quien llama
    tiene que confirmar la transacción igual, o el bloqueo no contaría nada.

    Raises:
        NoConfigurada, Bloqueado, ClaveIncorrecta.
    """
    if not configurada():
        raise NoConfigurada("La gestión de la base de datos no está configurada en el servidor")

    # Contar y registrar tiene que ser atómico: sin el lock, varios intentos
    # simultáneos leen el mismo conteo antes de que ninguno quede auditado y
    # juntos pasan el límite. La fila del usuario queda bloqueada hasta que
    # quien llama confirme (o deshaga) la transacción, así que los intentos
    # del mismo usuario se procesan de a uno.
    db.execute(select(Usuario.id).where(Usuario.id == usuario_id).with_for_update()).first()

    if _fallidos_recientes(db, usuario_id) >= MAX_FALLIDOS:
        raise Bloqueado(
            "Demasiados intentos fallidos. Esperá unos minutos antes de volver a probar"
        )

    # compare_digest no corta en el primer carácter distinto: no deja
    # adivinar la clave midiendo cuánto tarda la respuesta.
    correcta = hmac.compare_digest(
        clave.encode("utf-8"), settings.CLAVE_GESTION_BD.encode("utf-8")
    )
    registrar_auditoria(
        db,
        accion=ACCION_ACCESO if correcta else ACCION_ACCESO_FALLIDO,
        entidad="gestion_bd",
        usuario_id=usuario_id,
        ip_origen=ip_origen,
    )
    if not correcta:
        raise ClaveIncorrecta("Clave incorrecta")

    return _crear_token({"sub": str(usuario_id)}, duracion(), TIPO_TOKEN)


def permiso_vigente(token: str | None, usuario_id: int) -> dict | None:
    """
    Payload del permiso si es válido y es de este usuario; si no, None.

    Atarlo al usuario impide que un token copiado sirva con otra sesión.
    """
    if not token:
        return None
    try:
        payload = verificar_token(token, tipo=TIPO_TOKEN)
    except TokenInvalido:
        return None
    return payload if payload.get("sub") == str(usuario_id) else None


def _abrir_excel(contenido: bytes):
    from openpyxl import load_workbook

    try:
        return load_workbook(BytesIO(contenido), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - zip roto, otro formato, etc.
        raise ReglaDeNegocio("El archivo no es un Excel .xlsx válido") from exc


def importar(
    db: Session, autor: Usuario, tipo: str, contenido: bytes, ip_origen: str | None = None
) -> dict:
    """
    Procesa el .xlsx de una importación.

    Raises:
        ReglaDeNegocio: tipo desconocido o archivo que no es un .xlsx válido.
    """
    if tipo not in TIPOS_IMPORTACION:
        raise ReglaDeNegocio(f"Tipo de importación desconocido: {tipo}")
    if tipo == "proveedores":
        return importar_proveedores(db, autor, contenido, ip_origen)
    if tipo == "categorias":
        return importar_categorias(db, autor, contenido, ip_origen)
    if tipo == "stock":
        return importar_stock(db, autor, contenido, ip_origen)
    return importar_productos(db, autor, contenido, ip_origen)


# ============================================================================
# PROVEEDORES
# ============================================================================

# La hoja con los datos. Si el libro no la tiene, se usa la primera: el
# archivo modelo trae además hojas de documentación que no se importan.
HOJA_PROVEEDORES = "Proveedores"


def _clave_nombre(nombre: str) -> str:
    """Nombre comparable: sin espacios de más, sin tildes y en minúscula."""
    return sin_tildes(normalizar_texto(nombre) or "").lower()


def _es_numero(valor) -> bool:
    if isinstance(valor, bool):
        return False
    if isinstance(valor, (int, float, Decimal)):
        return True
    try:
        Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return False
    return True


def _filas(contenido: bytes, hoja_preferida: str, columnas: int, col_numero: int) -> list[tuple]:
    """
    Filas de datos de un Excel de importación, como `(número de fila, valores)`.

    - Usa la hoja `hoja_preferida` si existe y si no la primera: los archivos
      modelo traen a veces hojas de documentación que no se importan.
    - Las columnas se toman por posición y no por título: los títulos del
      modelo traen saltos de línea y cualquier variación los rompería.
    - Saltea las filas vacías, y la primera si es un encabezado: lo es si la
      columna `col_numero` (que en los datos siempre es un número) no lo es.
    """
    wb = _abrir_excel(contenido)
    try:
        hoja = wb[hoja_preferida] if hoja_preferida in wb.sheetnames else wb.worksheets[0]
        filas = list(hoja.iter_rows(min_col=1, max_col=columnas, values_only=True))
    finally:
        wb.close()

    resultado = []
    for numero, fila in enumerate(filas, start=1):
        valores = (tuple(fila) + (None,) * columnas)[:columnas]
        if all(c is None or str(c).strip() == "" for c in valores):
            continue
        if numero == 1 and not _es_numero(valores[col_numero]):
            continue
        resultado.append((numero, valores))
    return resultado


def _leer_proveedores(contenido: bytes) -> list[dict]:
    """Filas del Excel de proveedores: columna A el nombre, B el dólar."""
    return [
        {"fila": numero, "nombre": nombre, "dolar": dolar}
        for numero, (nombre, dolar) in _filas(contenido, HOJA_PROVEEDORES, 2, col_numero=1)
    ]


def importar_proveedores(
    db: Session, autor: Usuario, contenido: bytes, ip_origen: str | None = None
) -> dict:
    """
    Crea los proveedores nuevos y actualiza el dólar de los que ya existen
    (mismo nombre sin importar mayúsculas, tildes ni espacios). Así el mismo
    archivo se puede volver a subir sin duplicar nada.

    Es todo-o-nada, como la importación del dólar: si alguna fila tiene
    error no se aplica nada y se devuelve la lista completa. Quien llama
    hace el rollback en ese caso.

    El alta y el cambio de dólar pasan por las mismas funciones que la
    pantalla de proveedores, así que historial, auditoría y recálculo de
    precios son los de siempre.
    """
    registros = _leer_proveedores(contenido)
    if not registros:
        raise ReglaDeNegocio("El archivo no tiene filas de proveedores")

    errores: list[dict] = []
    validos: list[tuple[str, str, Decimal]] = []
    vistos: dict[str, int] = {}

    for reg in registros:
        fila = reg["fila"]
        nombre = normalizar_texto(str(reg["nombre"])) if reg["nombre"] is not None else None
        if not nombre:
            errores.append({"fila": fila, "error": "Falta el nombre del proveedor"})
            continue

        clave = _clave_nombre(nombre)
        if clave in vistos:
            errores.append(
                {"fila": fila, "error": f"'{nombre}' está repetido (ya aparece en la fila {vistos[clave]})"}
            )
            continue
        vistos[clave] = fila

        if not _es_numero(reg["dolar"]) or reg["dolar"] is None:
            errores.append({"fila": fila, "error": f"El dólar de '{nombre}' no es un número"})
            continue
        dolar = Decimal(str(reg["dolar"]).strip().replace(",", "."))
        if dolar <= 0:
            errores.append({"fila": fila, "error": f"El dólar de '{nombre}' tiene que ser mayor a cero"})
            continue

        validos.append((clave, nombre, dolar))

    if errores:
        return {"creados": 0, "actualizados": 0, "sin_cambios": 0, "inactivos": [], "errores": errores}

    # Todos los proveedores de una vez: son pocos, y comparar en Python
    # evita una consulta por fila sin poder usar el índice del nombre.
    existentes = {
        _clave_nombre(p.nombre): p for p in db.execute(select(Proveedor)).scalars()
    }

    creados = actualizados = sin_cambios = 0
    inactivos: list[str] = []
    for clave, nombre, dolar in validos:
        proveedor = existentes.get(clave)
        if proveedor is None:
            crear_proveedor(db, autor, nombre, dolar, ip_origen=ip_origen)
            creados += 1
            continue

        cambio = _aplicar_cambio_dolar(
            db, proveedor, dolar, autor, OrigenCambioDolar.IMPORTACION_EXCEL, ip_origen
        )
        if cambio is None:
            sin_cambios += 1
        else:
            actualizados += 1
        # El dólar se actualiza igual, pero no se reactiva: darlo de alta
        # otra vez es una decisión aparte. Se avisa para que se vea.
        if proveedor.estado != EstadoProveedor.ACTIVO:
            inactivos.append(proveedor.nombre)

    resultado = {
        "creados": creados,
        "actualizados": actualizados,
        "sin_cambios": sin_cambios,
        "inactivos": inactivos,
        "errores": [],
    }
    registrar_auditoria(
        db,
        accion="gestion_bd.importar_proveedores",
        entidad="proveedores",
        usuario_id=autor.id,
        estado_nuevo={k: v for k, v in resultado.items() if k != "errores"},
        ip_origen=ip_origen,
    )
    return resultado


# ============================================================================
# CATEGORÍAS
# ============================================================================

HOJA_CATEGORIAS = "Categorias"
_CODIGO = re.compile(r"^\d+(\.\d+)*$")


def _leer_categorias(contenido: bytes) -> list[dict]:
    """
    Filas del Excel de categorías, una por última rama del árbol:
    A–E los nombres de los niveles 1 a 5, F cuántos niveles tiene la fila y
    G el código de orden (un número por nivel: `01.01.02.01`).
    """
    return [
        {"fila": numero, "niveles": list(valores[:NIVEL_MAXIMO]),
         "cantidad": valores[5], "codigo": valores[6]}
        for numero, valores in _filas(contenido, HOJA_CATEGORIAS, 7, col_numero=5)
    ]


def _validar_fila_categoria(reg: dict) -> tuple[list[str], list[int]] | str:
    """Nombres y órdenes de la rama, o el mensaje de error de la fila."""
    cantidad = reg["cantidad"]
    if isinstance(cantidad, float) and cantidad.is_integer():
        cantidad = int(cantidad)
    if isinstance(cantidad, str) and cantidad.strip().isdigit():
        cantidad = int(cantidad.strip())
    if not isinstance(cantidad, int) or isinstance(cantidad, bool) or not 1 <= cantidad <= NIVEL_MAXIMO:
        return f"La cantidad de niveles (columna F) tiene que ser un número de 1 a {NIVEL_MAXIMO}"

    nombres = [normalizar_texto(str(n)) if n is not None else None for n in reg["niveles"]]
    if not all(nombres[:cantidad]):
        return f"Dice {cantidad} nivel(es) pero falta el nombre de alguno de ellos"
    if any(nombres[cantidad:]):
        return f"Dice {cantidad} nivel(es) pero tiene nombres en niveles posteriores"

    codigo = str(reg["codigo"] or "").strip()
    if not _CODIGO.match(codigo):
        return "El código (columna G) tiene que ser números separados por puntos, como 01.02.03"
    ordenes = [int(parte) for parte in codigo.split(".")]
    if len(ordenes) != cantidad:
        return f"El código {codigo} tiene {len(ordenes)} nivel(es) y la fila dice {cantidad}"

    return nombres[:cantidad], ordenes


def _rutas_existentes(db: Session) -> dict[tuple, Categoria]:
    """Todas las categorías de la base, por su ruta de nombres comparables."""
    todas = {c.id: c for c in db.execute(select(Categoria)).scalars()}
    rutas: dict[int, tuple] = {}

    def ruta(c: Categoria) -> tuple:
        if c.id not in rutas:
            padre = todas.get(c.parent_id) if c.parent_id else None
            rutas[c.id] = (ruta(padre) if padre else ()) + (_clave_nombre(c.nombre),)
        return rutas[c.id]

    return {ruta(c): c for c in todas.values()}


def importar_categorias(
    db: Session, autor: Usuario, contenido: bytes, ip_origen: str | None = None
) -> dict:
    """
    Arma el árbol de categorías desde el Excel: cada fila es una rama
    completa, y cada nivel de la rama se crea solo la primera vez que
    aparece (las filas siguientes que comparten el comienzo lo reutilizan).
    El orden de cada categoría sale del número de su nivel en el código.

    Una categoría que ya existe en la misma ruta (sin importar mayúsculas,
    tildes ni espacios) se reutiliza y, si su orden es otro, se corrige: el
    mismo archivo se puede volver a subir sin duplicar nada.

    Todo-o-nada, como proveedores. Alta y edición pasan por el service de
    categorías: nivel máximo, nombres únicos entre hermanos y auditoría son
    los de siempre.
    """
    registros = _leer_categorias(contenido)
    if not registros:
        raise ReglaDeNegocio("El archivo no tiene filas de categorías")

    errores: list[dict] = []
    ramas: list[tuple[list[str], list[int]]] = []
    # Una categoría que ya existe y tiene productos no puede recibir una
    # subcategoría nueva: dejaría de ser la última y sus productos quedarían
    # colgando de una categoría intermedia. Se pasan antes, desde Categorías.
    en_base = _rutas_existentes(db)
    productos_de: dict[int, int] = {}
    # Consistencia entre filas: una ruta tiene un solo código y un código
    # una sola ruta. Se guarda en qué fila apareció primero, para el mensaje.
    codigo_de_ruta: dict[tuple, tuple[str, int]] = {}
    ruta_de_codigo: dict[str, tuple[tuple, int]] = {}
    hojas: dict[tuple, int] = {}

    for reg in registros:
        fila = reg["fila"]
        validada = _validar_fila_categoria(reg)
        if isinstance(validada, str):
            errores.append({"fila": fila, "error": validada})
            continue
        nombres, ordenes = validada
        claves = tuple(_clave_nombre(n) for n in nombres)

        if claves in hojas:
            errores.append({"fila": fila, "error": f"La rama '{' › '.join(nombres)}' está repetida (fila {hojas[claves]})"})
            continue
        hojas[claves] = fila

        error_fila = None
        for nivel in range(1, len(nombres) + 1):
            ruta = claves[:nivel]
            codigo = ".".join(str(o) for o in ordenes[:nivel])
            texto = " › ".join(nombres[:nivel])
            previo = codigo_de_ruta.setdefault(ruta, (codigo, fila))
            if previo[0] != codigo:
                error_fila = f"'{texto}' tiene otro código que en la fila {previo[1]}"
                break
            otra = ruta_de_codigo.setdefault(codigo, (ruta, fila))
            if otra[0] != ruta:
                error_fila = f"El código de '{texto}' ya lo usa otra categoría en la fila {otra[1]}"
                break
        if error_fila is None:
            for nivel in range(1, len(nombres)):
                padre = en_base.get(claves[:nivel])
                if padre is None or claves[:nivel + 1] in en_base:
                    continue
                if padre.id not in productos_de:
                    productos_de[padre.id] = contar_productos(db, padre.id)
                cantidad = productos_de[padre.id]
                if cantidad:
                    error_fila = (
                        f"'{' › '.join(nombres[:nivel])}' tiene {cantidad} "
                        f"producto{'s' if cantidad != 1 else ''}: pasalos a otra "
                        "categoría antes de crearle subcategorías"
                    )
                    break
        if error_fila:
            errores.append({"fila": fila, "error": error_fila})
            continue
        ramas.append((nombres, ordenes))

    if errores:
        return {"creados": 0, "actualizados": 0, "sin_cambios": 0, "inactivos": [], "errores": errores}

    existentes = _rutas_existentes(db)
    # Cada categoría se cuenta una sola vez aunque aparezca en muchas ramas.
    vistas: set[tuple] = set()
    creados = actualizados = sin_cambios = 0

    for nombres, ordenes in ramas:
        padre_id = None
        ruta: tuple = ()
        for nombre, orden in zip(nombres, ordenes):
            ruta += (_clave_nombre(nombre),)
            categoria = existentes.get(ruta)
            if categoria is None:
                categoria = crear_categoria(
                    db, autor, nombre, parent_id=padre_id, orden=orden, ip_origen=ip_origen
                )
                existentes[ruta] = categoria
                creados += 1
            elif ruta not in vistas:
                if categoria.orden != orden:
                    editar_categoria(db, autor, categoria.id, orden=orden, ip_origen=ip_origen)
                    actualizados += 1
                else:
                    sin_cambios += 1
            vistas.add(ruta)
            padre_id = categoria.id

    resultado = {
        "creados": creados,
        "actualizados": actualizados,
        "sin_cambios": sin_cambios,
        "inactivos": [],
        "errores": [],
    }
    registrar_auditoria(
        db,
        accion="gestion_bd.importar_categorias",
        entidad="categorias",
        usuario_id=autor.id,
        estado_nuevo={k: v for k, v in resultado.items() if k not in ("errores", "inactivos")},
        ip_origen=ip_origen,
    )
    return resultado


# ============================================================================
# PRODUCTOS (migración del sistema viejo)
# ============================================================================

HOJA_PRODUCTOS = "Productos"
_COLUMNAS_PRODUCTOS = 11
_LARGO_SKU_PROVEEDOR = 30
_CENTAVO = Decimal("0.01")


def _leer_productos(contenido: bytes) -> list[dict]:
    """
    Filas del Excel de productos: A código del sistema viejo, B descripción,
    C SKU del proveedor, D nombre del proveedor, E–I la rama de la categoría
    (niveles 1 a 5, vacíos los que no llega), J precio USD, K stock inicial.
    """
    return [
        {"fila": numero, "codigo": v[0], "descripcion": v[1], "sku_proveedor": v[2],
         "proveedor": v[3], "niveles": list(v[4:9]), "precio": v[9], "stock": v[10]}
        for numero, v in _filas(contenido, HOJA_PRODUCTOS, _COLUMNAS_PRODUCTOS, col_numero=0)
    ]


def _entero(valor) -> int | None:
    """El valor como entero si lo es (también 31.0 o "31"), o None."""
    if isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float) and valor.is_integer():
        return int(valor)
    if isinstance(valor, str) and valor.strip().lstrip("-").isdigit():
        return int(valor.strip())
    return None


def _validar_fila_producto(
    reg: dict, proveedores: dict[str, Proveedor], rutas: dict[tuple, Categoria],
    con_hijos: set[int] | None = None,
) -> dict | str:
    """Los datos listos para el alta, o el mensaje de error de la fila."""
    codigo = _entero(reg["codigo"])
    try:
        sku = sku_migrado(codigo)
    except CodigoInvalido as exc:
        return str(exc)

    try:
        descripcion = _validar_descripcion(str(reg["descripcion"] or ""))
    except ReglaDeNegocio as exc:
        return str(exc)

    sku_proveedor = normalizar_texto(str(reg["sku_proveedor"])) if reg["sku_proveedor"] is not None else None
    if sku_proveedor and len(sku_proveedor) > _LARGO_SKU_PROVEEDOR:
        return f"El SKU del proveedor no puede pasar de {_LARGO_SKU_PROVEEDOR} caracteres"

    nombre_proveedor = normalizar_texto(str(reg["proveedor"] or ""))
    if not nombre_proveedor:
        return "Falta el proveedor"
    proveedor = proveedores.get(_clave_nombre(nombre_proveedor))
    if proveedor is None:
        return f"No existe el proveedor '{nombre_proveedor}'"

    niveles = [normalizar_texto(str(n)) if n is not None else None for n in reg["niveles"]]
    while niveles and not niveles[-1]:
        niveles.pop()
    if not niveles:
        return "Falta la categoría (columnas E a I)"
    if not all(niveles):
        return "La categoría tiene un nivel vacío en el medio (columnas E a I)"
    categoria = rutas.get(tuple(_clave_nombre(n) for n in niveles))
    if categoria is None:
        return f"No existe la categoría '{' › '.join(niveles)}'"
    # Un producto va siempre en la última categoría de su rama.
    if con_hijos is not None and categoria.id in con_hijos:
        return f"La categoría '{' › '.join(niveles)}' no es la última: elegí una subcategoría"

    if not _es_numero(reg["precio"]):
        return "El precio USD tiene que ser un número"
    precio = Decimal(str(reg["precio"]).strip().replace(",", "."))
    if precio <= 0:
        return "El precio USD tiene que ser mayor a cero"
    if precio != precio.quantize(_CENTAVO):
        return "El precio USD no puede tener más de 2 decimales"

    stock = _entero(reg["stock"]) if reg["stock"] not in (None, "") else 0
    if stock is None or stock < 0:
        return "El stock inicial tiene que ser un número entero, cero o mayor"

    return {
        "codigo": codigo, "sku": sku, "descripcion": descripcion,
        "sku_proveedor": sku_proveedor, "proveedor": proveedor,
        "categoria": categoria, "precio": precio, "stock": stock,
    }


def importar_productos(
    db: Session, autor: Usuario, contenido: bytes, ip_origen: str | None = None
) -> dict:
    """
    Migra los productos del sistema viejo conservando su código: el número
    de la columna A se completa con ceros a 5 dígitos (31 → `00031`) y ese es
    el SKU, con su variante BASE, su dígito verificador y su DataMatrix. Las
    altas posteriores siguen tomando el SKU de la secuencia, con letras, así
    que los dos formatos no se pisan (ver `app/core/codigos.py`).

    El alta pasa por `crear_producto`: precio en pesos con el dólar del
    proveedor (como el formulario), variante BASE, stock en cada ubicación,
    stock inicial ingresado al CD y auditoría.

    - Si el código ya existe, se actualizan descripción, SKU del proveedor,
      categoría y precio USD; el stock no se vuelve a sumar y el proveedor no
      se cambia (si el archivo trae otro, es un error). Así el archivo se
      puede volver a subir.
    - El sistema no admite dos productos con la misma descripción, proveedor
      y categoría. El primero conserva el nombre y a los siguientes se les
      agrega el código al final: "Aro de acero (1234)". Se decide siempre en
      el mismo orden, así que volver a subir el archivo da "sin cambios".

    Todo-o-nada, como las otras importaciones.
    """
    registros = _leer_productos(contenido)
    if not registros:
        raise ReglaDeNegocio("El archivo no tiene filas de productos")

    proveedores = {_clave_nombre(p.nombre): p for p in db.execute(select(Proveedor)).scalars()}
    rutas = _rutas_existentes(db)
    # Las categorías que tienen subcategorías: ahí no va un producto.
    con_hijos = {
        c.parent_id for c in rutas.values() if c.parent_id is not None
    }
    existentes = {
        p.sku: p
        for p in db.execute(select(Producto)).unique().scalars()
    }

    errores: list[dict] = []
    validos: list[tuple[int, dict]] = []
    fila_de_codigo: dict[int, int] = {}

    for reg in registros:
        fila = reg["fila"]
        datos = _validar_fila_producto(reg, proveedores, rutas, con_hijos)
        if isinstance(datos, str):
            errores.append({"fila": fila, "error": datos})
            continue
        previa = fila_de_codigo.setdefault(datos["codigo"], fila)
        if previa != fila:
            errores.append({"fila": fila, "error": f"El código {datos['codigo']} está repetido (fila {previa})"})
            continue

        actual = existentes.get(datos["sku"])
        if actual is not None and actual.proveedor_id != datos["proveedor"].id:
            errores.append({"fila": fila, "error": (
                f"El producto {datos['sku']} ya existe con el proveedor "
                f"'{actual.proveedor.nombre}': el proveedor no se cambia"
            )})
            continue
        if actual is None and datos["proveedor"].estado != EstadoProveedor.ACTIVO:
            errores.append({"fila": fila, "error": f"El proveedor '{datos['proveedor'].nombre}' está dado de baja"})
            continue
        validos.append((fila, datos))

    if errores:
        return {"creados": 0, "actualizados": 0, "sin_cambios": 0, "inactivos": [], "errores": errores}

    # Quién tiene cada descripción en cada proveedor y categoría: primero los
    # productos de la base, después los del archivo en orden de fila.
    def clave(descripcion: str, proveedor_id: int, categoria_id: int) -> tuple:
        return (_clave_nombre(descripcion), proveedor_id, categoria_id)

    duenio = {clave(p.descripcion, p.proveedor_id, p.categoria_id): p.sku for p in existentes.values()}

    creados = actualizados = sin_cambios = 0
    for fila, d in validos:
        k = clave(d["descripcion"], d["proveedor"].id, d["categoria"].id)
        if duenio.setdefault(k, d["sku"]) != d["sku"]:
            d["descripcion"] = f"{d['descripcion']} ({d['codigo']})"
            duenio.setdefault(clave(d["descripcion"], d["proveedor"].id, d["categoria"].id), d["sku"])

        try:
            actual = existentes.get(d["sku"])
            if actual is None:
                crear_producto(
                    db, autor,
                    categoria_id=d["categoria"].id,
                    proveedor_id=d["proveedor"].id,
                    precio_usd=d["precio"],
                    descripcion=d["descripcion"],
                    sku_proveedor=d["sku_proveedor"],
                    stock_inicial=d["stock"],
                    ip_origen=ip_origen,
                    sku=d["sku"],
                )
                creados += 1
                continue

            cambios: dict = {}
            if actual.descripcion != d["descripcion"]:
                cambios["descripcion"] = d["descripcion"]
            if actual.sku_proveedor != d["sku_proveedor"]:
                # "" y no None: None en `editar_producto` es "no lo toques".
                cambios["sku_proveedor"] = d["sku_proveedor"] or ""
            if actual.categoria_id != d["categoria"].id:
                cambios["categoria_id"] = d["categoria"].id
            if actual.precio_usd != d["precio"]:
                cambios["precio_usd"] = d["precio"]
            if cambios:
                editar_producto(db, autor, actual.id, ip_origen=ip_origen, **cambios)
                actualizados += 1
            else:
                sin_cambios += 1
        except ReglaDeNegocio as exc:
            # Lo que solo se descubre al aplicar (ej. una descripción con el
            # código agregado que igual choca): se informa como error de la
            # fila y quien llama deshace todo.
            errores.append({"fila": fila, "error": str(exc)})

    if errores:
        return {"creados": 0, "actualizados": 0, "sin_cambios": 0, "inactivos": [], "errores": errores}

    resultado = {
        "creados": creados,
        "actualizados": actualizados,
        "sin_cambios": sin_cambios,
        "inactivos": [],
        "errores": [],
    }
    registrar_auditoria(
        db,
        accion="gestion_bd.importar_productos",
        entidad="productos",
        usuario_id=autor.id,
        estado_nuevo={k: v for k, v in resultado.items() if k not in ("errores", "inactivos")},
        ip_origen=ip_origen,
    )
    return resultado


# ============================================================================
# STOCK
# ============================================================================

# El reporte "Productos por Pto. de Vta." del sistema viejo. Si el libro no
# tiene esa hoja, se usa la primera.
HOJA_STOCK = "Productos por Pto. de Vta."
_COL_CODIGO_STOCK = 2   # C
_COL_PRIMER_PUNTO = 4   # E
# Después de los puntos de venta el reporte trae el total: ahí se corta.
_FIN_DE_PUNTOS = "total"
_NOTA_STOCK = "Carga de stock desde Excel"


def _vacia(valor) -> bool:
    return valor is None or str(valor).strip() == ""


def _leer_stock(contenido: bytes) -> tuple[list[str], list[dict]]:
    """
    Los códigos de los puntos de venta (fila 1, desde la columna E hasta la
    primera vacía o "TOTAL") y las filas de datos: C el código del producto
    y, en el mismo orden, la cantidad de cada punto de venta.
    """
    wb = _abrir_excel(contenido)
    try:
        hoja = wb[HOJA_STOCK] if HOJA_STOCK in wb.sheetnames else wb.worksheets[0]
        filas = [tuple(f) for f in hoja.iter_rows(values_only=True)]
    finally:
        wb.close()
    if not filas:
        raise ReglaDeNegocio("El archivo está vacío")

    columnas: list[int] = []
    codigos: list[str] = []
    encabezado = filas[0]
    for i in range(_COL_PRIMER_PUNTO, len(encabezado)):
        titulo = normalizar_texto(str(encabezado[i] or "")) or ""
        if not titulo or titulo.lower() == _FIN_DE_PUNTOS:
            break
        columnas.append(i)
        codigos.append(titulo.upper())
    if not codigos:
        raise ReglaDeNegocio(
            "La fila 1 no tiene los códigos de los puntos de venta a partir de la columna E"
        )

    registros = []
    for numero, fila in enumerate(filas[1:], start=2):
        if all(_vacia(c) for c in fila):
            continue
        valor = lambda i: fila[i] if i < len(fila) else None  # noqa: E731
        registros.append({
            "fila": numero,
            "codigo": valor(_COL_CODIGO_STOCK),
            "cantidades": [valor(i) for i in columnas],
        })
    return codigos, registros


def _variantes_por_sku(db: Session, skus) -> dict[str, dict]:
    """Por SKU: si es de stock infinito y los ids de sus variantes (la base primero)."""
    productos: dict[str, dict] = {}
    skus = list(skus)
    for i in range(0, len(skus), _BLOQUE_SKUS):
        consulta = (
            select(Producto.sku, Producto.stock_infinito, Variante.id, Variante.es_base)
            .join(Variante, Variante.producto_id == Producto.id)
            .where(Producto.sku.in_(skus[i:i + _BLOQUE_SKUS]))
            .order_by(Producto.sku, Variante.es_base.desc(), Variante.id)
        )
        for sku, infinito, variante_id, es_base in db.execute(consulta):
            info = productos.setdefault(sku, {"infinito": infinito, "variantes": [], "base": None})
            info["variantes"].append(variante_id)
            if es_base:
                info["base"] = variante_id
    return productos


def importar_stock(
    db: Session, autor: Usuario, contenido: bytes, ip_origen: str | None = None
) -> dict:
    """
    Reemplaza el stock de cada producto en cada punto de venta por el del
    archivo: C el código del sistema viejo (31 → `00031`) y desde la columna
    E un punto de venta por columna, con su código en la fila 1 (STC, MPO…).

    - La cantidad es obligatoria en cada celda y pisa la que hay, sea mayor o
      menor. Cada diferencia queda como un movimiento `ajuste_auditoria`
      (ver `servicio_stock.fijar_cantidades`).
    - Los puntos de venta que no son columna del archivo no se tocan, y las
      columnas con un código que el sistema no tiene se ignoran (van a
      `omitidos`): se importan las de los puntos de venta que sí existen.
    - Se saltean, y se informan en `omitidos`, los códigos sin producto, los
      productos de stock infinito (no llevan cuenta) y los que tienen
      variantes: el archivo trae un total por producto y no hay cómo
      repartirlo entre ellas.

    Todo-o-nada ante un error de formato, como las otras importaciones.
    Volver a subir el mismo archivo da "sin cambios".
    """
    codigos, registros = _leer_stock(contenido)
    if not registros:
        raise ReglaDeNegocio("El archivo no tiene filas de productos")

    puntos = {p.codigo.upper(): p for p in db.execute(select(PuntoDeVenta)).scalars()}
    errores: list[dict] = []
    for codigo in sorted(set(codigos)):
        if codigos.count(codigo) > 1:
            errores.append({"fila": 1, "error": f"El punto de venta {codigo} está en más de una columna"})
    # Las columnas de puntos de venta que el sistema no tiene se ignoran (y se
    # informan): el resto del archivo se importa igual.
    usar = [i for i, codigo in enumerate(codigos) if codigo in puntos]
    columnas_omitidas = [
        f"Columna {codigo}: no es un punto de venta del sistema, no se importó"
        for codigo in dict.fromkeys(codigos) if codigo not in puntos
    ]
    if not usar:
        errores.append({"fila": 1, "error": "Ninguna columna es un punto de venta del sistema"})

    validos: list[tuple[str, list[int]]] = []
    fila_de_sku: dict[str, int] = {}
    for reg in registros:
        fila = reg["fila"]
        try:
            sku = sku_migrado(_entero(reg["codigo"]))
        except CodigoInvalido as exc:
            errores.append({"fila": fila, "error": str(exc)})
            continue

        cantidades: list[int] = []
        for i in usar:
            codigo, valor = codigos[i], reg["cantidades"][i]
            cantidad = _entero(valor)
            if cantidad is None:
                errores.append({"fila": fila, "error": (
                    f"Falta la cantidad de {codigo}" if _vacia(valor)
                    else f"La cantidad de {codigo} tiene que ser un número entero: {valor}"
                )})
                break
            cantidades.append(cantidad)
        else:
            previa = fila_de_sku.setdefault(sku, fila)
            if previa != fila:
                errores.append({"fila": fila, "error": f"El producto {sku} está repetido (fila {previa})"})
                continue
            validos.append((sku, cantidades))

    if errores:
        return {"creados": 0, "actualizados": 0, "sin_cambios": 0, "inactivos": [],
                "omitidos": [], "errores": errores}

    productos = _variantes_por_sku(db, (sku for sku, _ in validos))
    omitidos: list[str] = list(columnas_omitidas)
    objetivos: dict[tuple[int, int], int] = {}
    aplicados = 0
    for sku, cantidades in validos:
        info = productos.get(sku)
        if info is None:
            omitidos.append(f"{sku}: no existe en el sistema")
        elif info["infinito"]:
            omitidos.append(f"{sku}: es de stock infinito")
        elif len(info["variantes"]) > 1 or info["base"] is None:
            omitidos.append(f"{sku}: tiene variantes, el stock se carga en cada una")
        else:
            aplicados += 1
            for i, cantidad in zip(usar, cantidades):
                objetivos[(info["base"], puntos[codigos[i]].id)] = cantidad

    cambiadas = servicio_stock.fijar_cantidades(db, autor, objetivos, notas=_NOTA_STOCK)

    resultado = {
        "creados": 0,
        "actualizados": len(cambiadas),
        "sin_cambios": aplicados - len(cambiadas),
        "inactivos": [],
        "omitidos": omitidos,
        "errores": [],
    }
    registrar_auditoria(
        db,
        accion="gestion_bd.importar_stock",
        entidad="stock",
        usuario_id=autor.id,
        estado_nuevo={
            "puntos_de_venta": [codigos[i] for i in usar],
            "actualizados": resultado["actualizados"],
            "sin_cambios": resultado["sin_cambios"],
            "omitidos": len(omitidos),
        },
        ip_origen=ip_origen,
    )
    return resultado


# ============================================================================
# FOTOS DE PRODUCTOS
# ============================================================================

# Extensiones que se tienen en cuenta al leer la carpeta. El formato real lo
# decide `producto_fotos` por los bytes del archivo, no por la extensión.
EXTENSIONES_FOTO = (".jpg", ".jpeg", ".png", ".gif", ".webp")

ACCION_IMPORTAR_FOTOS = "gestion_bd.importar_fotos"


def sku_de_archivo(nombre: str) -> str | None:
    """
    SKU del producto al que corresponde una imagen, según su nombre: el
    código del sistema viejo con ceros a 5, como la importación de productos.

    '00031.jpg' → '00031'; '31.jpg' y '000031.jpg' también. None si no es
    una imagen, si el nombre no es solo dígitos ('-00007.jpg') o si el
    número no entra en un código (más de 99999).
    """
    base = nombre.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    raiz, punto, extension = base.rpartition(".")
    if not punto or f".{extension.lower()}" not in EXTENSIONES_FOTO:
        return None
    if not raiz.isascii() or not raiz.isdigit():
        return None
    try:
        return sku_migrado(int(raiz))
    except CodigoInvalido:
        return None


# PostgreSQL acepta hasta 65535 parámetros por consulta y una carpeta trae
# decenas de miles de nombres: se consulta por bloques.
_BLOQUE_SKUS = 5000


def _productos_por_sku(db: Session, skus) -> dict[str, int]:
    """{sku: producto_id} de los que existen."""
    skus = sorted(set(skus))
    encontrados: dict[str, int] = {}
    for i in range(0, len(skus), _BLOQUE_SKUS):
        bloque = skus[i:i + _BLOQUE_SKUS]
        consulta = select(Producto.sku, Producto.id).where(Producto.sku.in_(bloque))
        encontrados.update({sku: id_ for sku, id_ in db.execute(consulta)})
    return encontrados


def analizar_fotos(db: Session, nombres: list[str]) -> dict:
    """
    Con solo los nombres de los archivos de la carpeta: cuáles tienen
    producto. Así el navegador sube únicamente esas.
    """
    skus = {n: sku_de_archivo(n) for n in nombres}
    productos = _productos_por_sku(db, {s for s in skus.values() if s})
    asociables = [{"nombre": n, "sku": s} for n, s in skus.items() if s in productos]
    invalidos = sum(1 for s in skus.values() if s is None)
    return {
        "asociables": asociables,
        "sin_producto": len(skus) - invalidos - len(asociables),
        "nombre_invalido": invalidos,
    }


def importar_fotos(
    db: Session,
    autor: Usuario,
    archivos: list[tuple[str, bytes]],
    ip_origen: str | None = None,
) -> dict:
    """
    Agrega cada imagen como una foto más de su producto (tope 5).

    No es todo-o-nada como las importaciones de Excel: cada archivo se
    resuelve solo y un error (no es una imagen, pesa demasiado) se informa
    y se sigue con el próximo. Quien llama confirma la tanda.

    Volver a importar la misma carpeta no duplica: el archivo se guarda con
    el hash de su contenido en el nombre, y si el producto ya tiene una foto
    con ese hash, se saltea.
    """
    from app.models.producto_foto import MAX_FOTOS_POR_PRODUCTO, ProductoFoto
    from app.services.producto_fotos import subir_foto

    productos = _productos_por_sku(db, {s for s in (sku_de_archivo(n) for n, _ in archivos) if s})
    resultado = {"asociadas": 0, "ya_estaban": 0, "con_5_fotos": 0, "sin_producto": 0, "errores": []}

    for nombre, contenido in archivos:
        producto_id = productos.get(sku_de_archivo(nombre) or "")
        if producto_id is None:
            resultado["sin_producto"] += 1
            continue

        sufijo = "i" + hashlib.sha256(contenido).hexdigest()[:16]
        fotos = db.execute(
            select(ProductoFoto.url).where(
                ProductoFoto.producto_id == producto_id, ProductoFoto.variante_id.is_(None)
            )
        ).scalars().all()
        if any(f"_{sufijo}." in url for url in fotos):
            resultado["ya_estaban"] += 1
            continue
        if len(fotos) >= MAX_FOTOS_POR_PRODUCTO:
            resultado["con_5_fotos"] += 1
            continue

        try:
            with db.begin_nested():
                subir_foto(db, autor, producto_id, contenido, ip_origen=ip_origen, sufijo=sufijo)
        except ReglaDeNegocio as exc:
            resultado["errores"].append({"archivo": nombre, "error": str(exc)})
            continue
        resultado["asociadas"] += 1

    registrar_auditoria(
        db,
        accion=ACCION_IMPORTAR_FOTOS,
        entidad="producto_fotos",
        usuario_id=autor.id,
        estado_nuevo={**{k: v for k, v in resultado.items() if k != "errores"},
                      "errores": len(resultado["errores"])},
        ip_origen=ip_origen,
    )
    return resultado
