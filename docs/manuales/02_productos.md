# Manual de usuario — Productos

## ¿Para qué sirve este módulo?

El módulo de Productos es el catálogo del sistema. Desde acá se dan de alta los artículos, se administran sus variantes (talle, color, etc.), se cargan fotos y se imprimen las etiquetas.

---

## Listado de productos

Accedé desde el sidebar: **Productos**.

La tabla muestra una fila por cada **variante**, no por producto. Un producto con tres talles ocupa tres filas porque cada una tiene su propio stock y su propia etiqueta.

### Columnas principales

| Columna | Qué muestra |
|---|---|
| SKU | Código interno del sistema |
| Descripción | Nombre del producto + sufijo de variante |
| Categoría | Árbol de categorías |
| Proveedor | Proveedor del artículo |
| Precio USD / Precio $ | Precios actuales |
| Stock | Cantidad disponible en el local o total |
| Estado | Activo / Inactivo |

### Filtros disponibles

| Filtro | Cómo funciona |
|---|---|
| Texto libre | Busca en descripción, SKU y SKU proveedor |
| Categoría | Filtra por rama completa |
| Proveedor | Filtra por proveedor |
| Estado | Todos / Activo / Inactivo |
| Stock 0 | Muestra solo artículos sin stock |

---

## Dar de alta un producto

1. Hacé clic en **"+ Nuevo producto"**.
2. Completá el formulario:

### Campos del formulario

| Campo | Obligatorio | Descripción |
|---|---|---|
| Categoría | Sí | Elegí hasta el último nivel del árbol: un producto va siempre en la última categoría de su rama |
| Proveedor | Sí | Solo en el alta; no se puede cambiar después |
| Descripción | Sí | Nombre del artículo (mínimo 1 carácter) |
| Precio USD | Sí | Precio de costo en dólares |
| SKU Proveedor | No | Código del proveedor para identificar el artículo |
| Descuento % | No | Descuento permanente del producto |
| Peso (gramos) | No | Peso para cálculo de envíos |
| Temporada | No | Atemporal / Otoño-Invierno / Primavera-Verano |
| Foto | No | Una foto inicial (se pueden agregar más desde la ficha) |
| Stock inicial | No | Cantidad en el Centro de Distribución al dar de alta |

> **Descripción duplicada**: el sistema avisa si ya existe un artículo con nombre, categoría y proveedor iguales. Si es el mismo artículo en otro color o talle, usá variantes en vez de crear otro producto.

3. Hacé clic en **"Crear"** (crea el producto con una sola variante base) o **"Crear con variantes"** (abre el formulario de variantes inmediatamente).

---

## Variantes

Un producto puede tener múltiples variantes para representar diferentes talles, colores u otras características.

### Agregar una variante

1. Abrí la ficha del producto (ícono 👁).
2. Hacé clic en **"+ Agregar variante"**.
3. Completá:
   - **Sufijo**: lo que distingue esta variante (ej: `T` para talle, `C` para color). Puede ser un número o cualquier letra, salvo la **I** y la **O**, que se confunden con el 1 y el 0.
   - **Descripción del sufijo**: el valor concreto (ej: `38`, `Rojo`).
   - **SKU Proveedor** (opcional).
   - **Precio USD** (si difiere del producto base).
   - **Ubicación en depósito** (opcional).
4. Hacé clic en **"Agregar"**.

### Editar una variante

1. Abrí la ficha del producto.
2. Hacé clic en el ícono de edición ✏️ de la variante.
3. Modificá los campos y guardá.

---

## Fotos

Cada producto tiene hasta 5 fotos. Las fotos pueden ser del producto completo (compartidas por todas las variantes) o específicas de una variante.

### Subir una foto

1. Abrí la ficha del producto.
2. En la sección de fotos, hacé clic en **"Subir foto"** o **"Tomar foto"** (con cámara).
3. La primera foto que subís se marca como principal automáticamente.

