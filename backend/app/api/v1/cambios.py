"""
Endpoints del módulo de cambios de producto.

Flujo:
  1. POST /cambios                           → iniciar (estado: pendiente)
  2. POST /cambios/{id}/items-devueltos      → agregar ítems que devuelve el cliente
  3. POST /cambios/{id}/items-nuevos         → agregar ítems que se lleva el cliente
  4. GET  /cambios/{id}/diferencia           → calcular diferencia actual
  5. POST /cambios/{id}/confirmar            → confirmar (mueve stock, genera código)
  6. PATCH /cambios/{id}/cancelar            → cancelar sin efecto en stock
  7. POST /cambios/{id}/anular               → deshacer un cambio confirmado

Permisos: cualquier vendedor con acceso a VENTAS puede crear y confirmar
cambios. Cancelar también.
"""

from datetime import date
from decimal import Decimal

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.device_deps import get_current_device
from app.core.device_scope import DeviceScope, get_device_scope, local_de_la_operacion
from app.core.permisos import Modulo, Recurso, requiere_permiso
from app.core.utils import ahora_db, ip_de_request
from app.models.cambio import Cambio, CambioItemDevuelto, CambioItemNuevo
from app.models.venta import Venta
from app.schemas.cambios import (
    AgregarOrigenRequest,
    AnularCambioRequest,
    BuscarVentaCambioRequest,
    CambioResponse,
    ConfirmarCambioRequest,
    DiferenciaResponse,
    IniciarCambioRequest,
    ItemDevueltoRequest,
    ItemDevueltoResponse,
    ItemNuevoRequest,
    ItemNuevoResponse,
    OrigenCambioResponse,
    ProductoParaCambioResponse,
    StockEnCambioResponse,
    TicketCambioResponse,
    VentaParaCambioResponse,
)
from app.schemas.comunes import RespuestaPaginada
from app.schemas.gift_cards import OpcionesGiftCard, OpcionFisica, OpcionPlataforma, PlataformaOpcion
from app.schemas.medios_pago import MedioDisponible
from app.api.v1.gift_cards import _http as http_gift_card
from app.services import cambios as servicio
from app.services import gift_cards as servicio_gift_cards
from app.services.roles import NoEncontrado, ReglaDeNegocio

router = APIRouter(prefix="/cambios", tags=["cambios"])


def _404(exc):
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


def _409(exc):
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


# ── Helpers de respuesta ────────────────────────────────────────────────────

def _desc_variante(variante) -> str:
    """Descripción legible de una variante: 'Producto · Talle/color'."""
    desc = variante.producto.descripcion
    if variante.descripcion_sufijo:
        desc = f"{desc} · {variante.descripcion_sufijo}"
    return desc


def _item_devuelto_response(item: CambioItemDevuelto) -> ItemDevueltoResponse:
    variante = item.variante
    return ItemDevueltoResponse(
        id=item.id,
        variante_id=item.variante_id,
        variante_descripcion=_desc_variante(variante),
        variante_sku=variante.codigo_con_verificador,
        precio_reconocido=item.precio_reconocido,
        cambio_item_nuevo_id=item.cambio_item_nuevo_id,
        en_promocion=item.en_promocion,
        tipo_promo=item.tipo_promo.value if item.tipo_promo else None,
        material_id=item.material_id,
        material_nombre=item.material.nombre if item.material else None,
        foto_url=variante.foto_url,
    )


def _item_nuevo_response(item: CambioItemNuevo, aviso: str | None = None) -> ItemNuevoResponse:
    variante = item.variante
    return ItemNuevoResponse(
        id=item.id,
        variante_id=item.variante_id,
        variante_descripcion=_desc_variante(variante),
        variante_sku=variante.codigo_con_verificador,
        precio_actual=item.precio_actual,
        material_id=item.material_id,
        material_nombre=item.material.nombre if item.material else None,
        foto_url=variante.foto_url,
        aviso=aviso,
    )


