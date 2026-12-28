/* ==========================================================================
   Soleil / Mallorca — JavaScript global

   Solo utilidades transversales. La interactividad de cada componente
   vive en su propio x-data de Alpine (ver /templates/components/).
   ========================================================================== */

/* --------------------------------------------------------------------------
   Mensajes de error entendibles (Principio 2: un solo lugar)

   - Sin internet, el navegador tira un TypeError "Failed to fetch". Se
     envuelve `fetch` una sola vez para que cualquier llamada (las de
     `window.pedir` y las sueltas) muestre el mensaje en castellano. El error
     sigue sin `status`, así `esCorteDeConexion` lo reconoce igual.
   - `mensajeDeError` saca el texto del cuerpo de un error de la API: el
     servidor manda `detail` como texto, pero un 409 estructurado trae un
     objeto con `mensaje`. Nunca más "[object Object]".
   -------------------------------------------------------------------------- */
window.MENSAJE_SIN_CONEXION = 'No hay conexión con el servidor. Revisá internet y probá de nuevo.';

(function () {
    const fetchOriginal = window.fetch.bind(window);
    window.fetch = async function (...args) {
        try {
            return await fetchOriginal(...args);
        } catch (e) {
            if (e && e.name === 'AbortError') throw e;
            const error = new Error(window.MENSAJE_SIN_CONEXION);
            error.corteDeConexion = true;
            error.cause = e;
            throw error;
        }
    };
})();

window.mensajeDeError = function (cuerpo, porDefecto = 'No se pudo completar la operación') {
    const detalle = cuerpo && cuerpo.detail;
    if (typeof detalle === 'string' && detalle) return detalle;
    if (detalle && typeof detalle === 'object' && !Array.isArray(detalle) && detalle.mensaje) {
        return detalle.mensaje;
    }
    if (Array.isArray(detalle) && detalle.length) {
        return detalle.map((d) => d.mensaje || d.msg).filter(Boolean).join('; ') || porDefecto;
    }
    return porDefecto;
};

/**
 * Estado del tema claro/oscuro. Se usa como x-data del <html> en base.html.
 * La preferencia persiste en localStorage y se aplica sin recargar.
 */
function temaApp() {
    return {
        dark: localStorage.getItem('theme') === 'dark',

        aplicar() {
            document.documentElement.classList.toggle('dark', this.dark);
        },

        alternar() {
            this.dark = !this.dark;
            localStorage.setItem('theme', this.dark ? 'dark' : 'light');
            this.aplicar();
        },
    };
}

/**
 * Dispara un toast desde cualquier lugar: window.toast('Guardado', 'exito').
 * Tipos: 'exito' | 'error' | 'info'.
 */
/**
 * Valor del dólar para mostrar: sin decimales cuando no los tiene.
 *
 * `Number.isInteger` y no `maximumFractionDigits: 0`: ese modificador
 * aplica su PROPIO redondeo half-expand, así que 1234,49 se mostraría
 * "1.234" y 1400,50 se mostraría "1.401" — números que nadie guardó. Acá lo
 * que se muestra tiene que ser exactamente lo que hay en la base.
 *
 * Vive en app.js porque la usan la pantalla de proveedores y la de cambio
 * masivo: estaba copiada en las dos y cualquier ajuste tenía que hacerse
 * dos veces para que no divergieran (Principio 2).
 */
window.formatearDolar = function (v) {
    if (v === null || v === undefined || v === '') return '—';
    const n = Number(v);
    const decimales = Number.isInteger(n) ? 0 : 2;
    return n.toLocaleString('es-AR', {
        minimumFractionDigits: decimales,
        maximumFractionDigits: decimales,
    });
};

/**
 * Variación del dólar como texto: 0.5 → "+50%", -0.312 → "-31,2%".
 * `variacion` es la fracción que devuelve la API.
 */
window.textoVariacionDolar = function (variacion) {
    if (variacion === null || variacion === undefined) return '';
    const pct = Number(variacion) * 100;
    return (pct > 0 ? '+' : '') + pct.toLocaleString('es-AR', { maximumFractionDigits: 1 }) + '%';
};

/**
 * Renglones del cartel "el dólar cambia más de un 30%" (409 `salto_dolar`):
 * uno por proveedor, con el valor anterior y el nuevo. Lo usan el cambio
 * individual, el masivo y el Excel (Principio 2).
 */
window.textoSaltosDolar = function (saltos) {
    return (saltos || []).map((s) =>
        `${s.nombre}: antes $ ${window.formatearDolar(s.valor_anterior)}, `
        + `ahora $ ${window.formatearDolar(s.valor_nuevo)} (${window.textoVariacionDolar(s.variacion)})`
    ).join('\n');
};

/**
 * Importe en pesos, mostrando EXACTAMENTE lo que guarda el backend.
 *
 * Los decimales aparecen solo si existen. La pantalla NO vuelve a redondear:
 * el redondeo del precio es una regla de negocio, lo hace el backend y es
 * CEIL sobre el múltiplo configurado. Una versión anterior de esta función
 * usaba `maximumFractionDigits: 0`, que aplica su propio redondeo half-up:
 * con el redondeo del sistema en 0,50, un precio guardado como 1234,49 se
 * mostraba "$1.234" — menos de lo que se cobra.
 *
 * Vive acá y no en cada componente porque la usan productos, clientes, el
 * carrito, el cobro y el listado de ventas: copiada seis veces, alcanzaba
 * con corregir una para que las demás mostraran otra cosa (Principio 2).
 */
/**
 * La marca de una unidad devuelta que entró en una promoción de su venta
 * ("2x1", "3x2", "Promo %"), o '' si no entró. La usan el cambio de desktop
 * y el de celular: en los dos el valor final de esa unidad depende de lo
 * que se lleve el cliente.
 */
window.etiquetaPromo = function (item) {
    if (!item || !item.en_promocion) return '';
    return { dos_x_uno: '2x1', tres_x_dos: '3x2', porcentaje: 'Promo %' }[item.tipo_promo] || 'Promo';
};

// El plan con el que se paga la diferencia de un cambio, que es siempre en
// UN pago: la API (`/cambios/{id}/medios-de-pago`) ya trae cada medio con su
// único plan de 1 cuota, o sin planes si el medio no los usa.
window.planEnUnPago = function (medios, medioId) {
    const medio = (medios || []).find(m => m.id === medioId);
    return medio && medio.planes && medio.planes.length ? medio.planes[0].id : null;
};

/**
 * Qué decir de un código que no se encontró: "Este código es de Soleil"
 * (o de Mallorca) si por el formato es de la otra marca, o "Ese código no
 * corresponde a ningún producto". La regla vive en el backend; si la
 * consulta falla, el mensaje genérico.
 */
window.MENSAJE_CODIGO_GENERICO = 'Ese código no corresponde a ningún producto';
window.mensajeCodigoNoEncontrado = async function (codigo) {
    try {
        const r = await window.pedir(
            `/api/v1/productos/codigo-no-encontrado?codigo=${encodeURIComponent(codigo)}`
        );
        return r.mensaje;
    } catch (e) {
        return window.MENSAJE_CODIGO_GENERICO;
    }
};