### Cambiar la foto principal

Hacé clic en el ícono de estrella ⭐ de la foto que querés como principal.

### Eliminar una foto

Hacé clic en el ícono de papelera 🗑️ de la foto. Se pide confirmación.

---

## Etiquetas

Las etiquetas se imprimen en las impresoras **Zebra** desde la pantalla **Imprimir etiquetas**. El sistema arma cada etiqueta y se la manda a la impresora que tiene puesto ese rollo, a través del programa **Zebra Browser Print** instalado en la PC (ver el manual de **Ajustes**).

### Llegar a la pantalla de impresión

- **Desde el listado de productos:** el botón con la **impresora** (a la derecha de "Producto") en la fila de la variante.
- **Desde un producto:** abrí la variante en el listado y hacé clic en **"Imprimir etiqueta"**, a la derecha del código cuadrado. Llega con esa variante cargada y tantas copias como su stock.
- **Desde una compra:** en una compra cerrada, **"Imprimir etiquetas"** (ver el manual de Compras).
- **Desde la misma pantalla:** escribí en el buscador al menos 2 caracteres del código, el SKU o la descripción y elegí de la lista (cada opción con su foto), o escaneá el código con el lector: con **Enter** se agrega solo.

Si agregás un producto que ya está en la lista, se le suma una copia.

### Qué imprimir

Cada renglón tiene el código, el producto, la cantidad de **copias** y un tilde para **escribir un texto** en la etiqueta. Con **"+ Solo texto"** se agregan etiquetas sin código, para carteles como "LIQUIDACION 50%".

La forma de la etiqueta sale sola:

| Opción | Cuándo | Cómo sale |
|---|---|---|
| 1 | Sin texto | Código cuadrado y el número al costado |
| 2 | Con texto | Código cuadrado, el texto y el número abajo |
| 3 | Sin código | Solo el texto |

### Tipo de etiqueta e impresora

Arriba de la pantalla hay dos bloques, que se abren con la flecha de la derecha:

- **Tipo de etiqueta:** elegí el rollo (**Múltiple 32×10**, tres por fila, o **Colita 66×11**). Abierto, muestra el tilde **"Algunos productos llevan otra etiqueta"** (para cambiar el tipo renglón por renglón) y el **diseño**.
- **A qué impresora va:** cada tipo de etiqueta va solo a su impresora, y se ve si está **Lista** o **No responde**. Abierto, muestra cuántas etiquetas van, cómo salen (vista previa) y, para la Cuenta Maestra, **Etiqueta de prueba** y **Calibrar rollo**.

### Antes de imprimir

El bloque **"Antes de imprimir"** avisa si un texto no entra en la etiqueta (no deja imprimir), si se achicó o quedó en dos renglones (para revisarlo en la vista previa), si a la última fila de la múltiple le quedan etiquetas en blanco y si la impresora no responde.

Hacé clic en **"Imprimir N etiquetas"**. Si la impresora no recibió la orden, el sistema lo avisa y **esas etiquetas no se dan por impresas**: revisá y volvé a mandarlas.

### Cómo es la etiqueta

Cada etiqueta lleva un **código cuadrado (DataMatrix)** y el número del código en letra grande para poder leerlo y tipearlo. El código cuadrado es el que se lee con la cámara del celular: aunque la etiqueta esté algo gastada o arrugada, se sigue leyendo.

> **Códigos de barras (rayas):** la cámara del celular también lee los **Code 39**: se pone el código sobre la línea roja del medio del recuadro. Las **etiquetas viejas del sistema**, con código de barras Code 128, desde el 20/10/2026 **ya no se leen**. Hay que reimprimirlas para que salgan con el código cuadrado. Mientras tanto, el número se puede tipear a mano.

### Diseños de etiqueta

