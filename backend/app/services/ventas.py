"""
El flujo de venta: del primer código escaneado hasta el stock descontado.

Dos ideas gobiernan este archivo.

**La venta se arma sobre la base, no en memoria.** Desde el primer producto
hay una fila `en_curso` con sus ítems. Una vendedora a la que se le cierra
la app o se le cae la sesión encuentra su venta donde la dejó, y el banner
"tenés una venta sin concluir" del home sale de acá.

**Nada pasa hasta confirmar.** Mientras la venta está `en_curso` no se tocó
el stock, ni los puntos, ni el saldo de ninguna seña: es un carrito. Al
confirmar, esas tres cosas y la auditoría se escriben en UNA transacción. Si
cualquiera falla, no queda ninguna aplicada — una venta que descontó stock
pero no sumó puntos es peor que una venta que no ocurrió.

Los importes se recalculan enteros en `_recalcular()` después de cada cambio,
y no se van parcheando de a poco. Es más trabajo por request y es a propósito:
un total que se ajusta sumando y restando deltas se despega de sus ítems al
primer camino que alguien se olvide de actualizar, y el error no se ve hasta
que la caja no cierra.
"""

import secrets
import string
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.auditoria import registrar_auditoria, snapshot
from app.core.codigos import codigo_es_valido
from app.core.device_scope import DeviceScope
from app.core.permisos import ROL_VENDEDOR
from app.core.utils import ahora_db, redondear, redondear_hacia_abajo
from app.models.cambio import Cambio, diferencia_cobrada
from app.models.cliente import TipoPunto
from app.models.dispositivo import Dispositivo
from app.models.medio_pago import MedioDePago, PlanCuotas
from app.models.producto import Producto, Variante
from app.models.promocion import Promocion, TipoPromocion
from app.models.punto_de_venta import PuntoDeVenta
from app.models.stock import TipoMovimiento
from app.models.turno import Turno
from app.models.usuario import Usuario
from app.models.venta import EstadoVenta, MotivoDescuento, TipoVenta, Venta, VentaItem, VentaPago
from app.services import clientes as servicio_clientes
from app.services import configuracion as servicio_configuracion
from app.services import descuentos as servicio_descuentos
from app.services import fidelizacion as servicio_fidelizacion
from app.services import medios_pago as servicio_medios
from app.services import promociones as servicio_promociones
from app.services import senas as servicio_senas
from app.services import stock as servicio_stock
from app.services.roles import NoEncontrado, ReglaDeNegocio
from app.services.turnos import bloquear_caja, obtener_turno_activo, turno_para_operar

# Alfabeto del código de cambio. Sin I, O, 0 ni 1: la vendedora lo copia a
# mano al ticket de papel y después alguien lo tipea para hacer el cambio.
# Un cero que se lee como O es un cambio que no se puede buscar.
_ALFABETO_CAMBIO = "".join(
    c for c in (string.ascii_uppercase + string.digits) if c not in "IO01"
)
LARGO_CODIGO_CAMBIO = 4

# Cuántos medios de pago admite una venta. Dos: efectivo + tarjeta cubre lo
# que pasa en el mostrador, y con tres la pantalla del celular se vuelve
# impracticable.
MAX_MEDIOS_DE_PAGO = 2


# ============================================================================
# NUMERACIÓN Y CÓDIGO DE CAMBIO
# ============================================================================


def _siguiente_numero(db: Session) -> str:
    """
    Correlativo de la venta, formato V-000001.

    De una SEQUENCE y no de MAX(numero)+1: dos cajas confirmando al mismo
    tiempo sacan números distintos sin bloquearse.
    """
    numero = db.execute(select(func.nextval("ventas_numero_seq"))).scalar_one()
    return f"V-{numero:06d}"


def generar_codigo_cambio(db: Session) -> str:
    """
    Código alfanumérico de 4 caracteres, único, para el ticket de cambio.

    No se imprime: en los locales no hay impresoras conectadas al sistema.
    La vendedora lo copia a mano al ticket de papel, y por eso el alfabeto
    excluye los caracteres que se confunden al leer una letra manuscrita.

    Es aleatorio y no correlativo a propósito: un código secuencial dejaría
    adivinar el de la venta siguiente, y con él se puede pedir un cambio.

    Es el único generador: lo usan la venta, el cambio (para lo que se lleva
    el cliente) y el retiro de mercadería, así todos los códigos tienen el
    mismo largo y el mismo alfabeto.

    Reintenta ante una colisión en vez de confiar en que no va a pasar. Con
    32^4 (~1 millón) combinaciones es poco probable, pero "poco probable" no
    es "imposible" y el UNIQUE de la base cortaría la confirmación.
    """
    for _ in range(10):
        codigo = "".join(secrets.choice(_ALFABETO_CAMBIO) for _ in range(LARGO_CODIGO_CAMBIO))
        if not codigo_cambio_en_uso(db, codigo):
            return codigo
    raise ReglaDeNegocio(
        "No se pudo generar un código de cambio único: reintentá la confirmación"
    )


def codigo_cambio_en_uso(db: Session, codigo: str) -> bool:
    """
    Si el código ya identifica algo que se puede cambiar.

    Hay tres lugares que emiten códigos de cambio —ventas, cambios (para los
    productos nuevos) y retiros de mercadería de empleadas— y el módulo de
    cambios los busca a todos por el mismo campo del ticket. Un código
    repetido entre dos de ellos haría ambigua la búsqueda, así que la
    unicidad se controla contra los tres en un solo lugar.
    """
    from app.models.cambio import Cambio
    from app.models.operaciones_caja import RetiroMercaderia

    for columna in (
        Venta.codigo_cambio,
        Cambio.codigo_cambio_nuevo,
        RetiroMercaderia.codigo_cambio,
    ):
        if db.execute(select(columna).where(columna == codigo).limit(1)).first():
            return True
    return False


# ============================================================================
# LECTURA
# ============================================================================


def obtener_venta(db: Session, venta_id: int, scope: DeviceScope | None = None) -> Venta:
    """
    Una venta, verificando que este dispositivo pueda verla.

    El scope se exige acá y no solo en el endpoint: es la última barrera
    antes de devolver datos de otro local, y así cualquier camino nuevo que
    llame a esta función lo respeta sin tener que acordarse.
    """
    venta = db.get(Venta, venta_id)
    if venta is None:
        raise NoEncontrado("Venta inexistente")
    if scope is not None:
        scope.exigir(venta.punto_de_venta_id)
    return venta


def venta_en_curso(db: Session, usuario_id: int, punto_de_venta_id: int) -> Venta | None:
    """
    La venta sin concluir de esta vendedora en este local, si la hay.

    Es lo que alimenta el banner del home mobile. Va por (usuario, local) y
    no por dispositivo: la vendedora puede haber arrancado la venta en un
    celular y seguirla en otro del mismo local.
    """
    return (
        db.execute(
            select(Venta)
            .where(
                Venta.usuario_id == usuario_id,
                Venta.punto_de_venta_id == punto_de_venta_id,
                Venta.estado == EstadoVenta.EN_CURSO,
            )
            .order_by(Venta.created_at.desc())
        )
        .scalars()
        .first()
    )


def por_codigo_cambio(db: Session, codigo: str) -> Venta:
    """
    La venta original a partir del código del ticket de cambio.

    Insensible a mayúsculas: quien lo tipea lo está copiando de un papel
    escrito a mano.
    """
    limpio = (codigo or "").strip().upper()
    if not limpio:
        raise NoEncontrado("Hay que ingresar un código de cambio")

    venta = db.execute(
        select(Venta).where(Venta.codigo_cambio == limpio)
    ).scalar_one_or_none()
    if venta is None:
        raise NoEncontrado(f"No hay ninguna venta con el código de cambio {limpio}")
    return venta


def listar_ventas(
    db: Session,
    scope: DeviceScope,
    *,
    punto_de_venta_id: int | None = None,
    cliente_id: int | None = None,
    usuario_id: int | None = None,
    estado: EstadoVenta | None = None,
    tipo: TipoVenta | None = None,
    numero: str | None = None,
    total_desde: Decimal | None = None,
    total_hasta: Decimal | None = None,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
    turno_id: int | None = None,
    con_cambios_del_turno: bool = False,
    pagina: int = 1,
    tamano: int = 50,
) -> tuple[list[Venta], int]:
    """
    Listado con los filtros del Principio 5, todos resueltos en el backend.

    Un vendedor sin local asignado recibe la lista vacía y no un 403: tiene
    que poder abrir la pantalla y leer por qué no hay nada.
    """
    if scope.restringido and scope.sin_asignacion:
        return [], 0

    consulta = select(Venta).options(
        joinedload(Venta.cliente),
        joinedload(Venta.punto_de_venta),
        joinedload(Venta.usuario),
        # Para `Venta.medios_pago` (columna del listado), sin hacer un N+1
        # por fila. `selectinload` y no `joinedload`: `pagos` es una
        # colección (uno-a-muchos), y un `joinedload` de una colección
        # multiplicaría filas ANTES del `LIMIT`/`OFFSET` de más abajo —
        # una venta con dos pagos contaría el doble en la página y en el
        # total. `selectinload` trae los pagos en una segunda consulta
        # aparte (`WHERE venta_id IN (...)`), así que no toca la paginación.
        selectinload(Venta.pagos).joinedload(VentaPago.medio_de_pago),
        selectinload(Venta.gift_card),
    )

    if scope.restringido:
        consulta = consulta.where(Venta.punto_de_venta_id == scope.punto_de_venta_id)
    elif punto_de_venta_id is not None:
        consulta = consulta.where(Venta.punto_de_venta_id == punto_de_venta_id)

    if cliente_id is not None:
        consulta = consulta.where(Venta.cliente_id == cliente_id)
    if usuario_id is not None:
        consulta = consulta.where(Venta.usuario_id == usuario_id)
    if estado is not None:
        consulta = consulta.where(Venta.estado == estado)
    if tipo is not None:
        consulta = consulta.where(Venta.tipo == tipo)
    if numero:
        consulta = consulta.where(Venta.numero.ilike(f"%{numero.strip()}%"))
    if total_desde is not None:
        consulta = consulta.where(Venta.total >= total_desde)
    if total_hasta is not None:
        consulta = consulta.where(Venta.total <= total_hasta)
    if fecha_desde is not None:
        consulta = consulta.where(func.date(Venta.created_at) >= fecha_desde)
    if fecha_hasta is not None:
        consulta = consulta.where(func.date(Venta.created_at) <= fecha_hasta)
    if turno_id is not None and con_cambios_del_turno:
        # Para anular desde el celular: las cobradas en el turno y también
        # las de antes que tuvieron un cambio en este turno (la vendedora
        # puede anular ese cambio, que es de su turno).
        from app.models.cambio import CambioOrigen, EstadoCambio

        turno = db.get(Turno, turno_id)
        cambio_del_turno = or_(
            Cambio.turno_id == turno_id,
            and_(Cambio.turno_id.is_(None), Cambio.punto_de_venta_id == turno.punto_de_venta_id,
                 Cambio.created_at >= turno.fecha_apertura),
        ) if turno is not None else Cambio.turno_id == turno_id
        con_cambio = (
            select(CambioOrigen.venta_id)
            .join(Cambio, CambioOrigen.cambio_id == Cambio.id)
            .where(Cambio.estado == EstadoCambio.CONFIRMADO, cambio_del_turno,
                   CambioOrigen.venta_id.is_not(None))
        )
        consulta = consulta.where(or_(Venta.turno_id == turno_id, Venta.id.in_(con_cambio)))
    elif turno_id is not None:
        consulta = consulta.where(Venta.turno_id == turno_id)

    total = db.execute(select(func.count()).select_from(consulta.subquery())).scalar_one()

    filas = (
        db.execute(
            consulta.order_by(Venta.created_at.desc(), Venta.id.desc())
            .offset((pagina - 1) * tamano)
            .limit(tamano)
        )
        .unique()
        .scalars()
        .all()
    )
    return list(filas), total


