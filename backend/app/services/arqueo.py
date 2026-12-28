"""
Servicio de arqueo de cierre de turno.

El arqueo compara lo que el sistema registró (venta_pagos del turno)
contra lo que la vendedora declara al cerrar.

Reglas:
  - El efectivo esperado arranca en el efectivo de apertura del turno.
  - Los retiros de efectivo se descuentan del esperado de efectivo.
  - Las novedades de caja suman (entrada) o restan (salida) al efectivo.
  - Los cobros de joyero suman al medio con que pagó el cliente (no son venta).
  - Las señas que se DEJAN en el turno suman al medio con que pagó el cliente.
  - La diferencia que el cliente paga en un cambio suma al medio con que la
    pagó. La diferencia a su favor no se devuelve en dinero: no resta nada.
  - Los retiros de mercadería de empleadas NO afectan el arqueo.
  - Las ventas anuladas no cuentan: solo se suman las confirmadas.
  - Los medios agrupados (agrupa_en_terminal=TRUE) se suman por grupo.
  - Los medios informativos (es_informativo=TRUE) se muestran pero no
    suman al total (ej: gift cards virtuales).
  - Las señas usadas en ventas son INFORMATIVAS: se muestran con su total
    pero no se cuentan ni suman (la plata entró cuando se dejó la seña, no en
    este turno). Lo resuelve `_es_informativo`, por la marca `es_sena`.
  - Los canjes de gift card (virtual, física y plataforma) van en la línea
    informativa "Gift cards canjeadas": no es plata que entra. Su diferencia
    cobrada sí suma, por su medio, como la de cualquier cambio.
  - La diferencia != 0 genera notificaciones para Dueños y Cuenta Maestra.
  - Todo se escribe en la misma transacción que el cierre del turno.
"""

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.auditoria import registrar_auditoria, snapshot
from app.core.permisos import ROLES_AVISO_CAJA
from app.core.utils import ahora_db, pesos_texto
from app.models.medio_pago import MedioDePago
from app.models.rol import Rol
from app.models.turno import (
    Arqueo,
    ArqueoItem,
    EstadoTurno,
    MedioPagoArqueoConfig,
    Notificacion,
    TipoNotificacion,
    Turno,
    TurnoVendedora,
)
from app.models.usuario import Usuario
from app.models.venta import EstadoVenta, Venta, VentaPago
from app.services.roles import NoEncontrado, ReglaDeNegocio


def _entro_y_salio(turno_id: int, turno_cobro, turno_anulacion, anulada):
    """
    Lo que cuenta cada turno de algo cobrado (una venta o la diferencia de un
    cambio) que pudo anularse, como dos condiciones SQL:

    - `entro`: lo cobrado en este turno que sigue en la caja de este turno.
      Lo vigente, y lo anulado en OTRO turno: esa plata entró acá, y la
      devolución salió de la caja que estaba abierta al anular. Así un turno
      ya cerrado no cambia.
    - `salio`: lo anulado en este turno pero cobrado en otro: la devolución
      sale de esta caja.

    Anulado en el mismo turno del cobro: ni entra ni sale (da 0, como antes).

    Una sola regla para el arqueo y para Movimientos de caja, de ventas y de
    cambios.
    """
    from sqlalchemy import and_, or_

    # `is_distinct_from` y no `!=`: con NULL (algo cobrado sin turno) `!=`
    # da NULL y la devolución quedaría fuera de la caja.
    entro = and_(
        turno_cobro == turno_id,
        or_(~anulada, and_(turno_anulacion.is_not(None), turno_anulacion != turno_id)),
    )
    salio = and_(anulada, turno_anulacion == turno_id, turno_cobro.is_distinct_from(turno_id))
    return entro, salio


def condiciones_venta(turno_id: int):
    """`(entro, salio)` de los pagos de ventas en el turno (ver arriba)."""
    return _entro_y_salio(
        turno_id, Venta.turno_id, Venta.turno_anulacion_id, Venta.estado == EstadoVenta.ANULADA,
    )


