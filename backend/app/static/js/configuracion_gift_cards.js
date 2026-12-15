/* ==========================================================================
   Configuración → Gift cards (solo Cuenta Maestra, sesión 12)

   Los valores van y vienen de /api/v1/configuracion/gift-cards; las
   plataformas, de la API de la sesión 07 (/configuracion/plataformas-gift-card).
   Un campo vacío de monto o valor viaja como null: "sin límite" / "sin valor".
   ========================================================================== */

function configuracionGiftCards() {
    const API = '/api/v1/configuracion/gift-cards';
    const PLATAFORMAS = '/api/v1/configuracion/plataformas-gift-card';
    const vacioANull = (v) => (v === '' || v === null || v === undefined ? null : Number(v));

    return {
        valores: null,
        plataformas: [],
        nueva: '',
        guardando: false,

        async cargar() {
            try {
                [this.valores, this.plataformas] = await Promise.all([
                    window.pedir(API), window.pedir(PLATAFORMAS),
                ]);
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        async guardar() {
            this.guardando = true;
            try {
                this.valores = await window.pedir(API, {
                    method: 'PUT',
                    body: JSON.stringify({
                        ...this.valores,
                        monto_minimo: vacioANull(this.valores.monto_minimo),
                        monto_maximo: vacioANull(this.valores.monto_maximo),
                        fisica_valor: vacioANull(this.valores.fisica_valor),
                    }),
                });
                window.toast('Configuración guardada', 'exito');
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.guardando = false;
            }
        },

        async crear() {
            try {
                const p = await window.pedir(PLATAFORMAS, {
                    method: 'POST', body: JSON.stringify({ nombre: this.nueva }),
                });
                this.plataformas.push(p);
                this.nueva = '';
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        async renombrar(p) {
            if (!p.nombre) return;
            try {
                await window.pedir(`${PLATAFORMAS}/${p.id}`, {
                    method: 'PUT', body: JSON.stringify({ nombre: p.nombre }),
                });
                window.toast('Plataforma renombrada', 'exito');
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        async alternar(p) {
            try {
                Object.assign(p, await window.pedir(`${PLATAFORMAS}/${p.id}/estado`, { method: 'PATCH', body: '{}' }));
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },
    };
}
