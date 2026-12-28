"""
Endpoints del flujo de venta.

Todos llevan `get_device_scope`: una vendedora solo ve y opera las ventas de
su local. Va como dependency y no como lógica dentro de cada handler porque
un endpoint que se olvide del filtro no falla — simplemente deja ver todo, y
eso no se nota hasta que ya pasó.

Cada endpoint que modifica hace UN commit al final. Los services no
commitean: así el stock, los puntos, la seña y la auditoría de una
confirmación se guardan o se descartan juntos.
"""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session, object_session

from app.core.database import get_db
from app.core.device_deps import get_active_device
from app.core.device_scope import DeviceScope, get_device_scope
from app.core.permisos import Modulo, Recurso, requiere_permiso
from app.core.utils import ahora_db, ip_de_request
from app.models.venta import EstadoVenta, TipoVenta, Venta
from app.schemas.comunes import MensajeResponse, RespuestaPaginada
from app.schemas.medios_pago import MedioDisponible, PlanCuotasResponse
from app.schemas.cambios import VentaParaCambioResponse
from app.schemas.ventas import (
    AnalisisVentasResponse,
    BeneficioCumpleanosResponse,
    CumpleanosCambiar,
    ClienteAsociar,
    DescuentoAplicar,
    ItemAgregadoResponse,
    ItemAgregar,
    MotivoDescuentoResponse,
    OpcionesDescuento,
    PagosRegistrar,
    ProductoEscaneado,
    PromocionAplicar,
    ResumenDiarioResponse,
    ResumenPuntoVentaResponse,
    OpcionesAnulacion,
    DescuentoGiftCard,
    VentaAnular,
    VentaEnCursoResponse,
    VentaGiftCardDatos,
    VentaResponse,
    VentaResumen,
)
from app.schemas.promociones import PromocionResumen
from app.services import configuracion as servicio_configuracion
from app.services import descuentos as servicio_descuentos
from app.services import fidelizacion as servicio_fidelizacion
from app.services import gift_cards as servicio_gift_cards
from app.services import giftcard_mail
from app.services import medios_pago as servicio_medios
from app.services import promociones as servicio_promociones
from app.services import stock as servicio_stock
from app.services import ventas as servicio
from app.services.roles import NoEncontrado, ReglaDeNegocio

router = APIRouter(prefix="/ventas", tags=["ventas"])

_ESTADOS = "|".join(e.value for e in EstadoVenta)


def _404(exc):
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


def _409(exc):
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


def _respuesta(venta: Venta) -> VentaResponse:
    """
    La venta como la ve el frontend, con `a_cobrar` ya calculado.

    Es la suma de los `precio_final` sin recargos: el número contra el que se
    validan los pagos. Va resuelto en el backend para que la pantalla no
    tenga que sumar la lista de ítems y arriesgarse a dar otro resultado
    (Principio 1).
    """
    respuesta = VentaResponse.model_validate(venta)
    respuesta.a_cobrar = servicio.cobrable(venta)

    # Fidelización. La sesión sale de la venta: `_respuesta` se llama desde
    # todos los endpoints y pasarle `db` a cada uno sería ruido.
    db = object_session(venta)
    if db is not None and venta.cliente_id is not None:
        categoria = servicio_fidelizacion.categoria_de(db, venta.cliente_id)
        respuesta.categoria_cliente = categoria.nombre if categoria else None
        beneficio = servicio_fidelizacion.beneficio_cumpleanos(db, venta.cliente)
        if beneficio is not None:
            respuesta.beneficio_cumpleanos = BeneficioCumpleanosResponse(
                categoria=beneficio.categoria,
                porcentaje=beneficio.porcentaje,
                activo=not venta.sin_descuento_cumpleanos,
            )
    return respuesta


def _venta(db: Session, venta_id: int, scope: DeviceScope) -> Venta:
    try:
        return servicio.obtener_venta(db, venta_id, scope)
    except NoEncontrado as exc:
        raise _404(exc) from exc


# ============================================================================
# CONSULTA
# ============================================================================