# ============================================================================
# ARMADO DEL CARRITO
# ============================================================================


def iniciar_venta(
    db: Session,
    autor: Usuario,
    dispositivo: Dispositivo,
    scope: DeviceScope,
    ip_origen: str | None = None,
) -> Venta:
    """
    Abre una venta, o devuelve la que ya estaba abierta.

    Devolver la existente en vez de crear otra no es una comodidad: dos
    ventas `en_curso` de la misma vendedora en el mismo local significan que
    una quedó huérfana, con productos que nadie va a cobrar y que tampoco
    están reservados. El banner del home lleva justamente a esta.

    Es un paso interno: una venta sin productos no existe, así que la API
    abre ventas solo a través de `iniciar_con_producto`.
    """
    punto_de_venta_id = dispositivo.punto_de_venta_id
    if punto_de_venta_id is None:
        raise ReglaDeNegocio(
            "Este dispositivo no tiene un local asignado: no se puede vender desde acá"
        )
    scope.exigir(punto_de_venta_id)
    # Sin turno abierto no se vende: no hay caja donde entre la plata.
    turno_para_operar(punto_de_venta_id, db)

    abierta = venta_en_curso(db, autor.id, punto_de_venta_id)
    if abierta is not None:
        if abierta.es_gift_card:
            raise ReglaDeNegocio(VENTA_SIN_CONCLUIR)
        return abierta

    venta = Venta(
        numero=_siguiente_numero(db),
        punto_de_venta_id=punto_de_venta_id,
        usuario_id=autor.id,
        dispositivo_id=dispositivo.id,
        estado=EstadoVenta.EN_CURSO,
        subtotal=Decimal("0"),
        descuento_total=Decimal("0"),
        recargo_total=Decimal("0"),
        total=Decimal("0"),
        puntos_acumulados=0,
        created_at=ahora_db(),
        updated_at=ahora_db(),
    )
    db.add(venta)
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="venta.iniciar",
        entidad="ventas",
        entidad_id=venta.id,
        estado_nuevo=venta,
        ip_origen=ip_origen,
    )
    return venta


VENTA_SIN_CONCLUIR = "Tenés una venta sin concluir: terminala o descartala primero."


def _exigir_en_curso(venta: Venta) -> None:
    """
    Una venta confirmada o anulada ya no se arma.

    Sin esto, agregar un ítem a una venta cobrada cambiaría su total después
    de que el cliente pagó, y el stock descontado dejaría de coincidir con el
    detalle.
    """
    if venta.estado != EstadoVenta.EN_CURSO:
        raise ReglaDeNegocio(
            f"La venta {venta.numero} está {venta.estado.value}: ya no se puede modificar"
        )


def buscar_variante(db: Session, codigo: str) -> Variante:
    """
    La variante que corresponde a un código escaneado o tipeado.

    Acepta las dos formas que llegan del mostrador: la etiqueta completa con
    su dígito verificador (`SAB123R7`, lo que emite el lector) y el código
    sin dígito, que es como queda si alguien lo copia a mano y se le pierde
    el último carácter. El dígito NO se persiste: la columna guarda el cuerpo.
    """
    texto = (codigo or "").strip().upper()
    if not texto:
        raise NoEncontrado("Hay que ingresar un código")

    condiciones = [Variante.codigo_completo == texto]
    if codigo_es_valido(texto):
        condiciones.append(Variante.codigo_completo == texto[:-1])

    variante = (
        db.execute(
            select(Variante)
            .options(joinedload(Variante.producto))
            .where(or_(*condiciones))
        )
        .scalars()
        .first()
    )
    if variante is None:
        # "Este código es de Soleil / Mallorca" si por el formato es de la
        # otra marca; si no, "Ese código no corresponde a ningún producto".
        from app.services.productos import codigo_no_encontrado

        raise NoEncontrado(codigo_no_encontrado(db, texto)["mensaje"])
    return variante


def agregar_item(
    db: Session,
    autor: Usuario,
    venta: Venta,
    *,
    codigo: str | None = None,
    variante_id: int | None = None,
    ip_origen: str | None = None,
) -> tuple[VentaItem, str | None]:
    """
    Suma UNA unidad al carrito. Devuelve el ítem y un aviso, si lo hay.

    El aviso de stock en cero NO bloquea, y eso es deliberado: la vendedora
    tiene el producto en la mano, así que el que está mal es el sistema, no
    ella. Frenar la venta ahí significaría no vender algo que está sobre el
    mostrador. Lo que sí hace el aviso es pedirle que controle el código,
    porque la otra explicación posible es que escaneó otra cosa.

    Cada unidad es una fila. Dos anillos iguales son dos ítems, porque la
    promoción 2x1 tiene que poder dejar uno en $0 y cobrar el otro.
    """
    _exigir_en_curso(venta)
    if venta.es_gift_card:
        raise ReglaDeNegocio("Una venta de gift card no lleva productos: son dos ventas")

    variante = _variante_vendible(db, codigo, variante_id)
    producto = variante.producto

    # Los que ya están en el carrito también cuentan: si hay 1 y es el
    # segundo que se escanea, el aviso corresponde igual.
    aviso = servicio_stock.aviso_sin_stock(
        db, variante, venta.punto_de_venta_id,
        ya_agregadas=sum(1 for i in venta.items if i.variante_id == variante.id),
    )

    precio_lista = Decimal(variante.precio_venta_efectivo)
    redondeo = _redondeo(db)

    # El descuento propio del producto ya está en el precio de la etiqueta:
    # `precio_unitario` es lo que dice el cartel, y `precio_lista` es el
    # precio sin ningún descuento, que es el que vale para un cambio.
    precio_unitario = servicio_descuentos.aplicar_descuentos(
        precio_lista, Decimal(producto.descuento_producto), Decimal("0"), redondeo
    )

    item = VentaItem(
        venta_id=venta.id,
        variante_id=variante.id,
        precio_lista=precio_lista,
        precio_unitario=precio_unitario,
        descuento_item=Decimal("0"),
        precio_final=precio_unitario,
        en_promocion=False,
        orden=_proximo_orden(venta),
    )
    db.add(item)
    db.flush()
    # `venta.items` está cacheada por la relación: sin esto el recálculo
    # siguiente no vería el ítem recién agregado.
    db.refresh(venta)

    _recalcular(db, venta)
    return item, aviso


def _variante_vendible(db: Session, codigo: str | None, variante_id: int | None) -> Variante:
    """La variante a sumar al carrito, por id o por código, si se puede vender."""
    if variante_id is not None:
        variante = servicio_stock.obtener_variante(db, variante_id)
    else:
        assert codigo is not None, "Se requiere variante_id o codigo"
        variante = buscar_variante(db, codigo)

    from app.services.productos import exigir_activo

    exigir_activo(variante, "vender")
    return variante


def iniciar_con_producto(
    db: Session,
    autor: Usuario,
    dispositivo: Dispositivo,
    scope: DeviceScope,
    *,
    codigo: str | None = None,
    variante_id: int | None = None,
    ip_origen: str | None = None,
) -> tuple[Venta, VentaItem, str | None]:
    """
    Abre la venta junto con su primer producto (o suma a la que ya estaba
    abierta).

    Una venta sin productos no existe: si existiera, el home avisaría de una
    "venta sin concluir" que no tiene nada que cobrar. Por eso la venta nace
    con el primer escaneo y no al entrar a la pantalla.

    El producto se valida ANTES de abrir la venta: un código mal escaneado
    no tiene que consumir un número de venta (la secuencia no vuelve atrás
    con el rollback).
    """
    variante = _variante_vendible(db, codigo, variante_id)
    venta = iniciar_venta(db, autor, dispositivo, scope, ip_origen=ip_origen)
    item, aviso = agregar_item(
        db, autor, venta, variante_id=variante.id, ip_origen=ip_origen
    )
    return venta, item, aviso


def _proximo_orden(venta: Venta) -> int:
    """
    El siguiente número de orden de carga.

    Se calcula sobre el máximo y no sobre la cantidad de ítems: quitar uno
    del medio dejaría dos ítems con el mismo orden, y el desempate de las
    promociones dejaría de ser estable.
    """
    return max((i.orden for i in venta.items), default=0) + 1


def quitar_item(
    db: Session, autor: Usuario, venta: Venta, item_id: int, ip_origen: str | None = None
) -> bool:
    """
    Saca una unidad del carrito y vuelve a calcular todo.

    Si era la última, la venta se descarta: una venta sin productos no
    existe. Devuelve True en ese caso.
    """
    _exigir_en_curso(venta)

    item = next((i for i in venta.items if i.id == item_id), None)
    if item is None:
        raise NoEncontrado("Ese ítem no está en esta venta")

    venta.items.remove(item)
    db.flush()
    db.refresh(venta)

    if not venta.items:
        descartar_venta(db, autor, venta, ip_origen=ip_origen)
        return True

    _recalcular(db, venta)
    return False