La Cuenta Maestra puede ajustar los diseños desde **Imprimir etiquetas → Tipo de etiqueta → "Editar diseños"**: tamaño del código cuadrado, letras, márgenes y distancia al doblez de la colita, cada uno con su explicación. Mientras cambiás un valor se ve cómo salen las tres opciones en los dos rollos, sin guardar.

Cada vez que se guarda queda una **versión** nueva, con quién y cuándo; con **"Volver a esta"** se recupera una anterior. También se puede **duplicar** un diseño, **archivarlo** (deja de ofrecerse al imprimir, pero no se pierde) y **bajarlo o subirlo como archivo**.

---

## Categorías

Las categorías forman un árbol de hasta 5 niveles (por ejemplo, *Aros › Plata 925 › Circón*). Se arman desde **Productos → Categorías**.

**Un producto va siempre en la última categoría de su rama**: las promociones, los reportes y la reposición se arman por categoría. El sistema no deja guardar un producto en una categoría que tiene subcategorías, ni desde la pantalla, ni desde la API, ni al importar el Excel: aparece *"'Zapatillas' no es la última categoría: elegí una de sus subcategorías"*.

### Crear una subcategoría debajo de una categoría con productos

Si la categoría ya tiene productos, al crearle una subcategoría dejaría de ser la última. Por eso el sistema pregunta **"¿A dónde pasan los productos?"** (*"'Running' tiene 12 productos: al crearle una subcategoría tienen que pasar a otra categoría"*):

- **A la subcategoría nueva** (viene elegida), o
- a **otra categoría** que sea la última de su rama.

Tocá **"Crear y pasar los productos"**: se crea la subcategoría y los productos pasan todos juntos (queda registrado en la auditoría). El aviso dice cuántos pasaron y a dónde. Con **Cancelar** no se crea nada.

> **Mover una rama** debajo de una categoría con productos no se puede: primero pasá esos productos a otra categoría.

---

## Activar / Desactivar productos

Un producto inactivo (dado de baja) no aparece en la búsqueda para vender, ni en la del cambio, ni en la de una compra. Si igual se busca por código, el sistema lo frena con el aviso *"'Anillo X' está dado de baja: no se puede vender"* (o *cambiar*, *comprar*, *retirar*, según dónde estés).

> En un **cambio**, lo que el cliente **devuelve** se acepta aunque el producto esté dado de baja: es mercadería que vuelve. Lo que no se puede es **llevárselo**.

### Desactivar un producto

- **Individual**: en el listado, usá el switch de Estado de la fila.
- **Masivo**: marcá varios productos con el checkbox y usá **"Desactivar seleccionados"**.

Desactivar un producto apaga **todas** sus variantes. Por eso, antes de desactivar, el sistema se fija si alguna variante todavía tiene stock para vender:

- **Uno solo**: el cartel de confirmación suma cuántas unidades tiene y en qué variantes (por ejemplo, "Talle 12 · 3").
- **Varios**: aparece el aviso **"Hay productos con stock en otra variante"**, con cada producto, el total de unidades y las variantes que las tienen.
  - **"Sacar de la selección"** saca ese producto y no lo desactiva.
  - **"Sacar todos los que tienen stock"** los saca a todos de una vez.
  - **"Desactivar N"** desactiva lo que quedó seleccionado, incluidos los que tienen stock si los dejaste a propósito.
  - **"Volver"** no desactiva nada.

No cuenta el stock de las Ubicaciones Especiales ni el de los productos con stock infinito.

### Filtro de stock 0

Usá el filtro **"Stock 0"** para ver rápidamente todos los artículos sin stock y desactivarlos masivamente si ya no se venden.

> El filtro muestra las **variantes** sin stock. Otra variante del mismo producto puede tener unidades: si es así, el aviso de arriba te lo muestra antes de desactivar.

---

## Historial del Producto

Muestra toda la vida de un producto en un solo informe. Está en **Reportes → Reportes de Producto → Historial del Producto** y requiere permiso de **Reportes** para ver.