@router.get("", response_model=RespuestaPaginada[VentaResumen], summary="Listado")
def listar(
    punto_de_venta_id: int | None = Query(default=None),
    cliente_id: int | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    estado: str | None = Query(default=None, pattern=f"^({_ESTADOS})$"),
    tipo: TipoVenta | None = Query(default=None),
    numero: str | None = Query(default=None),
    total_desde: Decimal | None = Query(default=None),
    total_hasta: Decimal | None = Query(default=None),
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    turno_id: int | None = Query(
        default=None, description="Las ventas cobradas en ese turno"
    ),
    con_cambios_del_turno: bool = Query(
        default=False,
        description="Con `turno_id`: suma las ventas de antes con un cambio en ese turno",
    ),
    pagina: int = Query(default=1, ge=1),
    tamano: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    """
    Filtros del Principio 5, todos resueltos en el backend.

    Un vendedor sin local asignado recibe la lista vacía y no un 403: tiene
    que poder abrir la pantalla y leer por qué no hay nada.
    """
    filas, total = servicio.listar_ventas(
        db,
        scope,
        punto_de_venta_id=punto_de_venta_id,
        cliente_id=cliente_id,
        usuario_id=usuario_id,
        estado=EstadoVenta(estado) if estado else None,
        tipo=tipo,
        numero=numero,
        total_desde=total_desde,
        total_hasta=total_hasta,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        turno_id=turno_id,
        con_cambios_del_turno=con_cambios_del_turno,
        pagina=pagina,
        tamano=tamano,
    )
    return RespuestaPaginada[VentaResumen](
        total=total, pagina=pagina, tamano=tamano, resultados=filas  # type: ignore[arg-type]
    )


@router.get(
    "/en-curso",
    response_model=VentaEnCursoResponse,
    summary="La venta sin concluir de este equipo",
)
def en_curso(
    db: Session = Depends(get_db),
    dispositivo=Depends(get_active_device),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    """
    Alimenta el banner "tenés una venta sin concluir" del home mobile.

    Devuelve `venta: null` en vez de un 404 cuando no hay ninguna: "no hay
    venta abierta" es una respuesta válida a esa pregunta, no un error.

    Va antes de `/{venta_id}` para que `en-curso` no se lea como un id.
    """
    abierta = servicio.venta_en_curso(db, autor.id, dispositivo.punto_de_venta_id)
    # Una promoción que empezó (o terminó) con el carrito armado se aplica
    # al abrirlo, sin esperar a que se toque.
    if abierta is not None and servicio.refrescar_promocion(db, abierta):
        db.commit()
        db.refresh(abierta)
    return VentaEnCursoResponse(venta=abierta)  # type: ignore[arg-type]


@router.get(
    "/opciones-descuento",
    response_model=OpcionesDescuento,
    summary="Motivos y porcentajes válidos",
)
def opciones_descuento(
    db: Session = Depends(get_db),
    usuario=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    """
    Lo que la pantalla de descuento necesita para dibujarse.

    Los porcentajes salen de acá y no de una constante en el JavaScript: son
    una regla de negocio, y dos listas que puedan separarse terminarían
    ofreciendo un valor que la API rechaza.

    Al rol Vendedor no le llegan los motivos no seleccionables por vendedor.
    """
    return OpcionesDescuento(
        motivos=[
            MotivoDescuentoResponse.model_validate(m)
            for m in servicio_descuentos.motivos_para(db, usuario)
        ],
        porcentajes=servicio_configuracion.porcentajes_descuento(db),
        tope=servicio_configuracion.tope_descuento_venta(db),
    )


@router.get(
    "/producto",
    response_model=ProductoEscaneado,
    summary="El producto de un código, con el stock de ESTE local",
)
def producto_escaneado(
    codigo: str = Query(min_length=1, description="Código de la etiqueta, con o sin dígito"),
    db: Session = Depends(get_db),
    dispositivo=Depends(get_active_device),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    """
    Lo que la pantalla de escaneo dibuja apenas el lector emite el código.

    El stock que devuelve es el del local del dispositivo, no el total del
    sistema: a la vendedora no le sirve saber que hay 12 unidades repartidas
    en seis locales. Que sea 0 NO es un error — se devuelve igual, y la
    pantalla avisa sin bloquear.

    Va antes de `/{venta_id}` para que `producto` no se lea como un id.
    """
    from app.services import stock as servicio_stock

    try:
        variante = servicio.buscar_variante(db, codigo)
    except NoEncontrado as exc:
        raise _404(exc) from exc

    producto = variante.producto
    # foto_url del modelo ya implementa el fallback correcto:
    # fotos propias de la variante → fotos del producto → None.
    foto = variante.foto_url

    # El precio de la etiqueta: el de lista con el descuento propio del
    # producto ya aplicado. Se calcula con la MISMA función que usa el
    # carrito, o la pantalla mostraría un número y el ticket otro.
    precio_lista = Decimal(variante.precio_venta_efectivo)
    precio = servicio_descuentos.aplicar_descuentos(
        precio_lista,
        Decimal(producto.descuento_producto),
        Decimal("0"),
        servicio._redondeo(db),
    )

    return ProductoEscaneado(
        variante_id=variante.id,
        codigo=variante.codigo_con_verificador,
        descripcion=producto.descripcion
        + (f" — {variante.descripcion_sufijo}" if variante.descripcion_sufijo else ""),
        categoria=producto.categoria.nombre if producto.categoria else None,
        precio=precio,
        precio_lista=precio_lista,
        stock=servicio_stock.cantidad_en(
            db, variante.id, dispositivo.punto_de_venta_id
        ),
        stock_infinito=producto.stock_infinito,
        foto=foto,
    )


@router.get(
    "/por-codigo-cambio/{codigo}",
    response_model=VentaResponse,
    summary="Buscar la venta original por su código de cambio",
)
def por_codigo_cambio(
    codigo: str,
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    """
    Lo que se tipea del ticket de papel para hacer un cambio.

    NO aplica el filtro por dispositivo, y es a propósito: un cambio se
    puede hacer en cualquier local, no solo en el que vendió. Justamente por
    eso el ticket lleva un código y no un número de venta correlativo.
    """
    try:
        return _respuesta(servicio.por_codigo_cambio(db, codigo))
    except NoEncontrado as exc:
        raise _404(exc) from exc


@router.get(
    "/buscar-para-cambio",
    response_model=list[VentaParaCambioResponse],
    summary="Buscar ventas válidas para iniciar un cambio",
)
def buscar_para_cambio(
    fecha_desde: date = Query(...),
    fecha_hasta: date = Query(...),
    sku: str | None = Query(default=None),
    descripcion: str | None = Query(default=None),
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    """
    Ventas confirmadas del local con codigo_cambio_activo=TRUE en el rango
    de fechas. Filtros opcionales por SKU o descripción de producto.
    """
    from datetime import date as date_type
    from app.core.utils import ahora_db as _ahora
    from app.services import cambios as servicio_cambios
    from decimal import Decimal

    def _desc_variante(variante) -> str:
        desc = variante.producto.descripcion
        if variante.descripcion_sufijo:
            desc = f"{desc} · {variante.descripcion_sufijo}"
        return desc

    ventas = servicio_cambios.buscar_ventas_para_cambio(
        db,
        punto_de_venta_id=scope.punto_de_venta_id,
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        sku=sku,
        descripcion=descripcion,
    )

    hoy = _ahora().date()
    resultado = []
    for v in ventas:
        dias = (hoy - v.created_at.date()).days
        total = sum(Decimal(i.precio_lista) for i in v.items)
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
            for i in v.items
        ]
        resultado.append(VentaParaCambioResponse(
            id=v.id,
            numero=v.numero,
            fecha=v.created_at,
            total=total,
            codigo_cambio=v.codigo_cambio,
            dias_desde_venta=dias,
            plazo_vencido=dias > 30,
            items=items,
        ))
    return resultado


@router.get(
    "/analisis-productos",
    response_model=AnalisisVentasResponse,
    summary="Reporte: análisis de ventas por producto",
)
def analisis_productos(
    busqueda: str | None = Query(default=None),
    categoria_id: int | None = Query(default=None),
    proveedor_id: int | None = Query(default=None),
    punto_de_venta_id: int | None = Query(default=None),
    pagina: int = Query(default=1, ge=1),
    tamano: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.REPORTES, "ver")),
):
    """
    Productos con al menos una venta confirmada en los últimos 90 días, con
    cuánto vendieron en 30/90 días y su primera y última venta (todo el
    historial). Sin aislamiento por dispositivo: es un reporte global.

    Declarado ANTES de `GET /{venta_id}`: si no, FastAPI intentaría leer
    "analisis-productos" como un id numérico y devolvería 422 (mismo
    criterio que `/usuarios/autorizadores` en `api/v1/usuarios.py`).
    """
    resultados, total = servicio.analisis_por_producto(
        db,
        punto_de_venta_id=punto_de_venta_id,
        categoria_id=categoria_id,
        proveedor_id=proveedor_id,
        busqueda=busqueda,
        pagina=pagina,
        tamano=tamano,
    )
    return AnalisisVentasResponse(
        resultados=resultados,
        total=total,
        pagina=pagina,
        tamano=tamano,
        opciones_locales=servicio_stock.opciones_locales(db),
    )


@router.get(
    "/analisis-productos/exportar",
    response_class=Response,
    summary="Exportar a Excel el análisis de ventas por producto",
)
def analisis_productos_exportar(
    busqueda: str | None = Query(default=None),
    categoria_id: int | None = Query(default=None),
    proveedor_id: int | None = Query(default=None),
    punto_de_venta_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.REPORTES, "ver")),
):
    """Mismo filtro que `/analisis-productos`, sin paginar."""
    from app.reports.analisis_ventas_excel import generar_xls_analisis_ventas

    resultados, _total = servicio.analisis_por_producto(
        db,
        punto_de_venta_id=punto_de_venta_id,
        categoria_id=categoria_id,
        proveedor_id=proveedor_id,
        busqueda=busqueda,
        tamano=None,
    )
    return Response(
        content=generar_xls_analisis_ventas(resultados),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="analisis-ventas-por-producto.xlsx"'},
    )


@router.get(
    "/resumen-por-punto",
    response_model=ResumenPuntoVentaResponse,
    summary="Reporte: resumen por punto de venta",
)
def resumen_por_punto(
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    """
    Una fila por local, con el total vendido y el porcentaje cobrado con
    cada medio de pago. Solo ventas confirmadas.

    Declarado ANTES de `GET /{venta_id}` (mismo motivo que
    `/analisis-productos`): si no, FastAPI leería "resumen-por-punto" como
    un id numérico y devolvería 422.
    """
    filas, columnas_medios = servicio.resumen_por_punto_de_venta(
        db, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta
    )
    return ResumenPuntoVentaResponse(filas=filas, columnas_medios=columnas_medios)


@router.get(
    "/resumen-por-punto/exportar",
    response_class=Response,
    summary="Exportar a Excel el resumen por punto de venta",
)
def resumen_por_punto_exportar(
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    """Mismo filtro que `/resumen-por-punto`."""
    from app.reports.resumen_por_punto_excel import generar_xls_resumen_por_punto

    filas, columnas_medios = servicio.resumen_por_punto_de_venta(
        db, fecha_desde=fecha_desde, fecha_hasta=fecha_hasta
    )
    return Response(
        content=generar_xls_resumen_por_punto(filas, columnas_medios),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="resumen-por-punto-de-venta.xlsx"'},
    )


@router.get(
    "/resumen-diario",
    response_model=ResumenDiarioResponse,
    summary="Reporte: resumen diario consolidado (control de cierres)",
)
def resumen_diario(
    fecha: date | None = Query(default=None),
    punto_de_venta_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    """
    Un turno por fila, con su local, franja horaria, cantidad de ventas
    confirmadas y total. `fecha` en NULL toma el día de hoy.

    Declarado ANTES de `GET /{venta_id}` (mismo motivo que
    `/analisis-productos` y `/resumen-por-punto`): si no, FastAPI leería
    "resumen-diario" como un id numérico y devolvería 422.
    """
    filas = servicio.resumen_diario_consolidado(
        db,
        fecha=fecha or ahora_db().date(),
        punto_de_venta_id=punto_de_venta_id,
    )
    return ResumenDiarioResponse(
        filas=filas, opciones_locales=servicio_stock.opciones_locales(db)
    )


@router.get(
    "/resumen-diario/exportar",
    response_class=Response,
    summary="Exportar a Excel el resumen diario consolidado",
)
def resumen_diario_exportar(
    fecha: date | None = Query(default=None),
    punto_de_venta_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    """Mismo filtro que `/resumen-diario`."""
    from app.reports.resumen_diario_excel import generar_xls_resumen_diario

    filas = servicio.resumen_diario_consolidado(
        db,
        fecha=fecha or ahora_db().date(),
        punto_de_venta_id=punto_de_venta_id,
    )
    return Response(
        content=generar_xls_resumen_diario(filas),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="resumen-diario-consolidado.xlsx"'},
    )


@router.get("/{venta_id}", response_model=VentaResponse, summary="Detalle de venta")
def detalle(
    venta_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    venta = _venta(db, venta_id, scope)
    # En curso: si empezó o terminó una promoción, el carrito ya la muestra.
    if servicio.refrescar_promocion(db, venta):
        db.commit()
        db.refresh(venta)
    return _respuesta(venta)


def medios_disponibles_response(medios_y_planes) -> list[MedioDisponible]:
    """`(medio, planes)` del service → filas de la respuesta. Lo usa también Cambios."""
    filas = []
    for medio, planes in medios_y_planes:
        fila = MedioDisponible.model_validate(medio)
        fila.requiere_plan = servicio_medios.requiere_plan(medio)
        fila.planes = [PlanCuotasResponse.model_validate(p) for p in planes]
        filas.append(fila)
    return filas


@router.get(
    "/{venta_id}/medios-de-pago",
    response_model=list[MedioDisponible],
    summary="Medios y planes que habilita esta venta",
)
def medios_de_pago(
    venta_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver", movil=True)),
):
    """
    Los medios activos, cada uno con los planes que ESTE monto habilita.

    Filtrado en el backend: la vendedora no tiene que conocer las reglas de
    montos mínimos, solo elegir entre lo que se le ofrece. Y si algún motivo
    de descuento de la venta habilita las cuotas sin interés, esos planes
    aparecen aunque la venta no llegue al mínimo.
    """
    venta = _venta(db, venta_id, scope)
    a_cobrar = servicio.cobrable(venta)
    habilita = servicio._habilita_cuotas_sin_interes(venta)

    return medios_disponibles_response(
        servicio_medios.medios_para_cobrar(db, a_cobrar, habilita)
    )


@router.get(
    "/{venta_id}/promociones",
    response_model=list[PromocionResumen],
    summary="Promociones que se pueden aplicar a esta venta",
)
def promociones_de_venta(
    venta_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "ver")),
):
    """
    Las vigentes hoy, más las asignadas al cliente de la venta. En una venta
    de gift card, solo las de porcentaje sobre todo el catálogo.
    """
    venta = _venta(db, venta_id, scope)
    return servicio.promociones_de_la_venta(db, venta)


# ============================================================================
# ARMADO DEL CARRITO
# ============================================================================


def _exigir_producto(datos: ItemAgregar) -> None:
    """Agregar al carrito pide el código de la etiqueta o el id de la variante."""
    if datos.codigo is None and datos.variante_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Hay que mandar el código de la etiqueta o el id de la variante",
        )


@router.post(
    "",
    response_model=ItemAgregadoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Iniciar una venta con su primer producto",
)
def iniciar(
    datos: ItemAgregar,
    request: Request,
    db: Session = Depends(get_db),
    dispositivo=Depends(get_active_device),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Abre una venta con su primer producto, o lo suma a la que ya estaba
    abierta en este local.

    Una venta sin productos no existe: por eso este endpoint exige el
    producto y no hay forma de abrir un carrito vacío. Devolver la existente
    en vez de crear otra evita dejar carritos huérfanos: dos ventas
    `en_curso` de la misma vendedora significan que una tiene productos que
    nadie va a cobrar.
    """
    _exigir_producto(datos)
    try:
        venta, item, aviso = servicio.iniciar_con_producto(
            db, autor, dispositivo, scope,
            codigo=datos.codigo,
            variante_id=datos.variante_id,
            ip_origen=ip_de_request(request),
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    db.refresh(venta)
    return ItemAgregadoResponse(venta=_respuesta(venta), item_id=item.id, aviso=aviso)


# ── Gift card (sesión 12) ───────────────────────────────────────────────────


def _errores_gift_card(exc: Exception) -> HTTPException:
    if isinstance(exc, NoEncontrado):
        return _404(exc)
    if isinstance(exc, servicio_gift_cards.NoConfigurada):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    return _409(exc)


@router.post(
    "/gift-card",
    response_model=VentaResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Iniciar la venta de una gift card",
)
def iniciar_gift_card(
    datos: VentaGiftCardDatos,
    request: Request,
    db: Session = Depends(get_db),
    dispositivo=Depends(get_active_device),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Una venta propia, sin productos, con una gift card por el monto elegido.
    El código y la clave nacen recién al confirmar la venta (cobrada) y van
    solo al mail del comprador. Con otra venta en curso → 409.
    """
    try:
        venta = servicio_gift_cards.iniciar_venta_gift_card(
            db, autor, dispositivo, scope, datos.monto, datos.mail,
            ip_origen=ip_de_request(request),
        )
    except (NoEncontrado, ReglaDeNegocio, servicio_gift_cards.NoConfigurada) as exc:
        db.rollback()
        raise _errores_gift_card(exc) from exc
    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


@router.put(
    "/{venta_id}/gift-card", response_model=VentaResponse, summary="Corregir monto y mail"
)
def editar_gift_card(
    venta_id: int,
    datos: VentaGiftCardDatos,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """Solo mientras la venta está en curso."""
    venta = _venta(db, venta_id, scope)
    try:
        servicio_gift_cards.editar_venta_gift_card(
            db, autor, venta, datos.monto, datos.mail, ip_origen=ip_de_request(request)
        )
    except (NoEncontrado, ReglaDeNegocio) as exc:
        db.rollback()
        raise _errores_gift_card(exc) from exc
    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


@router.post(
    "/{venta_id}/gift-card/descuento",
    response_model=VentaResponse,
    summary="Descuento con motivo sobre la gift card",
)
def descuento_gift_card(
    venta_id: int,
    datos: DescuentoGiftCard,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", Recurso.VENTA_DESCUENTO, movil=True)),
):
    """
    Mismas reglas que el descuento de un ítem. Baja lo cobrado, nunca el
    valor de la gift card. `motivo_id` null lo saca.
    """
    venta = _venta(db, venta_id, scope)
    try:
        servicio_gift_cards.aplicar_descuento_gift_card(
            db, autor, venta, datos.motivo_id, datos.porcentaje,
            ip_origen=ip_de_request(request),
        )
    except (NoEncontrado, ReglaDeNegocio) as exc:
        db.rollback()
        raise _errores_gift_card(exc) from exc
    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


@router.post(
    "/{venta_id}/items",
    response_model=ItemAgregadoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Agregar una unidad al carrito",
)
def agregar_item(
    venta_id: int,
    datos: ItemAgregar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Una unidad por llamada. Dos anillos iguales son dos ítems, porque la
    promoción 2x1 tiene que poder dejar uno en $0 y cobrar el otro.

    El aviso de stock en cero viaja en el cuerpo, no como error: NO bloquea.
    La vendedora tiene el producto en la mano, así que lo que corresponde es
    pedirle que controle el código, no frenarle la venta.
    """
    _exigir_producto(datos)
    venta = _venta(db, venta_id, scope)
    try:
        item, aviso = servicio.agregar_item(
            db,
            autor,
            venta,
            codigo=datos.codigo,
            variante_id=datos.variante_id,
            ip_origen=ip_de_request(request),
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    db.refresh(venta)
    return ItemAgregadoResponse(venta=_respuesta(venta), item_id=item.id, aviso=aviso)


@router.delete(
    "/{venta_id}/items/{item_id}",
    response_model=VentaResponse | None,
    summary="Quitar una unidad del carrito",
)
def quitar_item(
    venta_id: int,
    item_id: int,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Si era la última unidad, la venta se descarta (una venta sin productos
    no existe) y la respuesta es `null`.
    """
    venta = _venta(db, venta_id, scope)
    try:
        descartada = servicio.quitar_item(
            db, autor, venta, item_id, ip_origen=ip_de_request(request)
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    if descartada:
        return None
    db.refresh(venta)
    return _respuesta(venta)


@router.post(
    "/{venta_id}/descuento-cumpleanos",
    response_model=VentaResponse,
    summary="Quitar o reponer el descuento de cumpleaños",
)
def descuento_cumpleanos(
    venta_id: int,
    datos: CumpleanosCambiar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    El descuento del mes del cumpleaños se aplica solo; esto lo quita de la
    venta (`activo: false`) o lo repone. Vale hasta que cambie el cliente.
    """
    venta = _venta(db, venta_id, scope)
    try:
        servicio.cambiar_descuento_cumpleanos(
            db, autor, venta, datos.activo, ip_origen=ip_de_request(request)
        )
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


@router.post(
    "/{venta_id}/cliente", response_model=VentaResponse, summary="Asociar el cliente"
)
def asociar_cliente(
    venta_id: int,
    datos: ClienteAsociar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    El cliente es opcional: `cliente_id` en NULL lo desasocia. Con
    `cliente_nuevo` se da de alta en el momento y queda asociado.

    Vuelve a calcular la venta porque el cliente puede traer promociones
    propias: la misma bolsa de productos puede valer distinto según quién
    compre.
    """
    venta = _venta(db, venta_id, scope)
    try:
        servicio.asociar_cliente(
            db, autor, venta, datos.cliente_id, ip_origen=ip_de_request(request),
            cliente_nuevo=datos.cliente_nuevo.model_dump() if datos.cliente_nuevo else None,
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


@router.post(
    "/{venta_id}/descuento",
    response_model=VentaResponse,
    summary="Aplicar o sacar el descuento de una unidad",
)
def aplicar_descuento(
    venta_id: int,
    datos: DescuentoAplicar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(
        requiere_permiso(Modulo.VENTAS, "crear", Recurso.VENTA_DESCUENTO, movil=True)
    ),
):
    """
    Pide el permiso `venta.descuento`, aparte del de vender: descontar es
    una decisión comercial y no todas las vendedoras la tienen.

    `motivo_id` en NULL saca el descuento del ítem.

    Si el descuento cambia la promoción de la venta, 409 con un `detail`
    estructurado (`codigo: cambia_promocion` y los dos totales) y la venta
    sin tocar; repetir con `confirmar_cambio_promocion: true` lo aplica.
    """
    venta = _venta(db, venta_id, scope)
    try:
        servicio.aplicar_descuento_item(
            db,
            autor,
            venta,
            datos.item_id,
            motivo_id=datos.motivo_id,
            porcentaje=datos.porcentaje,
            confirmar_cambio_promocion=datos.confirmar_cambio_promocion,
            ip_origen=ip_de_request(request),
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except servicio.PerderiaPromocion as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "codigo": "cambia_promocion",
                "mensaje": str(exc),
                "promocion": exc.promocion,
                "se_pierde": exc.se_pierde,
                "total_actual": str(exc.total_actual),
                "total_nuevo": str(exc.total_nuevo),
            },
        ) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


@router.post(
    "/{venta_id}/promocion",
    response_model=VentaResponse,
    summary="Elegir la promoción a mano",
)
def aplicar_promocion(
    venta_id: int,
    datos: PromocionAplicar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear")),
):
    """
    El sistema ya elige sola la promoción que más conviene cada vez que
    cambia el carrito. Esto sirve para forzar otra —o ninguna— y **vale
    hasta el próximo cambio del carrito**: agregar o quitar un producto
    vuelve a disparar la elección automática, para que el total nunca quede
    peor de lo que corresponde por una promo elegida a mano y olvidada.
    """
    venta = _venta(db, venta_id, scope)
    try:
        servicio.elegir_promocion(
            db, autor, venta, datos.promocion_id, ip_origen=ip_de_request(request)
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


# ============================================================================
# COBRO Y CIERRE
# ============================================================================


@router.post(
    "/{venta_id}/pagos", response_model=VentaResponse, summary="Registrar los medios de pago"
)
def registrar_pagos(
    venta_id: int,
    datos: PagosRegistrar,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Reemplaza lo que hubiera cargado antes. Hasta dos medios, más la seña.

    Los montos suman lo que valen los productos, SIN recargos: el recargo lo
    calcula el sistema sobre cada parte financiada y lo suma después. Con
    `usar_sena`, los montos cubren solo lo que la seña no cubre.
    """
    venta = _venta(db, venta_id, scope)
    try:
        servicio.registrar_pagos(
            db,
            autor,
            venta,
            [p.model_dump() for p in datos.pagos],
            ip_origen=ip_de_request(request),
            usar_sena=datos.usar_sena,
        )
    except NoEncontrado as exc:
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


@router.post(
    "/{venta_id}/confirmar", response_model=VentaResponse, summary="Confirmar la venta"
)
def confirmar(
    venta_id: int,
    request: Request,
    tareas: BackgroundTasks,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Descuenta el stock, suma los puntos, consume las señas y genera el
    código de cambio. Todo en UNA transacción: si algo falla, no queda nada
    aplicado.

    El único commit está acá abajo, y es lo que da esa garantía.
    """
    venta = _venta(db, venta_id, scope)
    # Empezó o terminó una promoción desde que se armó el cobro: se guarda el
    # total nuevo (los pagos se descartan) y se avisa, en vez de cobrar mal.
    if servicio.refrescar_promocion(db, venta):
        db.commit()
        from app.core.utils import pesos_texto

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Empezó o terminó una promoción y el total de la venta cambió a "
                f"{pesos_texto(venta.total)}: revisá el cobro"
            ),
        )
    try:
        servicio.confirmar_venta(db, autor, venta, scope, ip_origen=ip_de_request(request))
    except NoEncontrado as exc:
        db.rollback()
        raise _404(exc) from exc
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc
    except servicio_gift_cards.NoConfigurada as exc:
        db.rollback()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    envio = servicio_gift_cards.envio_pendiente_de_venta(db, venta)
    db.commit()
    # El mail con la gift card sale después del commit, nunca antes.
    if envio is not None:
        tareas.add_task(giftcard_mail.enviar, envio.id)
    db.refresh(venta)
    return _respuesta(venta)


@router.get(
    "/{venta_id}/anulacion",
    response_model=OpcionesAnulacion,
    summary="Qué se puede anular de una venta y cuánto sale de la caja",
)
def opciones_anulacion(
    venta_id: int,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    _=Depends(requiere_permiso(Modulo.VENTAS, "eliminar", Recurso.VENTA_ANULAR, movil=True)),
):
    """
    Antes de anular una venta con cambios, la pantalla pregunta "¿anular el
    último cambio o la venta completa?": esto trae el último cambio (el único
    que se anula solo, con `POST /cambios/{id}/anular`) y cuánto se devuelve
    en cada caso. Sin cambios (`cambios == 0`) se anula como siempre.
    """
    venta = _venta(db, venta_id, scope)
    return servicio.opciones_de_anulacion(db, venta)


@router.patch(
    "/{venta_id}/anular", response_model=VentaResponse, summary="Anular una venta"
)
def anular(
    venta_id: int,
    datos: VentaAnular,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "eliminar", Recurso.VENTA_ANULAR, movil=True)),
):
    """
    Supervisor y Dueño: cualquier venta. Vendedor: solo las del turno
    abierto actual de su local (lo valida `anular_venta`, no este permiso).

    La venta COMPLETA: si tuvo cambios, los anula todos (del último al
    primero) y la caja abierta devuelve la venta y sus diferencias.
    Devuelve el stock, saca los puntos y repone el saldo de las señas usadas.
    La fila NO se borra: la venta ocurrió, y la caja de ese día tiene que
    poder explicarse.
    """
    venta = _venta(db, venta_id, scope)
    try:
        servicio.anular_venta(
            db, autor, venta, datos.motivo, ip_origen=ip_de_request(request)
        )
    except ReglaDeNegocio as exc:
        db.rollback()
        raise _409(exc) from exc
    except servicio_gift_cards.SinPermiso as exc:
        db.rollback()
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc

    db.commit()
    db.refresh(venta)
    return _respuesta(venta)


@router.delete(
    "/{venta_id}", response_model=MensajeResponse, summary="Descartar una venta en curso"
)
def descartar(
    venta_id: int,
    request: Request,
    db: Session = Depends(get_db),
    scope: DeviceScope = Depends(get_device_scope),
    autor=Depends(requiere_permiso(Modulo.VENTAS, "crear", movil=True)),
):
    """
    Tira el carrito.

    Se borra de verdad, a diferencia de la anulación: nunca tocó el stock ni
    los puntos, así que no hay nada que revertir. Lo que queda es el registro
    de auditoría de que se descartó.
    """
    venta = _venta(db, venta_id, scope)
    try:
        servicio.descartar_venta(db, autor, venta, ip_origen=ip_de_request(request))
    except ReglaDeNegocio as exc:
        raise _409(exc) from exc

    db.commit()
    return MensajeResponse(mensaje="Venta descartada")