def _respuesta_cambio(cambio: Cambio) -> CambioResponse:
    return CambioResponse(
        id=cambio.id,
        tipo=cambio.tipo,
        estado=cambio.estado,
        origenes=[
            OrigenCambioResponse(
                tipo=o.tipo_origen,
                venta_id=o.venta_id,
                retiro_mercaderia_id=o.retiro_mercaderia_id,
                cambio_previo_id=o.cambio_previo_id,
                codigo=o.codigo,
            )
            for o in cambio.origenes
        ],
        punto_de_venta_id=cambio.punto_de_venta_id,
        punto_de_venta_nombre=cambio.punto_de_venta.nombre,
        usuario_id=cambio.usuario_id,
        usuario_nombre=cambio.usuario.nombre,
        autorizador_id=cambio.autorizador_id,
        autorizador_nombre=(
            cambio.autorizador.nombre if cambio.autorizador else None
        ),
        diferencia=cambio.diferencia,
        medio_pago_diferencia_id=cambio.medio_pago_diferencia_id,
        medio_pago_diferencia_nombre=(
            cambio.medio_pago_diferencia.nombre if cambio.medio_pago_diferencia else None
        ),
        plan_cuotas_diferencia_id=cambio.plan_cuotas_diferencia_id,
        contador_cambios_previos=cambio.contador_cambios_previos,
        codigo_cambio_nuevo=cambio.codigo_cambio_nuevo,
        notas=cambio.notas,
        valor_gift_card=cambio.valor_gift_card,
        gift_card_vencimiento=cambio.gift_card.fecha_vencimiento if cambio.gift_card else None,
        plataforma_id=cambio.plataforma_id,
        plataforma_nombre=cambio.plataforma.nombre if cambio.plataforma else None,
        items_devueltos=[_item_devuelto_response(i) for i in cambio.items_devueltos],
        items_nuevos=[_item_nuevo_response(i) for i in cambio.items_nuevos],
        created_at=cambio.created_at,
        updated_at=cambio.updated_at,
    )


def _respuesta_venta_cambio(venta: Venta) -> VentaParaCambioResponse:
    hoy = ahora_db().date()
    dias = (hoy - venta.created_at.date()).days
    total = sum(Decimal(i.precio_lista) for i in venta.items)
    items = [
        {
            "id": i.id,
            "variante_id": i.variante_id,
            "variante_descripcion": _desc_variante(i.variante),
            "variante_sku": i.variante.codigo_con_verificador,
            "precio_lista": str(i.precio_lista),
            "precio_final": str(i.precio_final),
            "en_promocion": i.en_promocion,
        }
        for i in venta.items
    ]
    return VentaParaCambioResponse(
        id=venta.id,
        numero=venta.numero,
        fecha=venta.created_at,
        total=total,
        codigo_cambio=venta.codigo_cambio,
        dias_desde_venta=dias,
        plazo_vencido=dias > 30,
        items=items,
    )


def _obtener(db: Session, cambio_id: int, scope: DeviceScope) -> Cambio:
    """
    El cambio, solo si es del local del dispositivo (para una vendedora).

    Los endpoints piden el cambio por id: sin este control, cambiando el
    número en la URL se podría ver, completar, confirmar o cancelar un
    cambio de otro local. Los roles superiores no tienen límite.
    """
    try:
        cambio = servicio.obtener_cambio(db, cambio_id)
    except NoEncontrado as exc:
        raise _404(exc) from exc
    scope.exigir(cambio.punto_de_venta_id)
    return cambio


# ── Búsqueda de ventas para cambio (en el router de ventas, pero acá el helper)
# El endpoint GET /ventas/buscar-para-cambio vive en ventas.py por el prefijo.
# Acá van todos los endpoints bajo /cambios.

# ── Endpoints ───────────────────────────────────────────────────────────────