def asociar_cliente(
    db: Session,
    autor: Usuario,
    venta: Venta,
    cliente_id: int | None,
    ip_origen: str | None = None,
    cliente_nuevo: dict | None = None,
) -> Venta:
    """
    Asocia (o desasocia, con None) el cliente de la venta.

    Con `cliente_nuevo` lo da de alta en el momento y lo asocia, en la
    misma transacción: el cliente que no estaba cargado se carga sin salir
    del cobro (igual que al dejar una seña). El alta queda auditada como
    `cliente.crear`.

    Vuelve a calcular porque el cliente puede traer promociones propias: la
    misma bolsa de productos puede valer distinto según quién compre.
    """
    _exigir_en_curso(venta)

    if cliente_nuevo is not None:
        venta.cliente = servicio_clientes.crear_cliente(
            db, autor, ip_origen=ip_origen, **cliente_nuevo
        )
    elif cliente_id is None:
        venta.cliente = None
    else:
        cliente = servicio_clientes.obtener_cliente(db, cliente_id)
        if not cliente.activo:
            raise ReglaDeNegocio(
                f"{cliente.nombre_completo} está dado de baja: no se le puede facturar"
            )
        # La relación y no solo el id: el recálculo lee `venta.cliente` para
        # el descuento de cumpleaños, y con el id solo seguiría viendo el
        # cliente anterior hasta el próximo refresh.
        venta.cliente = cliente
    # Otro cliente, otra decisión: si se había quitado el descuento de
    # cumpleaños, era para el anterior.
    venta.sin_descuento_cumpleanos = False

    db.flush()
    _recalcular(db, venta)
    return venta


class PerderiaPromocion(ReglaDeNegocio):
    """
    El descuento pedido cambia la promoción de la venta: la hace caer, le
    saca unidades o hace que convenga otra. No se aplica hasta que la
    vendedora lo confirma (`confirmar_cambio_promocion`).

    Lleva los datos crudos para que la pantalla arme el aviso con su formato
    de pesos (Principio 1): el texto de la excepción es para quien llama a la
    API sin pantalla.
    """

    def __init__(self, promocion: str, se_pierde: bool, total_actual: Decimal,
                 total_nuevo: Decimal):
        self.promocion = promocion
        self.se_pierde = se_pierde
        self.total_actual = total_actual
        self.total_nuevo = total_nuevo
        accion = f"se pierde la promoción {promocion}" if se_pierde else (
            f"cambian las condiciones de la promoción {promocion}"
        )
        super().__init__(
            f"Si aplicás este descuento {accion}: el total pasa de "
            f"${total_actual} a ${total_nuevo}"
        )


def _foto_promocion(venta: Venta) -> tuple:
    """Qué promoción tiene la venta y qué unidades cubre: lo que un descuento no debe cambiar a ciegas."""
    return venta.promocion_id, frozenset(i.id for i in venta.items if i.en_promocion)


def aplicar_descuento_item(
    db: Session,
    autor: Usuario,
    venta: Venta,
    item_id: int,
    *,
    motivo_id: int | None,
    porcentaje: Decimal | None = None,
    confirmar_cambio_promocion: bool = False,
    ip_origen: str | None = None,
) -> VentaItem:
    """
    Aplica —o saca, con `motivo_id=None`— el descuento de una unidad.

    El orden importa y es el de la pantalla: primero el motivo, después el
    porcentaje. Sin motivo no hay descuento, porque un descuento que no se
    puede explicar no sirve para nada en el reporte de fin de mes.

    Las tres barreras, en este orden:
      1. El ítem no puede estar en promoción (serían dos beneficios).
      2. El porcentaje tiene que estar en la lista (nada de campo libre).
      3. La suma con el descuento propio del producto no puede pasar del tope.

    Y un aviso: en una promoción de grupo (2x1, 3x2) solo la unidad que va
    gratis queda marcada `en_promocion`, así que la que se paga sí se puede
    descontar — pero un ítem con descuento sale del agrupamiento, el grupo
    queda incompleto y el regalo se cobra. Si el descuento cambia la
    promoción (la hace caer, le saca unidades o conviene otra), se prueba en
    un savepoint, se deshace y se lanza `PerderiaPromocion` con los dos
    totales. Con `confirmar_cambio_promocion` se aplica igual.
    """
    _exigir_en_curso(venta)

    item = next((i for i in venta.items if i.id == item_id), None)
    if item is None:
        raise NoEncontrado("Ese ítem no está en esta venta")

    # Un descuento manual reemplaza al automático de cumpleaños en este
    # ítem. Sacarlo lo deja sin manual, y el recálculo vuelve a poner el de
    # cumpleaños: para quitarlo de la venta está `cambiar_descuento_cumpleanos`.
    item.descuento_automatico = False

    if motivo_id is None:
        item.motivo_descuento_id = None
        item.descuento_item = Decimal("0")
        item.porcentaje_modificado = False
        db.flush()
        _recalcular(db, venta)
        return item

    if item.en_promocion:
        raise ReglaDeNegocio(
            "Ese producto ya está en una promoción: una unidad no puede llevar "
            "promoción y descuento a la vez"
        )

    motivo = servicio_descuentos.obtener_motivo(db, motivo_id)
    elegido, modificado = servicio_descuentos.resolver_porcentaje(
        db, motivo, porcentaje, autor
    )

    descuento_producto = Decimal(item.variante.producto.descuento_producto)
    servicio_descuentos.validar_tope(db, descuento_producto, elegido)

    # Se prueba en un savepoint: si cambia la promoción y no vino confirmado,
    # el rollback deja la venta exactamente como estaba (precios, promoción
    # y pagos, que `_recalcular` descarta cuando cambia el total).
    foto = _foto_promocion(venta)
    nombre_promocion = venta.promocion.nombre if venta.promocion_id else None
    total_actual = Decimal(venta.total)
    db.flush()
    punto = db.begin_nested()

    item.motivo_descuento_id = motivo.id
    item.descuento_item = elegido
    item.porcentaje_modificado = modificado
    db.flush()

    _recalcular(db, venta)

    cambio_promocion = foto[0] is not None and _foto_promocion(venta) != foto
    if cambio_promocion and not confirmar_cambio_promocion:
        aviso = PerderiaPromocion(
            nombre_promocion, venta.promocion_id is None, total_actual, Decimal(venta.total)
        )
        punto.rollback()
        raise aviso
    punto.commit()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="venta.descuento",
        entidad="venta_items",
        entidad_id=item.id,
        estado_nuevo={
            "venta": venta.numero,
            "motivo": motivo.nombre,
            "porcentaje": elegido,
            "porcentaje_modificado": modificado,
            "precio_final": item.precio_final,
            "cambio_promocion": cambio_promocion,
        },
        ip_origen=ip_origen,
    )
    return item


def elegir_promocion(
    db: Session,
    autor: Usuario,
    venta: Venta,
    promocion_id: int | None,
    ip_origen: str | None = None,
) -> Venta:
    """
    Fija a mano qué promoción se aplica, o la saca con None.

    El sistema ya elige sola la que más conviene cada vez que cambia el
    carrito (ver `_recalcular`). Esto existe para el caso en que el local
    quiera aplicar otra —o ninguna—, y **vale hasta el próximo cambio del
    carrito**: agregar o quitar un producto vuelve a disparar la elección
    automática. Es la única forma de que el total nunca quede peor de lo que
    corresponde por una promo elegida a mano y después olvidada.
    """
    _exigir_en_curso(venta)

    if promocion_id is None:
        _recalcular(db, venta, promocion=None, automatica=False)
        return venta

    promocion = servicio_promociones.obtener_promocion(db, promocion_id)
    aplicables = promociones_de_la_venta(db, venta)
    if promocion.id not in {p.id for p in aplicables}:
        raise ReglaDeNegocio(
            f"La promoción '{promocion.nombre}' no está vigente o no corresponde a "
            "esta venta"
        )

    _recalcular(db, venta, promocion=promocion, automatica=False)
    return venta


# ============================================================================
# CÁLCULO
# ============================================================================


def cobrable(venta: Venta) -> Decimal:
    """
    Lo que hay que cobrar antes del recargo de cuotas: la suma de los ítems,
    o lo cobrado por la gift card en una venta de gift card.
    """
    if venta.es_gift_card:
        return Decimal(venta.gift_card.precio_final) if venta.gift_card else Decimal("0")
    return redondear(sum((Decimal(i.precio_final) for i in venta.items), Decimal("0")))


def _tiene_que_cobrar(venta: Venta) -> bool:
    return venta.gift_card is not None if venta.es_gift_card else bool(venta.items)


def promociones_de_la_venta(db: Session, venta: Venta) -> list[Promocion]:
    """
    Las promociones que se le pueden aplicar a esta venta. En una de gift
    card, solo las de porcentaje sobre todo el catálogo: un 2x1 o una promo
    de un producto no tienen sentido sobre una gift card.
    """
    aplicables = servicio_promociones.promociones_aplicables(db, venta.cliente_id)
    if not venta.es_gift_card:
        return aplicables
    return [
        p for p in aplicables
        if p.tipo == TipoPromocion.PORCENTAJE
        and servicio_promociones.productos_alcanzados(db, p) is None
        and servicio_promociones.aplica_en_contexto(p, venta.punto_de_venta_id, medio_de_pago_id=None)
    ]


def _recalcular_gift_card(
    db: Session, venta: Venta, promocion: Promocion | None, automatica: bool
) -> Venta:
    """
    Importes de una venta de gift card. `subtotal` es el valor de la gift
    card y `total` lo cobrado: un descuento o una promoción bajan lo que se
    cobra, nunca el valor. El recargo por cuotas va sobre los pagos, como
    siempre, y tampoco toca el valor.

    Con descuento manual no hay promoción (como en un ítem). Sin él, la
    promoción de porcentaje que más conviene, o la elegida a mano.
    """
    gc = venta.gift_card
    redondeo = _redondeo(db)
    valor = Decimal(gc.valor) if gc else Decimal("0")
    elegida = None
    if gc is not None and Decimal(gc.descuento) == 0:
        candidatas = promociones_de_la_venta(db, venta)
        if automatica:
            elegida = max(
                candidatas,
                key=lambda p: (Decimal(str(p.porcentaje_descuento)), -p.id),
                default=None,
            )
        elif promocion is not None and promocion.id in {p.id for p in candidatas}:
            elegida = promocion
    venta.promocion_id = elegida.id if elegida else None

    if gc is not None:
        gc.en_promocion = elegida is not None
        if elegida is not None:
            pct = Decimal(str(elegida.porcentaje_descuento)) / Decimal("100")
            gc.precio_final = max(
                redondear_hacia_abajo(valor * (Decimal("1") - pct), redondeo), redondeo
            )
        else:
            gc.precio_final = servicio_descuentos.aplicar_descuentos(
                valor, Decimal("0"), Decimal(gc.descuento), redondeo
            )

    a_cobrar = cobrable(venta)
    venta.subtotal = redondear(valor)
    venta.descuento_total = venta.subtotal - a_cobrar
    if venta.pagos and a_cobrar != _suma_pagos(venta):
        venta.pagos.clear()
        db.flush()
    venta.recargo_total = redondear(sum((Decimal(p.recargo) for p in venta.pagos), Decimal("0")))
    venta.total = a_cobrar + venta.recargo_total
    venta.updated_at = ahora_db()
    db.flush()
    return venta


