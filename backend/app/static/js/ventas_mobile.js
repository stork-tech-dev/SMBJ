/* ==========================================================================
   Punto de venta mobile: home, escaneo, carrito, cobro y consulta de stock.

   Los cinco componentes están en un archivo porque son UN flujo y comparten
   la misma base (`ventaBase`): la vendedora entra por el home, escanea,
   revisa el carrito y cobra. Separarlos en cinco archivos duplicaría el
   manejo de errores y la carga de la venta en curso en cada uno.

   Regla de oro de todo el archivo: **acá no se calcula ningún precio**. El
   total, los descuentos, las promociones y los recargos los devuelve el
   backend ya resueltos. Si la pantalla hiciera su propia cuenta y diera
   distinto, la vendedora vería un número y el cliente pagaría otro.

   La única cuenta que sí se hace es el reparto entre dos medios de pago
   —cuánto falta— y se hace para AYUDAR a completar el formulario; el
   backend la vuelve a validar antes de cobrar.
   ========================================================================== */

const API_VENTAS = '/api/v1/ventas';
const API_CLIENTES = '/api/v1/clientes';
const API_STOCK = '/api/v1/stock';

// Cuántos productos distintos se pueden sumar juntos al carrito desde la
// consulta de stock (con un filtro aplicado). Más que eso ya no es "estos
// que encontré", es agregar a ciegas.
const MAX_AGREGAR_JUNTOS = 4;
const API_TURNOS = '/api/v1/turnos';

// Implementación compartida en app.js (Principio 2): la usa también
// cambios_mobile.js. Resuelta en el momento de llamar y no acá arriba:
// este script no lleva `defer` y corre antes que app.js.
const pedir = (url, opciones) => window.pedir(url, opciones);

/**
 * Suma una unidad al carrito. Sin venta abierta, la abre con este mismo
 * producto: una venta sin productos no existe, así que nace con el primero.
 * Devuelve `{venta, item_id, aviso}`.
 */
function sumarAlCarrito(ventaId, varianteId) {
    const url = ventaId ? `${API_VENTAS}/${ventaId}/items` : API_VENTAS;
    return pedir(url, {
        method: 'POST',
        body: JSON.stringify({ variante_id: varianteId }),
    });
}

// La venta que se está confirmando, por si se corta internet en el medio
// (sessionStorage: es de esta pestaña y se va al cerrarla).
const CLAVE_VENTA_POR_CONFIRMAR = 'venta_por_confirmar';

/* Lo que comparten las pantallas del flujo: la venta en curso y el formato
   de importes. */