// Búsqueda de productos de la pantalla del cambio (celular y computadora):
// se mezcla en el componente Alpine, que tiene que tener `cambioId`. Trae de
// a 10 con el stock del local del cambio; `verMas()` suma la página
// siguiente. Ver `pages/cambios/_productos.html`.
window.busquedaProductosCambio = function () {
    const VACIA = () => ({
        codigo: '', resultados: [], sinResultados: false, mensajeSinResultados: '', total: 0, pagina: 1,
    });
    return {
        scan: VACIA(),

        async buscar() {
            const codigo = this.scan.codigo.trim();
            if (!codigo) return;
            this.scan = { ...VACIA(), codigo };
            await this._paginaDeProductos(1);
        },

        async verMas() {
            await this._paginaDeProductos(this.scan.pagina + 1);
        },

        limpiarBusqueda() {
            this.scan = VACIA();
        },

        async _paginaDeProductos(pagina) {
            const params = new URLSearchParams({ busqueda: this.scan.codigo, pagina, tamano: 10 });
            try {
                const datos = await window.pedir(`/api/v1/cambios/${this.cambioId}/productos?${params}`);
                this.scan.pagina = pagina;
                this.scan.total = datos.total;
                this.scan.resultados = pagina === 1
                    ? datos.resultados : [...this.scan.resultados, ...datos.resultados];
                this.scan.sinResultados = datos.total === 0;
                // "Este código es de Soleil" o "…no corresponde a ningún producto".
                if (this.scan.sinResultados) {
                    this.scan.mensajeSinResultados = await window.mensajeCodigoNoEncontrado(this.scan.codigo);
                }
            } catch (e) {
                window.toast(e.message, 'error');
            }
        },
    };
};

window.pesos = function (valor) {
    if (valor === null || valor === undefined || valor === '') return '—';
    const n = Number(valor);
    const decimales = Number.isInteger(n) ? 0 : 2;
    return n.toLocaleString('es-AR', {
        style: 'currency',
        currency: 'ARS',
        minimumFractionDigits: decimales,
        maximumFractionDigits: decimales,
    });
};

/**
 * Campo de pesos con separador de miles: `x-monto="variable"` en lugar de
 * `x-model`, en un `<input>` de texto.
 *
 * La vendedora ve `125.000` o `1.250,50` mientras tipea —con los puntos es
 * difícil errarle por un cero— y en la variable queda un Number (o '' si
 * está vacío): el JS de cada pantalla sigue usando `Number()` como antes.
 *
 * Los puntos de miles los pone el campo. Un punto TIPEADO se toma como la
 * coma decimal: el teclado de algunos celulares solo ofrece punto.
 */
const _agruparMiles = (entero) => entero.replace(/\B(?=(\d{3})+(?!\d))/g, '.');

function _textoDeMonto(valor) {
    if (valor === '' || valor === null || valor === undefined || Number.isNaN(Number(valor))) return '';
    const [entero, decimales] = String(Math.round(Number(valor) * 100) / 100).split('.');
    return _agruparMiles(entero) + (decimales ? ',' + decimales : '');
}

document.addEventListener('alpine:init', () => {
    window.Alpine.directive('monto', (el, { expression }, { evaluateLater, effect, cleanup }) => {
        const leer = evaluateLater(expression);
        const escribir = evaluateLater(`${expression} = __monto`);
        el.type = 'text';
        el.inputMode = 'decimal';
        el.autocomplete = 'off';

        // Lo último que escribió el campo: mientras se tipea no se reformatea
        // lo propio (borraría una coma recién puesta); un cambio que viene de
        // afuera —la precarga del efectivo inicial— sí se muestra.
        let ultimo;
        effect(() => leer((valor) => {
            if (document.activeElement === el && valor === ultimo) return;
            el.value = _textoDeMonto(valor);
        }));

        const alTipear = (e) => {
            let texto = el.value;
            const cursor = el.selectionStart ?? texto.length;
            if (e.data === '.' && !texto.includes(',')) {
                texto = texto.slice(0, cursor - 1) + ',' + texto.slice(cursor);
            }
            const antes = texto.slice(0, cursor).replace(/[^\d,]/g, '').length;

            const [crudo, ...resto] = texto.split(',');
            const entero = crudo.replace(/\D/g, '').replace(/^0+(?=\d)/, '');
            const decimales = resto.length ? resto.join('').replace(/\D/g, '').slice(0, 2) : null;
            const visible = _agruparMiles(entero) + (decimales !== null ? ',' + decimales : '');

            el.value = visible;
            // El cursor vuelve a quedar después del mismo dígito.
            let pos = 0;
            for (let n = 0; pos < visible.length && n < antes; pos++) {
                if (/[\d,]/.test(visible[pos])) n++;
            }
            el.setSelectionRange(pos, pos);

            ultimo = entero === '' && !decimales ? '' : Number(`${entero || '0'}.${decimales || '0'}`);
            escribir(() => {}, { scope: { __monto: ultimo } });
        };
        el.addEventListener('input', alTipear);
        cleanup(() => el.removeEventListener('input', alTipear));
    });
});

/**
 * Hoy en hora local como "YYYY-MM-DD" (lo que espera un <input type="date">).
 * A mano y no con toISOString(): esa da la fecha UTC, que después de las
 * 21 h en Argentina ya es mañana. La usan los filtros de fecha de reportes.
 */
window.hoyISO = function () {
    const d = new Date();
    const mes = String(d.getMonth() + 1).padStart(2, '0');
    const dia = String(d.getDate()).padStart(2, '0');
    return `${d.getFullYear()}-${mes}-${dia}`;
};

/** Primer día del mes en curso, "YYYY-MM-01": el "desde" por defecto de los reportes por período. */
window.inicioMesISO = function () {
    return window.hoyISO().slice(0, 8) + '01';
};

/**
 * Una fecha sin hora de la API ("2026-11-28") como "28/11/2026".
 *
 * Se arma a mano y no con `new Date(iso)`: esa lectura la toma como
 * medianoche UTC, y en Argentina (UTC-03) la mostraría como el día anterior.
 */
window.fechaDia = function (iso) {
    if (!iso) return '—';
    const [anio, mes, dia] = String(iso).slice(0, 10).split('-');
    return `${dia}/${mes}/${anio}`;
};

/**
 * Buscador de clientes por DNI o nombre de las pantallas mobile (macro
 * `components/buscador_cliente.html`). Lo usan el cobro de la venta y el
 * alta de señas: la misma búsqueda con el mismo mínimo de caracteres.
 */
window.buscadorClientes = function () {
    return {
        clientes: [],
        clienteBusqueda: '',
        buscandoCliente: false,

        async buscarCliente() {
            const texto = this.clienteBusqueda.trim();
            if (texto.length < 2) {
                this.clientes = [];
                return;
            }
            this.buscandoCliente = true;
            try {
                this.clientes = await window.pedir(
                    `/api/v1/clientes/buscar?q=${encodeURIComponent(texto)}`
                );
            } catch (e) {
                this.clientes = [];
            } finally {
                this.buscandoCliente = false;
            }
        },

        limpiarBusquedaCliente() {
            this.clientes = [];
            this.clienteBusqueda = '';
        },
    };
};