def _redondeo(db: Session) -> Decimal:
    """El múltiplo al que se redondean los precios, de la configuración."""
    config = servicio_configuracion.obtener_configuracion(db)
    return Decimal(config.redondeo) if config else Decimal("1")


def _recalcular(
    db: Session,
    venta: Venta,
    *,
    promocion: Promocion | None = None,
    automatica: bool = True,
) -> Venta:
    """
    Recalcula la venta entera: promoción, precios de cada ítem e importes.

    Entera y no por partes. Ajustar el total sumando y restando deltas es más
    barato y se despega de los ítems al primer camino que se olvide de
    actualizarlo — y ese error no se ve hasta que la caja no cierra.

    El orden no es casual:
      1. Se limpia la promoción de todos los ítems y se recalcula el precio
         de cada uno con sus descuentos. Sin este reset, sacar un producto
         del carrito dejaría regalado uno que ya no completa ningún grupo.
      2. Se elige la promoción y se ponen en $0 las unidades que van gratis.
      3. Descuento de cumpleaños (fidelización) en lo que quedó sin promoción
         ni descuento manual.
      4. Se suman los importes.

    Una venta de gift card no tiene ítems: va por `_recalcular_gift_card`.
    """
    if venta.es_gift_card:
        return _recalcular_gift_card(db, venta, promocion, automatica)
    redondeo = _redondeo(db)
    motivo_cumple = servicio_fidelizacion.motivo_cumpleanos(db)

    # ---- 1. Precio de cada unidad, sin promoción -------------------------
    for item in venta.items:
        item.en_promocion = False
        item.en_grupo_promocion = False
        # El descuento automático de cumpleaños se recalcula siempre desde
        # cero (paso 3): si quedara puesto, sacaría al ítem de la elección de
        # promoción. Uno manual —aunque use el mismo motivo— no se toca.
        if item.descuento_automatico:
            item.motivo_descuento_id = None
            item.descuento_item = Decimal("0")
            item.porcentaje_modificado = False
            item.descuento_automatico = False
        descuento_producto = Decimal(item.variante.producto.descuento_producto)
        item.precio_unitario = servicio_descuentos.aplicar_descuentos(
            Decimal(item.precio_lista), descuento_producto, Decimal("0"), redondeo
        )
        item.precio_final = servicio_descuentos.aplicar_descuentos(
            Decimal(item.precio_lista),
            descuento_producto,
            Decimal(item.descuento_item),
            redondeo,
        )

    # ---- 2. Promoción ----------------------------------------------------
    elegida = _mejor_promocion(db, venta) if automatica else promocion
    venta.promocion_id = elegida.id if elegida else None
    venta.promocion_manual = not automatica

    if elegida is not None:
        if elegida.tipo == TipoPromocion.PORCENTAJE:
            pct = Decimal(str(elegida.porcentaje_descuento)) / Decimal("100")
            redondeo = _redondeo(db)
            for item in _candidatos_alcanzados(db, venta, elegida):
                item.en_promocion = True
                item.en_grupo_promocion = True
                # `precio_unitario` ya tiene el descuento del producto aplicado
                # (paso 1 de _recalcular). Se aplica el % de promo encima.
                # Candidatos excluyen ítems con descuento_item, así que solo
                # hay que bajar el precio_unitario.
                item.precio_final = redondear_hacia_abajo(
                    Decimal(item.precio_unitario) * (Decimal("1") - pct), redondeo
                )
        else:
            candidatos = _candidatos_alcanzados(db, venta, elegida)
            # Todas las unidades de los grupos completos entraron en la
            # promoción, no solo la gratis: importa para el cambio.
            for item in servicio_promociones.unidades_en_grupos(candidatos, elegida):
                item.en_grupo_promocion = True
            for item in servicio_promociones.elegir_unidades_gratis(candidatos, elegida):
                item.en_promocion = True
                item.precio_final = Decimal("0")

    # ---- 3. Cumpleaños ---------------------------------------------------
    _aplicar_cumpleanos(db, venta, motivo_cumple, redondeo)

    # ---- 4. Importes -----------------------------------------------------
    venta.subtotal = redondear(sum((Decimal(i.precio_lista) for i in venta.items), Decimal("0")))
    cobrable = redondear(sum((Decimal(i.precio_final) for i in venta.items), Decimal("0")))
    venta.descuento_total = venta.subtotal - cobrable

    # Los pagos ya cargados dejan de valer si el total cambió: sus montos
    # sumaban el total viejo. Se descartan en vez de arrastrarse, para que no
    # quede una venta que dice estar paga por un importe que ya no es.
    if venta.pagos and cobrable != _suma_pagos(venta):
        venta.pagos.clear()
        db.flush()

    venta.recargo_total = redondear(
        sum((Decimal(p.recargo) for p in venta.pagos), Decimal("0"))
    )
    venta.total = cobrable + venta.recargo_total
    venta.updated_at = ahora_db()
    db.flush()
    return venta


def _aplicar_cumpleanos(
    db: Session, venta: Venta, motivo: MotivoDescuento | None, redondeo: Decimal
) -> None:
    """
    En el mes del cumpleaños del cliente, el % de su categoría de fidelización
    en cada ítem sin promoción ni descuento manual (la vendedora puede
    quitarlo en la venta con `sin_descuento_cumpleanos`).

    Se encadena con el descuento del producto y respeta el tope de la venta:
    si la suma lo pasa, en ese ítem se aplica hasta el tope. No pasa por la
    lista de porcentajes de la vendedora: lo fijó la Cuenta Maestra en
    Ajustes, y la vendedora no lo elige.
    """
    if motivo is None or venta.sin_descuento_cumpleanos:
        return
    beneficio = servicio_fidelizacion.beneficio_cumpleanos(db, venta.cliente)
    if beneficio is None:
        return

    tope = servicio_configuracion.tope_descuento_venta(db)
    for item in venta.items:
        if item.en_promocion or Decimal(item.descuento_item) > 0:
            continue
        descuento_producto = Decimal(item.variante.producto.descuento_producto)
        porcentaje = min(beneficio.porcentaje, tope - descuento_producto)
        if porcentaje <= 0:
            continue
        item.motivo_descuento_id = motivo.id
        item.descuento_item = porcentaje
        item.porcentaje_modificado = False
        item.descuento_automatico = True
        item.precio_final = servicio_descuentos.aplicar_descuentos(
            Decimal(item.precio_lista), descuento_producto, porcentaje, redondeo
        )


def cambiar_descuento_cumpleanos(
    db: Session,
    autor: Usuario,
    venta: Venta,
    activo: bool,
    ip_origen: str | None = None,
) -> Venta:
    """La vendedora quita (o vuelve a poner) el descuento de cumpleaños de esta venta."""
    _exigir_en_curso(venta)
    venta.sin_descuento_cumpleanos = not activo
    db.flush()
    _recalcular(db, venta)
    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="venta.cumpleanos",
        entidad="ventas",
        entidad_id=venta.id,
        estado_nuevo={"venta": venta.numero, "descuento_cumpleanos": activo},
        ip_origen=ip_origen,
    )
    return venta


def _suma_pagos(venta: Venta) -> Decimal:
    """Lo que cubren los pagos cargados, antes de recargos."""
    return redondear(sum((Decimal(p.monto) for p in venta.pagos), Decimal("0")))


def _candidatos_alcanzados(
    db: Session, venta: Venta, promocion: Promocion
) -> list[VentaItem]:
    """
    Los ítems del carrito que el alcance de la promoción cubre.

    No incluye ítems con descuento manual: promoción y descuento son
    excluyentes sobre la misma unidad.
    """
    productos = servicio_promociones.productos_alcanzados(db, promocion)
    return [
        i
        for i in venta.items
        if (productos is None or i.variante.producto_id in productos)
        and Decimal(i.descuento_item) == 0
    ]


def _items_alcanzados(db: Session, venta: Venta, promocion: Promocion) -> list[VentaItem]:
    """
    Las unidades que la promoción deja en $0 (solo para tipos de grupo).

    Un ítem con descuento aplicado queda AFUERA del agrupamiento, no solo sin
    regalo: si entrara, ocuparía un lugar en un grupo y podría empujar fuera
    de la promoción a otro que sí tenía derecho. Promoción y descuento son
    excluyentes, y esta es la mitad de esa regla que no está en el CHECK.
    """
    candidatos = _candidatos_alcanzados(db, venta, promocion)
    return servicio_promociones.elegir_unidades_gratis(candidatos, promocion)


def _ahorro_promocion(db: Session, venta: Venta, promocion: Promocion) -> Decimal:
    """Cuánto ahorra el cliente con esta promoción en este carrito."""
    if promocion.tipo == TipoPromocion.PORCENTAJE:
        pct = Decimal(str(promocion.porcentaje_descuento)) / Decimal("100")
        candidatos = _candidatos_alcanzados(db, venta, promocion)
        return sum((Decimal(i.precio_final) * pct for i in candidatos), Decimal("0"))
    else:
        gratis = _items_alcanzados(db, venta, promocion)
        return sum((Decimal(i.precio_final) for i in gratis), Decimal("0"))


def refrescar_promocion(db: Session, venta: Venta) -> bool:
    """
    Si con el carrito armado empezó, terminó o se desactivó una promoción,
    vuelve a elegir la mejor sin esperar a que se toque el carrito. Devuelve
    True solo si de verdad cambió algo: la promoción, el total o el precio de
    algún ítem.

    - Elegida a mano: se respeta mientras siga vigente; si ya no lo está,
      vuelve a la elección automática.
    - Automática: se recalcula y se compara el resultado. No se compara
      contra `_mejor_promocion` sobre el carrito tal como está: con un 2x1 ya
      aplicado los precios están en $0 y "la mejor" daría otra cosa, y el
      refresco creería que cambió siempre (y confirmar daría 409 siempre).

    Toma el lock de la venta (como la anulación) y relee su estado antes de
    tocar nada: dos pedidos a la vez no recalculan una venta que otro ya
    confirmó. Si no cambió nada, no queda nada para guardar: quien llama
    hace commit solo con True. `_recalcular` descarta los pagos solo si el
    total cambia.
    """
    if venta.estado != EstadoVenta.EN_CURSO or not venta.items:
        return False
    aplicables = servicio_promociones.promociones_aplicables(db, venta.cliente_id)
    vigentes = {p.id for p in aplicables}
    if venta.promocion_manual and (venta.promocion_id is None or venta.promocion_id in vigentes):
        return False
    if not vigentes and venta.promocion_id is None:
        return False

    bloquear_ventas(db, [venta.id])
    if venta.estado != EstadoVenta.EN_CURSO:
        return False

    def foto():
        return (
            venta.promocion_id,
            Decimal(venta.total),
            sorted((i.id, Decimal(i.precio_final)) for i in venta.items),
        )

    antes = foto()
    _recalcular(db, venta)
    return foto() != antes


