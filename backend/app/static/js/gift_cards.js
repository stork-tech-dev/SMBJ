/* ==========================================================================
   Gift cards — escritorio (sesión 12)

   Listado con filtros (botón "Buscar": crece con cada venta), detalle con
   envíos e historial, y la administración: reenviar el mismo PDF, corregir
   el mail (código y clave nuevos) y anular. La Cuenta Maestra además emite
   gift cards de regalo. `?id=` abre un detalle (link de las notificaciones).

   Todo lo filtra y lo decide el backend (Principio 5): esto solo dibuja.
   ========================================================================== */

/** 'maria@gmail.com' → 'ma***@gmail.com' (igual que `core/utils.enmascarar_email`). */
function enmascarar(mail) {
    const [usuario, dominio] = String(mail || '').split('@');
    if (!dominio) return mail || '';
    return `${usuario.length > 2 ? usuario.slice(0, 2) : usuario.slice(0, 1)}***@${dominio}`;
}

function listadoGiftCards({ administra = false, maestra = false } = {}) {
    const API = '/api/v1/gift-cards';
    const filtrosVacios = () => ({
        origen: '', estado: '', punto_de_venta_id: '', usuario_id: '', mail: '', desde: '', hasta: '',
    });

    return {
        administra,
        maestra,
        filas: [],
        total: 0,
        pagina: 1,
        tamano: 10,
        cargando: false,
        filtros: filtrosVacios(),

        detalle: null,
        correccion: { abierta: false, mail: '' },
        motivoAnulacion: { abierta: false, texto: '' },
        confirmacion: { abierta: false, titulo: '', mensaje: '', advertencia: '', accion: () => {} },
        anulacion: { abierta: false, titulo: '', mensaje: '', advertencia: '', accion: () => {} },
        emision: { abierta: false, paso: 1, monto: null, mail: '', motivo: '', enviando: false },

        pesos: (v) => window.pesos(v),
        fechaDia: (v) => window.fechaDia(v),
        fechaHora(iso) {
            if (!iso) return '—';
            return new Date(iso).toLocaleString('es-AR', {
                day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
            });
        },

        etiquetaEstado(e) {
            return {
                pendiente: 'Pendiente de cobro', activa: 'Activa', usada: 'Usada',
                vencida: 'Vencida', anulada: 'Anulada',
            }[e] || e;
        },
        colorEstado(e) {
            if (e === 'activa') return 'text-success';
            if (e === 'anulada' || e === 'vencida') return 'text-danger';
            return 'text-texto-muted';
        },
        etiquetaMotivo(m) {
            return { venta: 'Venta', cortesia: 'Regalo', reenvio: 'Reenvío', correccion_mail: 'Corrección de mail' }[m] || m;
        },
        etiquetaEnvio(e) {
            return { pendiente: 'Pendiente', enviado: 'Enviado', entregado: 'Entregado',
                     rebotado: 'Rebotado', error: 'Error' }[e] || e;
        },
        etiquetaAccion(a) {
            return {
                'gift_card.venta_iniciada': 'Venta iniciada',
                'gift_card.venta_editada': 'Monto o mail corregido antes de cobrar',
                'gift_card.activada': 'Vendida y enviada',
                'gift_card.cortesia_emitida': 'Emitida de regalo',
                'gift_card.usada': 'Usada',
                'gift_card.anulada': 'Anulada',
                'gift_card.mail_corregido': 'Mail corregido',
                'gift_card.reenviada': 'PDF reenviado',
                'gift_card.mail_rebotado': 'Mail rebotado',
                'gift_card.clave_incorrecta': 'Clave mal puesta',
                'venta.descuento': 'Descuento aplicado',
            }[a] || a;
        },

        async iniciar() {
            await this.cargar();
            const id = new URLSearchParams(window.location.search).get('id');
            if (id) this.abrirDetalle(Number(id));
        },

        parametros() {
            const p = new URLSearchParams({ pagina: this.pagina, tamano: this.tamano });
            Object.entries(this.filtros).forEach(([k, v]) => { if (v) p.set(k, v); });
            return p;
        },

        async cargar() {
            this.cargando = true;
            try {
                const datos = await window.pedir(`${API}?${this.parametros()}`);
                this.filas = datos.resultados;
                this.total = datos.total;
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

        limpiar() {
            this.filtros = filtrosVacios();
            this.buscar();
        },

        async abrirDetalle(id) {
            try {
                this.detalle = await window.pedir(`${API}/${id}`);
                this.correccion = { abierta: false, mail: '' };
                this.motivoAnulacion = { abierta: false, texto: '' };
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        /* --- Administración --- */

        pedirReenvio() {
            this.confirmacion = {
                abierta: true,
                titulo: 'Reenviar PDF',
                mensaje: `Se reenvía el mismo PDF a ${this.detalle.mail}.`,
                advertencia: '',
                accion: () => this.accion(`${API}/${this.detalle.id}/reenviar`, 'POST', null),
            };
        },

        pedirCorreccion() {
            this.confirmacion = {
                abierta: true,
                titulo: 'Corregir mail',
                mensaje: `Se manda a ${this.correccion.mail}.`,
                advertencia: 'Se genera un código y una clave nuevos y el PDF anterior deja de servir.',
                accion: () => this.accion(`${API}/${this.detalle.id}/mail`, 'PATCH',
                                          { mail_nuevo: this.correccion.mail }),
            };
        },

        pedirAnulacion() {
            this.anulacion = {
                abierta: true,
                titulo: 'Anular gift card',
                mensaje: `Gift card de ${this.pesos(this.detalle.valor)} (${this.detalle.mail}).`,
                advertencia: 'El PDF deja de servir en el acto. La devolución de dinero, si corresponde, '
                    + 'se gestiona aparte.',
                accion: () => this.accion(`${API}/${this.detalle.id}/anular`, 'PATCH',
                                          { motivo: this.motivoAnulacion.texto || null }),
            };
        },

        async accion(url, metodo, cuerpo) {
            this.confirmacion.abierta = false;
            this.anulacion.abierta = false;
            try {
                const r = await window.pedir(url, { method: metodo, body: cuerpo ? JSON.stringify(cuerpo) : '{}' });
                window.toast(r.mensaje || 'Listo', 'exito');
                await this.abrirDetalle(this.detalle.id);
                await this.cargar();
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        /* --- Emitir de regalo (Cuenta Maestra) --- */

        abrirEmision() {
            this.emision = { abierta: true, paso: 1, monto: null, mail: '', motivo: '', enviando: false };
        },

        revisarEmision() {
            if (!Number.isInteger(Number(this.emision.monto)) || Number(this.emision.monto) <= 0) {
                window.toast('El monto tiene que ser un número entero mayor a cero', 'error');
                return;
            }
            this.emision.paso = 2;
        },

        async emitir() {
            this.emision.enviando = true;
            try {
                const gc = await window.pedir(`${API}/cortesia`, {
                    method: 'POST',
                    body: JSON.stringify({
                        monto: Number(this.emision.monto),
                        mail: this.emision.mail,
                        motivo: this.emision.motivo,
                    }),
                });
                this.emision.abierta = false;
                window.toast(`Gift card enviada a ${enmascarar(gc.mail)}`, 'exito');
                await this.cargar();
                this.detalle = gc;
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.emision.enviando = false;
            }
        },
    };
}