def condiciones_cambio(turno_id: int):
    """`(entro, salio)` de las diferencias cobradas en cambios (ver arriba)."""
    from app.models.cambio import Cambio, EstadoCambio

    entro, salio = _entro_y_salio(
        turno_id, Cambio.turno_id, Cambio.turno_anulacion_id, Cambio.estado == EstadoCambio.ANULADO,
    )
    cobrada = Cambio.estado.in_([EstadoCambio.CONFIRMADO, EstadoCambio.ANULADO]) & (
        Cambio.diferencia > 0
    ) & Cambio.medio_pago_diferencia_id.is_not(None)
    # Anulado sin `turno_anulacion_id` (los de ventas anuladas antes de la
    # 0067, ver la 0068): la devolución no pasó por ninguna caja, así que lo
    # cobrado sigue en el turno donde entró.
    sin_devolucion = (
        (Cambio.estado == EstadoCambio.ANULADO)
        & Cambio.turno_anulacion_id.is_(None)
        & (Cambio.turno_id == turno_id)
    )
    return (entro | sin_devolucion) & cobrada, salio & cobrada


def _pagos_del_turno(turno: Turno, db: Session) -> dict[int, Decimal]:
    """
    Suma los pagos de ventas del turno por medio_de_pago_id, menos lo
    devuelto en este turno por ventas cobradas en otro.
    Retorna {medio_de_pago_id: monto_total}.

    Por `Venta.turno_id` (el turno del cobro) y no por la franja horaria de
    `created_at`: un carrito abierto antes del cierre y cobrado después es
    plata del turno nuevo. La devolución de una anulación sale por el mismo
    medio con que se cobró (`condiciones_venta`).
    """
    entro, salio = condiciones_venta(turno.id)
    pagos: dict[int, Decimal] = {}
    for condicion, signo in ((entro, 1), (salio, -1)):
        for medio_id, monto in db.execute(
            select(VentaPago.medio_de_pago_id, func.sum(VentaPago.monto_total))
            .join(Venta, Venta.id == VentaPago.venta_id)
            .where(Venta.estado.in_([EstadoVenta.CONFIRMADA, EstadoVenta.ANULADA]), condicion)
            .group_by(VentaPago.medio_de_pago_id)
        ).all():
            pagos[medio_id] = pagos.get(medio_id, Decimal("0")) + signo * (monto or Decimal("0"))
    return pagos


def _retiros_efectivo_del_turno(turno_id: int, db: Session) -> Decimal:
    """Suma los retiros de efectivo del turno."""
    from app.models.turno import RetiroEfectivo
    stmt = select(func.sum(RetiroEfectivo.monto)).where(
        RetiroEfectivo.turno_id == turno_id
    )
    return db.execute(stmt).scalar_one_or_none() or Decimal("0")


def _cobros_joyero_del_turno(turno_id: int, db: Session) -> dict[int, Decimal]:
    """Cobros de joyero del turno por medio de pago: {medio_de_pago_id: monto}."""
    from app.models.operaciones_caja import CobroJoyero

    filas = db.execute(
        select(CobroJoyero.medio_de_pago_id, func.sum(CobroJoyero.monto_cobrado))
        .where(CobroJoyero.turno_id == turno_id)
        .group_by(CobroJoyero.medio_de_pago_id)
    ).all()
    return {medio_id: monto or Decimal("0") for medio_id, monto in filas}


def _senas_del_turno(turno_id: int, db: Session) -> dict[int, Decimal]:
    """
    Señas recibidas en el turno por medio de pago: {medio_de_pago_id: monto}.

    Es la plata que el cliente dejó hoy. Se cuenta por `monto` y no por
    `saldo`: lo que entró a la caja es lo entregado, se haya usado o no.
    """
    from app.models.sena import Sena

    filas = db.execute(
        select(Sena.medio_de_pago_id, func.sum(Sena.monto))
        .where(Sena.turno_id == turno_id, Sena.medio_de_pago_id.is_not(None))
        .group_by(Sena.medio_de_pago_id)
    ).all()
    return {medio_id: monto or Decimal("0") for medio_id, monto in filas}


