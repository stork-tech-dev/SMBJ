/* ==========================================================================
   Reportes de Gift Cards (sesión 12): un componente para los cuatro.

   Cada reporte lleva sus filtros (`filtros` de la ruta: rango, local,
   usuario, estado, origen). Tablas chicas: recargan en cada cambio. Los
   filtros los resuelve el backend (Principio 5).
   ========================================================================== */

function reporteGiftCards(slug, conFiltros = []) {
    const base = '/api/v1/reportes/gift-cards/' + slug;
    const lleva = (f) => conFiltros.includes(f);

    return {
        datos: null,
        locales: [],
        usuarios: [],
        cargando: false,
        filtros: {},

        pesos: (v) => window.pesos(v),
        fechaDia: (v) => window.fechaDia(v),
        fechaHora(iso) {
            return new Date(iso).toLocaleString('es-AR', {
                day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
            });
        },
        mes(aaaamm) {
            const [anio, mes] = aaaamm.split('-');
            return `${mes}/${anio}`;
        },
        origen: (o) => (o === 'cortesia' ? 'De regalo' : 'Vendida'),
        estado: (e) => ({ pendiente: 'Pendiente', activa: 'Activa', usada: 'Usada',
                          vencida: 'Vencida', anulada: 'Anulada' }[e] || e),
        colorEstado(e) {
            if (e === 'activa') return 'text-success';
            if (e === 'anulada' || e === 'vencida') return 'text-danger';
            return 'text-texto';
        },

        iniciar() {
            this.filtros = this.filtrosIniciales();
            this.cargar();
        },

        filtrosIniciales() {
            return {
                fecha_desde: window.inicioMesISO(),
                fecha_hasta: window.hoyISO(),
                punto_de_venta_id: '',
                usuario_id: '',
                estado: '',
                origen: '',
            };
        },

        parametros() {
            const p = new URLSearchParams();
            if (lleva('rango')) {
                if (this.filtros.fecha_desde) p.set('fecha_desde', this.filtros.fecha_desde);
                if (this.filtros.fecha_hasta) p.set('fecha_hasta', this.filtros.fecha_hasta);
            }
            if (lleva('local') && this.filtros.punto_de_venta_id) p.set('punto_de_venta_id', this.filtros.punto_de_venta_id);
            if (lleva('usuario') && this.filtros.usuario_id) p.set('usuario_id', this.filtros.usuario_id);
            if (lleva('estado') && this.filtros.estado) p.set('estado', this.filtros.estado);
            if (lleva('origen') && this.filtros.origen) p.set('origen', this.filtros.origen);
            return p;
        },

        async cargar() {
            this.cargando = true;
            try {
                this.datos = await window.pedir(base + '?' + this.parametros());
                this.locales = this.datos.opciones_locales || [];
                this.usuarios = this.datos.opciones_usuarios || [];
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        limpiar() {
            this.filtros = this.filtrosIniciales();
            this.cargar();
        },

        urlExportar() {
            return base + '/exportar?' + this.parametros();
        },
    };
}
