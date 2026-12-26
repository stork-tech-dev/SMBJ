/* ==========================================================================
   Ajustes → Gestión de la base de datos (solo Cuenta Maestra).

   Primero pide la segunda clave contra la API, que deja el permiso en una
   cookie HttpOnly de pocos minutos (este script nunca ve el token). Con el
   permiso vigente muestra las importaciones desde Excel; cada una sube su .xlsx.
   Las fotos de productos se importan desde una carpeta, en tandas.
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
    {
        tipo: 'stock',
        nombre: 'Actualizar stock',
        descripcion: 'C: código · desde la E: un punto de venta por columna, con su código en la fila 1 '
            + '(STC, MPO…). Reemplaza el stock de cada producto en cada uno de esos puntos de venta '
            + 'por el del archivo; los demás no se tocan, y las columnas de puntos de venta que el sistema '
            + 'no tiene se ignoran. Si hay un error no se cambia nada.',
        resumen: (r) => `Stock actualizado: ${r.actualizados} producto(s) con cambios`
            + ` · ${r.sin_cambios} sin cambios`
            + (r.omitidos.length ? ` · ${r.omitidos.length} salteado(s)` : ''),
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

/* Fotos de productos: tandas chicas, para que cada pedido sea corto y un
   corte a mitad de camino pierda poco (lo ya subido queda guardado). */
const FOTOS_POR_TANDA = 20;
const EXTENSIONES_FOTO = ['.jpg', '.jpeg', '.png', '.gif', '.webp'];

const fotosVacias = () => ({
    archivos: [], procesando: false, total: 0, hechas: 0, resultado: null, errores: [],
});

/* Solo las imágenes sueltas en la carpeta elegida: ni subcarpetas ni ocultos
   (.DS_Store, Thumbs.db). `webkitRelativePath` es "carpeta/archivo.jpg". */
function imagenesDeLaCarpeta(lista) {
    return Array.from(lista || []).filter((f) => {
        const partes = (f.webkitRelativePath || f.name).split('/');
        const nombre = f.name.toLowerCase();
        return partes.length <= 2 && !nombre.startsWith('.')
            && EXTENSIONES_FOTO.some((ext) => nombre.endsWith(ext));
    });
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
        archivos: { proveedores: null, categorias: null, productos: null, stock: null },
        // Errores por fila de la última importación de cada opción.
        errores: { proveedores: [], categorias: [], productos: [], stock: [] },
        // Filas que se leyeron bien pero no se aplicaron, con el motivo (stock).
        omitidos: { proveedores: [], categorias: [], productos: [], stock: [] },
        procesando: null,
        fotos: fotosVacias(),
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
            this.omitidos[op.tipo] = [];
        },

        numero: (n) => Number(n || 0).toLocaleString('es-AR'),

        elegirCarpeta(lista) {
            this.fotos = { ...fotosVacias(), archivos: imagenesDeLaCarpeta(lista) };
            if (lista && lista.length && !this.fotos.archivos.length) {
                window.toast('La carpeta no tiene imágenes (JPG, PNG, GIF o WebP)', 'error');
            }
        },

        confirmarFotos() {
            this.confirmacion = {
                abierta: true,
                titulo: '¿Importar fotos de productos?',
                mensaje: `Se van a revisar ${this.numero(this.fotos.archivos.length)} imágenes y subir `
                    + 'las que tienen producto.',
                accion: () => {
                    this.confirmacion.abierta = false;
                    this.importarFotos();
                },
            };
        },

        resumenFotos() {
            const r = this.fotos.resultado;
            const filas = [
                ['Fotos asociadas', r.asociadas],
                ['Ya estaban importadas', r.ya_estaban],
                ['Productos que ya tenían 5 fotos', r.con_5_fotos],
                ['Sin producto con ese código', r.sin_producto],
                ['Con nombre que no es un código', r.nombre_invalido],
                ['Con error', this.fotos.errores.length],
            ];
            return filas.filter(([, v], i) => i === 0 || v);
        },

        /* 1) Los nombres, para saber cuáles tienen producto. 2) Solo esas, en
           tandas, sumando el resultado de cada una. */
        async importarFotos() {
            const f = this.fotos;
            f.procesando = true;
            f.resultado = null;
            f.errores = [];
            f.hechas = 0;
            f.total = 0;
            try {
                const analisis = await window.pedir(`${API_GESTION_BD}/fotos/analizar`, {
                    method: 'POST', body: JSON.stringify({ nombres: f.archivos.map((a) => a.name) }),
                });
                const porNombre = new Map(f.archivos.map((a) => [a.name, a]));
                const aSubir = analisis.asociables.map((x) => porNombre.get(x.nombre)).filter(Boolean);
                const total = {
                    asociadas: 0, ya_estaban: 0, con_5_fotos: 0,
                    sin_producto: analisis.sin_producto, nombre_invalido: analisis.nombre_invalido,
                };
                f.total = aSubir.length;

                for (let i = 0; i < aSubir.length; i += FOTOS_POR_TANDA) {
                    const fd = new FormData();
                    aSubir.slice(i, i + FOTOS_POR_TANDA).forEach((a) => fd.append('archivos', a, a.name));
                    // `window.pedir` fuerza JSON cuando hay body: el FormData va con fetch.
                    const resp = await fetch(`${API_GESTION_BD}/fotos`, {
                        method: 'POST', credentials: 'same-origin', body: fd,
                    });
                    const datos = await resp.json().catch(() => ({}));
                    if (resp.status === 403) {
                        this.habilitado = false;
                        throw new Error('El acceso venció: ingresá la clave y volvé a procesar. '
                            + 'Lo ya importado no se repite.');
                    }
                    if (!resp.ok) throw new Error(window.mensajeDeError(datos, 'No se pudieron subir las fotos'));
                    ['asociadas', 'ya_estaban', 'con_5_fotos', 'sin_producto'].forEach((k) => {
                        total[k] += datos[k];
                    });
                    f.errores.push(...datos.errores);
                    f.hechas = Math.min(i + FOTOS_POR_TANDA, aSubir.length);
                    f.resultado = { ...total };
                }
                f.resultado = total;
                window.toast(`Importación terminada: ${this.numero(total.asociadas)} foto(s) asociada(s)`,
                    'exito', 8000);
            } catch (e) {
                window.toast(e.message, 'error', 8000);
            } finally {
                f.procesando = false;
            }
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
                if (!resp.ok) throw new Error(window.mensajeDeError(datos, 'No se pudo procesar el archivo'));
                this.errores[op.tipo] = datos.errores || [];
                this.omitidos[op.tipo] = datos.omitidos || [];
                if (this.errores[op.tipo].length) {
                    window.toast(
                        `${this.errores[op.tipo].length} error(es): no se importó nada`, 'error', 6000,
                    );
                    return;
                }
                window.toast((op.resumen || resumenImportacion)(datos), 'exito', 8000);
            } catch (e) {
                window.toast(e.message, 'error');
            } finally {
                this.procesando = null;
            }
        },
    };
}
