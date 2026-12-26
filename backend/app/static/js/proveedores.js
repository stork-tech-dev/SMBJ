/* ==========================================================================
   ABM de proveedores.

   Estado local; datos siempre desde /api/v1/proveedores. Filtrado,
   validaciones y reglas de negocio en el backend (Principios 1 y 5).
   ========================================================================== */

function abmProveedores() {
    return {
        proveedores: [],
        cargando: false,
        // Paginación en pantalla: la API devuelve la lista filtrada entera
        // (tabla chica, y la usan también los desplegables de otras
        // pantallas), así que acá solo se corta lo que se muestra. El
        // filtrado sigue siendo del backend (Principio 5).
        pagina: 1,
        tamano: 25,
        // El estado arranca en 'activo': la pantalla del día a día muestra solo
        // los proveedores operativos. Acá el filtro es un select y no el switch
        // "Solo activos" de los otros listados, porque hay TRES estados
        // (activo, desactivado, inhabilitado) y un sí/no no los distingue.
        filtros: {
            nombre: '', provincia: '', pais: '', estado: 'activo',
            dolar_desde: '', dolar_hasta: '',
        },

        // El cambio de dólar y su historial viven en el FORMULARIO, no en la
        // ficha: la ficha es de consulta y muestra el valor actual sin más.
        form: {
            abierto: false, guardando: false, id: null,
            nombre: '', pais: '', telefono: '', email: '', provincia: '', notas: '',
            dolar_actual: '',
            historial: [], nuevoDolar: '', guardandoDolar: false,
        },

        ficha: { abierta: false, proveedor: null },

        baja: { abierta: false, proveedor: null, estado: 'desactivado', advertencia: '', procesando: false },

        // El dólar cambia más de un 30%: confirmar con el valor anterior y el nuevo.
        confirmacionDolar: { abierta: false, titulo: '', mensaje: '', accion: () => {} },

        /* --- Presentación --- */

        // Delega en el helper global: estaba copiado acá y en la otra
        // pantalla, y las dos copias tenían que cambiar juntas.
        formatearDolar: window.formatearDolar,

        // El historial del dólar muestra solo el día, sin la hora.
        fechaDia: (iso) => window.fechaDia(iso),

        etiquetaEstado(e) {
            return { activo: 'Activo', desactivado: 'Desactivado', inhabilitado: 'Inhabilitado' }[e] || e;
        },

        colorEstado(e) {
            return e === 'activo' ? 'text-success' : (e === 'inhabilitado' ? 'text-danger' : 'text-texto-muted');
        },

        etiquetaOrigen(o) {
            return {
                manual: 'Manual', masivo_valor: 'Masivo (valor)',
                masivo_porcentaje: 'Masivo (%)', importacion_excel: 'Excel',
            }[o] || o;
        },

        /* --- Listado --- */

        get paginaActual() {
            const desde = (this.pagina - 1) * this.tamano;
            return this.proveedores.slice(desde, desde + this.tamano);
        },

        // Un filtro nuevo vuelve a la primera página; recargar después de
        // editar o dar de baja se queda donde estaba.
        buscar() {
            this.pagina = 1;
            this.cargar();
        },

        async cargar() {
            this.cargando = true;
            try {
                const params = new URLSearchParams();
                for (const [k, v] of Object.entries(this.filtros)) {
                    if (v !== '' && v !== null) params.set(k, v);
                }
                const resp = await fetch('/api/v1/proveedores?' + params, { credentials: 'same-origin' });
                if (!resp.ok) throw new Error('No se pudo cargar el listado');
                this.proveedores = await resp.json();
                // Si la lista se achicó (una baja con el filtro "activo"), la
                // página actual puede haber quedado vacía.
                const ultima = Math.max(1, Math.ceil(this.proveedores.length / this.tamano));
                if (this.pagina > ultima) this.pagina = ultima;
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        limpiar() {
            this.filtros = {
                nombre: '', provincia: '', pais: '', estado: 'activo',
                dolar_desde: '', dolar_hasta: '',
            };
            this.buscar();
        },

        /* --- Alta / edición --- */

        abrirAlta() {
            this.form = {
                abierto: true, guardando: false, id: null,
                nombre: '', pais: '', telefono: '', email: '', provincia: '', notas: '',
                dolar_actual: '',
                historial: [], nuevoDolar: '', guardandoDolar: false,
            };
        },

        async abrirEdicion(p) {
            this.form = {
                abierto: true, guardando: false, id: p.id,
                nombre: p.nombre, pais: p.pais || '', telefono: p.telefono || '',
                email: p.email || '', provincia: p.provincia || '', notas: p.notas || '',
                dolar_actual: p.dolar_actual,
                historial: [], nuevoDolar: '', guardandoDolar: false,
            };
            await this.cargarHistorial(p.id);
        },

        async guardar() {
            this.form.guardando = true;
            try {
                const alta = !this.form.id;
                const cuerpo = {
                    nombre: this.form.nombre,
                    pais: this.form.pais || null,
                    telefono: this.form.telefono || null,
                    email: this.form.email || null,
                    provincia: this.form.provincia || null,
                    notas: this.form.notas || null,
                };
                if (alta) cuerpo.dolar_actual = this.form.dolar_actual;

                const resp = await fetch(
                    alta ? '/api/v1/proveedores' : '/api/v1/proveedores/' + this.form.id,
                    {
                        method: alta ? 'POST' : 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        credentials: 'same-origin',
                        body: JSON.stringify(cuerpo),
                    }
                );
                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(err, 'No se pudo guardar'));
                }
                this.form.abierto = false;
                window.toast(alta ? 'Proveedor creado' : 'Proveedor actualizado', 'exito');
                this.cargar();
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.form.guardando = false;
            }
        },

        /* --- Ficha: solo consulta --- */

        abrirFicha(p) {
            this.ficha = { abierta: true, proveedor: p };
        },

        /* --- Dólar e historial: dentro de la edición --- */

        async cargarHistorial(id) {
            const resp = await fetch(`/api/v1/proveedores/${id}/dolar/historial`, { credentials: 'same-origin' });
            if (resp.ok) this.form.historial = await resp.json();
        },

        /**
         * Si cambia más de un 30%, la API responde 409 `salto_dolar` sin
         * aplicar nada: se muestran el valor anterior y el nuevo y, al
         * confirmar, se repite con `confirmar_salto`.
         */
        async cambiarDolar(confirmar = false) {
            this.confirmacionDolar.abierta = false;
            this.form.guardandoDolar = true;
            try {
                const actualizado = await window.pedir(`/api/v1/proveedores/${this.form.id}/dolar`, {
                    method: 'PATCH',
                    body: JSON.stringify({ valor_nuevo: this.form.nuevoDolar, confirmar_salto: confirmar }),
                });
                this.form.dolar_actual = actualizado.dolar_actual;
                this.form.nuevoDolar = '';
                await this.cargarHistorial(this.form.id);
                window.toast('Dólar actualizado', 'exito');
                // Recarga la tabla: el cambio de dólar recalcula los precios
                // de todos los productos del proveedor.
                this.cargar();
            } catch (e) {
                if (e.detalle?.codigo === 'salto_dolar') {
                    this.confirmacionDolar = {
                        abierta: true,
                        titulo: 'El dólar cambia más de un 30%',
                        mensaje: window.textoSaltosDolar(e.detalle.saltos)
                            + '\n\nRevisá que no sea un error de tipeo: se recalcula el precio '
                            + 'de todos sus productos.',
                        accion: () => this.cambiarDolar(true),
                    };
                } else {
                    window.toast(e.message, 'error');
                }
            } finally {
                this.form.guardandoDolar = false;
            }
        },

        /* --- Baja / reactivación --- */

        abrirBaja(p) {
            this.baja = { abierta: true, proveedor: p, estado: 'desactivado', advertencia: '', procesando: false };
        },

        async confirmarBaja() {
            this.baja.procesando = true;
            try {
                // Si ya hubo advertencia de productos activos, se confirma la baja igual.
                const resp = await this._patchEstado(
                    this.baja.proveedor.id, this.baja.estado, !!this.baja.advertencia
                );
                if (resp.status === 409) {
                    // Productos activos: mostrar la advertencia y esperar 2da confirmación.
                    const err = await resp.json();
                    this.baja.advertencia = window.mensajeDeError(err, 'Este proveedor tiene productos activos');
                    return;
                }
                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(err, 'No se pudo dar de baja'));
                }
                this.baja.abierta = false;
                window.toast('Proveedor dado de baja', 'exito');
                this.cargar();
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.baja.procesando = false;
            }
        },

        async reactivar(p) {
            const resp = await this._patchEstado(p.id, 'activo', false);
            if (!resp.ok) {
                const err = await resp.json().catch(() => ({}));
                window.toast(window.mensajeDeError(err, 'No se pudo reactivar'), 'error');
                return;
            }
            window.toast('Proveedor reactivado', 'exito');
            this.cargar();
        },

        _patchEstado(id, estado, confirmar) {
            return fetch(`/api/v1/proveedores/${id}/estado`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'same-origin',
                body: JSON.stringify({ estado, confirmar_con_productos: confirmar }),
            });
        },
    };
}