def _diferencias_cambio_del_turno(turno_id: int, db: Session) -> dict[int, Decimal]:
    """
    Diferencias cobradas en cambios del turno, por medio de pago, menos las
    devueltas en este turno por cambios anulados que se cobraron en otro:
    {medio_de_pago_id: monto}. La diferencia a favor del cliente no está: no
    se devuelve en dinero, así que no tiene turno ni mueve la caja.
    """
    from app.models.cambio import Cambio

    entro, salio = condiciones_cambio(turno_id)
    diferencias: dict[int, Decimal] = {}
    for condicion, signo in ((entro, 1), (salio, -1)):
        for medio_id, monto in db.execute(
            select(Cambio.medio_pago_diferencia_id, func.sum(Cambio.diferencia))
            .where(condicion)
            .group_by(Cambio.medio_pago_diferencia_id)
        ).all():
            diferencias[medio_id] = diferencias.get(medio_id, Decimal("0")) + signo * (monto or Decimal("0"))
    return diferencias


# Línea informativa del arqueo con lo que reconocieron las gift cards
# canjeadas en el turno. No es plata que entró: la venta de la gift card ya
# entró por lo cobrado (o no entró, si fue de regalo).
GRUPO_GIFT_CARDS = "Gift cards canjeadas"


def gift_cards_canjeadas_del_turno(turno_id: int, db: Session) -> Decimal:
    """Suma de `valor_gift_card` de los canjes confirmados del turno (los tres tipos)."""
    from app.models.cambio import TIPOS_GIFT_CARD, Cambio, EstadoCambio

    return db.execute(
        select(func.coalesce(func.sum(Cambio.valor_gift_card), 0))
        .where(
            Cambio.turno_id == turno_id,
            Cambio.estado == EstadoCambio.CONFIRMADO,
            Cambio.tipo.in_(TIPOS_GIFT_CARD),
        )
    ).scalar_one()


def _novedades_del_turno(turno_id: int, db: Session) -> Decimal:
    """Neto de las novedades de caja del turno: entradas menos salidas."""
    from app.models.operaciones_caja import NovedadCaja, TipoNovedad

    filas = db.execute(
        select(NovedadCaja.tipo, func.sum(NovedadCaja.monto))
        .where(NovedadCaja.turno_id == turno_id)
        .group_by(NovedadCaja.tipo)
    ).all()
    neto = Decimal("0")
    for tipo, monto in filas:
        neto += (monto or 0) if tipo == TipoNovedad.ENTRADA else -(monto or 0)
    return neto


# Grupo de terminal en que se arquean juntos Tarjeta de Crédito y Débito
# (`medios_pago_arqueo_config`, cargado por la migración 0039): en el cierre
# es un solo renglón con la suma de lo esperado y un solo importe contado.
GRUPO_TARJETAS = "Tarjetas de Crédito / Débito"


def medio_efectivo(db: Session) -> MedioDePago | None:
    """
    El medio de pago "Efectivo". Se identifica por nombre: es el que recibe
    la apertura, los retiros y las novedades de caja.
    """
    return db.execute(
        select(MedioDePago).where(func.lower(MedioDePago.nombre) == "efectivo")
    ).scalar_one_or_none()


def efectivo_esperado(turno_id: int, db: Session) -> Decimal:
    """
    El efectivo que debería haber en la caja ahora mismo. Es la misma cuenta
    que la línea de efectivo del arqueo, para que el tope de un retiro y el
    cierre del turno nunca digan cosas distintas.
    """
    esperado = calcular_esperado(turno_id, db)
    efectivo = medio_efectivo(db)
    if efectivo is None:
        return Decimal("0")
    for item in esperado["items"]:
        if item["medio_de_pago_id"] == efectivo.id:
            return item["monto_esperado"]
    return Decimal("0")


def _es_informativo(medio: MedioDePago | None, cfg: MedioPagoArqueoConfig | None) -> bool:
    """
    Si el renglón del medio se muestra sin contarse: por configuración, o
    porque es el medio de las señas (su plata no entra en este turno).
    """
    return bool((cfg is not None and cfg.es_informativo) or (medio is not None and medio.es_sena))


