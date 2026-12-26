/* ==========================================================================
   ABM de puntos de venta.
   ========================================================================== */

function abmPuntos() {
    return {
        puntos: [],
        cargando: false,
        filtros: { nombre: '', tipo: '', activo: 'true' },
        form: { abierto: false, guardando: false, id: null, nombre: '', tipo: 'local', codigo: '' },
        // Mismo diálogo que el resto del sistema (components/modal_confirmacion).
        // `advertencia` es propia de acá: el backend responde 409 cuando el
        // punto tiene dispositivos activos, y recién ahí se ofrece insistir.
        baja: { abierta: false, punto: null, titulo: '', mensaje: '', advertencia: '' },

        etiquetaTipo(t) {
            return {
                cd: 'Centro de Distribución', local: 'Local', online: 'Online',
                especial: 'Ubicación Especial',
            }[t] || t;
        },
        badgeTipo(t) {
            return {
                cd: 'bg-primary/15 text-primary',
                local: 'bg-accent text-white',
                online: 'bg-success/15 text-success',
                especial: 'bg-danger/15 text-danger',
            }[t] || 'bg-surface-alt text-texto-muted';
        },

        async cargar() {
            this.cargando = true;
            try {
                const params = new URLSearchParams();
                for (const [k, v] of Object.entries(this.filtros)) if (v !== '') params.set(k, v);
                const resp = await fetch('/api/v1/puntos-de-venta?' + params, { credentials: 'same-origin' });
                if (!resp.ok) throw new Error('No se pudo cargar el listado');
                this.puntos = await resp.json();
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        limpiar() {
            this.filtros = { nombre: '', tipo: '', activo: 'true' };
            this.cargar();
        },

        abrirAlta() {
            this.form = { abierto: true, guardando: false, id: null, nombre: '', tipo: 'local', codigo: '' };
        },
        abrirEdicion(p) {
            this.form = {
                abierto: true, guardando: false, id: p.id, nombre: p.nombre,
                tipo: p.tipo, codigo: p.codigo || '',
            };
        },

        async guardar() {
            this.form.guardando = true;
            try {
                const alta = !this.form.id;
                // El código va siempre y para cualquier tipo: es obligatorio.
                const cuerpo = {
                    nombre: this.form.nombre,
                    tipo: this.form.tipo,
                    codigo: this.form.codigo,
                };

                const resp = await fetch(
                    alta ? '/api/v1/puntos-de-venta' : '/api/v1/puntos-de-venta/' + this.form.id,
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
                window.toast(alta ? 'Punto de venta creado' : 'Punto de venta actualizado', 'exito');
                this.cargar();
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.form.guardando = false;
            }
        },

        pedirBaja(p) {
            this.baja = {
                abierta: true,
                punto: p,
                titulo: 'Desactivar punto de venta',
                mensaje: `¿Desactivar ${p.nombre}? Deja de estar disponible para `
                    + 'asignar usuarios y dispositivos. No se borra y se puede reactivar.',
                advertencia: '',
            };
        },

        async confirmarBaja() {
            const resp = await this.cambiarEstado(this.baja.punto, false, !!this.baja.advertencia);
            if (resp && resp.status === 409) {
                const err = await resp.json();
                this.baja.advertencia = window.mensajeDeError(err, 'Este punto de venta tiene movimientos');
                return;
            }
            this.baja.abierta = false;
        },

        async cambiarEstado(p, activo, confirmar) {
            try {
                const resp = await fetch(`/api/v1/puntos-de-venta/${p.id}/estado`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: JSON.stringify({ activo, confirmar }),
                });
                if (resp.status === 409 && !activo) return resp;  // baja: manejar advertencia arriba
                if (!resp.ok) {
                    const err = await resp.json().catch(() => ({}));
                    throw new Error(window.mensajeDeError(err, 'No se pudo cambiar el estado'));
                }
                window.toast(activo ? 'Punto de venta activado' : 'Punto de venta desactivado', 'exito');
                this.cargar();
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },
    };
}
