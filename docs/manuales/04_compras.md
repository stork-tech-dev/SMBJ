# Manual de usuario — Compras a proveedores

## ¿Para qué sirve este módulo?

El módulo de Compras registra las órdenes de compra a proveedores y la recepción de mercadería. Permite hacer seguimiento de qué se pidió, cuándo llegó y a qué precio, y actualizar los precios de costo cuando cambian.

Accedé desde el sidebar: **Compras**.

---

## Listado de compras

La tabla muestra todas las órdenes de compra con su estado actual.

### Estados de una compra

| Estado | Significado |
|---|---|
| Borrador | En preparación, no enviada al proveedor |
| Enviada | Pedido enviado, esperando mercadería |
| Recibida | Mercadería recibida completa |
| Recibida parcial | Se recibió solo parte del pedido |
| Cancelada | La compra no se concretó |

### Filtros disponibles

| Filtro | Cómo funciona |
|---|---|
| Texto libre | Busca en número y notas |
| Proveedor | Filtra por proveedor |
| Estado | Filtra por estado actual |
| Fecha desde / hasta | Rango de fechas |

---

## Crear una nueva compra

1. Hacé clic en **"+ Nuevo ingreso"**. Siempre empieza una compra **nueva**, aunque tengas otras sin cerrar (esas se retoman con "Continuar compra", ver más abajo).
2. Seleccioná el **proveedor** y el **punto de venta**, y tocá **"Registro de compra"**. Desde ese momento la compra queda atada a ese proveedor y a ese punto de venta: ya no se pueden cambiar, y solo se pueden cargar productos de ese proveedor (uno de otro se rechaza con el aviso *"Este producto es de otro proveedor"*). Si te equivocaste, eliminá la compra sin cerrar y empezá otra.
3. Completá los datos de cabecera:
   - Número de orden / referencia del proveedor (opcional).
   - **Fecha de compra** (opcional). No puede ser una fecha futura: el calendario llega hasta hoy y, si se escribe una fecha posterior, aparece *"La fecha de compra no puede ser futura"* y no se guarda.
   - Notas generales (opcional).

> **Destino que no es el depósito.** El punto de venta viene elegido con el **Centro de Distribución**. Si elegís un local, antes de crear la compra el sistema pregunta *"La mercadería va a entrar directo en [local], ¿está bien?"*. Tocá **"Sí, está bien"** si es así; con **Cancelar** no se crea la compra y podés cambiar el destino.

### Agregar ítems

1. En el campo **"Código"**, escaneá el código de la etiqueta o escribí el SKU del artículo.
2. El sistema busca la variante y la agrega a la lista.
3. Ajustá la **cantidad** pedida. Cada producto va **una sola vez** en la compra: si lo buscás de nuevo, aparece en el centro de la pantalla el aviso *"Este producto ya está cargado en la compra"* y no se agrega. Al tocar **"Aceptar"** (o apretar Enter o Escape), el cursor queda en la **cantidad** de ese producto en **"Productos cargados"**, para que la cambies si necesitás más unidades.
4. El **precio USD** se pre-carga con el precio actual del producto; modificalo si el proveedor ofrece un precio distinto para esta compra.
5. Repetí para cada artículo.

> **Cantidades muy grandes.** Si ponés **más de 1.000 unidades** de un producto, el sistema pide confirmación (*"¿Seguro que son 100.000 unidades de Anillo plata?"*): casi siempre es un cero de más. Con **Cancelar**, la línea vuelve a la cantidad que tenía; con **"Sí, está bien"** se guarda.

> Si el código no existe, podés dar de alta el producto directamente desde esta pantalla con el botón **"Nuevo producto"**.

> Un producto **dado de baja** no aparece en la búsqueda y no se puede agregar a la compra: aparece el aviso *"'Anillo X' está dado de baja: no se puede comprar"*. Si hay que volver a comprarlo, primero reactivalo desde Productos.

### Compras sin cerrar (borradores)

Los productos que cargás se guardan solos. Si salís sin cerrar la compra, queda como **compra sin cerrar** y aparece arriba del listado de **Carga de Compras**, con su proveedor, cuándo se inició y cuántos productos tiene. Puede haber **varias** a la vez.

- **"Continuar compra"** abre esa compra para seguir cargándola. Es la única forma de retomarla: "+ Nuevo ingreso" no la toma.
- **"Eliminar borrador"** la borra (pide confirmación y no se puede deshacer).

### Enviar la compra

1. Revisá todos los ítems y cantidades.
2. Hacé clic en **"Marcar como enviada"**.
3. El estado cambia a "Enviada" y ya no se puede editar la lista de ítems.

---

## Recibir mercadería

Cuando llega la mercadería del proveedor:

1. En el listado, buscá la compra en estado "Enviada".
2. Hacé clic en **"Recibir"**.
3. Para cada ítem, ingresá la **cantidad recibida** (viene pre-cargada con la cantidad pedida).
4. Si el precio de algún ítem cambió respecto al pedido, actualizalo.
5. Hacé clic en **"Confirmar recepción"**.

El stock se acredita al **Centro de Distribución** en este momento.

### Recepción parcial

Si no llegó todo el pedido:

1. En la pantalla de recepción, modificá las cantidades recibidas a lo que llegó realmente.
2. Los ítems no recibidos quedan pendientes.
3. Hacé clic en **"Confirmar recepción parcial"**.

El estado de la compra queda en "Recibida parcial" hasta que llegue el resto.

---

## Actualización de precios

Cuando un proveedor cambia sus precios, el sistema puede actualizar los precios de costo de los productos de esa compra.

### Confirmar o rechazar un cambio de precio

1. En el detalle de la compra, buscá los ítems marcados con "Precio modificado".
2. Para cada uno, podés:
   - **Confirmar**: el precio de costo del producto se actualiza al nuevo valor.
   - **Rechazar**: el producto mantiene el precio anterior.

> Solo usuarios con permiso de edición de precios pueden realizar esta acción.

---

## Imprimir etiquetas de una compra

Hay dos formas de imprimir las etiquetas de todo lo que entró en una compra:

- **Desde el listado:** el botón con la **impresora** (a la derecha de "Items", con la leyenda "Imprimir Etiquetas") en la fila de la compra.
- **Desde el detalle:** en una compra cerrada, el botón **"Imprimir etiquetas"**.

Las dos llevan a la pantalla **Imprimir etiquetas** con todos los productos de la compra cargados, una copia por unidad comprada (la cantidad se puede cambiar). El resto se explica en el manual de Productos, sección **Etiquetas**.

---

## Exportar una compra

Desde el detalle de la compra, hacé clic en **"Exportar PDF"** o **"Exportar XLS"** para descargar el detalle completo.

---

## Preguntas frecuentes

**¿Puedo editar una compra después de marcarla como enviada?**
No se pueden agregar ni quitar ítems, pero sí ajustar cantidades y precios al momento de recibir.

**¿Dónde entra el stock al recibir?**
Siempre al Centro de Distribución. Desde ahí se distribuye a los locales con remitos.

**¿Qué pasa si el precio que cobró el proveedor es distinto al que está en el sistema?**
Podés actualizar el precio al momento de recibir. El sistema registra el cambio y te permite confirmar o rechazar la actualización del precio de costo.

**¿Puedo cancelar una compra?**
Sí, mientras esté en estado Borrador o Enviada. Las compras recibidas no se pueden cancelar.
