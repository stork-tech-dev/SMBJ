"""
Reportes de Caja: siete vistas globales (sin aislamiento por dispositivo) de
lo que pasó en las cajas de UN día, opcionalmente de un solo local.

El día se aplica por **turno** en todo lo que pertenece a uno (novedades,
arqueos, movimientos, retiros, cobros de joyero, retiros de mercadería): entra
todo lo de los turnos cuya `fecha_apertura` cae en esa fecha — el mismo
criterio que el Resumen diario consolidado (`ventas.resumen_diario_consolidado`).
Así un turno que cruza la medianoche no queda partido entre dos reportes.

Las señas no son de un turno ni de un local: se filtran por su fecha de alta.

Todo devuelve datos crudos (Decimal, datetime); el formato lo pone el frontend
o el Excel.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, aliased, joinedload

from app.core.utils import ahora_db
from app.models.cambio import TIPOS_GIFT_CARD, Cambio, EstadoCambio, TipoCambio
from app.models.cliente import Cliente
from app.models.medio_pago import MedioDePago
from app.models.operaciones_caja import CobroJoyero, NovedadCaja, TipoNovedad
from app.models.punto_de_venta import PuntoDeVenta
from app.models.sena import Sena
from app.models.turno import (
    Arqueo,
    ArqueoItem,
    MedioPagoArqueoConfig,
    RetiroEfectivo,
    Turno,
)
from app.models.usuario import Usuario
from app.models.venta import EstadoVenta, Venta, VentaPago
from app.services import arqueo as servicio_arqueo
from app.services import configuracion as servicio_configuracion
from app.services import retiros_mercaderia as servicio_mercaderia

CERO = Decimal("0")


# ---------------------------------------------------------------------------
# Turnos del día (base de casi todos los reportes)
# ---------------------------------------------------------------------------


def turnos_del_dia(db: Session, fecha: date, punto_de_venta_id: int | None) -> list[Turno]:
    """Turnos abiertos en *fecha* (de un local o de todos), por local y hora."""
    return turnos_del_rango(db, fecha, fecha, punto_de_venta_id)


def turnos_del_rango(
    db: Session, desde: date, hasta: date, punto_de_venta_id: int | None
) -> list[Turno]:
    """
    Turnos abiertos entre *desde* y *hasta*, los dos inclusive (de un local o
    de todos), por local y por hora de apertura.
    """
    consulta = (
        select(Turno)
        .join(PuntoDeVenta, PuntoDeVenta.id == Turno.punto_de_venta_id)
        .options(
            joinedload(Turno.punto_de_venta),
            joinedload(Turno.usuario_apertura),
            joinedload(Turno.usuario_cierre),
        )
        .where(func.date(Turno.fecha_apertura).between(desde, hasta))
        .order_by(func.lower(PuntoDeVenta.nombre), Turno.fecha_apertura, Turno.id)
    )
    if punto_de_venta_id is not None:
        consulta = consulta.where(Turno.punto_de_venta_id == punto_de_venta_id)
    return list(db.execute(consulta).unique().scalars())


def _datos_turno(turno: Turno) -> dict:
    """Cabecera común de los reportes agrupados por turno."""
    return {
        "turno_id": turno.id,
        "punto_de_venta_id": turno.punto_de_venta_id,
        "punto_de_venta_nombre": turno.punto_de_venta.nombre,
        "fecha_apertura": turno.fecha_apertura,
        "fecha_cierre": turno.fecha_cierre,
        # Nombre y apellido (`Usuario.nombre`), no el usuario de login: es lo
        # que se lee en la caja.
        "usuario_apertura_nombre": turno.usuario_apertura.nombre,
        "usuario_cierre_nombre": turno.usuario_cierre.nombre if turno.usuario_cierre else None,
    }


def _de_los_turnos(columna, turnos: list[Turno]):
    """Condición `columna IN (ids de los turnos)`; falsa si no hay turnos."""
    return columna.in_([t.id for t in turnos])


# ---------------------------------------------------------------------------
# 1. Novedades de caja
# ---------------------------------------------------------------------------


def novedades(
    db: Session, desde: date, hasta: date, punto_de_venta_id: int | None = None
) -> dict:
    """
    Novedades de los turnos abiertos entre *desde* y *hasta* (inclusive),
    agrupadas por turno, con subtotal de entradas, salidas y neto por turno y
    del período. Solo aparecen los turnos que tuvieron novedades.

    Es el único reporte de caja con rango y no de un día: las novedades
    (gastos, faltantes) se revisan por mes, no turno por turno.
    """
    turnos = turnos_del_rango(db, desde, hasta, punto_de_venta_id)
    filas = (
        db.execute(
            select(NovedadCaja)
            .options(
                joinedload(NovedadCaja.concepto),
                joinedload(NovedadCaja.autorizador),
                joinedload(NovedadCaja.registrado_por),
            )
            .where(_de_los_turnos(NovedadCaja.turno_id, turnos))
            .order_by(NovedadCaja.timestamp, NovedadCaja.id)
        )
        .unique()
        .scalars()
        .all()
    )

    por_turno: dict[int, list[NovedadCaja]] = {}
    for n in filas:
        por_turno.setdefault(n.turno_id, []).append(n)

    grupos = []
    total_entradas = total_salidas = CERO
    for turno in turnos:
        lista = por_turno.get(turno.id)
        if not lista:
            continue
        entradas = sum((n.monto for n in lista if n.tipo == TipoNovedad.ENTRADA), CERO)
        salidas = sum((n.monto for n in lista if n.tipo == TipoNovedad.SALIDA), CERO)
        total_entradas += entradas
        total_salidas += salidas
        grupos.append({
            **_datos_turno(turno),
            "novedades": [
                {
                    "id": n.id,
                    "timestamp": n.timestamp,
                    "concepto": n.concepto.nombre,
                    "tipo": n.tipo.value,
                    "monto": n.monto,
                    "autorizador_nombre": n.autorizador.nombre,
                    "registrado_por_nombre": n.registrado_por.nombre,
                    "notas": n.notas,
                }
                for n in lista
            ],
            "total_entradas": entradas,
            "total_salidas": salidas,
            "neto": entradas - salidas,
        })

    return {
        "fecha_desde": desde,
        "fecha_hasta": hasta,
        "turnos": grupos,
        "total_entradas": total_entradas,
        "total_salidas": total_salidas,
        "neto": total_entradas - total_salidas,
    }


# ---------------------------------------------------------------------------
# 2. Arqueos de caja
# ---------------------------------------------------------------------------


def _grupos_vigentes(db: Session) -> dict[int, str]:
    """{medio_de_pago_id: grupo_terminal} de los medios que hoy se arquean agrupados."""
    return dict(
        db.execute(
            select(MedioPagoArqueoConfig.medio_de_pago_id, MedioPagoArqueoConfig.grupo_terminal)
            .where(
                MedioPagoArqueoConfig.agrupa_en_terminal.is_(True),
                MedioPagoArqueoConfig.grupo_terminal.is_not(None),
            )
        ).all()
    )


def _nombre_item(item: ArqueoItem, grupos: dict[int, str]) -> str:
    """
    Columna del item: su grupo de terminal; si no tiene, el grupo en que su
    medio se arquea HOY (así los arqueos anteriores a agrupar Crédito y Débito
    caen en la misma columna que los nuevos); si no, el nombre del medio.
    """
    if item.grupo_terminal:
        return item.grupo_terminal
    if item.medio_de_pago_id in grupos:
        return grupos[item.medio_de_pago_id]
    return item.medio_de_pago.nombre if item.medio_de_pago else "Sin medio"


def arqueos(db: Session, fecha: date, punto_de_venta_id: int | None = None) -> dict:
    """
    Un arqueo por fila: por cada medio (o grupo de terminal) lo que decía el
    sistema, lo contado y la diferencia. Las columnas son las que aparecen en
    los arqueos del día, en el orden en que se declararon — si Débito y
    Crédito se arquean juntos en la terminal, son una sola columna.
    """
    turnos = turnos_del_dia(db, fecha, punto_de_venta_id)
    por_turno = {t.id: t for t in turnos}
    registros = (
        db.execute(
            select(Arqueo)
            .options(
                joinedload(Arqueo.items).joinedload(ArqueoItem.medio_de_pago),
                joinedload(Arqueo.usuario),
            )
            .where(_de_los_turnos(Arqueo.turno_id, turnos))
        )
        .unique()
        .scalars()
        .all()
    )
    orden = {t.id: i for i, t in enumerate(turnos)}
    registros = sorted(registros, key=lambda a: orden[a.turno_id])

    grupos = _grupos_vigentes(db)
    columnas: list[str] = []
    filas = []
    for arqueo in registros:
        # Un item por columna: si dos renglones viejos caen en el mismo grupo
        # (Crédito y Débito de antes de agruparlos), se suman.
        items: dict[str, dict] = {}
        for item in sorted(arqueo.items, key=lambda i: i.id):
            nombre = _nombre_item(item, grupos)
            if nombre not in columnas:
                columnas.append(nombre)
            actual = items.setdefault(nombre, {
                "columna": nombre,
                "monto_esperado": CERO,
                "monto_declarado": CERO,
                "diferencia": CERO,
                "es_informativo": item.es_informativo,
            })
            actual["monto_esperado"] += item.monto_esperado
            actual["monto_declarado"] += item.monto_declarado
            actual["diferencia"] += item.diferencia
        items = list(items.values())
        filas.append({
            **_datos_turno(por_turno[arqueo.turno_id]),
            "arqueo_id": arqueo.id,
            "usuario_nombre": arqueo.usuario.nombre,
            "items": items,
            "total_esperado": arqueo.total_esperado,
            "total_declarado": arqueo.total_declarado,
            "diferencia": arqueo.diferencia,
        })

    return {"columnas": columnas, "filas": filas}


# ---------------------------------------------------------------------------
# 3. Movimientos de caja por turno
# ---------------------------------------------------------------------------


def _movimiento(timestamp: datetime, tipo: str, detalle: str, medio: str | None,
                ingreso: Decimal = CERO, egreso: Decimal = CERO,
                informativo: Decimal = CERO, venta_id: int | None = None,
                anulada: bool = False, vendedor: str | None = None,
                anulada_por: str | None = None) -> dict:
    """
    `informativo` es un importe que se muestra pero no suma a la caja: el
    pago con seña de una venta, cuya plata entró cuando se dejó la seña, o
    el pago de una venta anulada.
    `venta_id` va en los pagos de venta, para poder abrir su detalle.
    `anulada` marca los pagos de una venta anulada, que la pantalla pinta
    en rojo.
    `vendedor` es el nombre y apellido de quien hizo el movimiento: vendió,
    cobró la diferencia del cambio, registró la novedad, el cobro o la seña,
    o retiró el efectivo. `anulada_por`, de quien anuló la venta.
    """
    return {
        "timestamp": timestamp,
        "tipo": tipo,
        "detalle": detalle,
        "medio_de_pago": medio,
        "ingreso": ingreso,
        "egreso": egreso,
        "informativo": informativo,
        "venta_id": venta_id,
        "anulada": anulada,
        "vendedor": vendedor,
        "anulada_por": anulada_por,
    }


def _ventas_del_turno(db: Session, turno: Turno) -> list[dict]:
    """
    Un movimiento por pago de venta confirmada o anulada del turno. Mismo
    criterio que el arqueo (`arqueo.condiciones_venta`): las ventas cobradas
    en este turno (`Venta.turno_id`) y las devoluciones de las anuladas en
    este turno.

    - Anulada en el mismo turno del cobro: aparece, pero sin sumar. La
      anulación no borra la venta, y si desapareciera de la lista nadie
      podría ver en la caja que existió y se anuló.
    - Anulada en otro turno: en el del cobro suma, porque esa plata entró
      ahí; en el de la anulación sale como devolución, por el mismo medio.
    """
    # Por el turno en que se cobró (`Venta.turno_id`), no por la hora en que
    # se abrió el carrito: es el mismo criterio que el arqueo.
    condicion = and_(
        or_(Venta.turno_id == turno.id, Venta.turno_anulacion_id == turno.id),
        Venta.estado.in_([EstadoVenta.CONFIRMADA, EstadoVenta.ANULADA]),
    )
    anulador = aliased(Usuario)
    filas = db.execute(
        select(Venta.id, Venta.created_at, Venta.numero, Venta.estado, MedioDePago.nombre,
               VentaPago.monto_total, VentaPago.sena_id, Cliente, Usuario.nombre,
               anulador.nombre, Venta.turno_id, Venta.turno_anulacion_id,
               Venta.fecha_anulacion)
        .join(VentaPago, VentaPago.venta_id == Venta.id)
        .join(Usuario, Usuario.id == Venta.usuario_id)
        .outerjoin(anulador, anulador.id == Venta.usuario_anulacion_id)
        .join(MedioDePago, MedioDePago.id == VentaPago.medio_de_pago_id)
        .outerjoin(Sena, Sena.id == VentaPago.sena_id)
        .outerjoin(Cliente, Cliente.id == Sena.cliente_id)
        .where(condicion)
        .order_by(Venta.created_at, VentaPago.id)
    ).all()

    movimientos = []
    for (venta_id, creada, numero, estado, medio, monto, sena_id, cliente, vendedor,
         anulo, turno_cobro, turno_anulacion, anulada_el) in filas:
        con_sena = f" (seña de {cliente.nombre_completo})" if sena_id is not None else ""
        anulada_en_otro = (
            estado == EstadoVenta.ANULADA and turno_anulacion is not None
            and turno_anulacion != turno_cobro
        )
        if anulada_en_otro and turno_cobro != turno.id:
            # La devolución: sale de esta caja por el mismo medio del cobro.
            # La parte pagada con seña vuelve al saldo de la seña, no a la caja.
            detalle = f"Devolución de la venta {numero}{con_sena}" + (f" — anulada por {anulo}" if anulo else "")
            movimientos.append(_movimiento(
                anulada_el or creada, "venta", detalle, medio,
                egreso=CERO if sena_id is not None else monto,
                informativo=monto if sena_id is not None else CERO,
                venta_id=venta_id, anulada=True, vendedor=anulo, anulada_por=anulo,
            ))
            continue
        if anulada_en_otro:
            # Se cobró acá y se anuló en otro turno: acá entró la plata.
            detalle = f"Venta {numero}{con_sena} — anulada después, en otro turno"
            movimientos.append(_movimiento(
                creada, "venta", detalle, medio,
                ingreso=CERO if sena_id is not None else monto,
                informativo=monto if sena_id is not None else CERO,
                venta_id=venta_id, vendedor=vendedor, anulada_por=anulo,
            ))
            continue
        if estado == EstadoVenta.ANULADA:
            detalle = f"Venta {numero}" + (
                f" (seña de {cliente.nombre_completo})" if sena_id is not None else ""
            )
            anulada = f"{detalle} — anulada" + (f" por {anulo}" if anulo else "")
            movimientos.append(_movimiento(creada, "venta", anulada, medio,
                                           informativo=monto, venta_id=venta_id,
                                           anulada=True, vendedor=vendedor,
                                           anulada_por=anulo))
        elif sena_id is None:
            movimientos.append(_movimiento(creada, "venta", f"Venta {numero}", medio,
                                           ingreso=monto, venta_id=venta_id,
                                           vendedor=vendedor))
        else:
            # La parte pagada con seña no entra a la caja: la plata ya entró
            # cuando se dejó la seña (ese mismo día o antes). Se muestra para
            # que la venta se lea completa, pero no suma. Mismo criterio que
            # el arqueo, que trata al medio de las señas como informativo.
            movimientos.append(_movimiento(
                creada, "venta", f"Venta {numero} (seña de {cliente.nombre_completo})", medio,
                informativo=monto, venta_id=venta_id, vendedor=vendedor,
            ))
    return movimientos


def _cambios_del_turno(db: Session, turno: Turno) -> list[dict]:
    """
    Las diferencias cobradas en cambios, con el mismo criterio que el arqueo
    (`arqueo.condiciones_cambio`): lo cobrado en este turno, y la devolución
    de los cambios cobrados en otro turno y anulados en este. Un cambio
    anulado en el mismo turno del cobro aparece sin sumar, como una venta.

    La hora del cobro es la de la confirmación (`updated_at`, que el cambio
    confirmado no vuelve a tocar salvo al anularse), y la de la devolución,
    `fecha_anulacion`.
    """
    entro, salio = servicio_arqueo.condiciones_cambio(turno.id)
    anulado_aca = and_(
        Cambio.estado == EstadoCambio.ANULADO, Cambio.turno_id == turno.id,
        Cambio.turno_anulacion_id == turno.id, Cambio.diferencia > 0,
        Cambio.medio_pago_diferencia_id.is_not(None),
    )
    cambios = db.execute(
        select(Cambio).options(
            joinedload(Cambio.medio_pago_diferencia),
            joinedload(Cambio.usuario),
            joinedload(Cambio.usuario_confirmacion),
            joinedload(Cambio.usuario_anulacion),
        )
        .where(or_(entro, salio, anulado_aca))
    ).unique().scalars()

    movimientos = []
    for cambio in cambios:
        medio = cambio.medio_pago_diferencia.nombre
        # Quien la cobró: el que confirmó el cambio (los de antes de la
        # 0064 sin auditoría, el que lo empezó).
        cobro = (cambio.usuario_confirmacion or cambio.usuario).nombre
        anulo = cambio.usuario_anulacion.nombre if cambio.usuario_anulacion else None
        anulado = cambio.estado == EstadoCambio.ANULADO
        if anulado and cambio.turno_anulacion_id is None:
            # Anulado con su venta antes de la 0067: la diferencia no se
            # devolvió por caja y sigue en este turno.
            movimientos.append(_movimiento(
                cambio.created_at, "cambio",
                f"Cambio #{cambio.id} — diferencia — anulado con la venta, sin devolución por caja",
                medio, ingreso=cambio.diferencia, vendedor=cobro, anulada_por=anulo,
            ))
        elif anulado and cambio.turno_id != turno.id:
            movimientos.append(_movimiento(
                cambio.fecha_anulacion or cambio.updated_at, "cambio",
                f"Devolución del cambio #{cambio.id}" + (f" — anulado por {anulo}" if anulo else ""),
                medio, egreso=cambio.diferencia, anulada=True, vendedor=anulo, anulada_por=anulo,
            ))
        elif anulado and cambio.turno_anulacion_id == turno.id:
            movimientos.append(_movimiento(
                cambio.created_at, "cambio",
                f"Cambio #{cambio.id} — diferencia — anulado" + (f" por {anulo}" if anulo else ""),
                medio, informativo=cambio.diferencia, anulada=True, vendedor=cobro, anulada_por=anulo,
            ))
        else:
            detalle = f"Cambio #{cambio.id} — diferencia" + (
                " — anulado después, en otro turno" if anulado else ""
            )
            movimientos.append(_movimiento(
                cambio.created_at if anulado else cambio.updated_at, "cambio", detalle,
                medio, ingreso=cambio.diferencia, vendedor=cobro, anulada_por=anulo,
            ))
    return movimientos


# Cuántos colores distintos tiene la pantalla para los medios de pago
# (`.serie-1` … `.serie-6` en custom.css). Del séptimo en adelante, gris.
SERIES_MEDIOS = 6


def _ingresos_por_medio(db: Session, lista: list[dict]) -> list[dict]:
    """
    Suma de los ingresos por medio de pago, de mayor a menor: de un turno, o
    del día con los movimientos de todos sus turnos.

    Sin el saldo inicial (la pantalla lo muestra aparte) y sin los importes
    informativos, que ya tienen `ingreso` en cero: así saldo inicial + la
    suma de estos da `total_ingresos`.

    `serie` es la posición del medio entre todos los medios por id: el mismo
    medio sale siempre del mismo color, en cualquier turno o día, y uno nuevo
    se suma al final sin repintar a los demás.
    """
    totales: dict[str, Decimal] = {}
    for m in lista:
        if m["tipo"] == "apertura" or not m["ingreso"]:
            continue
        totales[m["medio_de_pago"]] = totales.get(m["medio_de_pago"], CERO) + m["ingreso"]
    if not totales:
        return []

    medios = db.execute(select(MedioDePago.id, MedioDePago.nombre).order_by(MedioDePago.id)).all()
    posicion = {nombre: (i, id_) for i, (id_, nombre) in enumerate(medios)}
    filas = []
    for nombre, total in totales.items():
        i, id_ = posicion[nombre]
        filas.append({
            "medio_de_pago_id": id_,
            "medio_de_pago": nombre,
            "total": total,
            "serie": i + 1 if i < SERIES_MEDIOS else None,
        })
    return sorted(filas, key=lambda f: f["total"], reverse=True)


def movimientos(
    db: Session, fecha: date, punto_de_venta_id: int | None = None,
    recientes_primero: bool = False,
) -> dict:
    """
    Todos los ingresos y egresos de cada turno, en orden cronológico:
    apertura, pagos de ventas, cobros de joyero, señas recibidas, diferencias
    cobradas en cambios, novedades y retiros de efectivo. Los retiros de
    mercadería no mueven la caja y no aparecen.

    Cada turno trae además `efectivo_esperado` —la misma cuenta que el
    arqueo—, para controlar el recorrido contra lo que había que contar.

    `recientes_primero` da vuelta el orden de los turnos de cada local: el
    celular muestra arriba el turno en curso y los anteriores debajo.
    """
    turnos = turnos_del_dia(db, fecha, punto_de_venta_id)
    if recientes_primero:
        # Dos ordenamientos estables: la hora de mayor a menor, y por encima
        # el local, que mantiene el orden alfabético de siempre.
        turnos.sort(key=lambda t: (t.fecha_apertura, t.id), reverse=True)
        turnos.sort(key=lambda t: t.punto_de_venta.nombre.lower())
    efectivo = servicio_arqueo.medio_efectivo(db)
    nombre_efectivo = efectivo.nombre if efectivo else "Efectivo"

    grupos = []
    for turno in turnos:
        lista = [
            _movimiento(
                turno.fecha_apertura, "apertura", "Apertura de caja",
                nombre_efectivo, ingreso=Decimal(turno.efectivo_apertura),
                vendedor=turno.usuario_apertura.nombre,
            )
        ]
        lista += _ventas_del_turno(db, turno)

        for c in db.execute(
            select(CobroJoyero).options(
                joinedload(CobroJoyero.medio_de_pago), joinedload(CobroJoyero.registrado_por)
            )
            .where(CobroJoyero.turno_id == turno.id)
        ).unique().scalars():
            detalle = "Cobro de joyero" + (f" — reclamo {c.numero_reclamo}" if c.numero_reclamo else "")
            lista.append(_movimiento(c.timestamp, "cobro_joyero", detalle,
                                     c.medio_de_pago.nombre, ingreso=c.monto_cobrado,
                                     vendedor=c.registrado_por.nombre))

        for sena in db.execute(
            select(Sena).options(
                joinedload(Sena.medio_de_pago), joinedload(Sena.cliente), joinedload(Sena.usuario)
            )
            .where(Sena.turno_id == turno.id, Sena.medio_de_pago_id.is_not(None))
        ).unique().scalars():
            lista.append(_movimiento(sena.created_at, "sena", f"Seña — {sena.cliente.nombre_completo}",
                                     sena.medio_de_pago.nombre, ingreso=sena.monto,
                                     vendedor=sena.usuario.nombre))

        lista += _cambios_del_turno(db, turno)

        # Canjes de gift card: informativos, como la línea "Gift cards
        # canjeadas" del arqueo. Lo que reconoce la gift card no es plata que
        # entra; la diferencia, si la hubo, ya está arriba.
        nombres_canje = {
            TipoCambio.GIFT_CARD_VIRTUAL: "Gift card",
            TipoCambio.GIFT_CARD_FISICA: "Gift card física",
            TipoCambio.GIFT_CARD_PLATAFORMA: "Gift card de plataforma",
        }
        for cambio in db.execute(
            select(Cambio).where(
                Cambio.turno_id == turno.id,
                Cambio.estado == EstadoCambio.CONFIRMADO,
                Cambio.tipo.in_(TIPOS_GIFT_CARD),
            )
        ).scalars():
            lista.append(_movimiento(cambio.updated_at, "canje_gift_card",
                                     f"Cambio #{cambio.id} — {nombres_canje[cambio.tipo]} canjeada",
                                     None, informativo=Decimal(cambio.valor_gift_card)))

        for n in db.execute(
            select(NovedadCaja).options(
                joinedload(NovedadCaja.concepto), joinedload(NovedadCaja.registrado_por)
            )
            .where(NovedadCaja.turno_id == turno.id)
        ).unique().scalars():
            es_entrada = n.tipo == TipoNovedad.ENTRADA
            lista.append(_movimiento(
                n.timestamp, "novedad", f"Novedad: {n.concepto.nombre}", nombre_efectivo,
                ingreso=n.monto if es_entrada else CERO,
                egreso=CERO if es_entrada else n.monto,
                vendedor=n.registrado_por.nombre,
            ))

        for r in db.execute(
            select(RetiroEfectivo).options(joinedload(RetiroEfectivo.usuario))
            .where(RetiroEfectivo.turno_id == turno.id)
        ).unique().scalars():
            lista.append(_movimiento(r.timestamp, "retiro_efectivo", "Retiro de efectivo",
                                     nombre_efectivo, egreso=r.monto, vendedor=r.usuario.nombre))

        # Orden estable: a igual hora, la apertura primero.
        orden = {"apertura": 0}
        lista.sort(key=lambda m: (m["timestamp"], orden.get(m["tipo"], 1)))

        grupos.append({
            **_datos_turno(turno),
            "movimientos": lista,
            "ingresos_por_medio": _ingresos_por_medio(db, lista),
            "ingresos_sin_saldo_inicial": sum(
                (m["ingreso"] for m in lista if m["tipo"] != "apertura"), CERO
            ),
            "total_ingresos": sum((m["ingreso"] for m in lista), CERO),
            "total_egresos": sum((m["egreso"] for m in lista), CERO),
            "efectivo_esperado": servicio_arqueo.efectivo_esperado(turno.id, db),
        })

    # Lo que entró en el día por cada medio, sumando todos los turnos: la
    # misma cuenta que la de cada turno, sobre todos sus movimientos juntos.
    ingresos_dia = _ingresos_por_medio(db, [m for g in grupos for m in g["movimientos"]])
    return {
        "turnos": grupos,
        "ingresos_por_medio_dia": ingresos_dia,
        "ingresos_dia": sum((f["total"] for f in ingresos_dia), CERO),
    }


# ---------------------------------------------------------------------------
# 4. Retiros de efectivo
# ---------------------------------------------------------------------------


def retiros_efectivo(db: Session, fecha: date, punto_de_venta_id: int | None = None) -> dict:
    """Retiros de los turnos del día, en orden cronológico, con el total."""
    turnos = turnos_del_dia(db, fecha, punto_de_venta_id)
    filas = (
        db.execute(
            select(RetiroEfectivo)
            .options(
                joinedload(RetiroEfectivo.usuario),
                joinedload(RetiroEfectivo.registrado_por),
                joinedload(RetiroEfectivo.punto_de_venta),
            )
            .where(_de_los_turnos(RetiroEfectivo.turno_id, turnos))
            .order_by(RetiroEfectivo.timestamp, RetiroEfectivo.id)
        )
        .unique()
        .scalars()
        .all()
    )
    return {
        "filas": [
            {
                "id": r.id,
                "turno_id": r.turno_id,
                "timestamp": r.timestamp,
                "punto_de_venta_nombre": r.punto_de_venta.nombre,
                "usuario_nombre": r.usuario.nombre,
                "registrado_por_nombre": r.registrado_por.nombre,
                "monto": r.monto,
            }
            for r in filas
        ],
        "total": sum((r.monto for r in filas), CERO),
    }


# ---------------------------------------------------------------------------
# 5. Cobros de joyero
# ---------------------------------------------------------------------------


def cobros_joyero(db: Session, fecha: date, punto_de_venta_id: int | None = None) -> dict:
    """Cobros de los turnos del día, con total por medio de pago y general."""
    turnos = turnos_del_dia(db, fecha, punto_de_venta_id)
    filas = (
        db.execute(
            select(CobroJoyero)
            .options(
                joinedload(CobroJoyero.medio_de_pago),
                joinedload(CobroJoyero.registrado_por),
                joinedload(CobroJoyero.punto_de_venta),
            )
            .where(_de_los_turnos(CobroJoyero.turno_id, turnos))
            .order_by(CobroJoyero.timestamp, CobroJoyero.id)
        )
        .unique()
        .scalars()
        .all()
    )
    por_medio: dict[str, Decimal] = {}
    for c in filas:
        por_medio[c.medio_de_pago.nombre] = por_medio.get(c.medio_de_pago.nombre, CERO) + c.monto_cobrado

    return {
        "filas": [
            {
                "id": c.id,
                "turno_id": c.turno_id,
                "timestamp": c.timestamp,
                "punto_de_venta_nombre": c.punto_de_venta.nombre,
                "vendedora_nombre": c.registrado_por.nombre,
                "numero_reclamo": c.numero_reclamo,
                "medio_de_pago": c.medio_de_pago.nombre,
                "monto": c.monto_cobrado,
                "notas": c.notas,
            }
            for c in filas
        ],
        "totales_por_medio": [
            {"medio_de_pago": medio, "monto": monto} for medio, monto in sorted(por_medio.items())
        ],
        "total": sum((c.monto_cobrado for c in filas), CERO),
    }


# ---------------------------------------------------------------------------
# 6. Señas
# ---------------------------------------------------------------------------

ESTADOS_SENA = ("activa", "usada", "vencida")


def senas(db: Session, fecha: date, estado: str | None = None) -> dict:
    """
    Señas dadas de alta en *fecha*, con su saldo, vencimiento y estado:
    - usada: ya no le queda saldo;
    - vencida: le queda saldo y pasó su `vence_el`;
    - activa: el resto.

    El vencimiento es el que quedó fijado al registrar cada seña: cambiar la
    vigencia después no altera las ya entregadas.
    """
    dias = servicio_configuracion.dias_vigencia_sena(db)
    hoy = ahora_db().date()
    vencimiento = Sena.vence_el
    estado_sql = case(
        (Sena.saldo == 0, "usada"),
        (vencimiento < hoy, "vencida"),
        else_="activa",
    )

    consulta = (
        select(Sena, Cliente, vencimiento.label("vencimiento"), estado_sql.label("estado"))
        .join(Cliente, Cliente.id == Sena.cliente_id)
        .where(func.date(Sena.created_at) == fecha)
        .order_by(Sena.created_at, Sena.id)
    )
    if estado is not None:
        consulta = consulta.where(estado_sql == estado)

    filas = db.execute(consulta).all()
    return {
        "dias_vigencia": dias,
        "filas": [
            {
                "id": s.id,
                "created_at": s.created_at,
                "cliente_nombre": cliente.nombre_completo,
                "monto": s.monto,
                "saldo": s.saldo,
                "fecha_vencimiento": venc,
                "estado": est,
                "descripcion": s.descripcion,
            }
            for s, cliente, venc, est in filas
        ],
        "total_monto": sum((f[0].monto for f in filas), CERO),
        "total_saldo": sum((f[0].saldo for f in filas), CERO),
    }


# ---------------------------------------------------------------------------
# 7. Retiros de mercadería
# ---------------------------------------------------------------------------


def retiros_mercaderia(db: Session, fecha: date, punto_de_venta_id: int | None = None) -> dict:
    """
    Retiros de los turnos del día agrupados por empleada, con el subtotal a
    descontar del sueldo de cada una. Primero las de esta empresa, después
    las de la otra (el orden de `retiros_mercaderia.reporte`).
    """
    turnos = turnos_del_dia(db, fecha, punto_de_venta_id)
    retiros, _total = servicio_mercaderia.reporte(
        db, punto_de_venta_id=punto_de_venta_id, tamano=None,
        turno_ids=[t.id for t in turnos],
    )

    grupos: list[dict] = []
    for r in retiros:
        clave = (r.es_empresa_propia, r.empleada_usuario_id, r.nombre_empleada)
        if not grupos or grupos[-1]["_clave"] != clave:
            grupos.append({
                "_clave": clave,
                "empleada_nombre": r.nombre_empleada,
                "empleada_dni": r.empleada_dni,
                "es_empresa_propia": r.es_empresa_propia,
                "retiros": [],
                "subtotal_lista": CERO,
                "subtotal": CERO,
            })
        grupo = grupos[-1]
        grupo["retiros"].append(r)
        grupo["subtotal_lista"] += r.precio_lista
        grupo["subtotal"] += r.precio_con_descuento

    for grupo in grupos:
        del grupo["_clave"]

    return {
        "empleadas": grupos,
        "total_lista": sum((g["subtotal_lista"] for g in grupos), CERO),
        "total": sum((g["subtotal"] for g in grupos), CERO),
    }