/**
 * Alta rápida de cliente en el mostrador (macro
 * `components/cliente_alta_rapida.html`): lo usan el alta de señas y el
 * cobro de la venta, que lo mandan como `cliente_nuevo` (`ClienteAltaRapida`
 * en la API). Se incluye con `...altaRapidaCliente()`, junto a
 * `...buscadorClientes()`: aprovecha lo que ya se tipeó en el buscador.
 */
const _clienteNuevoVacio = () => ({
    apellido: '', nombre: '', email: '', fecha_nacimiento: '', dni: '', telefono: '',
});

window.altaRapidaCliente = function () {
    return {
        creandoCliente: false,
        nuevo: _clienteNuevoVacio(),

        /* Lo escrito en el buscador suele ser el DNI o el apellido: se
           aprovecha para no tipearlo dos veces. */
        abrirAltaCliente() {
            const texto = (this.clienteBusqueda || '').trim();
            this.nuevo = _clienteNuevoVacio();
            if (/^\d+$/.test(texto)) this.nuevo.dni = texto;
            else this.nuevo.apellido = texto;
            this.limpiarBusquedaCliente?.();
            this.creandoCliente = true;
        },

        cancelarAltaCliente() {
            this.creandoCliente = false;
            this.nuevo = _clienteNuevoVacio();
        },

        /* Los obligatorios (apellido, nombre, DNI con algún número y un email
           con forma de email). El backend valida igual; esto solo habilita
           el botón. */
        nuevoCompleto() {
            const n = this.nuevo;
            return n.apellido.trim() !== '' && n.nombre.trim() !== ''
                && /\d/.test(n.dni)
                && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(n.email.trim());
        },

        /* El cuerpo `cliente_nuevo` de la API: los opcionales vacíos van en null. */
        clienteNuevoParaApi() {
            const n = this.nuevo;
            return {
                apellido: n.apellido.trim(),
                nombre: n.nombre.trim(),
                email: n.email.trim(),
                fecha_nacimiento: n.fecha_nacimiento || null,
                dni: n.dni.trim(),
                telefono: n.telefono.trim() || null,
            };
        },
    };
};

window.toast = function (mensaje, tipo = 'info', duracion = 4000) {
    window.dispatchEvent(
        new CustomEvent('toast', { detail: { mensaje, tipo, duracion } })
    );
};

/* Quien abre una pantalla sin permiso vuelve al inicio con `?sin_permiso=1`
   (`requiere_pagina` en pages.py): se avisa y se limpia la dirección, para
   que recargar no repita el aviso. Con Alpine ya iniciado, porque el toast
   es un componente de Alpine. */
document.addEventListener('alpine:initialized', () => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has('sin_permiso')) return;
    url.searchParams.delete('sin_permiso');
    window.history.replaceState(null, '', url.pathname + url.search + url.hash);
    window.toast('No tenés permiso para entrar a esta pantalla', 'error', 6000);
});

/**
 * Llamada a la API con el manejo de error de las pantallas mobile: el
 * `detail` del backend es un mensaje pensado para quien está usando la
 * pantalla, así que se muestra tal cual en vez de un "error 409".
 *
 * Vive acá porque la usan ventas_mobile.js y cambios_mobile.js — dos flujos
 * distintos con el mismo manejo de error (Principio 2).
 */
window.pedir = async function (url, opciones = {}) {
    const resp = await fetch(url, {
        credentials: 'same-origin',
        ...opciones,
        // Un FormData (subir un archivo) arma su propio multipart: forzarle
        // JSON rompería la subida.
        headers: opciones.body && !(opciones.body instanceof FormData)
            ? { 'Content-Type': 'application/json', ...(opciones.headers || {}) }
            : opciones.headers,
    });
    if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        // Un `detail` estructurado (p. ej. `cambia_promocion`) trae su texto
        // en `mensaje` y los datos para que la pantalla decida qué hacer:
        // quedan en `e.detalle`.
        const detalle = err.detail;
        const error = new Error(window.mensajeDeError(err));
        error.status = resp.status;
        error.detalle = detalle && typeof detalle === 'object' && !Array.isArray(detalle) ? detalle : null;
        throw error;
    }
    return resp.status === 204 ? null : resp.json();
};

/* --------------------------------------------------------------------------
   Anular una venta que pudo tener cambios (escritorio y celular)

   Una sola lógica para las dos pantallas (Principio 2); el cuerpo del aviso
   es el macro `components/opciones_anulacion.html`. Con cambios, se elige
   entre anular el último cambio (`POST /cambios/{id}/anular`) o la venta
   completa (`PATCH /ventas/{id}/anular`, que anula también sus cambios).
   -------------------------------------------------------------------------- */

window.nuevaAnulacion = function (venta) {
    return { abierta: true, enviando: false, venta, motivo: '', entendido: false, opciones: null, que: 'venta' };
};

// Trae qué se puede anular y cuánto se devuelve. Con cambios, propone el
// último cambio (lo más común: la clienta se arrepiente de lo que cambió).
window.cargarOpcionesAnulacion = async function (anulacion) {
    anulacion.opciones = await window.pedir(`/api/v1/ventas/${anulacion.venta.id}/anulacion`);
    anulacion.que = anulacion.opciones.cambios ? 'cambio' : 'venta';
};

// Lo que sale de la caja con la opción elegida.
window.montoAnulacion = function (anulacion) {
    const o = anulacion.opciones;
    if (!o) return 0;
    if (anulacion.que === 'cambio') return Number(o.ultimo_cambio?.diferencia || 0);
    return Number(o.devolver_venta || 0) + Number(o.devolver_cambios || 0);
};

// Anula lo elegido y devuelve el texto del aviso de éxito.
window.ejecutarAnulacion = async function (anulacion) {
    const o = anulacion.opciones;
    const body = JSON.stringify({ motivo: anulacion.motivo || null });
    const monto = window.montoAnulacion(anulacion);
    const caja = monto ? `: se devuelven ${window.pesos(monto)} de la caja abierta` : '';
    if (anulacion.que === 'cambio' && o?.ultimo_cambio) {
        await window.pedir(`/api/v1/cambios/${o.ultimo_cambio.id}/anular`, { method: 'POST', body });
        return `Cambio #${o.ultimo_cambio.id} anulado${caja}`;
    }
    await window.pedir(`/api/v1/ventas/${anulacion.venta.id}/anular`, { method: 'PATCH', body });
    const conCambios = o?.cambios ? ` con sus ${o.cambios} cambio${o.cambios > 1 ? 's' : ''}` : '';
    return `Venta ${anulacion.venta.numero} anulada${conCambios}${caja}`;
};

/* --------------------------------------------------------------------------
   Corte de internet al confirmar (venta o cambio)

   Si la conexión se corta justo después de tocar Finalizar, el servidor puede
   haber confirmado igual: la pantalla no se queda con "Failed to fetch", sino
   que vuelve a preguntar en qué quedó y muestra el resultado real. Una sola
   lógica para la venta y para el cambio (Principio 2).
   -------------------------------------------------------------------------- */