def calcular_esperado(turno_id: int, db: Session) -> dict:
    """
    Calcula el arqueo esperado para el turno según:
    - Configuración de agrupamiento (medios_pago_arqueo_config)
    - Retiros de efectivo (se descuentan del efectivo esperado)

    Retorna dict con 'items' (lista de dicts) y 'total_esperado'.
    """
    turno = db.get(Turno, turno_id)
    if not turno:
        raise NoEncontrado("Turno no encontrado")

    # Obtener configuraciones de arqueo
    configs = db.execute(
        select(MedioPagoArqueoConfig, MedioDePago)
        .join(MedioDePago, MedioDePago.id == MedioPagoArqueoConfig.medio_de_pago_id)
    ).all()

    # Mapa medio_id → (config, medio)
    config_por_medio: dict[int, tuple] = {
        cfg.medio_de_pago_id: (cfg, medio) for cfg, medio in configs
    }

    # Pagos del turno por medio: ventas confirmadas + cobros de joyero +
    # señas recibidas + diferencias cobradas en cambios.
    pagos = _pagos_del_turno(turno, db)
    for entradas in (
        _cobros_joyero_del_turno(turno_id, db),
        _senas_del_turno(turno_id, db),
        _diferencias_cambio_del_turno(turno_id, db),
    ):
        for medio_id, monto in entradas.items():
            pagos[medio_id] = pagos.get(medio_id, Decimal("0")) + monto

    # El medio "efectivo" recibe además la apertura, los retiros y las
    # novedades de caja (que siempre son en efectivo).
    efectivo_medio = medio_efectivo(db)

    ajuste_efectivo = Decimal("0")
    if efectivo_medio:
        ajuste_efectivo = (
            Decimal(turno.efectivo_apertura)
            - _retiros_efectivo_del_turno(turno_id, db)
            + _novedades_del_turno(turno_id, db)
        )

    # Construir items agrupados.
    # Se siembra primero con TODOS los medios activos en $0 para que la
    # vendedora siempre pueda declarar Efectivo/Débito/etc. aunque no hayan
    # tenido ventas en este turno puntual — si no, esas filas desaparecían
    # de la pantalla de cierre en vez de mostrarse en $0.
    grupos: dict[str, dict] = {}  # key → item acumulado

    medios_activos = db.execute(
        select(MedioDePago).where(MedioDePago.activo.is_(True))
    ).scalars().all()

    for medio in medios_activos:
        cfg_tuple = config_por_medio.get(medio.id)
        if cfg_tuple and cfg_tuple[0].agrupa_en_terminal and cfg_tuple[0].grupo_terminal:
            cfg = cfg_tuple[0]
            key = f"grupo:{cfg.grupo_terminal}"
            grupos.setdefault(key, {
                "medio_de_pago_id": None,
                "medio_nombre": cfg.grupo_terminal,
                "grupo_terminal": cfg.grupo_terminal,
                "monto_esperado": Decimal("0"),
                "es_informativo": cfg.es_informativo,
            })
            continue

        es_informativo = _es_informativo(medio, cfg_tuple[0] if cfg_tuple else None)
        key = f"medio:{medio.id}"
        grupos[key] = {
            "medio_de_pago_id": medio.id,
            "medio_nombre": medio.nombre,
            "grupo_terminal": None,
            "monto_esperado": Decimal("0"),
            "es_informativo": es_informativo,
        }

    for medio_id, monto in pagos.items():
        cfg_tuple = config_por_medio.get(medio_id)
        if not cfg_tuple:
            key = f"medio:{medio_id}"
            if key not in grupos:
                # Medio sin configuración ni activo (caso borde: pagos de un
                # medio ya desactivado) → arquear individual con defaults.
                medio = db.get(MedioDePago, medio_id)
                grupos[key] = {
                    "medio_de_pago_id": medio_id,
                    "medio_nombre": medio.nombre if medio else f"Medio #{medio_id}",
                    "grupo_terminal": None,
                    "monto_esperado": Decimal("0"),
                    "es_informativo": _es_informativo(medio, None),
                }
            grupos[key]["monto_esperado"] += monto
            continue

        cfg, medio = cfg_tuple
        if cfg.agrupa_en_terminal and cfg.grupo_terminal:
            key = f"grupo:{cfg.grupo_terminal}"
            grupos.setdefault(key, {
                "medio_de_pago_id": None,
                "medio_nombre": cfg.grupo_terminal,
                "grupo_terminal": cfg.grupo_terminal,
                "monto_esperado": Decimal("0"),
                "es_informativo": cfg.es_informativo,
            })
            grupos[key]["monto_esperado"] += monto
        else:
            key = f"medio:{medio_id}"
            grupos.setdefault(key, {
                "medio_de_pago_id": medio_id,
                "medio_nombre": medio.nombre,
                "grupo_terminal": None,
                "monto_esperado": Decimal("0"),
                "es_informativo": _es_informativo(medio, cfg),
            })
            grupos[key]["monto_esperado"] += monto

    # Apertura, retiros y novedades sobre la línea de efectivo.
    if efectivo_medio:
        key = f"medio:{efectivo_medio.id}"
        if key in grupos:
            grupos[key]["monto_esperado"] = max(
                Decimal("0"), grupos[key]["monto_esperado"] + ajuste_efectivo
            )

    canjeado = Decimal(gift_cards_canjeadas_del_turno(turno_id, db))
    if canjeado > 0:
        grupos[f"grupo:{GRUPO_GIFT_CARDS}"] = {
            "medio_de_pago_id": None,
            "medio_nombre": GRUPO_GIFT_CARDS,
            "grupo_terminal": GRUPO_GIFT_CARDS,
            "monto_esperado": canjeado,
            "es_informativo": True,
        }

    items = list(grupos.values())
    total_esperado = sum(
        i["monto_esperado"] for i in items if not i["es_informativo"]
    )

    return {"turno_id": turno_id, "items": items, "total_esperado": total_esperado}