def _mejor_promocion(db: Session, venta: Venta) -> Promocion | None:
    """
    La promoción vigente que más le conviene al cliente con este carrito.

    Se elige sola y se elige la MEJOR: el sistema no puede cobrarle de más a
    alguien porque la vendedora no se acordó de activar la promo del mes.
    Con empate gana la de menor id, que es la más vieja — un criterio
    estable, para que el mismo carrito dé siempre el mismo detalle.

    Las restricciones de sucursal se evalúan acá (el PdV se conoce desde que
    se abre la venta). Las restricciones de medio de pago no se evalúan en
    esta etapa: los pagos se cargan al confirmar, no en el carrito.

    Devuelve None si ninguna aporta ahorro: marcar una promoción que no
    beneficia nada haría que el ticket dijera que hubo promoción cuando no.
    """
    if not venta.items:
        return None

    mejor: Promocion | None = None
    mejor_ahorro = Decimal("0")

    for promocion in servicio_promociones.promociones_aplicables(db, venta.cliente_id):
        # Filtrar por sucursal. El medio de pago es None (desconocido aún).
        if not servicio_promociones.aplica_en_contexto(
            promocion, venta.punto_de_venta_id, medio_de_pago_id=None
        ):
            continue
        ahorro = _ahorro_promocion(db, venta, promocion)
        if ahorro > mejor_ahorro or (
            ahorro == mejor_ahorro and ahorro > 0 and mejor is not None
            and promocion.id < mejor.id
        ):
            mejor, mejor_ahorro = promocion, ahorro

    return mejor if mejor_ahorro > 0 else None


# ============================================================================
# COBRO
# ============================================================================


def registrar_pagos(
    db: Session,
    autor: Usuario,
    venta: Venta,
    pagos: list[dict],
    ip_origen: str | None = None,
    *,
    usar_sena: bool = False,
) -> Venta:
    """
    Define con qué se paga. Reemplaza lo que hubiera cargado antes.

    Cada pago trae `medio_de_pago_id`, `monto` y, opcionalmente,
    `plan_cuotas_id`. Los montos tienen que sumar EXACTAMENTE lo que valen
    los productos, sin recargos: el recargo lo calcula el sistema sobre cada
    parte y se suma después. Pedirle a la vendedora que cargue el monto con
    recargo incluido sería pedirle que haga la cuenta que el sistema tiene
    que hacer, y cualquier diferencia terminaría en la caja.

    La seña no viene en `pagos`: con `usar_sena` el sistema aplica las señas
    vigentes del cliente de la venta (`senas.repartir_en_venta`) hasta cubrir
    como máximo el total, y `pagos` cubre lo que falte —nada, si la seña
    alcanza—. Que lo calcule el backend y no la pantalla es lo que garantiza
    el uso total: ningún cliente de la API puede usar "un poco" de una seña.

    Las señas NO se descuentan acá: se reservan y recién se consumen al
    confirmar, dentro de la misma transacción. Si se descontaran ahora, una
    venta abandonada se llevaría el saldo puesto.
    """
    _exigir_en_curso(venta)

    if not _tiene_que_cobrar(venta):
        raise ReglaDeNegocio("La venta no tiene productos: no hay nada que cobrar")
    if len(pagos) > MAX_MEDIOS_DE_PAGO:
        raise ReglaDeNegocio(
            f"Una venta admite hasta {MAX_MEDIOS_DE_PAGO} medios de pago"
        )

    a_cobrar = cobrable(venta)

    nuevos: list[VentaPago] = _pagos_con_sena(db, venta, a_cobrar) if usar_sena else []
    cubierto_por_sena = sum((p.monto for p in nuevos), Decimal("0"))
    a_cubrir = a_cobrar - cubierto_por_sena

    if not pagos and a_cubrir > 0:
        raise ReglaDeNegocio("Hay que elegir al menos un medio de pago")

    suma = redondear(sum((Decimal(p["monto"]) for p in pagos), Decimal("0")))
    if suma != a_cubrir:
        detalle = f" (la seña cubre ${cubierto_por_sena})" if cubierto_por_sena else ""
        raise ReglaDeNegocio(
            f"Los medios de pago suman ${suma} y falta cubrir ${a_cubrir}{detalle}: "
            "tienen que coincidir"
        )

    habilita_sin_interes = _habilita_cuotas_sin_interes(venta)

    for datos in pagos:
        monto = redondear(Decimal(datos["monto"]))
        if monto <= 0:
            raise ReglaDeNegocio("Cada medio de pago tiene que cubrir un monto mayor a cero")

        medio = servicio_medios.obtener_medio(db, datos["medio_de_pago_id"])
        if not medio.activo:
            raise ReglaDeNegocio(f"El medio de pago '{medio.nombre}' está inactivo")
        if medio.es_sena:
            raise ReglaDeNegocio(
                "La seña no se elige como medio de pago: se aplica con «usar seña»"
            )

        plan = _resolver_plan(
            db, medio, datos.get("plan_cuotas_id"), monto, habilita_sin_interes
        )

        recargo = servicio_medios.calcular_recargo(monto, plan)
        nuevos.append(
            VentaPago(
                venta_id=venta.id,
                medio_de_pago_id=medio.id,
                plan_cuotas_id=plan.id if plan else None,
                monto=monto,
                recargo=recargo,
                monto_total=monto + recargo,
            )
        )

    # Se reemplaza la lista entera: los pagos son una decisión, no un
    # historial, y el `delete-orphan` de la relación limpia los anteriores.
    venta.pagos.clear()
    db.flush()
    venta.pagos.extend(nuevos)
    db.flush()

    venta.recargo_total = redondear(sum((p.recargo for p in nuevos), Decimal("0")))
    venta.total = a_cobrar + venta.recargo_total
    venta.updated_at = ahora_db()
    db.flush()
    return venta


def _pagos_con_sena(db: Session, venta: Venta, cobrable: Decimal) -> list[VentaPago]:
    """
    Un pago por cada seña vigente que se usa, con lo que aplica a la venta y
    lo que consume de su saldo (puede ser más: la diferencia se pierde).

    Exige cliente en la venta —la seña es de alguien— y que el medio "Seña"
    esté configurado: es el que el arqueo reconoce como informativo.
    """
    if venta.cliente_id is None:
        raise ReglaDeNegocio(
            "Para pagar con una seña hay que asociar el cliente a la venta"
        )

    reparto = servicio_senas.repartir_en_venta(db, venta.cliente_id, cobrable)
    if not reparto:
        raise ReglaDeNegocio("El cliente no tiene una seña vigente para usar")

    medio = servicio_medios.medio_de_sena(db)
    if medio is None:
        raise ReglaDeNegocio(
            "No hay un medio de pago de señas activo: configuralo en Medios de pago"
        )

    return [
        VentaPago(
            venta_id=venta.id,
            medio_de_pago_id=medio.id,
            monto=aplicado,
            recargo=Decimal("0"),
            monto_total=aplicado,
            sena_id=sena.id,
            sena_consumido=consumido,
        )
        for sena, aplicado, consumido in reparto
    ]


def _habilita_cuotas_sin_interes(venta: Venta) -> bool:
    """
    Si algún motivo de descuento de la venta habilita los planes sin interés
    por debajo de su monto mínimo.

    Alcanza con uno: el beneficio es del cliente ("Empleada", "Cumpleaños"),
    no del producto, así que no tendría sentido exigir que TODOS los ítems lo
    tengan para reconocérselo.
    """
    motivos = [i.motivo_descuento for i in venta.items]
    if venta.gift_card is not None:
        motivos.append(venta.gift_card.motivo_descuento)
    return any(m is not None and m.habilita_cuotas_sin_interes for m in motivos)


def _resolver_plan(
    db: Session,
    medio: MedioDePago,
    plan_id: int | None,
    monto: Decimal,
    habilita_sin_interes: bool,
) -> PlanCuotas | None:
    """
    Valida el plan elegido contra los que ese monto realmente habilita.

    Se revalida acá aunque la pantalla ya haya filtrado: la pantalla es un
    cliente más de la API, y un plan que no corresponde cobrado igual es
    plata de más al cliente.

    Un medio con planes cargados (`requiere_plan`) no se cobra sin plan: o se
    elige uno de los que habilita el monto, o, si no habilita ninguno, ese
    medio no sirve para este pago.
    """
    if plan_id is None:
        if not servicio_medios.requiere_plan(medio):
            return None
        if servicio_medios.planes_disponibles(db, medio.id, monto, habilita_sin_interes):
            raise ReglaDeNegocio(f"Elegí el plan de cuotas de '{medio.nombre}'")
        raise ReglaDeNegocio(
            f"'{medio.nombre}' no tiene planes de cuotas para un pago de ${monto}: "
            "elegí otro medio"
        )

    if not medio.soporta_cuotas:
        raise ReglaDeNegocio(f"'{medio.nombre}' no se cobra en cuotas")

    disponibles = servicio_medios.planes_disponibles(
        db, medio.id, monto, habilita_sin_interes
    )
    plan = next((p for p in disponibles if p.id == plan_id), None)
    if plan is None:
        raise ReglaDeNegocio(
            f"Ese plan de cuotas no está disponible para un pago de ${monto} "
            f"con '{medio.nombre}'"
        )
    return plan


# ============================================================================
# CONFIRMACIÓN Y ANULACIÓN
# ============================================================================