// Un corte de conexión: fetch falló sin respuesta del servidor (TypeError),
// a diferencia de un error de la API, que trae `status`.
window.esCorteDeConexion = function (e) {
    return !!e && e.status === undefined && !e.sinConexion;
};

const _esperar = (ms) => new Promise((listo) => {
    // Despierta antes si vuelve la conexión.
    const alVolver = () => { clearTimeout(t); listo(); };
    const t = setTimeout(() => { window.removeEventListener('online', alVolver); listo(); }, ms);
    window.addEventListener('online', alVolver, { once: true });
});

/**
 * `consultar()` hasta que el servidor responda: reintenta cada `cada` ms (o
 * apenas vuelve internet) mientras el error sea un corte. Pasado `hasta`, lanza
 * `{ sinConexion: true }`. Un error de la API se lanza enseguida.
 */
window.consultarHastaQueResponda = async function (consultar, { cada = 3000, hasta = 120000 } = {}) {
    const limite = Date.now() + hasta;
    for (;;) {
        try {
            return await consultar();
        } catch (e) {
            if (!window.esCorteDeConexion(e)) throw e;
            if (Date.now() >= limite) throw { sinConexion: true };
            await _esperar(cada);
        }
    }
};

/**
 * Confirma sin perder el resultado si algo falla en el medio.
 *   enviar      () => Promise: el pedido de confirmar.
 *   consultar   () => Promise: el estado actual (GET de la venta o el cambio).
 *   quedoHecho  (estado) => bool: si ese estado es "confirmado".
 *   alCortarse  (bool) => void: prende/apaga el aviso "Se cortó internet…".
 * Devuelve { hecho: true, dato, recuperado } si quedó confirmado (por el
 * pedido o porque la consulta lo encontró así), o { hecho: false, error,
 * estado, sinConexion } si no.
 */
window.confirmarSinPerderElResultado = async function ({ enviar, consultar, quedoHecho, alCortarse }) {
    let error;
    try {
        return { hecho: true, dato: await enviar(), recuperado: false };
    } catch (e) {
        error = e;
    }
    const corte = window.esCorteDeConexion(error);
    if (corte) alCortarse?.(true);
    try {
        // Otro error (p. ej. "ya no se puede modificar" al tocar de nuevo):
        // también se pregunta, una vez, antes de mostrarlo.
        const estado = await window.consultarHastaQueResponda(consultar, corte ? {} : { hasta: 0 });
        if (quedoHecho(estado)) return { hecho: true, dato: estado, recuperado: true };
        return { hecho: false, error, estado, sinConexion: false };
    } catch (e) {
        return { hecho: false, error, estado: null, sinConexion: !!e?.sinConexion || corte };
    } finally {
        if (corte) alCortarse?.(false);
    }
};

/** El aviso cuando `confirmarSinPerderElResultado` no encontró la operación hecha. */
window.mensajeSiNoQuedoHecho = function (r, que, boton) {
    const masculino = que.startsWith('el ');
    if (r.sinConexion) {
        return `Sin conexión todavía. Cuando vuelva internet, abrí esta pantalla de nuevo: `
            + `te vamos a mostrar si ${que} quedó ${masculino ? 'hecho' : 'hecha'}.`;
    }
    if (window.esCorteDeConexion(r.error)) {
        const Que = que.charAt(0).toUpperCase() + que.slice(1);
        return `${Que} no llegó a confirmarse. Revisá y tocá ${boton} de nuevo.`;
    }
    return r.error.message;
};

/**
 * Lo que se le pide a la vendedora antes de agregar algo sin stock en el
 * local, en una venta o en un cambio. Se puede —si lo tiene en la mano, el
 * que está mal es el sistema, y el stock queda en negativo para auditarlo—,
 * pero lo más común es un código mal escaneado.
 */
window.AVISO_SIN_STOCK = 'No hay stock de este producto en el local. Controlá que el '
    + 'código sea el del producto que tenés en la mano antes de agregarlo.';

/**
 * Estado del `modal_confirmacion` "¿Agregar sin stock?": lo abren el
 * carrito de la venta y las dos pantallas de cambios. `accion` es lo que
 * hace "Agregar igual"; quien llama cierra el modal dentro de ella.
 */
window.confirmacionSinStock = (mensaje, accion) => ({
    abierta: true,
    titulo: '¿Agregar sin stock?',
    mensaje,
    advertencia: window.AVISO_SIN_STOCK,
    accion,
});

/**
 * ¿El producto nuevo de un cambio está sin stock en el local del cambio?
 * Se pregunta ANTES de agregarlo, para pedir confirmación como en la venta.
 * El stock infinito nunca cuenta como faltante.
 */
window.sinStockEnCambio = async (cambioId, varianteId) => {
    const s = await window.pedir(`/api/v1/cambios/${cambioId}/stock/${varianteId}`);
    return !s.stock_infinito && s.stock <= 0;
};

/**
 * Texto comparable: sin mayúsculas y sin acentos.
 *
 * Se descompone en NFD para separar la letra de su tilde y se borran los
 * diacríticos, así "Diseño" se encuentra escribiendo "diseno" y "Bijouterie"
 * escribiendo "bijou". Sin esto habría que acertar el acento para que el
 * buscador devuelva algo, que es exactamente lo que se quiere evitar.
 */
const normalizarTexto = (valor) =>
    String(valor ?? '')
        .normalize('NFD')
        .replace(/\p{Diacritic}/gu, '')
        .toLowerCase();

/**
 * Los ids desde la raíz hasta una categoría dada, ella incluida.
 *
 * `categorias` es la lista plana completa (con `parent_id`) que cada
 * pantalla ya tiene cargada en memoria: recorrer hacia arriba no cuesta
 * ninguna consulta. El árbol tiene 5 niveles como máximo; el tope corta
 * igual por si un dato quedara inconsistente. Devuelve vacío si la
 * categoría no está en la lista recibida.
 *
 * Vive acá y no en cada pantalla porque la necesitan productos, stock, la
 * consulta de stock, auditoría, el formulario de producto y promociones:
 * copiada en cada una, un ajuste no llegaría a todas por igual (Principio 2).
 */
window.rutaDeIds = function (categorias, categoriaId) {
    const porId = new Map(categorias.map((c) => [c.id, c]));
    const ids = [];

    let actual = porId.get(Number(categoriaId));
    for (let i = 0; i < 5 && actual; i++) {
        ids.unshift(actual.id);
        actual = actual.parent_id ? porId.get(actual.parent_id) : null;
    }
    return ids;
};

/**
 * Camino completo de una categoría: "Calzado - Zapatillas - Deportivas".
 *
 * Se arma acá y no en la API porque la lista de categorías ya está cargada
 * en el cliente con el `parent_id` de cada nodo, mientras que pedirle la
 * ruta al backend por cada fila de un listado sería un N+1. Además el
 * separador es presentación, y la API devuelve datos crudos (Principio 1).
 *
 * Si el catálogo todavía no llegó, devuelve el nombre suelto de `categoria`;
 * al llegar, Alpine vuelve a renderizar con la ruta completa.
 */
