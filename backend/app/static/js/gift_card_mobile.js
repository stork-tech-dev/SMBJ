/* ==========================================================================
   Venta de gift card — mobile (sesión 12)

   Monto y mail → confirmación → cobro en /ventas/finalizar (el mismo de
   una venta de productos). Si ya hay una venta de gift card en curso, se
   retoma con sus datos (y se corrige con PUT); si la venta en curso es de
   productos, primero hay que terminarla.
   ========================================================================== */

function ventaGiftCard() {
    const API = '/api/v1/ventas';

    return {
        paso: 'datos',
        monto: '',
        mail: '',
        ventaId: null,
        otraVenta: false,
        enviando: false,
        errorMonto: '',
        pesos: (v) => window.pesos(v),

        get montoNumero() {
            return Number(String(this.monto).replace(/\./g, '')) || 0;
        },

        async iniciar() {
            try {
                const { venta } = await window.pedir(`${API}/en-curso`);
                if (!venta) return;
                if (venta.tipo !== 'gift_card') {
                    this.otraVenta = true;
                    return;
                }
                this.ventaId = venta.id;
                this.monto = String(Math.round(Number(venta.gift_card.valor)));
                this.mail = venta.gift_card.mail;
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },

        continuar() {
            const monto = this.montoNumero;
            this.errorMonto = Number.isInteger(monto) && monto > 0
                ? '' : 'Ingresá un monto entero mayor a cero.';
            if (this.errorMonto || !this.mail) return;
            this.paso = 'confirmar';
        },

        async confirmar() {
            this.enviando = true;
            try {
                const datos = JSON.stringify({ monto: this.montoNumero, mail: this.mail });
                if (this.ventaId) {
                    await window.pedir(`${API}/${this.ventaId}/gift-card`, { method: 'PUT', body: datos });
                } else {
                    await window.pedir(`${API}/gift-card`, { method: 'POST', body: datos });
                }
                window.location.href = '/ventas/finalizar';
            } catch (e) {
                window.toast(e.message, 'error');
                this.paso = 'datos';
            } finally {
                this.enviando = false;
            }
        },
    };
}