def confirmar_venta(
    db: Session,
    autor: Usuario,
    venta: Venta,
    scope: DeviceScope,
    ip_origen: str | None = None,
) -> Venta:
    """
    Cierra la venta: descuenta stock, suma puntos, consume señas y genera el
    código de cambio. TODO en la misma transacción.

    La atomicidad no es un detalle técnico: una venta que descontó stock pero
    no sumó los puntos, o que consumió una seña y después falló, deja al
    negocio con datos que nadie puede arreglar sin reconstruir a mano qué
    pasó. No hay commit acá — lo hace el endpoint, sobre todo el bloque.

    Se valida ANTES de tocar nada. Con el stock ya restado, un error dejaría
    la transacción a medias esperando el rollback y el mensaje sería peor.

    Lo primero es el lock de la venta (como en la anulación), y recién
    después se mira el estado: dos confirmaciones a la vez —un doble toque,
    o el reintento tras un corte de internet— no pueden ver las dos "en
    curso" y descontar el stock dos veces. La segunda espera y ve la venta
    ya confirmada.
    """
    bloquear_ventas(db, [venta.id])
    _exigir_en_curso(venta)
    scope.exigir(venta.punto_de_venta_id)

    # Exige el turno abierto hoy: un turno del día anterior sin cerrar, o
    # uno cerrado mientras la venta estaba en curso, bloquean el cobro.
    turno = turno_para_operar(venta.punto_de_venta_id, db)

    if not _tiene_que_cobrar(venta):
        raise ReglaDeNegocio("No se puede confirmar una venta sin productos")
    if not venta.pagos:
        raise ReglaDeNegocio("Hay que registrar los medios de pago antes de confirmar")

    if _suma_pagos(venta) != cobrable(venta):
        raise ReglaDeNegocio(
            "Los medios de pago no cubren el total de la venta: volvé a registrarlos"
        )

    antes = snapshot(venta)

    # ---- Stock -----------------------------------------------------------
    # Agrupado por variante: tres anillos iguales son UN movimiento de 3 y no
    # tres de 1. El movimiento describe lo que salió del local, y partirlo en
    # filas de a una solo llenaría el historial.
    for variante_id, cantidad in _unidades_por_variante(venta).items():
        servicio_stock.aplicar_movimiento(
            db,
            autor,
            tipo=TipoMovimiento.VENTA,
            variante_id=variante_id,
            cantidad=cantidad,
            punto_venta_origen_id=venta.punto_de_venta_id,
            referencia_venta_id=venta.id,
            permitir_faltante=True,
            notas=f"Venta {venta.numero}",
            ip_origen=ip_origen,
        )

    # ---- Señas -----------------------------------------------------------
    for pago in venta.pagos:
        if pago.sena_id is not None:
            servicio_senas.consumir(
                db,
                autor,
                servicio_senas.obtener_sena(db, pago.sena_id),
                venta_id=venta.id,
                ip_origen=ip_origen,
            )

    # ---- Puntos ----------------------------------------------------------
    # Sobre lo que valen los productos, con sus descuentos: el recargo por
    # cuotas es interés de la financiación, no compra, y no suma puntos.
    puntos = 0
    if venta.cliente_id is not None:
        puntos = servicio_clientes.puntos_por_venta(db, venta.total - venta.recargo_total)
        if puntos > 0:
            servicio_clientes.registrar_movimiento_puntos(
                db,
                autor,
                cliente_id=venta.cliente_id,
                tipo=TipoPunto.ACUMULACION,
                cantidad=puntos,
                venta_id=venta.id,
                ip_origen=ip_origen,
            )
    venta.puntos_acumulados = puntos

    # ---- Promoción --------------------------------------------------------
    # La foto de la promoción tal como es hoy: el cambio de esta venta se
    # valúa con ella aunque la promo se edite o se venza después. Antes del
    # cierre: su consulta hace autoflush, y con el código de cambio ya puesto
    # y la venta todavía en curso la base rechazaría la fila.
    if venta.promocion_id is not None:
        venta.promocion_aplicada_id = servicio_promociones.foto_de_promocion(
            db, venta.promocion
        ).id

    # ---- Cierre ----------------------------------------------------------
    # La venta de gift card también lleva código de cambio (lo exige el
    # CHECK), aunque no se muestra: una gift card no se cambia.
    venta.codigo_cambio = generar_codigo_cambio(db)
    # La venta es del turno en que se cobra, aunque el carrito se haya
    # abierto en uno anterior.
    venta.turno_id = turno.id
    venta.estado = EstadoVenta.CONFIRMADA
    venta.updated_at = ahora_db()
    db.flush()

    # ---- Gift card -------------------------------------------------------
    # Se activa en la misma transacción: credencial y envío del mail (que
    # sale después del commit).
    if venta.es_gift_card:
        from app.services import gift_cards as servicio_gift_cards

        servicio_gift_cards.activar_por_venta(db, autor, venta, ip_origen=ip_origen)

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="venta.confirmada",
        entidad="ventas",
        entidad_id=venta.id,
        estado_anterior=antes,
        estado_nuevo=venta,
        ip_origen=ip_origen,
    )
    return venta


def _unidades_por_variante(venta: Venta) -> dict[int, int]:
    """Cuántas unidades de cada variante se llevan, para mover el stock."""
    conteo: dict[int, int] = {}
    for item in venta.items:
        conteo[item.variante_id] = conteo.get(item.variante_id, 0) + 1
    return conteo