window.rutaCategoria = function (categorias, categoria) {
    if (!categoria) return '—';

    const ids = window.rutaDeIds(categorias, categoria.id);
    if (!ids.length) return categoria.nombre || '—';

    const porId = new Map(categorias.map((c) => [c.id, c]));
    return ids.map((id) => porId.get(id).nombre).join(' - ');
};

/**
 * Categoría en cascada: opciones del selector de `nivel` (1 = raíz) según lo
 * ya elegido en `ruta` (array de ids, uno por nivel). Vacío si el nivel
 * anterior no está elegido.
 *
 * La usan el formulario de producto y los filtros de la consulta de stock
 * del celular: los dos arman la categoría eligiendo un nivel por vez.
 */
window.opcionesDeNivel = function (categorias, ruta, nivel) {
    if (nivel === 1) return categorias.filter((c) => !c.parent_id);
    const padre = ruta[nivel - 2];
    if (!padre) return [];
    return categorias.filter((c) => c.parent_id === Number(padre));
};

/** Si el selector de `nivel` se muestra: el anterior elegido y con hijos. */
window.nivelVisible = function (categorias, ruta, nivel) {
    if (nivel === 1) return true;
    if (!ruta[nivel - 2]) return false;
    return window.opcionesDeNivel(categorias, ruta, nivel).length > 0;
};

/**
 * Estado de un combobox: un campo con su lista desplegable propia. Lo usa el
 * macro `components/combobox.html`.
 *
 * Existe porque un `<select>` nativo no se puede filtrar —tipear solo salta
 * por la primera letra— y las categorías se muestran con su camino completo
 * ("Joyas - Anillos - Plata"), así que todas las de una misma rama empiezan
 * igual y ni ese salto sirve.
 *
 * También lo usan los campos que NO se buscan (`buscable=false` en el macro,
 * como Temporada, que tiene tres opciones): el input va `readonly`, así que
 * `filtrando` nunca se prende y la lista se muestra entera. Es el mismo
 * componente para que todos los desplegables de una pantalla se vean y se
 * manejen igual, que es lo que un `<select>` nativo no permite: su lista la
 * dibuja el sistema operativo y no se puede estilar.
 *
 * Config (todo son funciones para que se evalúen contra el scope de Alpine
 * que envuelve al componente, y sigan siendo reactivas):
 *   id        prefijo de los ids de cada fila, para `aria-activedescendant`.
 *   opciones  () => array de objetos con `id`.
 *   texto     (o) => etiqueta visible de una opción.
 *   valor     () => id seleccionado.
 *   elegir    (id) => guarda el elegido y dispara lo que corresponda.
 *   vacio     etiqueta de una primera opción que limpia la selección, o null.
 */
window.combobox = function ({ id, opciones, texto, valor, elegir, vacio = null }) {
    return {
        abierto: false,
        consulta: '',
        resaltado: 0,
        // Al abrir se muestra la lista ENTERA aunque el campo tenga escrito
        // el camino de la opción ya elegida: filtrar por él dejaría una sola
        // fila y no se podría ver el resto sin borrar a mano.
        filtrando: false,

        /** La opción vacía va primera y se filtra como cualquier otra. */
        todas() {
            const lista = opciones() || [];
            return vacio === null ? lista : [{ id: '', etiquetaVacio: vacio }, ...lista];
        },

        etiquetaDe(opcion) {
            if (!opcion) return '';
            return opcion.etiquetaVacio !== undefined ? opcion.etiquetaVacio : texto(opcion);
        },

        /** Se compara como texto: el filtro guarda strings y el form, números. */
        opcionElegida() {
            const actual = valor();
            if (actual === '' || actual === null || actual === undefined) return null;
            return this.todas().find((o) => String(o.id) === String(actual)) || null;
        },

        /**
         * Todos los términos tipeados tienen que aparecer, en cualquier orden:
         * "plata anillo" encuentra "Joyas - Anillos - Plata". Buscar la frase
         * completa obligaría a escribir la ruta en el orden exacto del árbol.
         */
        filtradas() {
            const lista = this.todas();
            if (!this.filtrando) return lista;

            const terminos = normalizarTexto(this.consulta).split(/\s+/).filter(Boolean);
            if (!terminos.length) return lista;

            return lista.filter((o) => {
                const etiqueta = normalizarTexto(this.etiquetaDe(o));
                return terminos.every((termino) => etiqueta.includes(termino));
            });
        },

        idOpcion(indice) {
            return `${id}-opcion-${indice}`;
        },

        /**
         * Deja el campo mostrando lo que está elegido. Corre en un `x-effect`,
         * así que también reacciona cuando el valor lo cambia otro —abrir la
         * edición de un producto ya cargado— y no solo cuando se elige acá.
         *
         * No toca nada con la lista abierta: ahí el texto es lo que el usuario
         * está escribiendo. Y no lee `this.consulta`, que es la variable que
         * escribe, para no reactivarse a sí misma.
         */
        sincronizar() {
            const etiqueta = this.etiquetaDe(this.opcionElegida());
            if (!this.abierto) this.consulta = etiqueta;
        },

        abrir() {
            this.abierto = true;
            this.filtrando = false;
            const elegida = this.opcionElegida();
            const lista = this.todas();
            this.resaltado = elegida ? Math.max(lista.indexOf(elegida), 0) : 0;
            this.$nextTick(() => this.desplazarALaResaltada());
        },

        /**
         * Cierra sin cambiar el valor y devuelve el campo al camino de la
         * opción elegida. Si no, quedaría mostrando "ani" mientras el producto
         * tiene guardado "Joyas - Anillos": el campo estaría mintiendo.
         */
        cerrar() {
            this.abierto = false;
            this.filtrando = false;
            this.consulta = this.etiquetaDe(this.opcionElegida());
        },

        alEscribir() {
            this.abierto = true;
            this.filtrando = true;
            this.resaltado = 0;
        },

        seleccionar(opcion) {
            if (!opcion) return;
            elegir(opcion.id);
            this.abierto = false;
            this.filtrando = false;
            this.consulta = this.etiquetaDe(opcion);
        },

        /* --- Teclado --- */

        mover(paso) {
            if (!this.abierto) {
                this.abrir();
                return;
            }
            const total = this.filtradas().length;
            if (!total) return;
            this.resaltado = Math.min(Math.max(this.resaltado + paso, 0), total - 1);
            this.$nextTick(() => this.desplazarALaResaltada());
        },

        elegirResaltada() {
            this.seleccionar(this.filtradas()[this.resaltado]);
        },

        /** `block: 'nearest'` mueve solo la lista, nunca la página de atrás. */
        desplazarALaResaltada() {
            document
                .getElementById(this.idOpcion(this.resaltado))
                ?.scrollIntoView({ block: 'nearest' });
        },
    };
};

/**
 * Cierra la sesión: revoca el refresh token y borra las cookies.
 * Se llama desde el menú de usuario del header.
 */
window.cerrarSesion = async function () {
    try {
        await fetch('/api/v1/auth/logout', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            credentials: 'same-origin',
            body: '{}',
        });
    } catch (e) {
        /* Aunque falle la revocación, se sale igual: las cookies se pierden */
    }
    window.location.href = '/login';
};

