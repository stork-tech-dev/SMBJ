/* ==========================================================================
   Ajustes → Gestión de la base de datos (solo Cuenta Maestra).

   Primero pide la segunda clave contra la API, que deja el permiso en una
   cookie HttpOnly de pocos minutos (este script nunca ve el token). Con el
   permiso vigente muestra las tres importaciones; cada una sube su .xlsx.
   Los mensajes del backend se muestran tal cual.
   ========================================================================== */

const API_GESTION_BD = '/api/v1/gestion-bd';

const OPCIONES_IMPORTACION = [
    {
        tipo: 'proveedores',
        nombre: 'Importar proveedores',
        descripcion: 'Columna A: nombre · Columna B: dólar. Crea los nuevos y actualiza el dólar '
            + 'de los que ya existen. Si hay un error no se importa nada.',
    },
    {
        tipo: 'categorias',
        nombre: 'Importar categorías de productos',
        descripcion: 'Columnas A–E: niveles · F: cantidad de niveles · G: código de orden. '
            + 'Crea las ramas que faltan y reutiliza las existentes. Si hay un error no se importa nada.',
    },
    {
        tipo: 'productos',
        nombre: 'Importar productos',
        descripcion: 'A: código · B: descripción · C: SKU proveedor · D: proveedor · E–I: categoría · '
            + 'J: precio USD · K: stock inicial (al CD). El código se conserva con ceros a 5 (31 → 00031). '
            + 'Si el código ya existe actualiza los datos sin sumar stock. Puede tardar unos minutos.',
    },
];

/* "98 creados · 5 actualizados · 0 sin cambios", y los inactivos si hubo:
   un número solo no dice que las filas sin cambios se leyeron bien. */
function resumenImportacion(r) {
    let texto = `Importación aplicada: ${r.creados} creado(s) · ${r.actualizados} actualizado(s)`
        + ` · ${r.sin_cambios} sin cambios`;
    if (r.inactivos && r.inactivos.length) {
        texto += `. Siguen dados de baja: ${r.inactivos.join(', ')}`;
    }
    return texto;
}

function gestionBaseDatos() {
    return {
        cargando: true,
        configurada: false,
        habilitado: false,
        expiraEn: null,
        clave: '',
        ingresando: false,
        opciones: OPCIONES_IMPORTACION,
        archivos: { proveedores: null, categorias: null, productos: null },
        // Errores por fila de la última importación de cada opción.
        errores: { proveedores: [], categorias: [], productos: [] },
        procesando: null,
        confirmacion: { abierta: false, titulo: '', mensaje: '', accion: () => {} },
        _vencimiento: null,

        async cargar() {
            try {
                this.tomar(await window.pedir(`${API_GESTION_BD}/acceso`));
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.cargando = false;
            }
        },

        tomar(estado) {
            this.configurada = estado.configurada;
            this.habilitado = estado.habilitado;
            this.expiraEn = estado.expira_en ? new Date(estado.expira_en) : null;
            this.programarVencimiento();
        },

        /* Al vencer el permiso se vuelve a pedir la clave sin recargar: si
           no, el próximo "Procesar" fallaría con un 403 sin explicación. */
        programarVencimiento() {
            clearTimeout(this._vencimiento);
            if (!this.expiraEn) return;
            const falta = this.expiraEn.getTime() - Date.now();
            this._vencimiento = setTimeout(() => {
                this.habilitado = false;
                window.toast('El acceso venció. Ingresá la clave otra vez.', 'error');
            }, Math.max(falta, 0));
        },

        horaVencimiento() {
            return this.expiraEn
                ? this.expiraEn.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' })
                : '';
        },

        async ingresar() {
            this.ingresando = true;
            try {
                const r = await window.pedir(`${API_GESTION_BD}/acceso`, {
                    method: 'POST', body: JSON.stringify({ clave: this.clave }),
                });
                this.tomar({ configurada: true, habilitado: true, expira_en: r.expira_en });
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                // La clave no queda en memoria ni en el input, salga bien o mal.
                this.clave = '';
                this.ingresando = false;
            }
        },

        async salir() {
            try {
                await window.pedir(`${API_GESTION_BD}/acceso`, { method: 'DELETE' });
            } catch (e) {
                window.toast(e.message, 'error');
            }
            this.tomar({ configurada: this.configurada, habilitado: false, expira_en: null });
        },

        confirmar(op) {
            this.confirmacion = {
                abierta: true,
                titulo: `¿${op.nombre}?`,
                mensaje: `Se va a procesar «${this.archivos[op.tipo].name}».`,
                accion: () => {
                    this.confirmacion.abierta = false;
                    this.importar(op);
                },
            };
        },

        elegirArchivo(op, file) {
            this.archivos[op.tipo] = file || null;
            this.errores[op.tipo] = [];
        },

        async importar(op) {
            this.procesando = op.tipo;
            try {
                const fd = new FormData();
                fd.append('archivo', this.archivos[op.tipo]);
                // `window.pedir` fuerza JSON cuando hay body: el FormData va con fetch.
                const resp = await fetch(`${API_GESTION_BD}/importar/${op.tipo}`, {
                    method: 'POST', credentials: 'same-origin', body: fd,
                });
                const datos = await resp.json().catch(() => ({}));
                if (resp.status === 403) this.habilitado = false;
                if (!resp.ok) throw new Error(datos.detail || 'No se pudo procesar el archivo');
                this.errores[op.tipo] = datos.errores || [];
                if (this.errores[op.tipo].length) {
                    window.toast(
                        `${this.errores[op.tipo].length} error(es): no se importó nada`, 'error', 6000,
                    );
                    return;
                }
                window.toast(resumenImportacion(datos), 'exito', 8000);
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.procesando = null;
            }
        },
    };
}