def bloquear_ventas(db: Session, ids: list[int]) -> None:
    """
    Toma el lock de fila de estas ventas (SELECT ... FOR UPDATE) hasta el
    fin de la transacción y les relee el estado. La anulación y la
    confirmación de un cambio controlan el estado de la venta antes de
    mover stock: sin el lock, las dos podrían ver "confirmada" a la vez y
    devolver el mismo producto dos veces. Ordenadas por id, para que dos
    transacciones nunca se esperen en cruz.
    """
    if not ids:
        return
    db.execute(
        select(Venta)
        .where(Venta.id.in_(ids))
        .order_by(Venta.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalars().all()


def caja_para_devolver(
    db: Session, punto_de_venta_id: int, efectivo: Decimal = Decimal("0"),
) -> Turno:
    """
    El turno de cuya caja sale lo que se le devuelve al cliente al anular una
    venta o un cambio: el abierto en este momento en el local, no el del
    cobro. Un turno ya cerrado no se modifica. Sin caja abierta no hay de
    dónde sacar la plata.

    `efectivo` es lo que se devuelve en efectivo: como un retiro, no puede
    pasar del efectivo que debería haber en la caja (`efectivo_esperado`, la
    misma cuenta del arqueo). Si no, la caja quedaría en negativo y el
    arqueo, que no baja de 0, no mostraría el faltante.
    """
    from app.services.arqueo import efectivo_esperado

    if obtener_turno_activo(punto_de_venta_id, db) is None:
        local = db.get(PuntoDeVenta, punto_de_venta_id)
        raise ReglaDeNegocio(
            "Para devolver la plata tiene que haber una caja abierta en "
            f"{local.nombre if local else 'el local'}: iniciá el turno primero."
        )
    # Con el lock del turno, siempre: dos salidas a la vez no usan el mismo
    # saldo, y ninguna devolución (tampoco una con tarjeta) se anota en un
    # turno que se está cerrando.
    turno = bloquear_caja(turno_para_operar(punto_de_venta_id, db), db)
    if efectivo > 0:
        disponible = efectivo_esperado(turno.id, db)
        if efectivo > disponible:
            raise ReglaDeNegocio(
                f"Hay que devolver ${efectivo} en efectivo y en la caja hay ${disponible}: "
                "no alcanza para la devolución"
            )
    return turno


def efectivo_de_pagos(db: Session, pagos) -> Decimal:
    """Lo cobrado en efectivo entre estos pagos (lo que se devuelve en efectivo)."""
    from app.services.arqueo import medio_efectivo

    medio = medio_efectivo(db)
    if medio is None:
        return Decimal("0")
    return sum(
        (Decimal(p.monto) for p in pagos if p.medio_de_pago_id == medio.id and p.sena_id is None),
        Decimal("0"),
    )


def exigir_turno_abierto_si_es_vendedor(
    db: Session, autor: Usuario, punto_de_venta_id: int, es_del_turno, que: str,
) -> None:
    """
    El alcance de anular que la tabla de permisos no puede expresar: el
    Vendedor solo anula lo de su turno abierto de ese local. El resto de los
    roles con el permiso (Supervisor, Cuenta Maestra, dueños) no tiene
    límite. `es_del_turno(turno)` dice si lo que se anula es de ese turno.
    """
    if autor.rol is None or autor.rol.nombre != ROL_VENDEDOR:
        return
    turno = obtener_turno_activo(punto_de_venta_id, db)
    if turno is None or not es_del_turno(turno):
        raise ReglaDeNegocio(
            f"{que} no es del turno abierto de este local: solo la supervisora o una "
            "cuenta autorizada puede anularlo."
        )


def _puntos_netos_de(db: Session, venta: Venta) -> int:
    """
    Los puntos que esta venta le dejó al cliente: lo que sumó la compra,
    menos lo que le sacó un cambio por lo devuelto, más lo que le sumó por
    lo nuevo (los dos movimientos del cambio van referidos a esta venta).
    Los canjes no entran: son puntos que el cliente gastó, no que ganó.
    """
    from app.models.cliente import PuntoCliente

    return int(db.execute(
        select(func.coalesce(func.sum(PuntoCliente.cantidad), 0)).where(
            PuntoCliente.venta_id == venta.id,
            PuntoCliente.tipo.in_([TipoPunto.ACUMULACION, TipoPunto.AJUSTE]),
        )
    ).scalar_one())


def anular_venta(
    db: Session,
    autor: Usuario,
    venta: Venta,
    motivo: str | None = None,
    ip_origen: str | None = None,
) -> Venta:
    """
    Revierte una venta confirmada: devuelve el stock, saca los puntos y
    repone el saldo de las señas usadas.

    La fila NO se borra ni se le cambian los importes. La venta ocurrió, y
    el día que alguien pregunte por qué la caja de ese día cerró como cerró,
    la respuesta tiene que estar. Lo que cambia es el estado y lo que se
    revierte son sus efectos.

    Todo en la misma transacción, por el mismo motivo que la confirmación:
    revertir el stock sin revertir los puntos deja al cliente con puntos de
    una compra que no existió.

    El permiso `venta.anular` lo tienen tanto Supervisor como Vendedor, pero
    con alcance distinto (eso no lo puede expresar la tabla de permisos):
    Supervisor (o una cuenta autorizada) anula cualquier venta; Vendedor solo
    la de su turno abierto, y con todos sus cambios también de ese turno.

    Es la venta COMPLETA: si tuvo cambios, primero se anulan todos, del
    último al primero (`servicio_cambios.anular_cambio`), y después la venta.
    Así el stock queda como antes de la venta y la caja devuelve todo lo
    cobrado: la venta y las diferencias de los cambios. Para deshacer solo el
    último cambio está `anular_cambio`.

    Lo que se devuelve sale de la caja abierta ahora en el local
    (`caja_para_devolver`, `turno_anulacion_id`), por el mismo medio con que
    se cobró: el turno del cobro, si ya cerró, no cambia.

    Una venta cuyo cambio juntó otro ticket no se anula completa: ese cambio
    se pagó también con el otro ticket. Se anula primero ese cambio solo.
    """
    from app.services import cambios as servicio_cambios

    bloquear_ventas(db, [venta.id])
    if venta.estado == EstadoVenta.ANULADA:
        raise ReglaDeNegocio(f"La venta {venta.numero} ya está anulada")
    if venta.estado != EstadoVenta.CONFIRMADA:
        raise ReglaDeNegocio(
            f"La venta {venta.numero} está {venta.estado.value}: solo se anulan las "
            "confirmadas"
        )

    if venta.es_gift_card:
        # La regla del turno del Vendedor no aplica: una gift card la anula
        # solo quien la administra, y una usada ya no se anula.
        from app.services import gift_cards as servicio_gift_cards

        servicio_gift_cards.controlar_anulacion_de_venta(db, autor, venta)

    cambios = servicio_cambios.cambios_del_arbol(db, [venta.id])
    for cambio in cambios:
        if len(cambio.origenes) > 1:
            raise ReglaDeNegocio(
                f"El cambio #{cambio.id} de la venta {venta.numero} juntó otro ticket: "
                "lo que se llevó el cliente se pagó también con ese otro ticket. "
                f"Primero anulá el cambio #{cambio.id} solo."
            )

    if not venta.es_gift_card:
        exigir_turno_abierto_si_es_vendedor(
            db, autor, venta.punto_de_venta_id,
            lambda turno: venta.turno_id == turno.id
            and all(servicio_cambios.es_del_turno(c, turno) for c in cambios),
            f"La venta {venta.numero}" + (" o alguno de sus cambios" if cambios else ""),
        )
    # La caja de cada local que devuelve algo, antes de tocar nada: la venta
    # devuelve en su local y cada cambio en el suyo (un cambio puede hacerse
    # en otro local). El efectivo se controla junto por local.
    efectivo_por_local: dict[int, Decimal] = {}
    if venta.pagos:
        efectivo_por_local[venta.punto_de_venta_id] = efectivo_de_pagos(db, venta.pagos)
    for cambio in cambios:
        if cambio.diferencia > 0 and cambio.medio_pago_diferencia_id is not None:
            efectivo_por_local[cambio.punto_de_venta_id] = efectivo_por_local.get(
                cambio.punto_de_venta_id, Decimal("0"),
            ) + servicio_cambios.efectivo_a_devolver(db, cambio)
    # En orden de local, para que dos anulaciones no se traben entre sí.
    cajas = {
        local_id: caja_para_devolver(db, local_id, efectivo_por_local[local_id])
        for local_id in sorted(efectivo_por_local)
    }
    turno = cajas.get(venta.punto_de_venta_id) if venta.pagos else None

    # ---- Cambios: del último al primero ---------------------------------
    for cambio in reversed(cambios):
        servicio_cambios.anular_cambio(
            db, autor, cambio,
            motivo=f"Anulación de la venta {venta.numero}" + (f": {motivo}" if motivo else ""),
            ip_origen=ip_origen, controlar_orden=False, controlar_caja=False,
        )

    antes = snapshot(venta)

    # ---- Stock de vuelta al local ---------------------------------------
    # Anulados los cambios, el cliente tiene otra vez lo que compró.
    notas = f"Anulación de la venta {venta.numero}"
    for variante_id, cantidad in _unidades_por_variante(venta).items():
        servicio_stock.aplicar_movimiento(
            db,
            autor,
            tipo=TipoMovimiento.DEVOLUCION_VENTA,
            variante_id=variante_id,
            cantidad=cantidad,
            punto_venta_destino_id=venta.punto_de_venta_id,
            referencia_venta_id=venta.id,
            notas=notas,
            ip_origen=ip_origen,
        )

    # ---- Señas -----------------------------------------------------------
    for pago in venta.pagos:
        if pago.sena_id is not None:
            servicio_senas.devolver(
                db,
                autor,
                servicio_senas.obtener_sena(db, pago.sena_id),
                Decimal(pago.sena_consumido if pago.sena_consumido is not None else pago.monto),
                ip_origen=ip_origen,
            )

    # ---- Puntos ----------------------------------------------------------
    # Con un ajuste de signo contrario y no borrando la acumulación:
    # `puntos_cliente` es de solo inserción y la base lo hace cumplir con un
    # trigger. El historial tiene que mostrar que se sumaron y que se
    # sacaron, no que nunca se sumaron. Por el neto de la venta y no por
    # `puntos_acumulados`: si hubo un cambio, ya ajustó una parte.
    puntos = _puntos_netos_de(db, venta) if venta.cliente_id is not None else 0
    if puntos > 0:
        servicio_clientes.registrar_movimiento_puntos(
            db,
            autor,
            cliente_id=venta.cliente_id,
            tipo=TipoPunto.AJUSTE,
            cantidad=-puntos,
            venta_id=venta.id,
            descripcion=f"Anulación de la venta {venta.numero}"
            + (f": {motivo}" if motivo else ""),
            ip_origen=ip_origen,
        )

    venta.estado = EstadoVenta.ANULADA
    venta.codigo_cambio_activo = False  # ya no se puede cambiar una venta anulada
    venta.usuario_anulacion_id = autor.id
    venta.usuario_anulacion = autor
    venta.fecha_anulacion = ahora_db()
    venta.turno_anulacion_id = turno.id if turno else None
    venta.updated_at = ahora_db()
    db.flush()

    if venta.es_gift_card:
        servicio_gift_cards.dar_de_baja(db, autor, venta.gift_card, motivo, ip_origen=ip_origen)

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="venta.anular",
        entidad="ventas",
        entidad_id=venta.id,
        estado_anterior=antes,
        estado_nuevo={**(snapshot(venta) or {}), "motivo": motivo},
        ip_origen=ip_origen,
    )
    return venta


def opciones_de_anulacion(db: Session, venta: Venta) -> dict:
    """
    Lo que la pantalla necesita para preguntar, antes de anular, "¿anular el
    último cambio o la venta completa?": cuántos cambios tiene la venta, cuál
    es el último (el único que se puede anular solo) y cuánto sale de la caja
    en cada caso. Lo pagado con seña no sale de la caja: vuelve a la seña.

    `bloqueo` dice por qué no se puede anular completa (un cambio que juntó
    otro ticket); el último cambio sí se puede anular igual.
    """
    from app.services import cambios as servicio_cambios

    cambios = servicio_cambios.cambios_del_arbol(db, [venta.id])
    ultimo = cambios[-1] if cambios else None

    def _cobrada(c) -> Decimal:
        return Decimal(c.diferencia) if c.diferencia > 0 and c.medio_pago_diferencia_id else Decimal("0")

    bloqueo = next((
        f"El cambio #{c.id} juntó otro ticket: primero anulá ese cambio solo"
        for c in cambios if len(c.origenes) > 1
    ), None)
    return {
        "venta_id": venta.id,
        "numero": venta.numero,
        "cambios": len(cambios),
        "devolver_venta": sum(
            (Decimal(p.monto_total) for p in venta.pagos if p.sena_id is None), Decimal("0")
        ),
        "devolver_cambios": sum((_cobrada(c) for c in cambios), Decimal("0")),
        "bloqueo": bloqueo,
        "ultimo_cambio": None if ultimo is None else {
            "id": ultimo.id,
            "fecha": ultimo.created_at,
            "diferencia": _cobrada(ultimo),
            "medio_de_pago": ultimo.medio_pago_diferencia.nombre if _cobrada(ultimo) else None,
            "devueltos": [servicio_cambios.producto_de(i.variante) for i in ultimo.items_devueltos],
            "nuevos": [servicio_cambios.producto_de(i.variante) for i in ultimo.items_nuevos],
        },
    }


def descartar_venta(
    db: Session, autor: Usuario, venta: Venta, ip_origen: str | None = None
) -> None:
    """
    Tira una venta que quedó `en_curso`.

    Se borra de verdad, a diferencia de la anulación: nunca tocó el stock ni
    los puntos, así que no hay nada que revertir ni nada que explicar
    después. Lo que sí queda es el registro de auditoría de que se descartó
    —y el número de venta, que se consumió y no se recicla—.
    """
    _exigir_en_curso(venta)

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="venta.descartar",
        entidad="ventas",
        entidad_id=venta.id,
        estado_anterior=venta,
        ip_origen=ip_origen,
    )
    # La gift card pendiente se va con su venta: nunca se activó.
    if venta.gift_card is not None:
        db.delete(venta.gift_card)
        db.flush()
    db.delete(venta)
    db.flush()


# ============================================================================
# REPORTES
# ============================================================================


def analisis_por_producto(
    db: Session,
    punto_de_venta_id: int | None = None,
    categoria_id: int | None = None,
    proveedor_id: int | None = None,
    busqueda: str | None = None,
    pagina: int = 1,
    tamano: int | None = 20,
) -> tuple[list[dict], int]:
    """
    Una fila por variante: cuánto vendió en los últimos 30 y 90 días, y
    cuándo fue su primera y su última venta — sobre TODO el historial, no
    solo la ventana de 90 días (sirve para distinguir un producto nuevo de
    uno recurrente).

    Solo entran variantes con al menos una venta CONFIRMADA en los últimos
    90 días: una venta `en_curso` es un carrito que no pasó nada todavía, y
    una `anulada` se revirtió — ninguna de las dos es una venta real.

    `VentaItem` no tiene columna `cantidad`: cada unidad vendida es una fila
    propia (una promoción 2x1 necesita poder dejar una en $0 y cobrar la
    otra), así que "cantidad vendida" es un COUNT de filas, no un SUM.

    Los filtros de ubicación/categoría/proveedor/búsqueda acotan TODAS las
    columnas por igual, incluidas las fechas: con un filtro de ubicación
    puesto, "primera venta" es la primera venta en esa ubicación.
    """
    from app.models.categoria import Categoria
    from app.models.proveedor import Proveedor

    ahora = ahora_db()
    corte_30 = ahora - timedelta(days=30)
    corte_90 = ahora - timedelta(days=90)

    consulta = (
        select(
            VentaItem.variante_id,
            Variante.codigo_completo,
            Variante.verificador,
            Variante.descripcion_sufijo,
            Producto.descripcion,
            Categoria.nombre.label("categoria_nombre"),
            Proveedor.nombre.label("proveedor_nombre"),
            func.count().filter(Venta.created_at >= corte_30).label("cantidad_30_dias"),
            func.count().filter(Venta.created_at >= corte_90).label("cantidad_90_dias"),
            func.min(Venta.created_at).label("fecha_primera_venta"),
            func.max(Venta.created_at).label("fecha_ultima_venta"),
        )
        .join(Venta, Venta.id == VentaItem.venta_id)
        .join(Variante, Variante.id == VentaItem.variante_id)
        .join(Producto, Producto.id == Variante.producto_id)
        .join(Categoria, Categoria.id == Producto.categoria_id)
        .join(Proveedor, Proveedor.id == Producto.proveedor_id)
        .where(Venta.estado == EstadoVenta.CONFIRMADA)
    )

    if punto_de_venta_id is not None:
        consulta = consulta.where(Venta.punto_de_venta_id == punto_de_venta_id)
    if categoria_id is not None:
        from app.services.categorias import rama_de_ids

        consulta = consulta.where(Producto.categoria_id.in_(rama_de_ids(db, categoria_id)))
    if proveedor_id is not None:
        consulta = consulta.where(Producto.proveedor_id == proveedor_id)
    if busqueda:
        from app.services.productos import condicion_busqueda_variante

        consulta = consulta.where(condicion_busqueda_variante(busqueda))

    consulta = consulta.group_by(
        VentaItem.variante_id,
        Variante.codigo_completo,
        Variante.verificador,
        Variante.descripcion_sufijo,
        Producto.descripcion,
        Categoria.nombre,
        Proveedor.nombre,
    ).having(func.count().filter(Venta.created_at >= corte_90) > 0)

    total = db.execute(
        select(func.count()).select_from(consulta.order_by(None).subquery())
    ).scalar_one()

    consulta_ordenada = consulta.order_by(
        func.count().filter(Venta.created_at >= corte_90).desc(),
        func.lower(Producto.descripcion),
    )
    if tamano is not None:
        consulta_ordenada = consulta_ordenada.limit(tamano).offset((pagina - 1) * tamano)

    filas = db.execute(consulta_ordenada).all()

    resultados = [
        {
            "variante_id": f.variante_id,
            "codigo_completo": f.codigo_completo,
            "verificador": f.verificador,
            "descripcion": f.descripcion,
            "descripcion_sufijo": f.descripcion_sufijo,
            "categoria_nombre": f.categoria_nombre,
            "proveedor_nombre": f.proveedor_nombre,
            "cantidad_30_dias": f.cantidad_30_dias,
            "cantidad_90_dias": f.cantidad_90_dias,
            "fecha_primera_venta": f.fecha_primera_venta,
            "fecha_ultima_venta": f.fecha_ultima_venta,
        }
        for f in filas
    ]
    return resultados, total