/* --------------------------------------------------------------------------
   Cámara: overlay compartido
   --------------------------------------------------------------------------

   Lo que tienen en común la foto de producto (`webcamCapture`) y el lector
   de códigos (`escanearCodigo`): el velo, el video de la cámara trasera, la
   barra de botones, Cancelar/Escape y apagar la cámara al cerrar. Una sola
   implementación para que "cerrar" signifique lo mismo en las dos — sobre
   todo cortar el stream, si no la luz de la cámara queda prendida.

   `alCancelar` se llama con Cancelar o Escape; `alFallar(error)` si no se
   pudo abrir la cámara. Devuelve `{ card, video, barra, cerrar }`; `cerrar`
   se puede llamar más de una vez.
   -------------------------------------------------------------------------- */

function abrirCamara({ alCancelar, alFallar }) {
    const overlay = document.createElement('div');
    overlay.className = 'fixed inset-0 z-[60] grid place-items-center bg-black/80 p-4';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');

    const card = document.createElement('div');
    card.className = 'w-full max-w-[36rem] bg-surface rounded-[10px] shadow-[0_0_15px_0_rgba(0,0,0,0.25)] overflow-hidden';
    overlay.appendChild(card);

    // El video va dentro de un contenedor `relative` para poder dibujarle
    // encima (el recuadro guía del lector).
    const marco = document.createElement('div');
    marco.className = 'relative';
    card.appendChild(marco);

    const video = document.createElement('video');
    video.autoplay = true;
    video.playsInline = true;
    video.muted = true;
    video.className = 'w-full aspect-[4/3] object-cover bg-black';
    marco.appendChild(video);

    const barra = document.createElement('div');
    barra.className = 'flex justify-center gap-4 px-6 py-4';
    card.appendChild(barra);

    const btnCancelar = document.createElement('button');
    btnCancelar.type = 'button';
    btnCancelar.textContent = 'Cancelar';
    btnCancelar.className = 'h-boton px-5 rounded-input border border-borde text-base hover:border-primary hover:text-primary';
    barra.appendChild(btnCancelar);

    document.body.appendChild(overlay);

    let stream = null;
    let cerrada = false;

    function onEscape(e) {
        if (e.key === 'Escape') {
            cerrar();
            alCancelar();
        }
    }

    function cerrar() {
        if (cerrada) return;
        cerrada = true;
        if (stream) stream.getTracks().forEach((t) => t.stop());
        document.removeEventListener('keydown', onEscape);
        overlay.remove();
    }

    btnCancelar.addEventListener('click', () => {
        cerrar();
        alCancelar();
    });
    document.addEventListener('keydown', onEscape);

    navigator.mediaDevices
        .getUserMedia({
            video: { facingMode: 'environment', width: { ideal: 1280 } },
        })
        .then((s) => {
            // Si cancelaron mientras el navegador pedía permiso, no queda
            // una cámara prendida sin overlay.
            if (cerrada) {
                s.getTracks().forEach((t) => t.stop());
                return;
            }
            stream = s;
            video.srcObject = stream;
        })
        .catch((err) => {
            cerrar();
            const denegado = err && (err.name === 'NotAllowedError' || err.name === 'SecurityError');
            alFallar(new Error(denegado
                ? 'Permiso de cámara denegado: habilitalo en el navegador para usarla'
                : 'No se pudo acceder a la cámara: ' + err.message));
        });

    return { card, marco, video, barra, cerrar };
}

/* Mismo chequeo para los dos usos: sin esto, el error del navegador es
   críptico ("undefined is not an object"). */
function camaraNoDisponible() {
    if (!window.isSecureContext) {
        return new Error('La cámara necesita que el sistema esté en https');
    }
    if (!navigator.mediaDevices?.getUserMedia) {
        return new Error('El navegador no soporta acceso a la cámara');
    }
    return null;
}

/* --------------------------------------------------------------------------
   Captura de foto desde webcam
   --------------------------------------------------------------------------

   Abre un overlay con el video de la cámara y devuelve un Blob JPEG al
   capturar. Si el usuario cancela devuelve null. Si la cámara no está
   disponible la promesa se rechaza.

   Uso:
     const blob = await window.webcamCapture();
     if (blob) { ... }
   -------------------------------------------------------------------------- */

window.webcamCapture = function () {
    return new Promise((resolve, reject) => {
        const error = camaraNoDisponible();
        if (error) {
            reject(error);
            return;
        }

        const { video, barra, cerrar } = abrirCamara({
            alCancelar: () => resolve(null),
            alFallar: reject,
        });

        const btnCapturar = document.createElement('button');
        btnCapturar.type = 'button';
        btnCapturar.textContent = 'Capturar';
        btnCapturar.className = 'h-boton px-8 rounded-input bg-primary text-white text-base font-medium hover:bg-primary-hover';
        barra.appendChild(btnCapturar);

        btnCapturar.addEventListener('click', () => {
            const canvas = document.createElement('canvas');
            canvas.width = video.videoWidth || 1280;
            canvas.height = video.videoHeight || 960;
            canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
            canvas.toBlob(
                (blob) => { cerrar(); resolve(blob); },
                'image/jpeg', 0.85
            );
        });
    });
};

/* --------------------------------------------------------------------------
   Lector del código de las etiquetas con la cámara
   --------------------------------------------------------------------------

   Lee el DataMatrix de las etiquetas (lo imprime la Zebra con el ZPL de
   `app/core/etiquetas/motor.py`) y también el código de barras Code 39, y
   devuelve el texto. null si cancelan. Se rechaza
   si no hay cámara, no hay https o niegan el permiso — quien llama lo
   muestra con un toast.

   Motor: `BarcodeDetector` nativo cuando el navegador lo trae con los dos
   formatos (Chrome Android); si no (Safari, Firefox), ZXing desde el CDN,
   cargado recién la primera vez que se abre el lector — no pesa en cada
   pantalla. Cada cuadro da dos recortes: el cuadrado del recuadro guía,
   para el DataMatrix, y una franja ancha y baja por la línea del medio,
   para el Code 39, que es largo.

   Un Code 39 se acepta recién cuando dos lecturas seguidas dan lo mismo:
   un código de barras leído de costado puede dar un texto equivocado, y
   el DataMatrix trae su propia corrección de errores.

   Con `conQr` lee también QR: el canje de gift cards (sesión 12) tiene que
   reconocer el QR de sucursales del PDF para avisar que no es la gift card.

   Uso (ver components/boton_escanear.html):
     const codigo = await window.escanearCodigo();
     const lectura = await window.escanearCodigo({ conQr: true });
   -------------------------------------------------------------------------- */

const ZXING_URL = 'https://unpkg.com/@zxing/library@0.21.3/umd/index.min.js';
let zxingCargando = null;

function cargarZXing() {
    if (window.ZXing) return Promise.resolve(window.ZXing);
    if (!zxingCargando) {
        zxingCargando = new Promise((resolve, reject) => {
            const script = document.createElement('script');
            script.src = ZXING_URL;
            script.onload = () => resolve(window.ZXing);
            script.onerror = () => {
                zxingCargando = null;
                reject(new Error('No se pudo cargar el lector de códigos'));
            };
            document.head.appendChild(script);
        });
    }
    return zxingCargando;
}

