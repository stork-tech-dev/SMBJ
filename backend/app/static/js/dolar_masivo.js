/* ==========================================================================
   Cambio masivo del dólar: modo manual (valor/porcentaje) con preview, e
   importación por Excel. El preview y el resultado los calcula el backend,
   para no repetir el redondeo del lado del cliente (Principio 1).
   ========================================================================== */

function dolarMasivo() {
    return {
        proveedores: [],
        modalidad: 'valor',
        valor: '',
        seleccion: [],
        todos: true,
        preview: [],
        // Lo que el backend rechazó en la vista previa (0, negativo, -100%).
        errorPreview: '',
        aplicando: false,

        // Diálogo de confirmación (components/modal_confirmacion).
        confirmacion: { abierta: false, titulo: '', mensaje: '', accion: () => {} },

        archivo: null,
        errores: [],
        importando: false,

        // Historial de cambios masivos (al pie), paginado en el backend.
        historial: [],
        pagina: 1,
        total: 0,
        tamano: 10,

        // Delega en el helper global: estaba copiado acá y en la otra
        // pantalla, y las dos copias tenían que cambiar juntas.
        formatearDolar: window.formatearDolar,
        fechaDia: (iso) => window.fechaDia(iso),
        textoVariacion: window.textoVariacionDolar,

        // Los que cambian y los que ya tienen ese valor (quedan afuera).
        cambian() { return this.preview.filter((r) => !r.sin_cambio); },
        sinCambio() { return this.preview.filter((r) => r.sin_cambio); },

        // "Quedan afuera (ya tienen ese valor): A, B" en la vista previa y
        // "Quedaron afuera (ya tenían ese valor): A, B" después de aplicar.
        textoAfuera(filas, yaPaso = false) {
            return (yaPaso ? 'Quedaron afuera (ya tenían ese valor): '
                           : 'Quedan afuera (ya tienen ese valor): ')
                + filas.map((r) => r.nombre).join(', ');
        },

        async cargar() {
            const [resp] = await Promise.all([
                fetch('/api/v1/proveedores?estado=activo', { credentials: 'same-origin' }),
                this.cargarHistorial(),
            ]);
            if (resp.ok) this.proveedores = await resp.json();
        },

        async cargarHistorial() {
            const params = new URLSearchParams({ pagina: this.pagina, tamano: this.tamano });
            const resp = await fetch(`/api/v1/proveedores/dolar/masivo/historial?${params}`, {
                credentials: 'same-origin',
            });
            if (!resp.ok) return;
            const datos = await resp.json();
            this.historial = datos.resultados;
            this.total = datos.total;
        },

        // "Valor fijo $ 1.500,00" o "Porcentaje +10%": lo que se aplicó.
        textoCambio(c) {
            if (c.modalidad === 'valor') return 'Valor fijo $ ' + this.formatearDolar(c.valor);
            const n = Number(c.valor);
            return 'Porcentaje ' + (n > 0 ? '+' : '') + n.toLocaleString('es-AR') + '%';
        },

        // ids seleccionados, o null si es "todos".
        _ids() {
            return this.todos ? null : this.seleccion.map(Number);
        },

        async calcularPreview() {
            this.errorPreview = '';
            if (this.valor === '' || (!this.todos && !this.seleccion.length)) {
                this.preview = [];
                return;
            }
            try {
                this.preview = await window.pedir('/api/v1/proveedores/dolar/masivo/preview', {
                    method: 'POST',
                    body: JSON.stringify({ proveedor_ids: this._ids(), modalidad: this.modalidad, valor: this.valor }),
                });
            } catch (e) {
                // El rechazo del backend se muestra debajo del campo, no se
                // traga en silencio: "El dólar tiene que ser mayor a 0".
                this.preview = [];
                this.errorPreview = e.status ? e.message : '';
            }
        },

        /** Cartel del 409 `salto_dolar` (masivo o Excel): reintenta con `confirmar_salto`. */
        _confirmarSaltos(saltos, reintentar) {
            this.confirmacion = {
                abierta: true,
                titulo: 'El dólar cambia más de un 30%',
                mensaje: 'Revisá que no sea un error de tipeo:\n\n' + window.textoSaltosDolar(saltos),
                accion: () => reintentar(),
            };
        },

        /**
         * Pide confirmación antes de aplicar el cambio masivo.
         *
         * Antes usaba el `confirm()` del navegador. Además de verse como un
         * cartel de Chrome, el mensaje no decía lo importante: esto recalcula
         * el precio de venta de TODOS los productos de esos proveedores.
         */
        confirmarAplicar() {
            const n = this.cambian().length;
            // Los que cambian más de un 30%, con su valor anterior y el nuevo:
            // la confirmación es la misma y la API recibe `confirmar_salto`.
            const saltos = this.preview.filter((r) => r.salto_grande).map((r) => ({
                nombre: r.nombre, valor_anterior: r.valor_actual,
                valor_nuevo: r.valor_nuevo, variacion: r.variacion,
            }));
            let mensaje = `¿Aplicar el cambio a ${n} proveedor${n === 1 ? '' : 'es'}? `
                + 'Se recalcula el precio de venta de todos sus productos. '
                + 'Queda auditado y el valor anterior se puede consultar en el historial.';
            if (saltos.length) {
                mensaje += '\n\nCambian más de un 30%:\n' + window.textoSaltosDolar(saltos);
            }
            this.confirmacion = {
                abierta: true,
                titulo: saltos.length ? 'El dólar cambia más de un 30%' : 'Aplicar cambio de dólar',
                mensaje,
                accion: () => this.aplicar(saltos.length > 0),
            };
        },

        async aplicar(confirmar = false) {
            this.confirmacion.abierta = false;
            this.aplicando = true;
            try {
                const r = await window.pedir('/api/v1/proveedores/dolar/masivo', {
                    method: 'POST',
                    body: JSON.stringify({
                        proveedor_ids: this._ids(), modalidad: this.modalidad, valor: this.valor,
                        confirmar_salto: confirmar,
                    }),
                });
                const aplicados = r.filter((f) => !f.sin_cambio).length;
                const afuera = r.filter((f) => f.sin_cambio);
                let mensaje = `Dólar actualizado en ${aplicados} proveedor${aplicados === 1 ? '' : 'es'}`;
                if (afuera.length) mensaje += ' · ' + this.textoAfuera(afuera, true);
                window.toast(mensaje, 'exito', afuera.length ? 8000 : undefined);
                this.valor = '';
                this.preview = [];
                // A la primera página: ahí aparece el cambio recién hecho.
                this.pagina = 1;
                this.cargar();
            } catch (e) {
                // Algo cambió desde la vista previa y ahora hay un salto que
                // no se confirmó: se muestra y se reintenta confirmado.
                if (e.detalle?.codigo === 'salto_dolar') {
                    this._confirmarSaltos(e.detalle.saltos, () => this.aplicar(true));
                } else {
                    window.toast(e.message, 'error');
                }
            } finally {
                this.aplicando = false;
            }
        },

        /* --- Excel --- */

        tomarArchivo(file) {
            this.errores = [];
            this.archivo = file || null;
        },

        async importar(confirmar = false) {
            this.confirmacion.abierta = false;
            this.importando = true;
            this.errores = [];
            try {
                const fd = new FormData();
                fd.append('archivo', this.archivo);
                // Filas que cambian más de un 30%, ya confirmadas en el cartel.
                if (confirmar) fd.append('confirmar_salto', 'true');
                const r = await window.pedir('/api/v1/proveedores/dolar/importar', {
                    method: 'POST', body: fd,
                });
                if (r.errores.length) {
                    this.errores = r.errores;
                    window.toast(`${r.errores.length} error(es): no se aplicó ningún cambio`, 'error');
                } else {
                    // Las filas cuyo valor ya era el mismo se saltean, y hay
                    // que decirlo: si no, subir 10 filas y leer "2 aplicados"
                    // parece que 8 se perdieron.
                    let mensaje = `Importación aplicada: ${r.aplicados} proveedor(es)`;
                    if (r.sin_cambios) {
                        mensaje += ` · ${r.sin_cambios} sin cambios (mismo valor)`;
                    }
                    window.toast(mensaje, 'exito', 6000);
                    this.archivo = null;
                    this.cargar();
                }
            } catch (e) {
                if (e.detalle?.codigo === 'salto_dolar') {
                    this._confirmarSaltos(e.detalle.saltos, () => this.importar(true));
                } else {
                    window.toast(e.message || 'No se pudo procesar el archivo', 'error');
                }
            } finally {
                this.importando = false;
            }
        },
    };
}