def resumen_por_punto_de_venta(
    db: Session,
    fecha_desde: date | None = None,
    fecha_hasta: date | None = None,
) -> tuple[list[dict], list[str]]:
    """
    Una fila por local: cuánto vendió (solo ventas CONFIRMADAS — una
    anulada no fue ingreso real, y una en_curso todavía no se cobró) y qué
    porcentaje de ese total se cobró con cada medio de pago.

    La diferencia cobrada en un cambio (`diferencia_cobrada`) también es
    venta del local: suma en el total, en su medio de pago y, aparte, en
    `diferencias_cambios` para ver cuánto vino de cambios. La que queda a
    favor del cliente no suma.

    Las columnas de medio de pago son dinámicas: solo entran los medios que
    de verdad se usaron en el período filtrado, no el catálogo completo
    (un local nunca usó "Cheque" en marzo, esa columna no tiene por qué
    aparecer).

    Dos consultas separadas y no una sola con joins: `Venta.total` y
    `VentaPago.monto_total` están a distinta granularidad (una venta, un
    pago), y agregarlas en el mismo GROUP BY multiplicaría el total de la
    venta por su cantidad de pagos.
    """

    def _rango(consulta):
        consulta = consulta.where(Venta.estado == EstadoVenta.CONFIRMADA)
        if fecha_desde is not None:
            consulta = consulta.where(func.date(Venta.created_at) >= fecha_desde)
        if fecha_hasta is not None:
            consulta = consulta.where(func.date(Venta.created_at) <= fecha_hasta)
        return consulta

    # ── Total por local ────────────────────────────────────────────────────
    consulta_totales = _rango(
        select(
            Venta.punto_de_venta_id,
            PuntoDeVenta.nombre.label("punto_de_venta_nombre"),
            func.sum(Venta.total).label("total"),
        )
        .join(PuntoDeVenta, PuntoDeVenta.id == Venta.punto_de_venta_id)
        .group_by(Venta.punto_de_venta_id, PuntoDeVenta.nombre)
    )
    totales = db.execute(consulta_totales.order_by(func.lower(PuntoDeVenta.nombre))).all()

    # ── Cobrado por local y medio de pago ──────────────────────────────────
    consulta_medios = _rango(
        select(
            Venta.punto_de_venta_id,
            MedioDePago.nombre.label("medio_nombre"),
            func.sum(VentaPago.monto_total).label("monto"),
        )
        .join(VentaPago, VentaPago.venta_id == Venta.id)
        .join(MedioDePago, MedioDePago.id == VentaPago.medio_de_pago_id)
        .group_by(Venta.punto_de_venta_id, MedioDePago.nombre)
    )
    montos_por_medio = db.execute(consulta_medios).all()

    # ── Diferencias cobradas en cambios, por local y medio ─────────────────
    consulta_cambios = (
        select(
            Cambio.punto_de_venta_id,
            PuntoDeVenta.nombre.label("punto_de_venta_nombre"),
            MedioDePago.nombre.label("medio_nombre"),
            func.sum(Cambio.diferencia).label("monto"),
        )
        .join(PuntoDeVenta, PuntoDeVenta.id == Cambio.punto_de_venta_id)
        .join(MedioDePago, MedioDePago.id == Cambio.medio_pago_diferencia_id)
        .where(diferencia_cobrada())
        .group_by(Cambio.punto_de_venta_id, PuntoDeVenta.nombre, MedioDePago.nombre)
    )
    if fecha_desde is not None:
        consulta_cambios = consulta_cambios.where(func.date(Cambio.created_at) >= fecha_desde)
    if fecha_hasta is not None:
        consulta_cambios = consulta_cambios.where(func.date(Cambio.created_at) <= fecha_hasta)
    cobrado_en_cambios = db.execute(consulta_cambios).all()

    columnas_medios = sorted(
        {fila.medio_nombre for fila in montos_por_medio}
        | {fila.medio_nombre for fila in cobrado_en_cambios}
    )

    montos: dict[int, dict[str, Decimal]] = {}
    for fila in montos_por_medio:
        montos.setdefault(fila.punto_de_venta_id, {})[fila.medio_nombre] = fila.monto
    diferencias: dict[int, Decimal] = {}
    nombres = {fila.punto_de_venta_id: fila.punto_de_venta_nombre for fila in totales}
    for fila in cobrado_en_cambios:
        del_local = montos.setdefault(fila.punto_de_venta_id, {})
        del_local[fila.medio_nombre] = del_local.get(fila.medio_nombre, Decimal("0")) + fila.monto
        diferencias[fila.punto_de_venta_id] = diferencias.get(fila.punto_de_venta_id, Decimal("0")) + fila.monto
        nombres.setdefault(fila.punto_de_venta_id, fila.punto_de_venta_nombre)

    # Un local con cambios cobrados y sin ventas también es una fila.
    ventas_por_local = {fila.punto_de_venta_id: fila.total or Decimal("0") for fila in totales}
    locales = sorted(nombres, key=lambda pid: nombres[pid].lower())

    resultados = []
    for punto_id in locales:
        montos_de_este_local = montos.get(punto_id, {})
        diferencias_cambios = diferencias.get(punto_id, Decimal("0"))
        total = ventas_por_local.get(punto_id, Decimal("0")) + diferencias_cambios
        porcentajes = {
            medio: (
                (montos_de_este_local.get(medio, Decimal("0")) / total * 100)
                if total > 0
                else Decimal("0")
            )
            for medio in columnas_medios
        }
        resultados.append({
            "punto_de_venta_id": punto_id,
            "punto_de_venta_nombre": nombres[punto_id],
            "total": total,
            "diferencias_cambios": diferencias_cambios,
            "porcentajes": porcentajes,
        })

    return resultados, columnas_medios


def resumen_diario_consolidado(
    db: Session,
    fecha: date,
    punto_de_venta_id: int | None = None,
) -> list[dict]:
    """
    Un turno por fila (no un local por fila): dos turnos del mismo local en
    el mismo día —uno que quedó abierto de más y se reabrió, por ejemplo—
    tienen que poder controlarse por separado, que es justamente para lo
    que sirve este reporte.

    Las ventas de cada turno son las CONFIRMADAS que se cobraron en él
    (`Venta.turno_id`) — el mismo criterio que ya usa el arqueo de caja
    (`_pagos_del_turno` en `services/arqueo.py`), para que este reporte
    cuadre con lo que la vendedora arqueó al cerrar.

    Un solo `LEFT JOIN` con agregación, no una consulta por turno: un turno
    sin ventas tiene que aparecer igual, con 0 y $0, para que sea visible en
    el control de cierres.

    La diferencia cobrada en un cambio entra en la caja del turno
    (`Cambio.turno_id`), y el arqueo la suma: acá también, dentro de `total`
    y aparte en `diferencias_cambios` / `cantidad_cambios`. Va en una
    subconsulta agrupada por turno para no cruzarla con las ventas.
    """
    cambios_por_turno = (
        select(
            Cambio.turno_id.label("turno_id"),
            func.count(Cambio.id).label("cantidad"),
            func.sum(Cambio.diferencia).label("monto"),
        )
        .where(diferencia_cobrada(), Cambio.turno_id.is_not(None))
        .group_by(Cambio.turno_id)
        .subquery()
    )

    condicion_venta = and_(
        Venta.turno_id == Turno.id,
        Venta.estado == EstadoVenta.CONFIRMADA,
    )

    consulta = (
        select(
            Turno.id.label("turno_id"),
            Turno.punto_de_venta_id,
            PuntoDeVenta.nombre.label("punto_de_venta_nombre"),
            Turno.fecha_apertura,
            Turno.fecha_cierre,
            func.count(Venta.id).label("cantidad_ventas"),
            func.coalesce(func.sum(Venta.total), 0).label("total_ventas"),
            func.coalesce(cambios_por_turno.c.cantidad, 0).label("cantidad_cambios"),
            func.coalesce(cambios_por_turno.c.monto, 0).label("diferencias_cambios"),
        )
        .join(PuntoDeVenta, PuntoDeVenta.id == Turno.punto_de_venta_id)
        .outerjoin(Venta, condicion_venta)
        .outerjoin(cambios_por_turno, cambios_por_turno.c.turno_id == Turno.id)
        .where(func.date(Turno.fecha_apertura) == fecha)
        .group_by(
            Turno.id, Turno.punto_de_venta_id, PuntoDeVenta.nombre,
            Turno.fecha_apertura, Turno.fecha_cierre,
            cambios_por_turno.c.cantidad, cambios_por_turno.c.monto,
        )
        .order_by(func.lower(PuntoDeVenta.nombre), Turno.fecha_apertura)
    )
    if punto_de_venta_id is not None:
        consulta = consulta.where(Turno.punto_de_venta_id == punto_de_venta_id)

    filas = db.execute(consulta).all()
    return [
        {
            "turno_id": f.turno_id,
            "punto_de_venta_id": f.punto_de_venta_id,
            "punto_de_venta_nombre": f.punto_de_venta_nombre,
            "fecha_apertura": f.fecha_apertura,
            "fecha_cierre": f.fecha_cierre,
            "cantidad_ventas": f.cantidad_ventas,
            "cantidad_cambios": f.cantidad_cambios,
            "diferencias_cambios": Decimal(f.diferencias_cambios),
            "total": Decimal(f.total_ventas) + Decimal(f.diferencias_cambios),
        }
        for f in filas
    ]
