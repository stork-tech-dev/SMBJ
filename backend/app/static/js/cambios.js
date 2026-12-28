/* ==========================================================================
   Cambios de producto.

   Dos componentes Alpine:
     - listadoCambios()  → historial de cambios (/cambios)
     - nuevoCambio()     → wizard de cambio nuevo (/cambios/nuevo)
   ========================================================================== */

const URL_CAMBIOS    = '/api/v1/cambios';
const URL_AUTORIZADORES = '/api/v1/usuarios/autorizadores';


// ── Listado ─────────────────────────────────────────────────────────────────

function listadoCambios() {
    return {
        cambios: [],
        cargando: false,
        total: 0,
        pagina: 1,
        tamano: 10,

        filtros: { tipo: '', estado: '' },
        detalle: { abierto: false, cambio: null },

        pesos: (v) => window.pesos(v),

        get paginas() { return Math.max(1, Math.ceil(this.total / this.tamano)); },

        fecha(iso) {
            if (!iso) return '—';
            return new Date(iso).toLocaleString('es-AR', {
                day: '2-digit', month: '2-digit', year: 'numeric',
                hour: '2-digit', minute: '2-digit',
            });
        },

        etiquetaTipo(tipo) {
            return {
                comun: 'Común',
                promocion: 'Promoción',
                falla: 'Por falla',
                gift_card_fisica: 'Gift card física',
                gift_card_virtual: 'Gift card virtual',
                gift_card_plataforma: 'Gift card de plataforma',
            }[tipo] || tipo;
        },

        /* "Venta origen": los tickets, o la gift card en un canje. Un cambio
           común con el código de un canje muestra ese código (es un ticket). */
        origenTexto(c) {
            if (c.valor_gift_card) {
                const de = c.plataforma_nombre ? ` (${c.plataforma_nombre})` : '';
                return `Canje de gift card${de}`;
            }
            return c.origenes.map((o) => o.codigo).join(', ') || '—';
        },

        etiquetaEstado(estado) {
            return { pendiente: 'Sin realizar', confirmado: 'Confirmado', cancelado: 'Cancelado' }[estado] || estado;
        },

        colorEstado(estado) {
            if (estado === 'confirmado') return 'text-success';
            if (estado === 'cancelado')  return 'text-danger';
            return 'text-warning';
        },

        async cargar() {
            this.cargando = true;
            try {
                const params = new URLSearchParams({ pagina: this.pagina, tamano: this.tamano });
                if (this.filtros.tipo)   params.set('tipo', this.filtros.tipo);
                if (this.filtros.estado) params.set('estado', this.filtros.estado);

                const resp = await fetch(`${URL_CAMBIOS}?${params}`, { credentials: 'same-origin' });
                if (!resp.ok) throw new Error('No se pudo cargar el historial');
                const datos = await resp.json();
                this.cambios = datos.resultados;
                this.total   = datos.total;
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        buscar() { this.pagina = 1; this.cargar(); },
        irA(p)   { if (p >= 1 && p <= this.paginas) { this.pagina = p; this.cargar(); } },

        limpiar() { this.filtros = { tipo: '', estado: '' }; this.buscar(); },

        async abrirDetalle(c) {
            this.detalle = { abierto: true, cambio: null };
            try {
                const resp = await fetch(`${URL_CAMBIOS}/${c.id}`, { credentials: 'same-origin' });
                if (!resp.ok) throw new Error('No se pudo cargar el cambio');
                this.detalle.cambio = await resp.json();
            } catch (e) {
                window.toast(e.message, 'error');
                this.detalle.abierto = false;
            }
        },
    };
}


// ── Wizard de nuevo cambio ───────────────────────────────────────────────────

function nuevoCambio(codigoInicial = '') {
    return {
        pasos: ['Iniciar', 'Ítems devueltos', 'Ítems nuevos', 'Confirmar', 'Listo'],
        paso: 0,
        enviando: false,
        cambioId: null,
        avisos: [],

        form: {
            tipo: 'comun',
            // El código que se está tipeando; los ya cargados van en `codigos`.
            codigo_cambio: codigoInicial || '',
            codigos: [],
            autorizador_id: null,
            punto_de_venta_id: null,
            // Canjes de gift card
            codigo_gift_card: '',
            clave: '',
            plataforma_id: null,
            monto_consumido: null,
        },
        opciones: { virtual: true, fisica: { habilitada: false, valor: null },
                    plataforma: { habilitada: false, plataformas: [] } },

        get usaTickets() {
            return ['comun', 'promocion'].includes(this.form.tipo);
        },
        get esCanje() {
            return this.form.tipo.startsWith('gift_card');
        },
        // Los tickets del cambio ya iniciado ({codigo, ...}), y el campo
        // para sumar otro desde "Ítems devueltos".
        origenes: [],
        otroCodigo: '',

        // Buscar, "Ver más" y la fila de resultados: compartidos (app.js).
        ...window.busquedaProductosCambio(),

        itemsDevueltos: [],
        itemsNuevos:    [],
        diferencia:     {},
        confirmacion:   { medio_pago_id: null, notas: '' },
        // Modal "¿Agregar sin stock?" (`window.confirmacionSinStock`). No se
        // llama `confirmacion` porque ese nombre ya es el del medio de pago.
        sinStock:       { abierta: false, titulo: '', mensaje: '', advertencia: '', accion: () => {} },
        resultado:      {},
        // "Se cortó internet. Estamos viendo si el cambio quedó hecho…"
        verificando:    false,

        medios: [],
        autorizadores: [],

        pesos: (v) => window.pesos(v),

        get totalDevuelto() {
            return this.itemsDevueltos.reduce((s, i) => s + parseFloat(i.precio_reconocido || 0), 0);
        },
        get totalNuevo() {
            return this.itemsNuevos.reduce((s, i) => s + parseFloat(i.precio_actual || 0), 0);
        },

        async init() {
            // Cargar autorizadores para el cambio por falla
            try {
                const resp = await fetch(URL_AUTORIZADORES, { credentials: 'same-origin' });
                if (resp.ok) this.autorizadores = await resp.json();
            } catch (_) { /* no bloquea */ }
            try {
                this.opciones = await window.pedir(`${URL_CAMBIOS}/opciones-gift-card`);
            } catch (_) { /* solo la virtual */ }
        },

        // ── Paso 0: iniciar cambio ──────────────────────────────────────────

        /* Consulta el ticket (valida el código en el momento) y despacha el
           popup informativo de cambios anteriores y plazo: si hay algo que
           avisar lo decide el macro `modal_historial_cambio`. */
        async consultarTicket(codigo) {
            const params = new URLSearchParams({ codigo });
            const ticket = await window.pedir(`${URL_CAMBIOS}/ticket?${params}`);
            window.dispatchEvent(new CustomEvent('historial-ticket', { detail: { codigo, ...ticket } }));
            return ticket;
        },

        /* Suma el código tipeado a la lista: el cliente puede traer varios
           tickets y lo devuelto de todos suma. Devuelve si quedó cargado. */
        async agregarCodigo() {
            const codigo = this.form.codigo_cambio.trim().toUpperCase();
            if (!codigo) return false;
            if (this.form.codigos.includes(codigo)) {
                window.toast(`El ticket ${codigo} ya está cargado`, 'error');
                return false;
            }
            try {
                await this.consultarTicket(codigo);
            } catch (e) {
                window.toast(e.message, 'error');
                return false;
            }
            this.form.codigos = [...this.form.codigos, codigo];
            this.form.codigo_cambio = '';
            return true;
        },

        /* "Seguir con …" del popup de historial: el código nuevo que dio un
           cambio anterior. Si el ticket consultado ya no tiene nada para
           devolver, se saca de la lista: se sigue con el nuevo. */
        async seguirConCodigo({ codigo, desde, agotado }) {
            if (this.cambioId) {
                this.otroCodigo = codigo;
                await this.agregarOrigen();
                return;
            }
            if (agotado) this.quitarCodigo(desde);
            this.form.codigo_cambio = codigo;
            await this.agregarCodigo();
        },

        quitarCodigo(codigo) {
            this.form.codigos = this.form.codigos.filter((c) => c !== codigo);
        },

        /* Otro ticket para el cambio ya iniciado (paso "Ítems devueltos"). */
        async agregarOrigen() {
            const codigo = this.otroCodigo.trim().toUpperCase();
            if (!codigo) return;
            try {
                await this.consultarTicket(codigo);
                const cambio = await window.pedir(`${URL_CAMBIOS}/${this.cambioId}/origenes`, {
                    method: 'POST',
                    body: JSON.stringify({ codigo_cambio: codigo }),
                });
                this.origenes = cambio.origenes;
                this.otroCodigo = '';
                window.toast(`Ticket ${codigo} agregado al cambio`, 'exito');
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        async iniciar() {
            if (!this.form.punto_de_venta_id) {
                window.toast('Completá el local donde se hace el cambio', 'error');
                return;
            }
            // Lo que quedó tipeado sin tocar "Agregar" también cuenta.
            if (this.usaTickets && this.form.codigo_cambio.trim() && !(await this.agregarCodigo())) return;
            if (this.usaTickets && !this.form.codigos.length) {
                window.toast('Ingresá el código de cambio del ticket', 'error');
                return;
            }

            this.enviando = true;
            try {
                const body = {
                    tipo: this.form.tipo,
                    punto_de_venta_id: this.form.punto_de_venta_id,
                    codigos_cambio: this.usaTickets ? this.form.codigos : [],
                    autorizador_id: this.form.tipo === 'falla' ? this.form.autorizador_id : null,
                };
                if (this.form.tipo === 'gift_card_virtual') {
                    body.codigo_gift_card = this.form.codigo_gift_card;
                    body.clave = this.form.clave;
                } else if (this.form.tipo === 'gift_card_plataforma') {
                    body.plataforma_id = this.form.plataforma_id;
                    body.monto_consumido = this.form.monto_consumido;
                }

                const resp = await fetch(URL_CAMBIOS, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: JSON.stringify(body),
                });

                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    if (this.form.tipo === 'gift_card_virtual') this.form.clave = '';
                    throw new Error(window.mensajeDeError(err, 'No se pudo iniciar el cambio'));
                }

                const cambio = await resp.json();
                this.cambioId = cambio.id;
                this.origenes = cambio.origenes;

                // Leer avisos del header X-Avisos si los hay
                const hdr = resp.headers.get('X-Avisos');
                if (hdr) {
                    try { this.avisos = JSON.parse(hdr); } catch (_) {}
                }

                // Un canje no devuelve productos: directo a los nuevos.
                this.paso = this.esCanje ? 2 : 1;
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.enviando = false;
            }
        },

        // ── Pasos 1 y 2: buscar producto ────────────────────────────────────

        // `buscar()` y `verMas()` vienen de `busquedaProductosCambio`: la
        // misma búsqueda para lo que devuelve y lo que se lleva.

        // ── Paso 1: agregar ítem devuelto ───────────────────────────────────

        async agregarDevuelto(variante) {
            if (!this.cambioId) return;
            this.enviando = true;
            try {
                const body = { variante_id: variante.variante_id, venta_item_id: null };
                const resp = await fetch(`${URL_CAMBIOS}/${this.cambioId}/items-devueltos`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: JSON.stringify(body),
                });
                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(err, 'No se pudo agregar el ítem'));
                }
                const item = await resp.json();
                this.itemsDevueltos.push(item);
                this.limpiarBusqueda();
                this.$nextTick(() => this.$refs.inputDevuelto?.focus());
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.enviando = false;
            }
        },

        // ── Paso 2: agregar ítem nuevo ──────────────────────────────────────

        /* Igual que el carrito de la venta: con stock agrega directo; sin
           stock en el local, primero pide controlar el código. */
        async agregarNuevoConControl(variante) {
            if (!this.cambioId) return;
            this.enviando = true;
            let faltante;
            try {
                faltante = await window.sinStockEnCambio(this.cambioId, variante.variante_id);
            } catch (e) {
                window.toast(e.message, 'error');
                this.enviando = false;
                return;
            }
            if (!faltante) {
                await this.agregarNuevo(variante);
                return;
            }
            this.enviando = false;
            this.sinStock = window.confirmacionSinStock(
                `${variante.codigo} ${variante.descripcion}\n` + this.pesos(variante.precio),
                () => {
                    this.sinStock.abierta = false;
                    this.agregarNuevo(variante);
                },
            );
        },

        async agregarNuevo(variante) {
            if (!this.cambioId) return;
            this.enviando = true;
            try {
                const body = { variante_id: variante.variante_id };
                const resp = await fetch(`${URL_CAMBIOS}/${this.cambioId}/items-nuevos`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: JSON.stringify(body),
                });
                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(err, 'No se pudo agregar el ítem'));
                }
                const item = await resp.json();
                this.itemsNuevos.push(item);
                // El aviso del backend cuenta las unidades que ya están en el
                // cambio: con 1 en stock, la segunda también avisa.
                if (item.aviso) window.toast(item.aviso, 'error');
                this.limpiarBusqueda();
                this.$nextTick(() => this.$refs.inputNuevo?.focus());
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.enviando = false;
            }
        },

        // ── Pasos 1 y 2: quitar un producto cargado por error ───────────────

        async quitar(destino, item) {
            const ruta = destino === 'devuelto' ? 'items-devueltos' : 'items-nuevos';
            this.enviando = true;
            try {
                await window.pedir(`${URL_CAMBIOS}/${this.cambioId}/${ruta}/${item.id}`, {
                    method: 'DELETE',
                });
                if (destino === 'devuelto') {
                    this.itemsDevueltos = this.itemsDevueltos.filter(i => i.id !== item.id);
                } else {
                    this.itemsNuevos = this.itemsNuevos.filter(i => i.id !== item.id);
                }
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.enviando = false;
            }
        },

        // ── Paso 3: calcular diferencia ─────────────────────────────────────

        async calcularDiferencia() {
            if (!this.cambioId) return;
            this.enviando = true;
            try {
                const resp = await fetch(`${URL_CAMBIOS}/${this.cambioId}/diferencia`, {
                    credentials: 'same-origin',
                });
                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(err, 'No se pudo calcular la diferencia'));
                }
                this.diferencia = await resp.json();

                // Los medios para pagar la diferencia los da el propio
                // cambio (permiso de Ventas): el catálogo de Configuración
                // no lo ve cualquiera, y el combo quedaba vacío sin avisar.
                const respMedios = await fetch(`${URL_CAMBIOS}/${this.cambioId}/medios-de-pago`, {
                    credentials: 'same-origin',
                });
                if (!respMedios.ok) {
                    const err = await respMedios.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(err, 'No se pudieron cargar los medios de pago'));
                }
                this.medios = await respMedios.json();
                this.paso = 3;
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.enviando = false;
            }
        },

        // ── Confirmar ────────────────────────────────────────────────────────

        async confirmar() {
            if (!this.cambioId) return;

            const difPositiva = parseFloat(this.diferencia.diferencia || 0) > 0;
            if (difPositiva && !this.confirmacion.medio_pago_id) {
                window.toast('Elegí el medio de pago para la diferencia', 'error');
                return;
            }

            this.enviando = true;
            const body = {
                medio_pago_diferencia_id: difPositiva ? this.confirmacion.medio_pago_id : null,
                plan_cuotas_diferencia_id: difPositiva
                    ? window.planEnUnPago(this.medios, this.confirmacion.medio_pago_id)
                    : null,
                notas: this.confirmacion.notas || null,
            };
            // Si se corta internet en el medio, se pregunta en qué quedó
            // antes de mostrar un error (ver app.js).
            const r = await window.confirmarSinPerderElResultado({
                enviar: () => window.pedir(`${URL_CAMBIOS}/${this.cambioId}/confirmar`, {
                    method: 'POST',
                    body: JSON.stringify(body),
                }),
                consultar: () => window.pedir(`${URL_CAMBIOS}/${this.cambioId}`),
                quedoHecho: (c) => c.estado === 'confirmado',
                alCortarse: (si) => { this.verificando = si; },
            });
            this.enviando = false;
            if (r.hecho) {
                this.resultado = r.dato;
                this.paso = 4;
                window.toast(r.recuperado ? 'El cambio quedó confirmado' : 'Cambio confirmado correctamente', 'exito');
                return;
            }
            window.toast(window.mensajeSiNoQuedoHecho(r, 'el cambio', 'Confirmar'), 'error', 8000);
        },
    };
}