function ventaBase() {
    return {
        venta: null,
        cargando: false,

        pesos: (v) => window.pesos(v),

        /* La venta abierta de este equipo, o null. Nunca crea una: abrir una
           venta es un acto de la vendedora, no un efecto de mirar una
           pantalla. */
        async traerEnCurso() {
            const datos = await pedir(`${API_VENTAS}/en-curso`);
            return datos.venta;
        },

        async cargarVenta() {
            this.cargando = true;
            try {
                const resumen = await this.traerEnCurso();
                // El endpoint de venta en curso devuelve el resumen; los
                // ítems y los pagos están en el detalle.
                this.venta = resumen ? await pedir(`${API_VENTAS}/${resumen.id}`) : null;
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        /* Quita o repone el descuento de cumpleaños de la venta. El total
           cambia: cada pantalla reacciona en `alCambiarVenta` (el cobro
           vuelve a repartir los medios de pago). */
        async cambiarCumpleanos(activo) {
            try {
                this.venta = await pedir(`${API_VENTAS}/${this.venta.id}/descuento-cumpleanos`, {
                    method: 'POST',
                    body: JSON.stringify({ activo }),
                });
                this.alCambiarVenta?.();
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },
    };
}

/* ==========================================================================
   Pantalla 2 — Home
   ========================================================================== */

function homeVentas() {
    return {
        enCurso: null,
        pesos: (v) => window.pesos(v),

        async cargar() {
            try {
                const datos = await pedir(`${API_VENTAS}/en-curso`);
                this.enCurso = datos.venta;
            } catch (e) {
                // El home tiene que abrirse igual: un fallo del banner no
                // puede dejar a la vendedora sin acceso a los demás botones.
                this.enCurso = null;
            }
        },

        cerrarSesion: () => window.cerrarSesion(),
    };
}

/* ==========================================================================
   Pantalla 3 — Venta en curso: buscador + carrito

   Una sola pantalla: arriba se escanea o tipea el código y abajo está el
   carrito con "Cerrar Venta". Antes eran dos ("Nueva venta" y "Carrito") y
   el paso entre una y otra no se entendía.
   ========================================================================== */

function carritoVenta(puedeDescontar = false) {
    return {
        ...ventaBase(),

        // --- Buscador ---
        codigo: '',
        producto: null,
        aviso: null,
        buscando: false,
        agregando: false,

        // --- Descuentos ---
        puedeDescontar,
        motivos: [],
        porcentajes: [],
        tope: 50,

        descuento: {
            abierto: false, item_id: null, descripcion: '',
            motivo_id: '', porcentaje: null, tenia: false,
        },

        async iniciar() {
            // Solo recupera la venta abierta, si hay: entrar a la pantalla no
            // crea nada. La venta nace con el primer producto (`agregar`).
            await this.cargarVenta();
            this.enfocar();
            if (this.puedeDescontar) await this.cargarOpciones();

            // F2 vuelve el foco al campo: el lector escribe donde esté el
            // cursor, y si el foco se perdió el código se pierde con él.
            window.addEventListener('atajo-buscar', () => this.enfocar());
        },

        /* --- Buscador --- */

        // Sin stock en el local: se puede agregar igual, pero pasando por una
        // confirmación (`agregarConControl`).
        get sinStock() {
            return !!this.producto && !this.producto.stock_infinito && this.producto.stock <= 0;
        },

        /* `$nextTick` y no un focus directo: cuando esto corre después de
           agregar un producto, Alpine todavía está redibujando y el input
           puede no estar en el DOM. */
        enfocar() {
            this.$nextTick(() => this.$refs.codigo?.focus());
        },

        async buscar() {
            const texto = this.codigo.trim();
            if (!texto) return;

            this.buscando = true;
            this.aviso = null;
            try {
                this.producto = await pedir(
                    `${API_VENTAS}/producto?codigo=${encodeURIComponent(texto)}`
                );
                // Se avisa ANTES de agregar, no después: la vendedora tiene
                // que poder mirar la foto y el stock antes de decidir.
                if (!this.producto.stock_infinito && this.producto.stock <= 0) {
                    this.aviso = 'Sin stock de este producto en el local: '
                        + 'controlá bien el código antes de continuar.';
                }
            } catch (e) {
                this.producto = null;
                window.toast(e.message, 'error');
                this.enfocar();
            } finally {
                this.buscando = false;
            }
        },

        confirmacion: { abierta: false, titulo: '', mensaje: '', advertencia: '', accion: () => {} },

        /* Con stock agrega directo; sin stock, primero pide controlar el
           código: lo más común es haber escaneado otra cosa. */
        agregarConControl() {
            if (!this.producto) return;
            if (!this.sinStock) {
                this.agregar();
                return;
            }
            // `AVISO_SIN_STOCK` y el armado del modal viven en app.js: los
            // comparte con las pantallas de cambios.
            this.confirmacion = window.confirmacionSinStock(
                `${this.producto.codigo} ${this.producto.descripcion}\n${this.pesos(this.producto.precio)}`,
                () => {
                    this.confirmacion.abierta = false;
                    this.agregar();
                },
            );
        },

        async agregar() {
            if (!this.producto) return;

            this.agregando = true;
            try {
                const datos = await sumarAlCarrito(this.venta?.id, this.producto.variante_id);

                this.venta = datos.venta;
                // El aviso del backend gana sobre el que calculó la pantalla:
                // él sabe cuántas unidades de esta variante ya hay en el
                // carrito, y con 1 en stock el segundo escaneo también avisa.
                if (datos.aviso) window.toast(datos.aviso, 'error');
                else window.toast('Agregado al carrito', 'exito');

                // Se limpia todo para el próximo escaneo: dejar el producto
                // en pantalla invita a tocar "Agregar" dos veces.
                this.producto = null;
                this.aviso = null;
                this.codigo = '';
                this.enfocar();
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.agregando = false;
            }
        },

        /* --- Carrito --- */

        /* Los motivos y los porcentajes salen del backend, de la misma
           constante que valida. Una lista copiada acá terminaría ofreciendo
           un valor que la API rechaza. */
        async cargarOpciones() {
            try {
                const datos = await pedir(`${API_VENTAS}/opciones-descuento`);
                this.motivos = datos.motivos;
                this.porcentajes = datos.porcentajes;
                this.tope = Number(datos.tope);
            } catch (e) {
                this.motivos = [];
            }
        },

        async quitar(item) {
            try {
                this.venta = await pedir(
                    `${API_VENTAS}/${this.venta.id}/items/${item.id}`,
                    { method: 'DELETE' }
                );
                // Era el último producto: la venta se descartó. Se queda en
                // la pantalla, con el buscador listo para empezar otra.
                if (!this.venta) {
                    window.toast('Venta descartada: no quedaban productos', 'exito');
                    this.enfocar();
                }
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        async descartar() {
            if (!this.venta) return;
            try {
                await pedir(`${API_VENTAS}/${this.venta.id}`, { method: 'DELETE' });
                window.toast('Venta descartada', 'exito');
                window.location.href = '/ventas';
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        /* --- Descuento --- */

        abrirDescuento(item) {
            // Si el ítem ya tiene motivo, determinar si ese motivo tiene sugerido.
            const motivoActual = item.motivo_descuento_id
                ? this.motivos.find((m) => m.id === item.motivo_descuento_id)
                : null;
            const elige = !motivoActual || motivoActual.porcentaje_sugerido === null;

            this.descuento = {
                abierto: true,
                item_id: item.id,
                descripcion: item.variante?.producto?.descripcion || '',
                motivo_id: item.motivo_descuento_id || '',
                porcentaje: Number(item.descuento_item) || null,
                tenia: Number(item.descuento_item) > 0,
                // TRUE cuando el motivo no tiene sugerido: la vendedora elige de la lista.
                elige_vendedora: elige,
            };
        },

        /* Al elegir el motivo:
           - Si tiene porcentaje sugerido → se aplica directamente, sin lista.
           - Si no tiene sugerido → la vendedora elige de la lista. */
        alElegirMotivo() {
            const motivo = this.motivos.find((m) => m.id === Number(this.descuento.motivo_id));
            if (!motivo) {
                this.descuento.elige_vendedora = true;
                this.descuento.porcentaje = null;
                return;
            }
            if (motivo.porcentaje_sugerido !== null) {
                this.descuento.porcentaje = Number(motivo.porcentaje_sugerido);
                this.descuento.elige_vendedora = false;
            } else {
                this.descuento.porcentaje = null;
                this.descuento.elige_vendedora = true;
            }
        },

        /* Si el descuento cambia la promoción de la venta (en un 2x1 la
           unidad paga sale del grupo y el regalo se cobra), la API no lo
           aplica y responde `cambia_promocion` con los dos totales: se
           pregunta antes. Aceptar lo repite confirmado; cancelar deja la
           promoción como estaba. */
        async aplicarDescuento(confirmar = false) {
            const pedido = {
                item_id: this.descuento.item_id,
                motivo_id: Number(this.descuento.motivo_id),
                porcentaje: this.descuento.porcentaje,
                confirmar_cambio_promocion: confirmar,
            };
            try {
                this.venta = await pedir(`${API_VENTAS}/${this.venta.id}/descuento`, {
                    method: 'POST',
                    body: JSON.stringify(pedido),
                });
                this.descuento.abierto = false;
                this.confirmacion.abierta = false;
                window.toast('Descuento aplicado', 'exito');
            } catch (e) {
                if (e.detalle?.codigo === 'cambia_promocion') {
                    this.avisarCambioPromocion(e.detalle);
                    return;
                }
                window.toast(e.message, 'error');
            }
        },

        avisarCambioPromocion(d) {
            const queCambia = d.se_pierde
                ? `se pierde el ${d.promocion}`
                : `cambian las condiciones de ${d.promocion}`;
            this.descuento.abierto = false;
            this.confirmacion = {
                abierta: true,
                titulo: '¿Aplicar el descuento?',
                mensaje: `Si aplicás este descuento ${queCambia}: el total pasa de `
                    + `${this.pesos(d.total_actual)} a ${this.pesos(d.total_nuevo)}.`,
                advertencia: d.se_pierde
                    ? 'Se pierde la promoción.'
                    : 'Cambian las condiciones de la promoción.',
                etiqueta: 'Aplicar igual',
                accion: () => this.aplicarDescuento(true),
            };
        },

        async quitarDescuento() {
            try {
                this.venta = await pedir(`${API_VENTAS}/${this.venta.id}/descuento`, {
                    method: 'POST',
                    body: JSON.stringify({
                        item_id: this.descuento.item_id,
                        motivo_id: null,
                    }),
                });
                this.descuento.abierto = false;
                window.toast('Descuento quitado', 'exito');
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },
    };
}

/* ==========================================================================
   Pantalla 5 — Finalización de compra
   ========================================================================== */

function finalizarVenta(puedeDescontar = false) {
    return {
        ...ventaBase(),
        // Venta de gift card (sesión 12): sin productos; el descuento con
        // motivo va sobre la gift card y baja lo cobrado, no el valor.
        motivosDescuento: [],
        porcentajesDescuento: [],
        descuentoGc: { motivo_id: null, porcentaje: null },

        get esGiftCard() {
            return this.venta?.tipo === 'gift_card';
        },
        ...window.buscadorClientes(),
        // "+ Cliente nuevo": el alta en el momento, la misma que en señas.
        ...window.altaRapidaCliente(),
        guardandoCliente: false,

        medios: [],
        senas: [],
        saldoSenas: 0,
        // Si el cliente tiene seña, arranca en Sí: si dejó plata, lo normal
        // es que la use en esta compra.
        usarSena: true,
        // Una línea por medio de pago. Arranca con una: el caso normal es
        // pagar con uno solo.
        lineas: [{ medio_de_pago_id: null, monto: 0, plan_cuotas_id: null }],
        confirmando: false,
        confirmada: null,
        // "Se cortó internet. Estamos viendo si la venta quedó hecha…"
        verificando: false,

        async cargar() {
            await this.cargarVenta();
            if (!this.venta) {
                // Sin venta abierta: si se cortó internet al finalizar y
                // después se recargó, la venta pudo quedar confirmada sin que
                // la vendedora viera el código. Se busca la que se estaba
                // confirmando.
                await this.recuperarConfirmada();
                return;
            }

            if (this.esGiftCard) {
                const gc = this.venta.gift_card;
                this.descuentoGc = {
                    motivo_id: gc.motivo_descuento_id,
                    porcentaje: gc.motivo_descuento_id ? Number(gc.descuento) : null,
                };
                if (puedeDescontar) await this.cargarOpcionesDescuento();
            }
            await this.cargarMedios();
            await this.cargarSenas();

            // La primera línea arranca cubriendo todo lo que la seña no
            // cubre: es lo que pasa cuando se paga con un solo medio, que es
            // la mayoría de las ventas.
            this.repartir(0);
            this.$watch('usarSena', () => this.repartir(0));

            // F10 confirma, como en el resto del sistema.
            window.addEventListener('atajo-confirmar', () => {
                if (this.puedeConfirmar && !this.confirmando) this.confirmar();
            });
        },

        async cargarMedios() {
            try {
                this.medios = await pedir(`${API_VENTAS}/${this.venta.id}/medios-de-pago`);
            } catch (e) {
                window.toast(e.message, 'error');
                this.medios = [];
            }
            // Los planes dependen del total: un plan elegido puede dejar de
            // estar, o quedar uno solo para preseleccionar.
            this.lineas.forEach((l) => this.ajustarPlan(l));
        },

        async cargarSenas() {
            if (!this.venta?.cliente) {
                this.senas = [];
                this.saldoSenas = 0;
                return;
            }
            try {
                this.senas = await pedir(`${API_CLIENTES}/${this.venta.cliente.id}/senas`);
                this.saldoSenas = this.senas.reduce((t, s) => t + Number(s.saldo), 0);
                this.usarSena = this.saldoSenas > 0;
            } catch (e) {
                this.senas = [];
                this.saldoSenas = 0;
            }
        },

        /* --- Cliente --- */

        async asociarCliente(clienteId) {
            await this.enviarCliente({ cliente_id: clienteId });
        },

        /* Da de alta el cliente y lo asocia a la venta, en un solo pedido:
           si el alta falla (email inválido, DNI repetido) no queda nada a
           medias y el formulario sigue abierto para corregir. */
        async crearYAsociarCliente() {
            if (!this.nuevoCompleto()) return;
            this.guardandoCliente = true;
            const ok = await this.enviarCliente({ cliente_nuevo: this.clienteNuevoParaApi() });
            this.guardandoCliente = false;
            if (ok) {
                this.cancelarAltaCliente();
                window.toast('Cliente creado y asociado a la venta', 'exito');
            }
        },

        async enviarCliente(cuerpo) {
            try {
                this.venta = await pedir(`${API_VENTAS}/${this.venta.id}/cliente`, {
                    method: 'POST',
                    body: JSON.stringify(cuerpo),
                });
                this.limpiarBusquedaCliente();

                // El cliente puede cambiar el total —trae promociones
                // propias— y con él cambian las señas y los planes que se
                // pueden ofrecer. Se recarga todo en vez de parchear.
                await this.cargarMedios();
                await this.cargarSenas();
                this.repartir(0);
                return true;
            } catch (e) {
                window.toast(e.message, 'error');
                return false;
            }
        },

        /* --- Medios de pago --- */

        medioDe(linea) {
            return this.medios.find((m) => m.id === linea.medio_de_pago_id) || null;
        },

        /* --- Seña ---
           Preview de lo que calcula el backend al registrar los pagos: la
           seña cubre hasta el total y se consume entera. */

        /* El total de productos, tal como lo resolvió el backend. */
        get aCobrar() {
            return this.venta ? Number(this.venta.a_cobrar) : 0;
        },

        get senaAplicada() {
            if (!this.usarSena) return 0;
            return Math.min(this.saldoSenas, this.aCobrar);
        },

        get senaPerdida() {
            return Math.max(Math.round((this.saldoSenas - this.senaAplicada) * 100) / 100, 0);
        },

        get vencimientoSena() {
            return this.senas.length ? this.senas[0].vence_el : null;
        },

        /* Lo que tienen que cubrir los medios de pago: los productos menos
           la seña. Sin recargos: el recargo se suma después. */
        get aCubrir() {
            return Math.round((this.aCobrar - this.senaAplicada) * 100) / 100;
        },

        planesDe(linea) {
            return this.medioDe(linea)?.planes || [];
        },

        /* El medio tiene planes cargados: hay que elegir uno (no hay "un
           pago" sin plan). Con la lista vacía, no sirve para este monto. */
        requierePlan(linea) {
            return Boolean(this.medioDe(linea)?.requiere_plan);
        },

        /* Un plan que ya no se ofrece se descarta; si queda uno solo, se
           elige solo — es la única opción y no hay nada que decidir. */
        ajustarPlan(linea) {
            const planes = this.planesDe(linea);
            if (!planes.some((p) => p.id === linea.plan_cuotas_id)) linea.plan_cuotas_id = null;
            if (linea.plan_cuotas_id === null && planes.length === 1) {
                linea.plan_cuotas_id = planes[0].id;
            }
        },

        planListo(linea) {
            if (!this.requierePlan(linea)) return true;
            return this.planesDe(linea).some((p) => p.id === linea.plan_cuotas_id);
        },

        etiquetaPlan(plan) {
            const cuotas = plan.cuotas === 1 ? '1 pago' : `${plan.cuotas} cuotas`;
            return plan.sin_interes
                ? `${cuotas} sin interés`
                : `${cuotas} · +${Number(plan.recargo_cliente)}%`;
        },

        /* El recargo se calcula sobre el monto de ESTA línea, no sobre el
           total: si el cliente paga mitad en efectivo, no paga intereses por
           esa mitad. Es un preview — el backend lo vuelve a calcular. */
        recargoDe(linea) {
            const plan = this.planesDe(linea).find((p) => p.id === linea.plan_cuotas_id);
            if (!plan) return 0;
            return (Number(linea.monto) || 0) * Number(plan.recargo_cliente) / 100;
        },

        get recargoTotal() {
            return this.lineas.reduce((t, l) => t + this.recargoDe(l), 0);
        },

        /* Lo que falta asignar entre los medios. Se compara contra el total
           de PRODUCTOS, sin recargos: el recargo se suma después y no es algo
           que la vendedora reparta. */
        get faltante() {
            if (this.aCubrir <= 0) return 0;
            const asignado = this.lineas.reduce((t, l) => t + (Number(l.monto) || 0), 0);
            return Math.round((this.aCubrir - asignado) * 100) / 100;
        },

        /* --- Descuento de la gift card --- */

        async cargarOpcionesDescuento() {
            try {
                const opciones = await pedir(`${API_VENTAS}/opciones-descuento`);
                this.motivosDescuento = opciones.motivos;
                this.porcentajesDescuento = opciones.porcentajes;
            } catch (e) {
                this.motivosDescuento = [];
            }
        },

        alElegirMotivoGc() {
            const motivo = this.motivosDescuento.find((m) => m.id === this.descuentoGc.motivo_id);
            // Sin motivo se saca el descuento; con sugerido, se aplica ya.
            this.descuentoGc.porcentaje = motivo?.porcentaje_sugerido ? Number(motivo.porcentaje_sugerido) : null;
            if (!this.descuentoGc.motivo_id || this.descuentoGc.porcentaje) this.aplicarDescuentoGc();
        },

        async aplicarDescuentoGc() {
            try {
                this.venta = await pedir(`${API_VENTAS}/${this.venta.id}/gift-card/descuento`, {
                    method: 'POST',
                    body: JSON.stringify({
                        motivo_id: this.descuentoGc.motivo_id || null,
                        porcentaje: this.descuentoGc.motivo_id ? this.descuentoGc.porcentaje : null,
                    }),
                });
                await this.cargarMedios();
                this.repartir(0);
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        get puedeConfirmar() {
            if (!this.venta?.items?.length && !this.esGiftCard) return false;
            // La seña cubre todo: no hay medios que elegir.
            if (this.aCubrir <= 0) return true;
            if (this.faltante !== 0) return false;
            return this.lineas.every(
                (l) => l.medio_de_pago_id && Number(l.monto) > 0 && this.planListo(l),
            );
        },

        agregarLinea() {
            if (this.lineas.length >= 2) return;
            // El segundo medio arranca con lo que falta: es exactamente el
            // caso de uso —"$5.000 en efectivo y el resto con tarjeta"— y
            // ahorra la resta que si no hace la vendedora a mano.
            this.lineas.push({
                medio_de_pago_id: null,
                monto: Math.max(this.faltante, 0),
                plan_cuotas_id: null,
            });
        },

        quitarLinea(indice) {
            this.lineas.splice(indice, 1);
            // Lo que quedó suelto vuelve a la primera línea: dejarlo sin
            // asignar obligaría a corregir un monto que la vendedora no tocó.
            this.repartir(0);
        },

        alCambiarMedio(indice) {
            this.lineas[indice].plan_cuotas_id = null;
            this.ajustarPlan(this.lineas[indice]);
        },

        alCambiarMonto(indice) {
            this.repartir(indice);
        },

        /* Ajusta la OTRA línea para que las dos sumen el total. Con una sola
           línea, esa línea cubre todo.

           Es la ayuda de la que habla el flujo: la vendedora carga el
           primero y el sistema calcula el segundo. */
        repartir(indiceFijo) {
            const total = Math.max(this.aCubrir, 0);

            if (this.lineas.length === 1) {
                this.lineas[0].monto = total;
                return;
            }

            const fijo = Number(this.lineas[indiceFijo].monto) || 0;
            const otro = indiceFijo === 0 ? 1 : 0;
            this.lineas[otro].monto = Math.max(Math.round((total - fijo) * 100) / 100, 0);
        },

        /* El descuento de cumpleaños cambió el total: los medios se reparten
           de nuevo sobre lo que falta cubrir. */
        alCambiarVenta() {
            this.repartir(0);
        },

        recalcular() {
            // Cambiar el plan no mueve montos: solo el recargo, que se
            // recalcula solo por ser un getter.
        },

        /* --- Confirmación --- */

        async confirmar() {
            this.confirmando = true;
            const ventaId = this.venta.id;
            // Por si se corta internet y la vendedora recarga: así la pantalla
            // sabe qué venta mirar (ver `recuperarConfirmada`).
            sessionStorage.setItem(CLAVE_VENTA_POR_CONFIRMAR, String(ventaId));
            const r = await window.confirmarSinPerderElResultado({
                enviar: () => this.enviarConfirmacion(ventaId),
                consultar: () => pedir(`${API_VENTAS}/${ventaId}`),
                quedoHecho: (v) => v.estado === 'confirmada',
                alCortarse: (si) => { this.verificando = si; },
            });
            this.confirmando = false;
            if (r.hecho) {
                // La vendedora ve el código: ya no hace falta recordarla.
                sessionStorage.removeItem(CLAVE_VENTA_POR_CONFIRMAR);
                this.confirmada = r.dato;
                window.toast(r.recuperado ? 'La venta quedó confirmada'
                    : (this.esGiftCard ? 'Gift card vendida' : 'Venta confirmada'), 'exito');
                return;
            }
            // Sin conexión todavía: se deja la clave para cuando se reabra.
            if (!r.sinConexion) sessionStorage.removeItem(CLAVE_VENTA_POR_CONFIRMAR);
            // Volvió internet y sigue abierta: se muestra como quedó.
            if (r.estado) this.venta = r.estado;
            window.toast(window.mensajeSiNoQuedoHecho(r, 'la venta', 'Finalizar'), 'error', 8000);
        },

        async enviarConfirmacion(ventaId) {
            // Dos pasos y no uno: registrar los pagos valida los planes y
            // la seña ANTES de tocar el stock. Si algo está mal, la venta
            // sigue abierta y corregible.
            await pedir(`${API_VENTAS}/${ventaId}/pagos`, {
                method: 'POST',
                body: JSON.stringify({
                    // Si la seña cubre todo, no va ningún medio.
                    pagos: this.aCubrir <= 0 ? [] : this.lineas.map((l) => ({
                        medio_de_pago_id: l.medio_de_pago_id,
                        monto: l.monto,
                        plan_cuotas_id: l.plan_cuotas_id || null,
                    })),
                    usar_sena: this.usarSena && this.saldoSenas > 0,
                }),
            });
            return pedir(`${API_VENTAS}/${ventaId}/confirmar`, { method: 'POST', body: '{}' });
        },

        /* La venta que se estaba confirmando cuando se cortó internet: si
           quedó confirmada, se muestra su pantalla con el código de cambio. */
        async recuperarConfirmada() {
            const id = sessionStorage.getItem(CLAVE_VENTA_POR_CONFIRMAR);
            if (!id) return;
            this.verificando = true;
            try {
                const v = await window.consultarHastaQueResponda(() => pedir(`${API_VENTAS}/${id}`));
                sessionStorage.removeItem(CLAVE_VENTA_POR_CONFIRMAR);
                if (v.estado === 'confirmada') {
                    this.confirmada = v;
                    window.toast('La venta quedó confirmada', 'exito');
                }
            } catch (e) {
                // Sin conexión todavía: se deja la clave para el próximo intento.
                if (!e?.sinConexion) sessionStorage.removeItem(CLAVE_VENTA_POR_CONFIRMAR);
            } finally {
                this.verificando = false;
            }
        },
    };
}

/* ==========================================================================
   Pantalla 7 — Consulta de stock
   ========================================================================== */

function consultaStockMobile(puntoDeVentaId, puedeVender = false) {
    return {
        // "Mi sucursal" (`punto_consulta_stock_id` del backend). 0 para un
        // rol que no es vendedor y no tiene local asignado: ve todos los
        // locales, solo lo que tiene stock, y no hay "mía" que separar.
        puntoDeVentaId: Number(puntoDeVentaId) || 0,
        puedeVender: Boolean(puedeVender),
        filas: [],
        total: 0,
        pagina: 1,
        tamano: 20,
        cargando: false,
        todosLosLocales: false,
        filtros: { busqueda: '' },
        // Se buscó un texto y no apareció nada: "Este código es de Soleil" o
        // "Ese código no corresponde a ningún producto".
        mensajeSinResultados: '',

        // Filtro por categoría, elegida nivel por nivel (Categoría →
        // Material → Subcategoría). Filtra por la rama del último nivel
        // elegido; lo resuelve el backend (`categoria_id`).
        filtrosAbiertos: false,
        categorias: [],
        categoriaRuta: [],

        get categoriaId() {
            const elegidos = this.categoriaRuta.filter(Boolean);
            return elegidos.length ? elegidos[elegidos.length - 1] : '';
        },

        get categoriaTexto() {
            return this.categoriaId
                ? window.rutaCategoria(this.categorias, { id: Number(this.categoriaId) })
                : '';
        },

        // El catálogo de categorías se pide una sola vez, al entrar: lo usan
        // los filtros y cada fila (Categoría · Material).
        async asegurarCategorias() {
            if (this.categorias.length) return;
            try {
                this.categorias = await pedir('/api/v1/categorias');
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        abrirFiltros() {
            this.filtrosAbiertos = !this.filtrosAbiertos;
            if (this.filtrosAbiertos) this.asegurarCategorias();
        },

        // "Categoría · Material": los dos primeros niveles de la rama del
        // producto. Si el catálogo todavía no llegó, el nombre suelto de su
        // categoría (mismo fallback que `rutaCategoria`).
        categoriaMaterial(f) {
            const categoria = f.variante?.producto?.categoria;
            if (!categoria) return '';
            const ids = window.rutaDeIds(this.categorias, categoria.id);
            if (!ids.length) return categoria.nombre || '';
            const porId = new Map(this.categorias.map((c) => [c.id, c]));
            return ids.slice(0, 2).map((id) => porId.get(id).nombre).join(' · ');
        },

        // El nombre del local solo hace falta en las filas de OTROS locales:
        // las propias ya se sabe dónde están. Sin local asignado todo cae en
        // `misFilas`, así que ahí se muestra siempre.
        mostrarLocal(f) {
            return !this.puntoDeVentaId || f.punto_de_venta?.id !== this.puntoDeVentaId;
        },

        elegirCategoria(nivel) {
            // Cambiar un nivel descarta lo elegido debajo.
            this.categoriaRuta = this.categoriaRuta.slice(0, nivel);
            this.buscar();
        },

        limpiarCategoria() {
            this.categoriaRuta = [];
            this.buscar();
        },

        pesos: (v) => window.pesos(v),

        // La sucursal propia primero; el resto abajo bajo "Otras Sucursales"
        // (ver el template). Es partición para MOSTRAR lo ya traído, no un
        // filtro nuevo: el filtro real es `todos_los_locales` en `cargar()`.
        get misFilas() {
            if (!this.puntoDeVentaId) return this.filas;
            return this.filas.filter((f) => f.punto_de_venta?.id === this.puntoDeVentaId);
        },
        get otrasFilas() {
            if (!this.puntoDeVentaId) return [];
            return this.filas.filter((f) => f.punto_de_venta?.id !== this.puntoDeVentaId);
        },

        // Lo que realmente queda para vender: el stock real menos lo que ya
        // está en MI carrito en curso (`reservado_carrito`, del backend).
        // Nunca negativo — dos vendedoras del mismo equipo no deberían
        // darse, pero si pasara, no hay "menos cero" que mostrar.
        disponible(f) {
            return Math.max(0, f.cantidad - (f.reservado_carrito || 0));
        },

        // Un solo botón, no uno por fila. Se ofrece cuando la búsqueda
        // resolvió a UN producto con stock DISPONIBLE acá, o —si la
        // vendedora ya acotó con un código o con los filtros de categoría—
        // a unos pocos (hasta MAX_AGREGAR_JUNTOS): ahí agrega todos los que
        // tienen disponible, previa confirmación.
        agregando: false,
        confirmacion: { abierta: false, titulo: '', mensaje: '', advertencia: '', accion: () => {} },

        get hayFiltro() {
            return this.filtros.busqueda.trim() !== '' || Boolean(this.categoriaId);
        },

        // Lo que realmente se puede agregar: las filas de este local con
        // disponible. Las que están en cero se muestran pero no se suman.
        get paraAgregar() {
            return this.misFilas.filter((f) => this.disponible(f) > 0);
        },

        get puedeAgregar() {
            // Sin "mi sucursal", `misFilas` son las de todos los locales: el
            // carrito del celular no puede vender lo de otro.
            if (!this.puntoDeVentaId) return false;
            const n = this.misFilas.length;
            // Un solo producto de mi local: se ofrece aunque esté en 0
            // (pasa por la confirmación de `agregarAlCarrito`).
            if (n === 1) return true;
            return this.hayFiltro && n <= MAX_AGREGAR_JUNTOS && this.paraAgregar.length > 0;
        },

        get textoAgregar() {
            if (this.misFilas.length === 1 && this.disponible(this.misFilas[0]) === 0) {
                return 'Agregar igual (sin stock)';
            }
            const n = this.paraAgregar.length;
            return n > 1 ? `Agregar ${n} productos al carrito` : 'Agregar al carrito de compra';
        },

        async cargar() {
            this.cargando = true;
            try {
                const params = new URLSearchParams({
                    pagina: this.pagina,
                    tamano: this.tamano,
                    // De mayor a menor stock, este local primero.
                    orden: 'stock',
                });
                if (this.filtros.busqueda) params.set('busqueda', this.filtros.busqueda);
                if (this.categoriaId) params.set('categoria_id', this.categoriaId);

                if (this.puntoDeVentaId) {
                    // Lo que está en cero no interesa, salvo que haya en otra
                    // sucursal: ahí la fila avisa "+Suc" (`hay_en_otros`).
                    params.set('sin_stock_solo_si_hay_en_otros', 'true');
                    // Sin esto, un vendedor atado a un local por su dispositivo
                    // no puede ver el stock de otro ni del CD: es la única
                    // excepción de solo lectura a ese aislamiento.
                    params.set('todos_los_locales', this.todosLosLocales ? 'true' : 'false');
                    // Al vendedor ya lo acota el scope; a los otros roles (que
                    // ven todo) los acota este filtro, en el backend.
                    if (!this.todosLosLocales) params.set('punto_de_venta_id', this.puntoDeVentaId);
                } else {
                    // Sin local asignado: todos los locales, solo con stock.
                    params.set('incluir_sin_stock', 'false');
                }
                // Para que `disponible()` descuente lo que ya está en mi
                // propio carrito en curso.
                params.set('restar_carrito', 'true');

                const datos = await pedir(`${API_STOCK}?${params}`);

                // Acumula al pasar de página: en el celular es "ver más", no
                // paginación con números.
                this.filas = this.pagina === 1 ? datos.resultados : [...this.filas, ...datos.resultados];
                this.total = datos.total;
                const texto = (this.filtros.busqueda || '').trim();
                this.mensajeSinResultados = texto && datos.total === 0
                    ? await window.mensajeCodigoNoEncontrado(texto) : '';
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        buscar() {
            this.pagina = 1;
            this.cargar();
        },

        verMas() {
            this.pagina += 1;
            this.cargar();
        },

        // Mismo criterio que `carritoVenta().agregar()`: abre la venta en
        // curso de este equipo o recupera la que ya había, nunca una
        // segunda. Se queda en esta pantalla después de agregar — la
        // vendedora puede seguir consultando otros productos sin perder
        // la búsqueda.
        // "Código Descripción — Sufijo", para los diálogos de confirmación.
        nombreFila(f) {
            return `${f.variante.codigo_completo}${f.variante.verificador} `
                + `${f.variante.producto?.descripcion || ''}`
                + (f.variante.descripcion_sufijo ? ` — ${f.variante.descripcion_sufijo}` : '');
        },

        // ---- Deslizar una fila para agregarla al carrito ----------------
        // Sin filtrar: cualquier producto de ESTE local con disponible se
        // agrega corriendo su fila a un lado o al otro y confirmando. Una
        // fila por vez, así que alcanza con un único estado.
        deslizando: { id: null, x0: 0, y0: 0, dx: 0, eje: null, ancho: 0 },

        sePuedeDeslizar(f) {
            // Las de mi local, aunque estén en 0: sin stock pide confirmar.
            return this.puedeVender && !this.mostrarLocal(f);
        },

        inicioDeslizar(f, e) {
            if (!this.sePuedeDeslizar(f) || this.agregando) return;
            this.deslizando = {
                id: f.id, x0: e.clientX, y0: e.clientY, dx: 0, eje: null,
                ancho: e.currentTarget.offsetWidth,
            };
        },

        moverDeslizar(f, e) {
            const d = this.deslizando;
            if (d.id !== f.id) return;
            const dx = e.clientX - d.x0;
            const dy = e.clientY - d.y0;
            // Los primeros píxeles deciden: si el dedo va para abajo es el
            // scroll de la lista, y la fila se suelta.
            if (!d.eje) {
                if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
                d.eje = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
                if (d.eje === 'y') {
                    this.soltarDeslizar();
                    return;
                }
                e.currentTarget.setPointerCapture?.(e.pointerId);
            }
            const tope = d.ancho * 0.4;
            d.dx = Math.max(-tope, Math.min(tope, dx));
        },

        finDeslizar(f) {
            const d = this.deslizando;
            if (d.id !== f.id) return;
            const umbral = Math.min(d.ancho * 0.3, 96);
            const alcanzo = d.eje === 'x' && Math.abs(d.dx) >= umbral;
            this.soltarDeslizar();
            if (alcanzo) this.confirmarAgregar(f);
        },

        soltarDeslizar() {
            this.deslizando = { id: null, x0: 0, y0: 0, dx: 0, eje: null, ancho: 0 };
        },

        // Solo la fila que se arrastra se corre; al soltarla vuelve a su
        // lugar con transición.
        estiloDeslizar(f) {
            const activa = this.deslizando.id === f.id;
            return {
                transform: `translateX(${activa ? this.deslizando.dx : 0}px)`,
                transition: activa ? 'none' : 'transform 200ms ease-out',
            };
        },

        confirmarAgregar(f) {
            const sinStock = this.disponible(f) === 0;
            this.confirmacion = {
                abierta: true,
                titulo: sinStock ? '¿Agregar sin stock?' : '¿Agregar al carrito?',
                mensaje: `${this.nombreFila(f)}\n${this.pesos(f.precio_con_descuento)}`,
                advertencia: sinStock ? window.AVISO_SIN_STOCK : '',
                accion: () => {
                    this.confirmacion.abierta = false;
                    this.agregarFilas([f]);
                },
            };
        },

        /**
         * Un producto: lo agrega directo, como siempre. Varios: primero pide
         * confirmación diciendo cuántos va a sumar, y solo con el "Agregar"
         * del diálogo los agrega.
         */
        agregarAlCarrito() {
            if (!this.puedeAgregar) return;
            if (this.misFilas.length === 1) {
                // Uno solo: directo, o con confirmación si está en 0.
                const [f] = this.misFilas;
                if (this.disponible(f) === 0) this.confirmarAgregar(f);
                else this.agregarFilas([f]);
                return;
            }
            const filas = this.paraAgregar;

            const sinStock = this.misFilas.length - filas.length;
            this.confirmacion = {
                abierta: true,
                titulo: `Agregar ${filas.length} productos`,
                mensaje: filas.map((f) => this.nombreFila(f)).join(' · ')
                    + (sinStock ? ` (${sinStock} sin stock disponible no se agregan)` : ''),
                advertencia: `Vas a sumar ${filas.length} productos al carrito.`,
                accion: () => {
                    this.confirmacion.abierta = false;
                    this.agregarFilas(filas);
                },
            };
        },

        /**
         * Suma una unidad de cada fila a la venta en curso de este equipo
         * (la abre o la recupera, nunca una segunda). En orden, una por vez:
         * si una falla, sigue con las demás y avisa cuáles no entraron.
         */
        async agregarFilas(filas) {
            this.agregando = true;
            try {
                // La venta la abre (o la recupera) la primera fila que entra.
                let ventaId = null;
                const avisos = [];
                let agregados = 0;
                for (const f of filas) {
                    try {
                        const datos = await sumarAlCarrito(ventaId, f.variante.id);
                        ventaId = datos.venta.id;
                        agregados += 1;
                        // Lo mismo que devolvería el backend al recargar
                        // (el stock real no se toca hasta cobrar), sin
                        // perder los "Ver más" ni el scroll.
                        f.reservado_carrito = (f.reservado_carrito || 0) + 1;
                        if (datos.aviso) avisos.push(datos.aviso);
                    } catch (e) {
                        avisos.push(`${f.variante.codigo_completo}${f.variante.verificador}: ${e.message}`);
                    }
                }

                if (avisos.length) window.toast(avisos.join(' · '), 'error');
                if (agregados) {
                    window.toast(
                        agregados === 1 ? 'Agregado al carrito' : `${agregados} productos agregados al carrito`,
                        'exito',
                    );
                }
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.agregando = false;
            }
        },
    };
}

/* ==========================================================================
   Pantalla 8 — Anular venta
   ========================================================================== */

function anularVenta(puntoDeVentaId, administraGiftCards = false) {
    return {
        puntoDeVentaId: Number(puntoDeVentaId) || 0,
        turno: null,
        ventas: [],
        cargando: false,

        pesos: (v) => window.pesos(v),

        anulacion: { abierta: false, enviando: false, venta: null, motivo: '', entendido: false,
                     opciones: null, que: 'venta' },

        async cargar() {
            this.cargando = true;
            try {
                // Sin turno abierto no hay nada para anular: el backend lo
                // rechazaría igual, pero mejor no ofrecer una lista vacía de
                // ventas que después van a rebotar todas.
                this.turno = await pedir(`${API_TURNOS}/activo`);
                if (!this.turno) {
                    this.ventas = [];
                    return;
                }

                // Todas las páginas: en un turno con muchas ventas, quedarse
                // con la primera dejaba las más viejas sin poder anularse.
                const ventas = [];
                for (let pagina = 1; ; pagina += 1) {
                    const params = new URLSearchParams({
                        punto_de_venta_id: this.puntoDeVentaId,
                        estado: 'confirmada',
                        // Las cobradas en este turno, aunque el carrito se
                        // haya abierto en el anterior.
                        turno_id: this.turno.id,
                        // Y las de antes con un cambio en este turno: ese
                        // cambio es de la vendedora y lo puede anular.
                        con_cambios_del_turno: true,
                        pagina,
                        tamano: 200,
                    });
                    // Una gift card la anula solo quien la administra: para el
                    // resto, sus ventas no aparecen.
                    if (!administraGiftCards) params.set('tipo', 'productos');
                    const datos = await pedir(`${API_VENTAS}?${params}`);
                    ventas.push(...datos.resultados);
                    if (!datos.resultados.length || ventas.length >= datos.total) break;
                }
                this.ventas = ventas;
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        /* Con cambios, el aviso pregunta si se anula el último cambio o la
           venta completa (`window.cargarOpcionesAnulacion`, app.js). */
        async pedirAnulacion(v) {
            this.anulacion = window.nuevaAnulacion(v);
            try {
                await window.cargarOpcionesAnulacion(this.anulacion);
            } catch (e) {
                this.anulacion.abierta = false;
                window.toast(e.message, 'error');
            }
        },

        async anular() {
            this.anulacion.enviando = true;
            try {
                const mensaje = await window.ejecutarAnulacion(this.anulacion);
                this.anulacion.abierta = false;
                window.toast(mensaje, 'exito');
                this.cargar();
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.anulacion.enviando = false;
            }
        },
    };
}
