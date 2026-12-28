# Manual de usuario — Configuración

## ¿Para qué sirve este módulo?

El módulo de Configuración centraliza los parámetros del sistema: medios de pago, planes de cuotas, motivos de descuento y promociones. Solo pueden acceder usuarios con los permisos correspondientes (normalmente Cuenta Maestra y, en algunos casos, Supervisor).

Accedé desde el sidebar: **Configuración**.

---

## Medios de pago

Los medios de pago son las formas en que los clientes pueden pagar: efectivo, débito, crédito, transferencia, etc.

### Ver los medios de pago

Accedé desde: **Configuración → Medios de pago**.

La tabla muestra todos los medios de pago con su estado y si soportan cuotas.

### Dar de alta un medio de pago

1. Hacé clic en **"+ Nuevo medio de pago"**.
2. Ingresá el nombre (ej: "Tarjeta Visa").
3. Indicá si soporta cuotas.
4. Hacé clic en **"Crear"**.

### Editar un medio de pago

1. Hacé clic en el ícono de edición ✏️.
2. Modificá los datos.
3. Guardá los cambios.

### Desactivar un medio de pago

Los medios de pago **no se borran**: las ventas ya cobradas apuntan a ellos y borrarlos dejaría esos registros sin referencia.

Usá el switch de Estado para desactivarlos. Un medio inactivo no aparece en el punto de venta.

---

## Planes de cuotas

Los planes de cuotas se configuran para cada medio de pago que soporta cuotas.

### Ver planes de un medio de pago

En el listado de medios de pago, hacé clic en **"Ver planes"** del medio correspondiente.

### Agregar un plan de cuotas

1. Hacé clic en **"+ Nuevo plan"**.
2. Completá:
   - **Cantidad de cuotas** (ej: 3, 6, 12).
   - **Recargo al cliente** (%): lo que paga de más el cliente por pagar en cuotas.
   - **Costo del medio** (%): lo que cobra la terminal o el banco (no afecta el precio al cliente).
3. Hacé clic en **"Agregar"**.

> El recargo al cliente y el costo del medio son dos campos distintos. El costo del medio es solo informativo — no se suma al precio de la venta.

> **Importante:** si un medio de pago tiene planes cargados, al cobrar una venta con ese medio **hay que elegir uno de sus planes**: ya no aparece la opción "Un pago". Si querés que se pueda cobrar en un solo pago con ese medio (por ejemplo, la tarjeta de crédito), cargale un plan de **1 cuota** sin recargo.

### Desactivar un plan

Los planes no se borran. Desactivalos con el switch de Estado. Un plan inactivo no aparece en el punto de venta. Si un medio queda sin ningún plan activo, se vuelve a cobrar en un pago, sin elegir plan.

---

## Motivos de descuento

Los motivos de descuento son las razones por las que una vendedora puede aplicar un descuento: empleado, mayorista, promoción especial, etc.

Accedé desde: **Configuración → Motivos de descuento**.

### Dar de alta un motivo

1. Hacé clic en **"+ Nuevo motivo"**.
2. Ingresá el nombre del motivo.
3. Indicá si el motivo **habilita cuotas sin interés** (ej: el descuento de empleado puede incluir cuotas sin recargo).
4. Opcionalmente, ingresá un **porcentaje sugerido** (en múltiplos de 5: 5%, 10%, 15%...).
5. Si el descuento lo tiene que dar alguien con más responsabilidad, marcá **"No seleccionable por vendedor"**: el motivo no aparece en la lista del **%** de la venta para el rol Vendedor, y tampoco lo puede aplicar. Supervisoras y dueños lo siguen viendo.
6. Hacé clic en **"Finalizar"**.

> El porcentaje sugerido es solo una preselección para la vendedora; puede cambiarlo al aplicar el descuento si tiene permiso.

### La tabla de motivos

Por cada motivo se ve: nombre (con una marca **Empleadas** o **Cumpleaños** si es el de esos descuentos automáticos, y un ícono con la nota interna si tiene), % sugerido, si habilita cuotas sin interés, si **lo ve el vendedor**, la **vigencia** (o "Siempre") y el estado. Las sucursales y medios de pago a los que se limita se ven al editarlo. Se puede filtrar por nombre, por cuotas sin interés, por si lo ve el vendedor y por activos.

### Desactivar un motivo

Los motivos no se borran. Las ventas ya realizadas con ese motivo mantienen el registro. Usá el switch de Estado para desactivarlos.

---

## Promociones

Las promociones permiten configurar descuentos automáticos que se aplican al agregar ciertos productos al carrito.

Accedé desde: **Configuración → Promociones**.

> El Supervisor también puede crear y editar promociones, aunque no tenga acceso a los demás ítems de configuración.

### Tipos de promoción

| Tipo | Cómo funciona |
|---|---|
| Porcentaje | Descuento de X% sobre los artículos incluidos |
| 2×1 / 3×2 | El cliente lleva N artículos y paga M |

### Crear una promoción

1. Hacé clic en **"+ Nueva promoción"**.
2. Ingresá el nombre de la promoción.
3. Seleccioná el tipo.
4. Definí el **alcance**: qué productos o categorías aplican.
   - Podés agregar categorías completas (incluye todos los subproductos de esa categoría) o productos individuales.
5. Definí las fechas de vigencia (inicio y fin).
6. Hacé clic en **"Crear"**.

### Activar y desactivar promociones

Una promoción puede estar activa (configurada) pero fuera de vigencia (las fechas no coinciden con hoy). Son dos cosas distintas:

- **Activa/Inactiva**: switch de Estado. Una promoción inactiva nunca aplica.
- **Vigente**: si la fecha de hoy cae entre inicio y fin. Aparece como indicador en el listado.