@router.post(
    "",
    response_model=CambioResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Iniciar un cambio de producto",
)
def iniciar(
    datos: IniciarCambioRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
    scope: DeviceScope = Depends(get_device_scope),
    dispositivo=Depends(get_current_device),
):
    """
    Crea un cambio en estado 'pendiente'. Validaciones:
    - el local lo decide el servidor (`local_de_la_operacion`): desde un
      dispositivo de local, cualquier rol, es SIEMPRE el del dispositivo
      (403 si el pedido manda otro); una vendedora sin dispositivo de local,
      403; desde el escritorio, el `punto_de_venta_id` del pedido. El ticket
      puede ser de una compra en otro local: eso no cambia;
    - comun/promocion: requiere uno o más códigos de cambio válidos y
      activos, de compras del mismo cliente; lo devuelto suma.
    - falla: requiere autorizador_id.
    - gift_card_virtual: código + clave (404 código no reconocido, 403 clave
      incorrecta, 409 usada/anulada/vencida/reemplazada/otra empresa, 429
      demasiados intentos).
    - gift_card_fisica: sin código; el valor fijo de la configuración.
    - gift_card_plataforma: plataforma activa y monto consumido.

    Los avisos (plazo vencido, etc.) van en el header `X-Avisos` (JSON).
    """
    punto = local_de_la_operacion(dispositivo, scope, datos.punto_de_venta_id)
    try:
        cambio, avisos = servicio.iniciar_cambio(
            db,
            autor,
            tipo=datos.tipo,
            punto_de_venta_id=punto,
            codigos_cambio=datos.codigos_cambio,
            autorizador_id=datos.autorizador_id,
            ip_origen=ip_de_request(request),
            codigo_gift_card=datos.codigo_gift_card,
            clave=datos.clave,
            plataforma_id=datos.plataforma_id,
            monto_consumido=datos.monto_consumido,
            dispositivo_id=dispositivo.id if dispositivo else None,
        )
    except servicio_gift_cards.ClaveIncorrecta as exc:
        # El intento fallido se confirma igual: es lo que cuenta el límite.
        db.commit()
        raise http_gift_card(exc) from exc
    except NoEncontrado as exc:
        db.rollback()
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc
    except (servicio_gift_cards.DemasiadosIntentos, servicio_gift_cards.NoConfigurada) as exc:
        db.rollback()
        raise http_gift_card(exc) from exc

    db.commit()
    db.refresh(cambio)

    if avisos:
        # ASCII: los headers HTTP no admiten tildes; JSON.parse las restituye.
        response.headers["X-Avisos"] = json.dumps(avisos)
    return _respuesta_cambio(cambio)