/* Los formatos que lee la cámara, con el nombre de `BarcodeDetector`. */
const FORMATOS_LECTOR = ['data_matrix', 'code_39'];

/*
 * Devuelve `async (cuadrado, franja) => {texto, formato} | null` con el
 * motor disponible: `cuadrado` es el recorte del DataMatrix (y del QR, con
 * `conQr`: el código del PDF de una gift card) y `franja`, el del Code 39.
 */
async function prepararDetector(conQr = false) {
    const pedidos = conQr ? [...FORMATOS_LECTOR, 'qr_code'] : FORMATOS_LECTOR;
    if ('BarcodeDetector' in window) {
        try {
            const soportados = await window.BarcodeDetector.getSupportedFormats();
            if (pedidos.every((f) => soportados.includes(f))) {
                const detector = new window.BarcodeDetector({ formats: pedidos });
                return async (cuadrado, franja) => {
                    for (const canvas of [cuadrado, franja]) {
                        const hallados = await detector.detect(canvas);
                        if (hallados.length) {
                            return { texto: hallados[0].rawValue, formato: hallados[0].format };
                        }
                    }
                    return null;
                };
            }
        } catch (e) {
            /* Sigue con ZXing */
        }
    }
    const ZXing = await cargarZXing();
    let delCuadrado = new ZXing.DataMatrixReader();
    if (conQr) {
        delCuadrado = new ZXing.MultiFormatReader();
        const pistas = new Map();
        pistas.set(ZXing.DecodeHintType.POSSIBLE_FORMATS,
                   [ZXing.BarcodeFormat.DATA_MATRIX, ZXing.BarcodeFormat.QR_CODE]);
        delCuadrado.setHints(pistas);
    }
    const lectores = [
        // El formato del cuadrado no importa: solo el Code 39 pide repetir.
        { lector: delCuadrado, formato: 'data_matrix' },
        { lector: new ZXing.Code39Reader(), formato: 'code_39' },
    ];
    const leer = ({ lector, formato }, canvas) => {
        try {
            const imagen = new ZXing.BinaryBitmap(
                new ZXing.HybridBinarizer(new ZXing.HTMLCanvasElementLuminanceSource(canvas))
            );
            return { texto: lector.decode(imagen).getText(), formato };
        } catch (e) {
            // NotFoundException en cada cuadro sin código: es lo normal.
            return null;
        } finally {
            lector.reset?.();
        }
    };
    return async (cuadrado, franja) => leer(lectores[0], cuadrado) || leer(lectores[1], franja);
}

/* Copia al canvas el recorte (sx, sy, ancho, alto) del cuadro del video. */
function recortar(video, canvas, ctx, sx, sy, ancho, alto) {
    canvas.width = ancho;
    canvas.height = alto;
    ctx.drawImage(video, sx, sy, ancho, alto, 0, 0, ancho, alto);
}

window.escanearCodigo = function ({ conQr = false } = {}) {
    return new Promise((resolve, reject) => {
        const error = camaraNoDisponible();
        if (error) {
            reject(error);
            return;
        }

        let activo = true;
        const terminar = (accion) => {
            activo = false;
            accion();
        };

        const { card, marco, video, cerrar } = abrirCamara({
            alCancelar: () => terminar(() => resolve(null)),
            alFallar: (e) => terminar(() => reject(e)),
        });

        // Recuadro guía: cuadrado y centrado, como el DataMatrix. El video
        // se ve en 4:3 apaisado, así que el lado lo da el alto (60%).
        const guia = document.createElement('div');
        guia.className = 'pointer-events-none absolute top-[20%] bottom-[20%] left-1/2 -translate-x-1/2 '
            + 'aspect-square rounded-input border-2 border-white shadow-[0_0_0_9999px_rgba(0,0,0,0.35)]';
        marco.appendChild(guia);
        // Y la línea del medio, de lado a lado, para el código de barras.
        const linea = document.createElement('div');
        linea.className = 'pointer-events-none absolute left-[5%] right-[5%] top-1/2 h-0.5 '
            + '-translate-y-1/2 bg-danger';
        marco.appendChild(linea);

        const ayuda = document.createElement('p');
        ayuda.className = 'px-6 pt-4 text-center text-base text-texto';
        // Que quede centrado importa: el detector de ZXing arranca del medio del recorte, y si
        // cae sobre el número de al lado no encuentra el código.
        ayuda.textContent = conQr
            ? 'Centrá el código del PDF en el recuadro'
            : 'Centrá el cuadradito en el recuadro, o el código de barras sobre la línea';
        card.insertBefore(ayuda, card.lastChild);

        const cuadrado = document.createElement('canvas');
        const ctxCuadrado = cuadrado.getContext('2d', { willReadFrequently: true });
        const franja = document.createElement('canvas');
        const ctxFranja = franja.getContext('2d', { willReadFrequently: true });

        prepararDetector(conQr)
            .then((detectar) => {
                let ultimo = 0;
                let code39Anterior = null;
                const ciclo = async (ahora) => {
                    if (!activo) return;
                    // ~8 lecturas por segundo: más no lee mejor y gasta batería.
                    if (ahora - ultimo >= 125 && video.videoWidth) {
                        ultimo = ahora;
                        // Recorte cuadrado y centrado, un poco más grande
                        // que el recuadro guía: el video puede venir en otra
                        // proporción que la que se ve (`object-cover`), y
                        // que sobre margen no le molesta al lector.
                        const ancho = video.videoWidth;
                        const alto = video.videoHeight;
                        const lado = Math.min(ancho, alto) * 0.7;
                        recortar(video, cuadrado, ctxCuadrado,
                                 (ancho - lado) / 2, (alto - lado) / 2, lado, lado);
                        // La franja del Code 39: 90% del ancho y 30% del
                        // alto, centrada en la línea guía.
                        recortar(video, franja, ctxFranja,
                                 ancho * 0.05, alto * 0.35, ancho * 0.9, alto * 0.3);
                        // Un cuadro que falla no corta la lectura: sin
                        // esto, un error de `detect()` dejaba la cámara
                        // abierta sin leer nunca más.
                        let leido = null;
                        try {
                            leido = await detectar(cuadrado, franja);
                        } catch (e) {
                            leido = null;
                        }
                        let texto = leido?.texto?.trim() || null;
                        if (texto && leido.formato === 'code_39') {
                            // Dos lecturas iguales seguidas (ver arriba).
                            const confirmado = texto === code39Anterior;
                            code39Anterior = texto;
                            if (!confirmado) texto = null;
                        }
                        if (texto && activo) {
                            navigator.vibrate?.(60);
                            cerrar();
                            terminar(() => resolve(texto));
                            return;
                        }
                    }
                    requestAnimationFrame(ciclo);
                };
                requestAnimationFrame(ciclo);
            })
            .catch((e) => {
                cerrar();
                terminar(() => reject(e));
            });
    });
};

/* --------------------------------------------------------------------------
   Integración con HTMX
   -------------------------------------------------------------------------- */