Las promociones no se borran: las ventas ya confirmadas guardan la referencia a la promoción que aplicó.

---

## Gift cards (solo Cuenta Maestra)

En **Configuración → Gift cards** se define:

- **Gift cards virtuales**:
  - **Vencimiento**, en meses desde que se emite. 12 = un año calendario (mismo día y mes). Las ya emitidas conservan su vencimiento.
  - **Monto mínimo** y **monto máximo** para vender una gift card. Vacíos = sin límite.
- **Gift card física**: si se pueden canjear y **cuánto vale** cada una (lo que se reconoce en el canje; no lleva código de ticket).
- **Gift cards de plataforma**: si se pueden canjear, y la lista de **plataformas** (dar de alta con **"Nueva plataforma"**).

Si una opción está deshabilitada, ese tipo de canje no aparece en Cambios.

---

## Proveedores: valor del dólar

El precio de venta de cada producto sale de su precio en dólares por el **dólar de su proveedor**. Cuando cambia el dólar de un proveedor, el sistema recalcula solo los precios de todos sus productos.

### Nombre del proveedor

No puede haber dos proveedores con el mismo nombre. Al dar de alta uno, o al cambiarle el nombre, si ya existe otro igual aparece *"Ya existe un proveedor con ese nombre: ABRIDORES LILI"* y no se guarda. No importan las mayúsculas, los espacios de más ni las tildes: "ABRIDORES LILI" y "abridores  lili" son el mismo. También cuentan los proveedores desactivados o inhabilitados (el aviso lo aclara): en ese caso, reactivá el que ya existe en vez de crear otro.

### Controles al cambiar el dólar

Valen igual al cambiar el dólar de un proveedor, en el cambio masivo y al importar el Excel:

- **Tiene que ser mayor a 0.** Un 0 o un valor negativo no se acepta: aparece *"El dólar tiene que ser mayor a 0"*. En el cambio masivo lo avisa ya la vista previa, también si el porcentaje deja algún dólar en 0 o menos (por ejemplo, −100%), y el botón **"Aplicar cambio"** queda deshabilitado.
- **Si cambia más de un 30%, pide confirmación.** Casi siempre es un error de tipeo (1.500 → 15.000), y aplicarlo recalcula el precio de todos los productos. El cartel muestra, por cada proveedor, el **valor anterior**, el **nuevo** y cuánto cambia (*"Distribuidora Norte: antes $ 1.000, ahora $ 15.000 (+1.400%)"*). Vale para subas y bajas; un 30% justo no pregunta. Si cancelás, no se cambia nada.

La lista de proveedores muestra **25 por página**; abajo están los botones para pasar de página. Los filtros buscan en todos los proveedores, no solo en la página que estás viendo.

### Historial del dólar de un proveedor

Al **editar** un proveedor, abajo se ve el **Historial del dólar**: cada cambio con su **fecha**, el valor **anterior** y el **nuevo**, el **origen** (manual, masivo o importación de Excel) y el **usuario** que lo hizo.

### Cambio masivo del dólar

Desde **Proveedores → Cambio masivo** se cambia el dólar de varios proveedores a la vez, con un **valor fijo** (el mismo para todos) o un **porcentaje** (sobre el dólar actual de cada uno). Antes de aplicar se ve una vista previa con el dólar actual, el nuevo y la **variación** de cada proveedor (en rojo si pasa del 30%). También se puede importar desde una planilla de Excel.

- **Los que quedan afuera:** si un proveedor ya tiene ese valor, no cambia. En la vista previa su fila dice *"Ya tiene ese valor: queda afuera"* y arriba se listan sus nombres; después de aplicar, el aviso de éxito dice cuántos se actualizaron y cuáles quedaron afuera.
- **Excel con saltos grandes:** si alguna fila cambia más de un 30%, no se aplica ninguna y aparece la confirmación con esas filas. Al confirmar se importa el mismo archivo.

Al pie de esa pantalla está el **Historial de cambios masivos**: cada cambio una sola vez, con su **fecha**, si fue **valor fijo o porcentaje** y cuánto, **quién lo hizo** y **a qué proveedores se aplicó** (con el dólar anterior y el nuevo de cada uno). Los proveedores que ya tenían ese valor no figuran, porque no cambiaron.

> Los cambios masivos hechos antes del 26/11/2026 se armaron a partir del historial de cada proveedor y figuran como **"reconstruido"**: el porcentaje se calculó con los valores anterior y nuevo, así que puede estar redondeado.

---

## Preguntas frecuentes

**¿Puedo borrar un medio de pago que creé por error?**
No. Los medios de pago se desactivan, no se borran. Si lo creaste por error y todavía no se usó en ninguna venta, contactá al soporte técnico para evaluarlo.

**¿Las promociones se aplican automáticamente?**
Sí. Cuando la vendedora agrega productos al carrito, el sistema detecta si aplica alguna promoción vigente y la aplica solo.

**¿Cuántas promociones pueden estar activas al mismo tiempo?**
No hay límite. Si dos promociones aplican al mismo artículo, el sistema aplica la que sea más beneficiosa para el cliente.

**¿Puedo cambiar las fechas de una promoción que ya empezó?**
Sí. Las ventas ya realizadas no se modifican (guardaron el precio y la promoción que aplicó); solo las ventas futuras usan las nuevas fechas.

**¿Qué pasa si desactivo el medio de pago "Efectivo"?**
No va a aparecer en el punto de venta. Asegurate de desactivarlo solo si tenés razón de hacerlo — en la mayoría de los locales el efectivo siempre debe estar disponible.