def _nombre_item(item: ArqueoItem, db: Session) -> str:
    """Cómo se llama un renglón del arqueo: su grupo de terminal o su medio."""
    if item.grupo_terminal:
        return item.grupo_terminal
    medio = db.get(MedioDePago, item.medio_de_pago_id) if item.medio_de_pago_id else None
    return medio.nombre if medio else "Sin medio"


# Quiénes reciben la notificación de diferencia en el arqueo.
ROLES_NOTIFICADOS = ROLES_AVISO_CAJA


def notificar_a_roles(
    db: Session,
    roles: tuple[str, ...],
    tipo: TipoNotificacion,
    titulo: str,
    cuerpo: str,
    metadata: dict,
) -> None:
    """
    Una notificación (la campanita) para cada usuario activo de esos roles,
    en la transacción del que la llama: si la acción que la origina falla,
    no queda notificación suelta.
    """
    destinatarios = db.execute(
        select(Usuario)
        .join(Rol, Rol.id == Usuario.rol_id)
        .where(Rol.nombre.in_(roles))
        .where(Usuario.activo.is_(True))
    ).scalars().all()

    ahora = ahora_db()
    for destinatario in destinatarios:
        db.add(Notificacion(
            usuario_id=destinatario.id,
            tipo=tipo,
            titulo=titulo,
            cuerpo=cuerpo,
            leida=False,
            metadata_=metadata,
            created_at=ahora,
        ))


def notificar_a_duenos(
    db: Session,
    tipo: TipoNotificacion,
    titulo: str,
    cuerpo: str,
    metadata: dict,
) -> None:
    """Las diferencias de caja: Dueño y Cuenta Maestra (`ROLES_AVISO_CAJA`)."""
    notificar_a_roles(db, ROLES_AVISO_CAJA, tipo, titulo, cuerpo, metadata)


def _notificar_diferencia(
    turno: Turno,
    arqueo: Arqueo,
    items: list[ArqueoItem],
    db: Session,
) -> None:
    """Notifica a los dueños la diferencia del arqueo. Solo si diferencia != 0."""
    vendedoras_nombres = [
        tv.usuario.nombre for tv in turno.vendedoras if tv.usuario
    ]

    fecha_str = turno.fecha_apertura.strftime("%d/%m/%Y")
    diferencia = arqueo.diferencia

    detalle_lines = []
    for item in items:
        if not item.es_informativo:
            detalle_lines.append(
                f"  {_nombre_item(item, db)}: "
                f"esperado {pesos_texto(item.monto_esperado)} — "
                f"declarado {pesos_texto(item.monto_declarado)} — "
                f"diferencia {pesos_texto(item.diferencia, con_signo=True)}"
            )

    cuerpo = (
        f"Local: {turno.punto_de_venta.nombre}\n"
        f"Fecha: {fecha_str}\n"
        f"Diferencia total: {pesos_texto(diferencia, con_signo=True)}\n"
        f"Vendedoras en el turno: {', '.join(vendedoras_nombres) or '—'}\n"
        f"Detalle:\n" + "\n".join(detalle_lines)
    )

    metadata_data = {
        "turno_id": turno.id,
        "diferencia": str(diferencia),
        "punto_de_venta": turno.punto_de_venta.nombre,
        "vendedoras": vendedoras_nombres,
    }

    notificar_a_duenos(
        db,
        TipoNotificacion.DIFERENCIA_ARQUEO,
        f"Diferencia en arqueo — {turno.punto_de_venta.nombre} — {fecha_str}",
        cuerpo,
        metadata_data,
    )