// El backend puede disparar toasts con el header:
//   HX-Trigger: {"toast": {"mensaje": "...", "tipo": "exito"}}
// HTMX convierte ese header en un evento del mismo nombre sobre el body.
document.addEventListener('DOMContentLoaded', function () {
    document.body.addEventListener('toast', function (evt) {
        if (evt.detail) {
            window.toast(evt.detail.mensaje, evt.detail.tipo, evt.detail.duracion);
        }
    });
});

/**
 * Sesión terminada: avisa y manda al login.
 *
 * Con `AuthRefreshMiddleware` en el backend, un 401 significa que la sesión
 * ya no sirve: pasaron los minutos de inactividad, se cumplieron los 7 días
 * o alguien cerró sesión. Es el final del camino, así que no se reintenta
 * nada.
 *
 * `yendoAlLogin` evita que varios requests en paralelo disparen tres toasts y
 * tres redirecciones a la vez.
 */
let yendoAlLogin = false;

function sesionTerminada() {
    if (yendoAlLogin) return;
    yendoAlLogin = true;
    window.toast('Tu sesión venció. Volvé a ingresar.', 'error');
    setTimeout(() => { window.location.href = '/login'; }, 1200);
}

// Envolver `fetch` una sola vez acá evita que cada pantalla tenga que
// acordarse de mirar el 401 (Principio 2: DRY). No renueva ni reintenta: de
// eso se ocupa el middleware, mucho antes de que la respuesta llegue.
const fetchOriginal = window.fetch.bind(window);
window.fetch = async function (...args) {
    // Cada request que sale es actividad, y es exactamente lo que el servidor
    // cuenta para correr la ventana: el reloj de esta pantalla y el de la
    // base miran el mismo hecho.
    document.dispatchEvent(new CustomEvent('sesion:actividad'));

    const respuesta = await fetchOriginal(...args);
    if (respuesta.status === 401) {
        const url = typeof args[0] === 'string' ? args[0] : args[0]?.url || '';
        // El login contesta 401 con las credenciales mal: ahí el 401 es la
        // respuesta esperada, no una sesión caída.
        if (!url.includes('/api/v1/auth/')) sesionTerminada();
    }
    return respuesta;
};

// HTMX no pasa por `fetch` —usa XMLHttpRequest—, así que sus requests se
// cuentan por su propio evento. Sin esto, una pantalla que trabaje solo con
// HTMX vería el cartel mientras la sesión se está renovando sola.
document.addEventListener('htmx:afterRequest', function () {
    document.dispatchEvent(new CustomEvent('sesion:actividad'));
});

/**
 * Aviso de "tu sesión está por vencer", con el botón para seguir.
 *
 * El servidor cierra la sesión después de N minutos sin actividad. Este
 * componente lleva el mismo reloj del lado del navegador para avisar DOS
 * minutos antes: en el punto de venta, que te saquen con una venta a medio
 * cargar cuesta la venta.
 *
 * `minutos` lo inyecta el backend desde la misma constante que aplica la
 * regla (`SESION_INACTIVIDAD_MINUTOS`): dos números que puedan separarse
 * terminarían avisando a destiempo, o no avisando nunca.
 *
 * No cuenta clicks ni teclas a propósito: cuenta REQUESTS, que es lo único
 * que el servidor ve. Mover el mouse no mantiene viva una sesión.
 */
const AVISO_ANTES_MS = 2 * 60 * 1000;

window.avisoSesion = function (minutos) {
    return {
        visible: false,
        restante: '2 minutos',
        vence: 0,
        reloj: null,

        init() {
            document.addEventListener('sesion:actividad', () => this.reiniciar());
            this.reiniciar();
        },

        /** Vuelve a arrancar la cuenta: hubo actividad. */
        reiniciar() {
            this.visible = false;
            this.vence = Date.now() + minutos * 60 * 1000;

            clearInterval(this.reloj);
            this.reloj = setInterval(() => this.mirar(), 1000);
        },

        mirar() {
            const falta = this.vence - Date.now();

            if (falta <= 0) {
                // Se acabó: el próximo request va a volver 401 igual, pero no
                // se espera a que el usuario haga uno para decírselo.
                clearInterval(this.reloj);
                this.visible = false;
                sesionTerminada();
                return;
            }

            this.visible = falta <= AVISO_ANTES_MS;
            if (this.visible) {
                const segundos = Math.ceil(falta / 1000);
                this.restante = segundos > 60
                    ? `${Math.ceil(segundos / 60)} minutos`
                    : `${segundos} segundos`;
            }
        },

        /**
         * "Seguir trabajando": renueva la sesión contra el servidor.
         *
         * Va por `/auth/refresh` —que ya existe y ya corre la ventana— y no
         * por un request cualquiera: así el reloj del navegador y el de la
         * base se reinician por el mismo hecho. Si el servidor dice que no,
         * la sesión ya estaba caída y el 401 hace el resto.
         */
        async seguir() {
            if (!this.visible) return;
            this.visible = false;
            try {
                const resp = await fetch('/api/v1/auth/refresh', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: JSON.stringify({}),
                });
                if (!resp.ok) throw new Error();
                this.reiniciar();
            } catch {
                sesionTerminada();
            }
        },
    };
};

// Cualquier respuesta de error de la API muestra un toast, sin que cada
// pantalla tenga que manejarlo (Principio 2: DRY).
document.addEventListener('htmx:responseError', function (evt) {
    if (evt.detail.xhr.status === 401) {
        sesionTerminada();
        return;
    }

    let mensaje = 'Ocurrió un error al procesar la solicitud.';
    try {
        const cuerpo = JSON.parse(evt.detail.xhr.responseText);
        mensaje = window.mensajeDeError(cuerpo, mensaje);
    } catch (e) {
        /* respuesta no-JSON: se usa el mensaje genérico */
    }
    window.toast(mensaje, 'error');
});

document.addEventListener('htmx:sendError', function () {
    window.toast(window.MENSAJE_SIN_CONEXION, 'error');
});

// Adjunta el fingerprint del dispositivo a cada request de HTMX, para que
// el backend pueda recuperar la identidad cuando no hay cookie.
document.body?.addEventListener('htmx:configRequest', function (evt) {
    if (window.__deviceFingerprint) {
        evt.detail.headers['X-Device-Fingerprint'] = window.__deviceFingerprint;
    }
});

/* --------------------------------------------------------------------------
   Atajos de teclado globales

   Los definidos por el design system: F2 buscar, F10 confirmar, ESC cancelar.
   Cada pantalla decide qué hacer escuchando los eventos que se despachan acá.
   -------------------------------------------------------------------------- */

document.addEventListener('keydown', function (evt) {
    // No interceptar mientras se escribe en un campo, salvo ESC.
    const editando = ['INPUT', 'TEXTAREA', 'SELECT'].includes(
        document.activeElement?.tagName
    );

    switch (evt.key) {
        case 'F2':
            evt.preventDefault();
            document.getElementById('buscador-global')?.focus();
            window.dispatchEvent(new CustomEvent('atajo-buscar'));
            break;

        case 'F10':
            if (editando && document.activeElement.tagName === 'TEXTAREA') return;
            evt.preventDefault();
            window.dispatchEvent(new CustomEvent('atajo-confirmar'));
            break;

        case 'Escape':
            window.dispatchEvent(new CustomEvent('atajo-cancelar'));
            break;
    }
});
