/* ==========================================================================
   Pantalla de stock.

   Cada fila es una VARIANTE EN UNA UBICACIÓN: el mismo código en dos locales
   son dos filas, porque son dos hechos distintos. No hay "stock global".

   La cantidad NUNCA se edita desde acá. Lo único que se toca a mano son los
   mínimos de reposición; para que el número cambie hay que registrar un
   movimiento —un ingreso, una baja, un remito o un ajuste de auditoría—, que
   es lo que deja el rastro de por qué cambió.

   El filtrado y el aislamiento por dispositivo son del backend (Principio 5):
   un vendedor recibe solo las filas de su local sin que esta pantalla haga
   nada especial.
   ========================================================================== */

/** Valor de un input numérico para la API: null si quedó vacío. */
function numeroOVacio(valor) {
    return valor === '' || valor === null || valor === undefined ? null : Number(valor);
}

function abmStock({ puntoFijo = null } = {}) {
    return {
        filas: [],
        total: 0,
        pagina: 1,
        tamano: 10,
        cargando: false,

        // Catálogos de los desplegables.
        puntos: [],
        categorias: [],
        proveedores: [],
        motivos: [],

        // La ubicación a la que está limitado este equipo, o null si ve
        // todas. La resuelve el servidor al renderizar la página: pedirla por
        // API obligaría a dibujar la pantalla entera y vaciarla después.
        puntoFijo,

        filtros: {
            busqueda: '', punto_de_venta_id: '', categoria_id: '', proveedor_id: '',
            // String y no booleano para que entre sin cambios en el bucle que
            // arma los query params, igual que en los otros listados.
            solo_bajo_minimo: '',
        },

        minimos: {
            abierto: false, guardando: false, variante_id: null,
            punto_de_venta_id: null, codigo: '', tipo: '', ubicacion: '',
            cargando: false, pedido: null, locales_distintos: false,
            stock_minimo_cd: '', stock_minimo_online: '', stock_minimo_local: '',
            // Sí = el mínimo de local va a todos los locales (como siempre);
            // No = solo al local de la fila desde la que se abrió.
            todos_los_locales: true,
            /**
             * El que rige en esta ubicación, que es lo que decide la alerta.
             * Solo de muestra: la regla de verdad está en el backend
             * (`COLUMNA_MINIMO`); las Ubicaciones Especiales no llevan mínimo.
             */
            aplicable() {
                const porTipo = {
                    cd: this.stock_minimo_cd,
                    online: this.stock_minimo_online,
                    local: this.stock_minimo_local,
                };
                return porTipo[this.tipo] ?? 0;
            },
        },

        baja: {
            abierto: false, guardando: false, variante_id: null,
            punto_de_venta_id: null, codigo: '', ubicacion: '', disponible: 0,
            cantidad: 1, motivo_baja_id: '', notas: '',
        },

        // Camino completo de una categoría, igual que en productos: dos ramas
        // pueden tener hojas con el mismo nombre y el nombre suelto no
        // alcanza para distinguirlas. Implementación compartida en app.js
        // (Principio 2).
        rutaCategoria(categoria) {
            return window.rutaCategoria(this.categorias, categoria);
        },

        /** Las ubicaciones a las que este equipo puede mandar mercadería. */
        puntosDestino() {
            if (!this.puntoFijo) return this.puntos;
            return this.puntos.filter((p) => p.id === this.puntoFijo);
        },

        motivosActivos() {
            return this.motivos.filter((m) => m.activo);
        },

        /* --- Carga --- */

        async cargar() {
            this.cargando = true;
            try {
                const params = new URLSearchParams();
                for (const [clave, valor] of Object.entries(this.filtros)) {
                    if (valor !== '' && valor !== null) params.set(clave, valor);
                }

                params.set('pagina', this.pagina);
                params.set('tamano', this.tamano);
                const resp = await fetch('/api/v1/stock?' + params, {
                    credentials: 'same-origin',
                });
                if (!resp.ok) throw new Error('No se pudo cargar el stock');

                const datos = await resp.json();
                this.filas = datos.resultados;
                this.total = datos.total;
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        async cargarCatalogos() {
            const [puntos, cats, provs, motivos] = await Promise.all([
                fetch('/api/v1/stock/ubicaciones', { credentials: 'same-origin' }),
                fetch('/api/v1/categorias', { credentials: 'same-origin' }),
                fetch('/api/v1/proveedores', { credentials: 'same-origin' }),
                fetch('/api/v1/stock/motivos-baja?activo=true', { credentials: 'same-origin' }),
            ]);
            // Vienen ya acotadas por el dispositivo y solo las activas: para
            // un vendedor la lista trae exactamente su local.
            if (puntos.ok) this.puntos = await puntos.json();
            if (cats.ok) this.categorias = await cats.json();
            if (provs.ok) {
                this.proveedores = (await provs.json()).filter((p) => p.estado === 'activo');
            }
            if (motivos.ok) this.motivos = await motivos.json();
        },

        limpiar() {
            this.filtros = {
                busqueda: '', punto_de_venta_id: '', categoria_id: '', proveedor_id: '',
                solo_bajo_minimo: '',
            };
            this.cargar();
        },

        /* --- Buscar una variante por su código --- */

        /**
         * Resuelve el código tipeado o escaneado a una variante concreta.
         *
         * Usa el mismo buscador del listado de productos, que entiende las
         * tres formas de nombrar un artículo —código de etiqueta con dígito
         * verificador, SKU o descripción—. Solo se toma como identificada si
         * devuelve UNA fila: con varias no hay forma de saber cuál es.
         */
        async buscarVariante(destino) {
            const contexto = this[destino];
            const texto = (contexto.codigo || '').trim();
            contexto.variante = null;
            if (texto.length < 3) return;

            try {
                const params = new URLSearchParams({ busqueda: texto, tamano: 2 });
                const resp = await fetch('/api/v1/productos/variantes?' + params, {
                    credentials: 'same-origin',
                });
                if (!resp.ok) return;

                const datos = await resp.json();
                if (datos.total === 1) contexto.variante = datos.resultados[0];
            } catch {
                // Silencioso: es una ayuda para completar el formulario y no
                // puede trabar la carga.
            }
        },

        /* --- Mínimos --- */

        /**
         * Abre el modal y pide los mínimos VIGENTES a la API: los que muestra
         * el listado en cada ubicación. No se leen de la fila clickeada —cada
         * fila guarda las tres columnas pero solo rige la de su tipo, y las
         * otras tienen valores viejos—.
         */
        async abrirMinimos(fila) {
            const pedido = Symbol();   // descarta la respuesta de un clic anterior
            this.minimos = {
                ...this.minimos,
                abierto: true,
                cargando: true,
                guardando: false,
                pedido,
                variante_id: fila.variante.id,
                punto_de_venta_id: fila.punto_de_venta.id,
                codigo: fila.variante.codigo_completo + fila.variante.verificador,
                tipo: fila.punto_de_venta.tipo,
                ubicacion: fila.punto_de_venta.nombre,
                stock_minimo_cd: '',
                stock_minimo_online: '',
                stock_minimo_local: '',
                locales_distintos: false,
                todos_los_locales: true,
            };
            try {
                const params = new URLSearchParams({ punto_de_venta_id: fila.punto_de_venta.id });
                const resp = await fetch(
                    `/api/v1/stock/minimos/${fila.variante.id}?` + params,
                    { credentials: 'same-origin' }
                );
                if (!resp.ok) throw new Error('No se pudieron leer los mínimos');
                const datos = await resp.json();
                if (this.minimos.pedido !== pedido) return;
                this.minimos.stock_minimo_cd = datos.stock_minimo_cd ?? '';
                this.minimos.stock_minimo_online = datos.stock_minimo_online ?? '';
                this.minimos.stock_minimo_local = datos.stock_minimo_local ?? '';
                this.minimos.locales_distintos = datos.locales_distintos;
            } catch (e) {
                window.toast(e.message, 'error');
                this.minimos.abierto = false;
            } finally {
                if (this.minimos.pedido === pedido) this.minimos.cargando = false;
            }
        },

        async guardarMinimos() {
            const m = this.minimos;
            m.guardando = true;
            try {
                const resp = await fetch(
                    `/api/v1/stock/minimos/${m.variante_id}`,
                    {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        credentials: 'same-origin',
                        body: JSON.stringify({
                            // Vacío = no tocar (la API ignora los null).
                            stock_minimo_cd: numeroOVacio(m.stock_minimo_cd),
                            stock_minimo_online: numeroOVacio(m.stock_minimo_online),
                            stock_minimo_local: numeroOVacio(m.stock_minimo_local),
                            aplica_a_todos_los_locales: m.tipo !== 'local' || m.todos_los_locales,
                            punto_de_venta_id: m.punto_de_venta_id,
                        }),
                    }
                );
                if (!resp.ok) {
                    const error = await resp.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(error, 'No se pudieron guardar los mínimos'));
                }
                window.toast('Mínimos actualizados', 'exito');
                m.abierto = false;
                this.cargar();
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                m.guardando = false;
            }
        },

        /* --- Bajas --- */

        abrirBaja(fila) {
            this.baja = {
                abierto: true, guardando: false,
                variante_id: fila.variante.id,
                punto_de_venta_id: fila.punto_de_venta.id,
                codigo: fila.variante.codigo_completo + fila.variante.verificador,
                ubicacion: fila.punto_de_venta.nombre,
                disponible: fila.cantidad,
                cantidad: 1, motivo_baja_id: '', notas: '',
            };
        },

        async guardarBaja() {
            const b = this.baja;
            b.guardando = true;
            try {
                const resp = await fetch('/api/v1/stock/bajas', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: JSON.stringify({
                        variante_id: b.variante_id,
                        punto_de_venta_id: b.punto_de_venta_id,
                        cantidad: Number(b.cantidad),
                        motivo_baja_id: Number(b.motivo_baja_id),
                        notas: b.notas || null,
                    }),
                });
                if (!resp.ok) {
                    const error = await resp.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(error, 'No se pudo registrar la baja'));
                }
                window.toast(`Se dieron de baja ${b.cantidad} unidades`, 'exito');
                b.abierto = false;
                this.cargar();
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                b.guardando = false;
            }
        },
    };
}