def registrar_arqueo(
    turno_id: int,
    items_declarados: list[dict],
    total_declarado: Decimal,
    usuario_id: int,
    db: Session,
    ip: str | None = None,
) -> Arqueo:
    """
    Registra el arqueo y cierra el turno.
    Si diferencia != 0, genera notificaciones para los Dueños.
    Todo en la misma transacción.
    """
    # El lock del turno, como las salidas de efectivo con tope
    # (`turnos.bloquear_caja`): el cierre no se cruza con un retiro o una
    # devolución a medio hacer, y se cuenta lo que quedó después.
    db.execute(select(Turno.id).where(Turno.id == turno_id).with_for_update())
    turno = db.execute(
        select(Turno)
        .where(Turno.id == turno_id)
        .options(
            joinedload(Turno.vendedoras).joinedload(TurnoVendedora.usuario),
            joinedload(Turno.punto_de_venta),
        )
        .execution_options(populate_existing=True)
    ).unique().scalar_one_or_none()

    if not turno:
        raise NoEncontrado("Turno no encontrado")
    if turno.estado != EstadoTurno.ABIERTO:
        raise ReglaDeNegocio("El turno ya está cerrado.")
    if turno.arqueo:
        raise ReglaDeNegocio("El turno ya tiene un arqueo registrado.")

    esperado = calcular_esperado(turno_id, db)
    total_esperado = esperado["total_esperado"]

    ahora = ahora_db()

    # diferencia es GENERATED ALWAYS AS en la DB; no se incluye en el INSERT
    arqueo = Arqueo(
        turno_id=turno_id,
        usuario_id=usuario_id,
        total_esperado=total_esperado,
        total_declarado=total_declarado,
        notificacion_enviada=False,
        created_at=ahora,
    )
    db.add(arqueo)
    db.flush()

    # Construir mapa esperado por key para los items
    esperado_map = {
        (i.get("medio_de_pago_id"), i.get("grupo_terminal")): i
        for i in esperado["items"]
    }

    arqueo_items: list[ArqueoItem] = []
    for decl in items_declarados:
        medio_id = decl.get("medio_de_pago_id")
        grupo = decl.get("grupo_terminal")
        esp = esperado_map.get((medio_id, grupo), {})
        monto_esperado = esp.get("monto_esperado", Decimal("0"))
        # Lo informativo lo decide el sistema, no el cliente: no se cuenta,
        # así que lo "declarado" es el total que muestra (diferencia 0).
        es_informativo = esp.get("es_informativo", decl.get("es_informativo", False))
        monto_declarado = (
            monto_esperado if es_informativo
            else Decimal(str(decl.get("monto_declarado", 0)))
        )

        # diferencia es GENERATED ALWAYS AS en la DB; no se incluye en el INSERT
        item = ArqueoItem(
            arqueo_id=arqueo.id,
            medio_de_pago_id=medio_id,
            grupo_terminal=grupo,
            monto_esperado=monto_esperado,
            monto_declarado=monto_declarado,
            es_informativo=es_informativo,
        )
        db.add(item)
        arqueo_items.append(item)

    db.flush()

    # Refrescar para leer la diferencia calculada por PostgreSQL (GENERATED ALWAYS AS)
    db.refresh(arqueo)
    for item in arqueo_items:
        db.refresh(item)

    # Cerrar el turno
    turno.estado = EstadoTurno.CERRADO
    turno.fecha_cierre = ahora
    turno.usuario_cierre_id = usuario_id
    turno.updated_at = ahora
    db.flush()

    # Notificar si hay diferencia
    if arqueo.diferencia != Decimal("0"):
        _notificar_diferencia(turno, arqueo, arqueo_items, db)
        arqueo.notificacion_enviada = True
        db.flush()

    registrar_auditoria(
        db=db,
        usuario_id=usuario_id,
        accion="caja.arqueo_cerrado",
        entidad="arqueos",
        entidad_id=arqueo.id,
        estado_nuevo=snapshot(arqueo),
        ip_origen=ip,
    )
    return arqueo
