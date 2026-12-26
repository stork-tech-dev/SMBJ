"""
Remitos: mercadería que viaja de una ubicación a otra.

El flujo tiene cuatro estados y cada paso mueve stock o lo deja quieto:

  1. `pendiente`  — se armó el envío. El stock YA SALIÓ del origen: la
     mercadería se bajó de la estantería aunque el camión no haya arrancado.
     Es lo que evita que dos envíos comprometan las mismas unidades.
  2. `en_camino`  — se despachó. Se genera el PDF que viaja con la carga.
  3. `confirmado` — el local contó y coincide. El stock entra al destino.
     `con_diferencia` si no coincide: entra lo que efectivamente llegó y la
     diferencia queda registrada para revisar.

Entre 1 y 3 la mercadería no está en ninguna de las dos puntas, y eso es a
propósito: sumarla al destino antes de que llegue habilitaría a venderla
mientras está en un camión.

Para confirmar hay que tipear el NÚMERO del remito. No es un secreto
criptográfico: es el papel que viaja con la carga, así que tenerlo es la
prueba de que la mercadería llegó a destino.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.auditoria import registrar_auditoria, snapshot
from app.core.device_scope import DeviceScope
from app.core.permisos import ROLES_REVISAN_LO_QUE_RECIBIERON
from app.core.utils import ahora_db, normalizar_texto
from app.models.producto import Variante
from app.models.punto_de_venta import TipoPuntoVenta
from app.models.remito import EstadoRemito, Remito, RemitoItem
from app.models.stock import TipoMovimiento
from app.models.usuario import Usuario
from app.services import stock as servicio_stock
from app.services.roles import NoEncontrado, ReglaDeNegocio


class CodigoIncorrecto(Exception):
    """
    El número tipeado no es el del remito que se quiere confirmar (403).

    Excepción propia y no `ReglaDeNegocio` porque el endpoint la traduce a un
    código distinto: no es que la operación sea inválida, es que quien la
    pide no demostró tener el remito en la mano.
    """


def obtener_remito(db: Session, remito_id: int) -> Remito:
    remito = db.execute(
        select(Remito)
        .where(Remito.id == remito_id)
        .options(
            joinedload(Remito.origen),
            joinedload(Remito.destino),
            joinedload(Remito.usuario_envio),
            joinedload(Remito.usuario_recepcion),
            joinedload(Remito.usuario_cierre),
            joinedload(Remito.usuario_revision),
            joinedload(Remito.items).joinedload(RemitoItem.variante).joinedload(
                Variante.producto
            ),
        )
    ).unique().scalar_one_or_none()

    if remito is None:
        raise NoEncontrado("Remito inexistente")
    return remito


def _obtener_para_cambiar(db: Session, remito_id: int) -> Remito:
    """
    El remito con su fila BLOQUEADA hasta el fin de la transacción, para
    despachar, recibir, cancelar o rechazar.

    Sin el bloqueo, dos pedidos a la vez sobre el mismo envío (dos
    cancelaciones, o cancelar mientras otro lo recibe) verían los dos el
    estado viejo y moverían el stock dos veces. Con él, el segundo espera a
    que el primero termine, ve el estado nuevo y corta con 409. Se bloquea
    solo la fila de `remitos`, sin joins.
    """
    db.execute(select(Remito.id).where(Remito.id == remito_id).with_for_update())
    remito = obtener_remito(db, remito_id)
    db.refresh(remito, attribute_names=["estado"])
    return remito


def _siguiente_numero(db: Session) -> str:
    """
    Correlativo del remito, con el formato R-000001.

    Sale de una SEQUENCE y no de MAX(numero)+1: dos envíos simultáneos sacan
    números distintos sin bloquearse, y no puede haber dos remitos con el
    mismo número ni con concurrencia. Mismo criterio que los SKU.
    """
    numero = db.execute(select(func.nextval("remitos_numero_seq"))).scalar_one()
    return f"R-{numero:06d}"


def _tipo_de_movimiento(origen, destino) -> TipoMovimiento:
    """
    Qué clase de transferencia es, según de dónde a dónde va.

    Del CD a cualquier lado es un envío; de un local al CD es una devolución.
    Entre dos locales se registra como envío: es mercadería que se reparte, y
    el tipo `devolucion_local_cd` mentiría sobre el destino.
    """
    if origen.tipo == TipoPuntoVenta.CD:
        return TipoMovimiento.ENVIO_CD_LOCAL
    if destino.tipo == TipoPuntoVenta.CD:
        return TipoMovimiento.DEVOLUCION_LOCAL_CD
    return TipoMovimiento.ENVIO_CD_LOCAL


def crear_remito(
    db: Session,
    autor: Usuario,
    scope: DeviceScope,
    *,
    punto_venta_origen_id: int,
    punto_venta_destino_id: int,
    items: list[dict],
    notas: str | None = None,
    ip_origen: str | None = None,
) -> Remito:
    """
    Arma el envío y descuenta el stock del origen en el acto.

    `items` es una lista de {variante_id, cantidad}.

    El descuento va acá y no al confirmar la recepción porque la mercadería
    sale del depósito ahora: si se descontara al final, el CD seguiría
    ofreciendo unidades que ya están en un camión y dos envíos podrían
    comprometer las mismas.
    """
    if not items:
        raise ReglaDeNegocio("Un remito sin ítems no mueve nada")

    origen = servicio_stock.obtener_punto(db, punto_venta_origen_id)
    destino = servicio_stock.obtener_punto(db, punto_venta_destino_id)

    if origen.id == destino.id:
        raise ReglaDeNegocio("El origen y el destino tienen que ser distintos")
    if not destino.activo:
        raise ReglaDeNegocio(f"{destino.nombre} está inactivo: no puede recibir mercadería")

    # Quien arma el envío tiene que estar habilitado en el ORIGEN: es de ahí
    # de donde sale la mercadería.
    scope.exigir(origen.id)

    # Una variante repetida serían dos líneas para el mismo código, y al
    # contar la recepción no habría forma de saber a cuál corresponde lo que
    # llegó. Lo ata un UNIQUE, pero el mensaje se da acá.
    vistas = [i["variante_id"] for i in items]
    if len(vistas) != len(set(vistas)):
        raise ReglaDeNegocio("Hay una variante repetida en el remito")

    remito = Remito(
        numero=_siguiente_numero(db),
        punto_venta_origen_id=origen.id,
        punto_venta_destino_id=destino.id,
        estado=EstadoRemito.PENDIENTE,
        usuario_envio_id=autor.id,
        fecha_envio=ahora_db(),
        notas=normalizar_texto(notas),
        created_at=ahora_db(),
        updated_at=ahora_db(),
    )
    db.add(remito)
    db.flush()

    tipo = _tipo_de_movimiento(origen, destino)

    for item in items:
        cantidad = int(item["cantidad"])
        if cantidad <= 0:
            raise ReglaDeNegocio("Las cantidades del remito tienen que ser mayores a cero")

        db.add(
            RemitoItem(
                remito_id=remito.id,
                variante_id=item["variante_id"],
                cantidad_enviada=cantidad,
            )
        )

        # Solo la punta del origen: el destino suma cuando confirme. Si acá
        # se aplicaran las dos, la mercadería estaría en el local antes de
        # llegar.
        servicio_stock.aplicar_movimiento(
            db,
            autor,
            tipo=tipo,
            variante_id=item["variante_id"],
            cantidad=cantidad,
            punto_venta_origen_id=origen.id,
            punto_venta_destino_id=destino.id,
            remito_id=remito.id,
            puntas=("origen",),
            notas=f"Salida por remito {remito.numero}",
            etapa="salida",
            ip_origen=ip_origen,
        )

    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="remito.crear",
        entidad="remitos",
        entidad_id=remito.id,
        estado_nuevo=remito,
        ip_origen=ip_origen,
    )
    return remito


def despachar(
    db: Session,
    autor: Usuario,
    scope: DeviceScope,
    remito_id: int,
    ip_origen: str | None = None,
) -> Remito:
    """
    Confirma que la mercadería salió y genera el PDF que la acompaña.

    No mueve stock: ya se descontó al armar el envío. Lo que cambia es que
    desde acá el remito es un documento imprimible con su número.
    """
    remito = _obtener_para_cambiar(db, remito_id)
    scope.exigir(remito.punto_venta_origen_id)

    if remito.estado != EstadoRemito.PENDIENTE:
        raise ReglaDeNegocio(
            f"El remito {remito.numero} ya está {remito.estado.value}: "
            "solo se despacha uno pendiente"
        )

    antes = snapshot(remito)
    remito.estado = EstadoRemito.EN_CAMINO
    remito.updated_at = ahora_db()

    # Desde el despacho el remito tiene PDF. No se guarda un archivo: se
    # arma al pedirlo (ver `reports/remito_pdf.py`).
    from app.reports.remito_pdf import url_del_pdf

    remito.pdf_url = url_del_pdf(remito)
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="remito.despachar",
        entidad="remitos",
        entidad_id=remito.id,
        estado_anterior=antes,
        estado_nuevo=remito,
        ip_origen=ip_origen,
    )
    return remito


def numero_confirma(ingresado: str | None, numero: str) -> bool:
    """
    Si lo que escribió el local confirma el remito `numero`: el número
    completo ("R-000011") o sus últimos 4 dígitos ("0011"). El papel trae el
    número completo, pero en el celular alcanza con el final para escribir
    rápido. Tienen que ser 4 exactos: "11" no confirma nada.
    """
    limpio = (ingresado or "").strip().upper()
    if limpio == numero.upper():
        return True
    return len(limpio) == 4 and limpio.isdigit() and numero[-4:] == limpio


def confirmar_recepcion(
    db: Session,
    autor: Usuario,
    scope: DeviceScope,
    remito_id: int,
    *,
    numero_confirmacion: str,
    recibidos: dict[int, int],
    notas: str | None = None,
    ip_origen: str | None = None,
) -> Remito:
    """
    El local cuenta lo que llegó y el stock entra a destino.

    `recibidos` es {variante_id: cantidad}. Las variantes que no vengan se
    toman como recibidas completas: lo normal es que todo llegue, y obligar a
    tipear cada línea para el caso habitual invita a equivocarse.

    `numero_confirmacion` es el número del remito, el que está impreso en el
    papel que viaja con la carga, completo o sus últimos 4 dígitos
    (`numero_confirma`). Tenerlo es la prueba de que la mercadería llegó a
    destino; si no coincide, 403.
    """
    remito = _obtener_para_cambiar(db, remito_id)

    # Confirma el local que RECIBE, no el que mandó.
    scope.exigir(remito.punto_venta_destino_id)

    if remito.estado == EstadoRemito.PENDIENTE:
        raise ReglaDeNegocio(
            f"El remito {remito.numero} todavía no se despachó: no se puede recibir"
        )
    if remito.estado != EstadoRemito.EN_CAMINO:
        raise ReglaDeNegocio(
            f"El remito {remito.numero} ya está {remito.estado.value}: "
            "no se puede recibir"
        )

    if not numero_confirma(numero_confirmacion, remito.numero):
        raise CodigoIncorrecto(
            "El número de remito no coincide con el que se está confirmando"
        )

    antes = snapshot(remito)
    tipo = _tipo_de_movimiento(remito.origen, remito.destino)
    hubo_diferencia = False

    for item in remito.items:
        cantidad = recibidos.get(item.variante_id, item.cantidad_enviada)
        if cantidad < 0:
            raise ReglaDeNegocio("Las cantidades recibidas no pueden ser negativas")

        item.cantidad_recibida = cantidad
        if cantidad != item.cantidad_enviada:
            hubo_diferencia = True

        # El stock del destino recibe exactamente lo que se contó, aunque
        # difiera de lo enviado. Si llegaron más o menos, la diferencia queda
        # registrada; el stock refleja la realidad física del local.
        if cantidad > 0:
            servicio_stock.aplicar_movimiento(
                db,
                autor,
                tipo=tipo,
                variante_id=item.variante_id,
                cantidad=cantidad,
                punto_venta_origen_id=remito.punto_venta_origen_id,
                punto_venta_destino_id=remito.punto_venta_destino_id,
                remito_id=remito.id,
                puntas=("destino",),
                notas=f"Recepción del remito {remito.numero}",
                etapa="recepcion",
                ip_origen=ip_origen,
            )

        # Si hubo diferencia, ajustar el origen para que el stock total del
        # sistema quede balanceado: lo que no llegó al destino vuelve al origen,
        # y lo que llegó de más se descuenta del origen.
        diferencia_unidades = cantidad - item.cantidad_enviada
        if diferencia_unidades < 0:
            # Llegó menos: el origen recupera las unidades faltantes.
            servicio_stock.aplicar_movimiento(
                db,
                autor,
                tipo=TipoMovimiento.AJUSTE_AUDITORIA,
                variante_id=item.variante_id,
                cantidad=abs(diferencia_unidades),
                punto_venta_destino_id=remito.punto_venta_origen_id,
                remito_id=remito.id,
                notas=(
                    f"Diferencia en recepción de {remito.numero}: "
                    f"enviado {item.cantidad_enviada}, recibido {cantidad}"
                ),
                ip_origen=ip_origen,
            )
        elif diferencia_unidades > 0:
            # Llegó más: el origen pierde las unidades adicionales encontradas.
            servicio_stock.aplicar_movimiento(
                db,
                autor,
                tipo=TipoMovimiento.AJUSTE_AUDITORIA,
                variante_id=item.variante_id,
                cantidad=diferencia_unidades,
                punto_venta_origen_id=remito.punto_venta_origen_id,
                remito_id=remito.id,
                permitir_faltante=True,
                notas=(
                    f"Diferencia en recepción de {remito.numero}: "
                    f"enviado {item.cantidad_enviada}, recibido {cantidad}"
                ),
                ip_origen=ip_origen,
            )

    remito.estado = (
        EstadoRemito.CON_DIFERENCIA if hubo_diferencia else EstadoRemito.CONFIRMADO
    )
    remito.usuario_recepcion_id = autor.id
    # Asignar el objeto también para que la plantilla del PDF lo resuelva sin
    # necesidad de una consulta adicional.
    remito.usuario_recepcion = autor
    remito.fecha_recepcion = ahora_db()
    if notas:
        # Se suma a lo que ya había: la nota del que recibe explica la
        # diferencia, y pisar la del que envió perdería el contexto.
        remito.notas = "\n".join(filter(None, [remito.notas, normalizar_texto(notas)]))
    remito.updated_at = ahora_db()
    db.flush()

    # El PDF no se regenera: se arma al pedirlo, así que ya sale con quién
    # recibió y lo recibido.

    # Con diferencia: le avisa al stock central y a la Cuenta Maestra, y el
    # remito queda "a revisar" hasta que lo marquen revisado.
    if hubo_diferencia:
        _avisar_diferencia(db, remito, autor)

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="remito.confirmar",
        entidad="remitos",
        entidad_id=remito.id,
        estado_anterior=antes,
        estado_nuevo=remito,
        ip_origen=ip_origen,
    )
    return remito


def cancelar(
    db: Session,
    autor: Usuario,
    scope: DeviceScope,
    remito_id: int,
    *,
    motivo: str,
    ip_origen: str | None = None,
) -> Remito:
    """
    El que armó el envío lo da de baja antes de que se reciba (pendiente o
    en camino): se armó mal, o no hay que mandarlo. El stock vuelve al
    origen y queda quién, cuándo y por qué.

    Lo cancela el ORIGEN, con el mismo permiso con que se arma y despacha.
    """
    remito = _obtener_para_cambiar(db, remito_id)
    scope.exigir(remito.punto_venta_origen_id)
    if remito.estado not in (EstadoRemito.PENDIENTE, EstadoRemito.EN_CAMINO):
        raise ReglaDeNegocio(
            f"El remito {remito.numero} ya está {remito.estado.value}: no se puede cancelar"
        )
    return _cerrar(
        db, autor, remito, EstadoRemito.CANCELADO, motivo, "remito.cancelar", "cancelado",
        ip_origen,
    )


def rechazar(
    db: Session,
    autor: Usuario,
    scope: DeviceScope,
    remito_id: int,
    *,
    motivo: str,
    ip_origen: str | None = None,
) -> Remito:
    """
    El depósito no acepta lo que le mandó un local: el stock vuelve al local
    y queda quién, cuándo y por qué.

    Solo un envío ya despachado (uno sin despachar lo cancela el local que
    lo armó), solo hacia el CD y desde un lugar que no es el CD. Lo rechaza
    el DESTINO, con el permiso de recibir remitos.
    """
    remito = _obtener_para_cambiar(db, remito_id)
    scope.exigir(remito.punto_venta_destino_id)
    if remito.destino.tipo != TipoPuntoVenta.CD or remito.origen.tipo == TipoPuntoVenta.CD:
        raise ReglaDeNegocio("Solo el depósito rechaza un envío, y solo el que le manda un local")
    if remito.estado == EstadoRemito.PENDIENTE:
        raise ReglaDeNegocio(
            f"El remito {remito.numero} todavía no se despachó: lo cancela el que lo armó"
        )
    if remito.estado != EstadoRemito.EN_CAMINO:
        raise ReglaDeNegocio(
            f"El remito {remito.numero} ya está {remito.estado.value}: no se puede rechazar"
        )
    return _cerrar(
        db, autor, remito, EstadoRemito.RECHAZADO, motivo, "remito.rechazar", "rechazado",
        ip_origen,
    )


def _cerrar(
    db: Session,
    autor: Usuario,
    remito: Remito,
    estado: EstadoRemito,
    motivo: str,
    accion: str,
    palabra: str,
    ip_origen: str | None,
) -> Remito:
    """Devuelve el stock al origen y deja el remito cancelado o rechazado."""
    motivo = normalizar_texto(motivo)
    if not motivo:
        raise ReglaDeNegocio(f"Indicá por qué se {'cancela' if palabra == 'cancelado' else 'rechaza'} el envío")

    antes = snapshot(remito)
    # El sentido inverso del envío: la mercadería vuelve. Solo la punta que
    # suma (el origen), porque el destino nunca la recibió. Atado al remito,
    # para que el historial de stock lo muestre junto a la salida.
    tipo = _tipo_de_movimiento(remito.destino, remito.origen)
    for item in remito.items:
        servicio_stock.aplicar_movimiento(
            db,
            autor,
            tipo=tipo,
            variante_id=item.variante_id,
            cantidad=item.cantidad_enviada,
            punto_venta_origen_id=remito.punto_venta_destino_id,
            punto_venta_destino_id=remito.punto_venta_origen_id,
            remito_id=remito.id,
            puntas=("destino",),
            notas=f"Vuelve por remito {remito.numero} {palabra}",
            etapa="vuelta",
            ip_origen=ip_origen,
        )

    remito.estado = estado
    remito.usuario_cierre_id = autor.id
    remito.usuario_cierre = autor
    remito.fecha_cierre = ahora_db()
    remito.motivo_cierre = motivo
    remito.updated_at = ahora_db()
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion=accion,
        entidad="remitos",
        entidad_id=remito.id,
        estado_anterior=antes,
        estado_nuevo=remito,
        ip_origen=ip_origen,
    )
    return remito


def _avisar_diferencia(db: Session, remito: Remito, receptor: Usuario) -> None:
    """
    La campanita del stock central (Distribución) y de la Cuenta Maestra:
    qué remito, a qué local, quién lo recibió y, por producto con
    diferencia, cuánto se mandó y cuánto llegó. En `metadata` van todos los
    productos, para quien quiera el detalle completo.
    """
    from app.core.permisos import ROLES_AVISO_REMITOS
    from app.models.turno import TipoNotificacion
    from app.services.arqueo import notificar_a_roles

    def descripcion(item) -> str:
        v = item.variante
        nombre = v.producto.descripcion
        if v.descripcion_sufijo:
            nombre = f"{nombre} — {v.descripcion_sufijo}"
        return f"{v.codigo_con_verificador} {nombre}"

    productos = [
        {
            "variante_id": i.variante_id,
            "producto": descripcion(i),
            "enviado": i.cantidad_enviada,
            "recibido": i.cantidad_recibida,
        }
        for i in remito.items
    ]
    con_diferencia = [p for p in productos if p["enviado"] != p["recibido"]]
    completos = len(productos) - len(con_diferencia)

    lineas = [
        f"{remito.origen.nombre} → {remito.destino.nombre}. Lo recibió {receptor.nombre}.",
        *(
            f"• {p['producto']}: se mandaron {p['enviado']}, llegaron {p['recibido']}"
            for p in con_diferencia
        ),
    ]
    if completos == 1:
        lineas.append("El otro producto llegó completo.")
    elif completos > 1:
        lineas.append(f"Los otros {completos} productos llegaron completos.")
    notificar_a_roles(
        db,
        ROLES_AVISO_REMITOS,
        TipoNotificacion.DIFERENCIA_REMITO,
        f"Remito {remito.numero} recibido con diferencia",
        "\n".join(lineas),
        {
            "remito_id": remito.id,
            "numero": remito.numero,
            "origen": remito.origen.nombre,
            "destino": remito.destino.nombre,
            "recibio": receptor.nombre,
            "productos": productos,
        },
    )


def puede_revisar_lo_que_recibio(usuario: Usuario) -> bool:
    """
    Quien recibió no revisa su propia diferencia: la revisión es el control
    del stock central sobre esa recepción. La Cuenta Maestra y los dueños
    quedan exentos. La pantalla usa lo mismo para ocultar "Revisar".
    """
    return usuario.rol is not None and usuario.rol.nombre in ROLES_REVISAN_LO_QUE_RECIBIERON


def revisar_diferencia(
    db: Session,
    autor: Usuario,
    remito_id: int,
    *,
    nota: str,
    ip_origen: str | None = None,
) -> Remito:
    """
    El stock central marca revisado un remito recibido con diferencia, con
    la nota de qué pasó. Hasta entonces el remito figura "a revisar".
    No mueve stock: la recepción ya dejó cada punta como quedó.
    """
    remito = _obtener_para_cambiar(db, remito_id)
    if remito.estado != EstadoRemito.CON_DIFERENCIA:
        raise ReglaDeNegocio(
            f"El remito {remito.numero} no tiene diferencia: no hay nada que revisar"
        )
    if remito.fecha_revision is not None:
        raise ReglaDeNegocio(f"El remito {remito.numero} ya está revisado")
    if not puede_revisar_lo_que_recibio(autor) and remito.usuario_recepcion_id == autor.id:
        raise ReglaDeNegocio(
            f"Vos recibiste el remito {remito.numero}: la diferencia la tiene "
            "que revisar otra persona del stock central"
        )
    nota = normalizar_texto(nota)
    if not nota:
        raise ReglaDeNegocio("Escribí qué pasó con la diferencia")

    antes = snapshot(remito)
    remito.usuario_revision_id = autor.id
    remito.usuario_revision = autor
    remito.fecha_revision = ahora_db()
    remito.nota_revision = nota
    remito.updated_at = ahora_db()
    db.flush()

    registrar_auditoria(
        db,
        usuario_id=autor.id,
        accion="remito.revisar_diferencia",
        entidad="remitos",
        entidad_id=remito.id,
        estado_anterior=antes,
        estado_nuevo=remito,
        ip_origen=ip_origen,
    )
    return remito


def listar_remitos(
    db: Session,
    scope: DeviceScope,
    estado: str | None = None,
    punto_venta_origen_id: int | None = None,
    punto_venta_destino_id: int | None = None,
    desde=None,
    hasta=None,
    pagina: int = 1,
    tamano: int = 50,
) -> tuple[list[Remito], int]:
    """
    Filtros del Principio 5. Un vendedor ve los remitos de su local por
    cualquiera de las dos puntas: los que le mandaron y los que él mandó.
    """
    consulta = select(Remito).options(
        joinedload(Remito.origen),
        joinedload(Remito.destino),
        joinedload(Remito.usuario_envio),
        joinedload(Remito.usuario_recepcion),
    )

    if scope.restringido:
        if scope.sin_asignacion:
            return [], 0
        propio = scope.punto_de_venta_id
        consulta = consulta.where(
            (Remito.punto_venta_origen_id == propio)
            | (Remito.punto_venta_destino_id == propio)
        )

    if estado == "a_revisar":
        # No es un estado guardado: con diferencia y todavía sin revisar.
        consulta = consulta.where(
            Remito.estado == EstadoRemito.CON_DIFERENCIA, Remito.fecha_revision.is_(None)
        )
    elif estado:
        consulta = consulta.where(Remito.estado == EstadoRemito(estado))
    if punto_venta_origen_id is not None:
        consulta = consulta.where(Remito.punto_venta_origen_id == punto_venta_origen_id)
    if punto_venta_destino_id is not None:
        consulta = consulta.where(Remito.punto_venta_destino_id == punto_venta_destino_id)
    if desde is not None:
        consulta = consulta.where(Remito.fecha_envio >= desde)
    if hasta is not None:
        consulta = consulta.where(Remito.fecha_envio <= hasta)

    total = db.execute(
        select(func.count()).select_from(consulta.order_by(None).subquery())
    ).scalar_one()

    filas = (
        db.execute(
            # El más reciente primero: lo que está por llegar es lo que se
            # mira. El id desempata los del mismo instante.
            consulta.order_by(Remito.fecha_envio.desc(), Remito.id.desc())
            .limit(tamano)
            .offset((pagina - 1) * tamano)
        )
        .unique()
        .scalars()
        .all()
    )
    return list(filas), total