@router.post(
    "/{cambio_id}/items-devueltos",
    response_model=ItemDevueltoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Agregar ítem devuelto por el cliente",
)
def agregar_item_devuelto(
    cambio_id: int,
    datos: ItemDevueltoRequest,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    cambio = _obtener(db, cambio_id, scope)
    try:
        item, avisos = servicio.agregar_item_devuelto(
            db, cambio, datos.variante_id, datos.venta_item_id, datos.retiro_mercaderia_id,
            datos.cambio_item_nuevo_id,
        )
    except (NoEncontrado, ReglaDeNegocio) as exc:
        db.rollback()
        if isinstance(exc, NoEncontrado):
            raise _404(exc) from exc
        raise _409(exc) from exc

    db.commit()
    db.refresh(item)

    return _item_devuelto_response(item)


@router.post(
    "/{cambio_id}/origenes",
    response_model=CambioResponse,
    summary="Sumar otro ticket al cambio",
)
def agregar_origen(
    cambio_id: int,
    datos: AgregarOrigenRequest,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear")),
):
    """
    Otro código de cambio para el mismo cambio pendiente: lo devuelto de
    todos los tickets suma. Mismas validaciones que al iniciar (código
    activo, mismo tipo, mismo cliente).
    """
    cambio = _obtener(db, cambio_id, scope)
    try:
        servicio.agregar_origen(
            db, autor, cambio, datos.codigo_cambio, ip_origen=ip_de_request(request)
        )
    except NoEncontrado as exc:
        db.rollback()
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc

    db.commit()
    return _respuesta_cambio(servicio.obtener_cambio(db, cambio_id))


@router.post(
    "/{cambio_id}/items-nuevos",
    response_model=ItemNuevoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Agregar ítem nuevo que se lleva el cliente",
)
def agregar_item_nuevo(
    cambio_id: int,
    datos: ItemNuevoRequest,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    cambio = _obtener(db, cambio_id, scope)
    try:
        item, aviso = servicio.agregar_item_nuevo(db, cambio, datos.variante_id)
    except (NoEncontrado, ReglaDeNegocio) as exc:
        db.rollback()
        if isinstance(exc, NoEncontrado):
            raise _404(exc) from exc
        raise _409(exc) from exc

    db.commit()
    db.refresh(item)

    return _item_nuevo_response(item, aviso)


@router.delete(
    "/{cambio_id}/items-devueltos/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Quitar un ítem devuelto cargado por error",
)
def quitar_item_devuelto(
    cambio_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """Solo en un cambio pendiente (409 si no). No mueve stock: un pendiente no reserva nada."""
    return _quitar(db, _obtener(db, cambio_id, scope), item_id, servicio.quitar_item_devuelto)


@router.delete(
    "/{cambio_id}/items-nuevos/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Quitar un ítem nuevo cargado por error",
)
def quitar_item_nuevo(
    cambio_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """Solo en un cambio pendiente (409 si no). La diferencia se recalcula en `/diferencia`."""
    return _quitar(db, _obtener(db, cambio_id, scope), item_id, servicio.quitar_item_nuevo)


def _quitar(db: Session, cambio: Cambio, item_id: int, quitar) -> Response:
    try:
        quitar(db, cambio, item_id)
    except NoEncontrado as exc:
        db.rollback()
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{cambio_id}/productos",
    response_model=RespuestaPaginada[ProductoParaCambioResponse],
    summary="Buscar productos para el cambio, con el stock de su local",
)
def buscar_productos(
    cambio_id: int,
    busqueda: str = Query(..., min_length=1, max_length=100),
    pagina: int = Query(default=1, ge=1),
    tamano: int = Query(default=10, ge=1, le=50),
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    """
    Por código, SKU o descripción, como la venta. Cada fila trae la
    descripción completa (producto + variante), la foto, el precio y el
    stock en el local del cambio; `total` dice si hay más para "Ver más".
    """
    cambio = _obtener(db, cambio_id, scope)
    filas, total = servicio.buscar_productos(db, cambio, busqueda, pagina, tamano)
    return RespuestaPaginada[ProductoParaCambioResponse](
        total=total, pagina=pagina, tamano=tamano,
        resultados=[ProductoParaCambioResponse(**f) for f in filas],
    )


@router.get(
    "/{cambio_id}/stock/{variante_id}",
    response_model=StockEnCambioResponse,
    summary="Stock de una variante en el local del cambio",
)
def stock_en_cambio(
    cambio_id: int,
    variante_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Lo que la pantalla consulta ANTES de agregar un producto nuevo: sin
    stock en el local se puede agregar igual, pero primero se le pide a la
    vendedora que controle el código (como en el carrito de la venta).
    """
    from app.services import stock as servicio_stock

    cambio = _obtener(db, cambio_id, scope)
    try:
        variante = servicio_stock.obtener_variante(db, variante_id)
    except NoEncontrado as exc:
        raise _404(exc) from exc
    return StockEnCambioResponse(
        variante_id=variante.id,
        stock=servicio_stock.cantidad_en(db, variante.id, cambio.punto_de_venta_id),
        stock_infinito=variante.producto.stock_infinito,
    )


@router.get(
    "/opciones-gift-card", response_model=OpcionesGiftCard, summary="Canjes habilitados"
)
def opciones_gift_card(
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    """Qué canjes de gift card ofrece el paso Tipo, según la configuración."""
    from app.models.turno import PlataformaGiftCard
    from app.services import configuracion as servicio_configuracion

    config = servicio_configuracion.config_gift_cards(db)
    plataformas = db.execute(
        select(PlataformaGiftCard).where(PlataformaGiftCard.activo.is_(True))
        .order_by(PlataformaGiftCard.nombre)
    ).scalars().all()
    return OpcionesGiftCard(
        virtual=True,
        fisica=OpcionFisica(
            habilitada=config["giftcard_fisica_habilitada"],
            valor=config["giftcard_fisica_valor"],
        ),
        plataforma=OpcionPlataforma(
            habilitada=config["giftcard_plataforma_habilitada"],
            plataformas=[PlataformaOpcion(id=p.id, nombre=p.nombre) for p in plataformas],
        ),
    )


@router.get(
    "/ticket",
    response_model=TicketCambioResponse,
    summary="Productos del ticket de un código de cambio",
)
def ticket(
    codigo: str = Query(..., min_length=1, max_length=20),
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Lo que se compró con ese código de cambio (el producto del retiro de
    mercadería, o lo que se llevó el cliente si es el ticket de un cambio),
    para elegir en la primera pantalla qué se devuelve. Mismas validaciones
    que iniciar el cambio: 404 si el código no existe, 409 si ya se usó o la
    venta fue anulada. Declarado antes de `/{cambio_id}`.

    Trae además lo que la pantalla muestra en un popup informativo: el
    historial de cambios anteriores de esos productos y si el ticket pasó el
    plazo habitual de cambio (`dias_plazo_cambio` de Ajustes).
    """
    try:
        return servicio.items_del_ticket(db, codigo)
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc


@router.get(
    "/{cambio_id}/diferencia",
    response_model=DiferenciaResponse,
    summary="Calcular diferencia actual del cambio",
)
def diferencia(
    cambio_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    cambio = _obtener(db, cambio_id, scope)
    calculo = servicio.calcular_diferencia(db, cambio)
    db.commit()  # persiste recálculo de precio_reconocido en ítems de promo
    return DiferenciaResponse(**calculo)


@router.get(
    "/{cambio_id}/medios-de-pago",
    response_model=list[MedioDisponible],
    summary="Medios para pagar la diferencia del cambio",
)
def medios_de_pago(
    cambio_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    """
    Los medios para pagar la diferencia EN UN PAGO, sin cuotas: los que no
    piden plan, y los que piden plan solo con su plan de 1 cuota. Un medio
    que solo existe en cuotas no aparece. Con el permiso de Ventas, como el
    resto del cambio: el catálogo de Configuración no lo ve una vendedora.
    """
    from app.api.v1.ventas import medios_disponibles_response
    from app.services import medios_pago as servicio_medios

    cambio = _obtener(db, cambio_id, scope)
    diferencia = max(Decimal(servicio.calcular_diferencia(db, cambio)["diferencia"]), Decimal("0"))
    return medios_disponibles_response(
        servicio_medios.medios_para_cobrar_en_un_pago(db, diferencia)
    )


@router.post(
    "/{cambio_id}/confirmar",
    response_model=CambioResponse,
    summary="Confirmar el cambio",
)
def confirmar(
    cambio_id: int,
    datos: ConfirmarCambioRequest,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Mueve el stock, ajusta puntos y genera el código de cambio para los
    nuevos ítems. Todo en una transacción.
    """
    cambio = _obtener(db, cambio_id, scope)
    try:
        cambio = servicio.confirmar_cambio(
            db,
            autor,
            cambio,
            medio_pago_diferencia_id=datos.medio_pago_diferencia_id,
            plan_cuotas_diferencia_id=datos.plan_cuotas_diferencia_id,
            notas=datos.notas,
            ip_origen=ip_de_request(request),
        )
    except NoEncontrado as exc:
        # El medio de pago de la diferencia no existe.
        db.rollback()
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc

    db.commit()
    db.refresh(cambio)
    return _respuesta_cambio(cambio)


@router.patch(
    "/{cambio_id}/cancelar",
    response_model=CambioResponse,
    summary="Cancelar un cambio pendiente",
)
def cancelar(
    cambio_id: int,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear")),
):
    cambio = _obtener(db, cambio_id, scope)
    try:
        cambio = servicio.cancelar_cambio(
            db, autor, cambio, ip_origen=ip_de_request(request)
        )
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc

    db.commit()
    db.refresh(cambio)
    return _respuesta_cambio(cambio)


@router.post(
    "/{cambio_id}/anular",
    response_model=CambioResponse,
    summary="Anular un cambio confirmado",
)
def anular(
    cambio_id: int,
    datos: AnularCambioRequest,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "eliminar", Recurso.VENTA_ANULAR, movil=True)),
):
    """
    Deshace el último cambio de una venta: lo que la clienta se llevó vuelve
    al stock, lo que había devuelto sale otra vez, los puntos se revierten y
    la caja abierta devuelve la diferencia cobrada. Se anulan de a uno, del
    último al primero. Mismo permiso y alcance que anular una venta: la
    vendedora, solo lo de su turno abierto.
    """
    cambio = _obtener(db, cambio_id, scope)
    try:
        cambio = servicio.anular_cambio(
            db, autor, cambio, datos.motivo, ip_origen=ip_de_request(request)
        )
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc

    db.commit()
    db.refresh(cambio)
    return _respuesta_cambio(cambio)


@router.get(
    "/{cambio_id}",
    response_model=CambioResponse,
    summary="Obtener un cambio por ID",
)
def obtener(
    cambio_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    return _respuesta_cambio(_obtener(db, cambio_id, scope))


@router.get(
    "",
    response_model=RespuestaPaginada[CambioResponse],
    summary="Historial de cambios",
)
def listar(
    punto_de_venta_id: int | None = Query(default=None),
    tipo: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    pagina: int = Query(default=1, ge=1),
    tamano: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    from app.models.cambio import EstadoCambio, TipoCambio

    tipo_enum = TipoCambio(tipo) if tipo else None
    estado_enum = EstadoCambio(estado) if estado else None

    filas, total = servicio.listar_cambios(
        db,
        punto_de_venta_id=punto_de_venta_id,
        tipo=tipo_enum,
        estado=estado_enum,
        pagina=pagina,
        tamano=tamano,
    )
    return RespuestaPaginada[CambioResponse](
        total=total,
        pagina=pagina,
        tamano=tamano,
        resultados=[_respuesta_cambio(c) for c in filas],
    )