### Buscar el producto

Escribí al menos 2 caracteres del **SKU**, de la **descripción** o del **código de etiqueta**. A medida que escribís aparecen los productos que coinciden, cada uno con su foto y su **código de etiqueta** completo (con el último dígito, por ejemplo `AAA01`). Tocá el que quieras para ver su historial.

El producto elegido queda en la dirección de la página: podés guardar el link o compartirlo para volver directo a ese producto.

### Qué muestra

Arriba, una ficha con el precio de venta, el stock actual y la cantidad de variantes. Si el producto está dado de baja, la ficha lo dice en rojo, con **quién lo dio de baja y cuándo** (*"Dado de baja el 12/10/2026 18:40 por Ana Pérez"*). Debajo, cinco partes, cada una ordenada de lo más reciente a lo más viejo:

- **Carga**: cuándo se dio de alta el producto y cada variante, cada ingreso de mercadería (cantidad, dónde y quién) y cada vez que se **dio de baja** o se **reactivó**, con quién y cuándo.
- **Movimientos de stock**: todos los movimientos, con tipo, variante, cantidad, origen → destino, quién lo hizo y su referencia (remito, venta o compra). Un envío entre locales aparece dos veces, una al salir y otra al llegar, y se distinguen: **"Envío · salida"** y **"Envío · recepción"** (si se canceló o rechazó, **"Envío · vuelve al origen"**). Lo mismo con las devoluciones al depósito.
- **Ventas**: un resumen por local (unidades e importe) y el detalle de cada venta. Solo cuentan las ventas confirmadas.
- **Fallas**: los cambios por falla (con quién los autorizó) y las bajas de stock (con su motivo: rotura, robo, merma…).
- **Modificaciones de precio**: los cambios de precio en dólares, de precio de venta o de descuento (antes → después y quién), y cada cambio del dólar del proveedor desde el alta del producto, aclarando si fue masivo o por importación de Excel.

En los cambios de dólar se ve el dólar anterior y el nuevo, no el precio de venta que resultó: ese precio no queda guardado.

### Descargar en PDF

Con el producto elegido, tocá **"Descargar PDF"** para bajar el mismo informe con el logo de la empresa.

---

## Preguntas frecuentes

**¿Puedo cambiar el proveedor de un producto?**
No. El proveedor determina el tipo de cambio para calcular el precio en pesos y no se puede cambiar después del alta.

**¿Cómo se actualiza el precio en pesos?**
Automáticamente cuando cambia el dólar del proveedor. No hace falta tocar nada en el producto.

**¿Puedo borrar un producto?**
Los productos no se borran, se desactivan. Esto preserva el historial de ventas.

**¿Qué es el SKU?**
Un código único que genera el sistema para identificar cada variante. Se usa en las etiquetas y en el punto de venta.

**¿Cómo son los códigos de los productos?**
Los genera el sistema, siempre sin las letras I y O, para que no se confundan con el 1 y el 0. En Soleil tienen tres letras y un número (`AAA0`) y en Mallorca, dos letras y dos números (`AA01`). Si el producto tiene variantes, se suma el sufijo al final (`AA01M`).

**¿Por qué algunos productos tienen un código de cinco números, como 00031?**
Son los productos que vinieron del sistema anterior: conservan el código que tenían, completado con ceros adelante. Se buscan y se escanean igual que los demás (buscar "31" también los encuentra). Los productos que se carguen de ahora en más siguen saliendo con el código de letras y números.

**¿Cambian los códigos de los productos que ya tenía cargados?**
No. Conservan su código de siempre, con la letra de la empresa adelante (`MAA005M`), y sus etiquetas siguen sirviendo. Las variantes nuevas de esos productos también llevan esa letra.

**¿Por qué una venta no aparece en el Historial del Producto?**
Solo se muestran las ventas confirmadas. Las anuladas o las que todavía están en curso no aparecen.
