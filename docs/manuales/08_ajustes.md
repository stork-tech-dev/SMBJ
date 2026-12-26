# Manual de usuario — Ajustes

## ¿Para qué sirve este módulo?

Ajustes reúne los parámetros que cambian el comportamiento de todo el sistema y la configuración de las impresoras de etiquetas. Es **exclusivo de la Cuenta Maestra**.

Accedé desde el sidebar: **Ajustes** (abajo de todo). Se abre una página con tres tarjetas:

- **Parámetros generales:** precios, descuentos, señas, puntos y plazos de cambio.
- **Impresoras:** las impresoras Zebra de etiquetas, qué rollo imprime cada una y sus ajustes.
- **Gestión de la base de datos:** carga masiva de proveedores, categorías, productos y stock desde planillas de Excel, y de las fotos de los productos.

---

## Parámetros generales

| Parámetro | Para qué |
|---|---|
| Redondeo de precios | Múltiplo al que se redondean los precios de venta |
| Máximo por producto | Tope del descuento propio de cada producto |
| Tope total en la venta | La suma del descuento del producto y el de la venta no puede pasarlo |
| Paso de los porcentajes | La vendedora elige el descuento de una lista que va de este valor en este valor |
| Vigencia de las señas | Días desde que se deja la seña hasta que vence |
| Pesos por punto | Cuántos pesos de compra suman un punto. Cuenta lo que valen los productos con sus descuentos; el recargo por pagar en cuotas no suma puntos |
| Plazo habitual de cambio | Pasado este plazo, el cambio avisa (no se bloquea) |

Al guardar, el sistema pide **dos confirmaciones**: primero muestra qué cambia (antes → después) y después pide aplicarlo. Los cambios rigen desde que se guardan: las ventas, señas y puntos ya registrados no cambian.

---

## Impresoras

### Qué hace falta en cada PC

Las etiquetas salen por **Zebra Browser Print**, un programa gratis de Zebra que va instalado en cada PC desde donde se imprime. El sistema arma la etiqueta y Browser Print se la pasa a la Zebra.

1. Instalar Browser Print (una vez por PC) y aceptar la licencia y el aviso de seguridad que abre el navegador.
2. En la configuración de Browser Print (clic en el iconito de Zebra al lado del reloj → **Settings**), **tildar "Driver Search"**. Sin esto no ve las Zebra compartidas desde otra PC. Hay que hacerlo con **cada usuario de Windows** que use esa PC.
3. La PC que tiene conectada cada Zebra tiene que estar **prendida y sin suspender**.

### Ver las impresoras

Arriba de la pantalla se ve si **Browser Print responde en esta PC** y cuántas impresoras ve. **"Volver a buscar en Browser Print"** vuelve a preguntar.

Cada impresora cargada muestra si Browser Print **la ve** o **no la ve**.

### Agregar una impresora

- Si Browser Print ve una impresora que no está cargada, aparece en un aviso con el botón **"Agregar como impresora nueva"**. Si en realidad es una que **cambió de nombre**, no la agregues: elegí el nombre nuevo en su ficha y guardá.
- También se puede agregar **a mano**, por si en ese momento no está conectada: **"+ Agregar"**, con un nombre para mostrar y el nombre exacto con el que la ve Browser Print (por ejemplo `\\STELLA\ZDesigner GC420t (EPL)`).

### Qué impresora imprime cada tipo de etiqueta

Cada tipo de etiqueta (**Múltiple 32×10** y **Colita 66×11**) tiene **una** impresora asignada: la que tiene puesto ese rollo. Al imprimir no se elige impresora, así no se manda una colita a la Zebra que tiene el rollo de la múltiple. Un tipo **sin impresora no se puede imprimir**.

Elegí la impresora de cada tipo y hacé clic en **"Guardar"**.

### La ficha de cada impresora

| Dato | Para qué |
|---|---|
| Nombre | Para reconocerla en las pantallas |
| Nombre en Browser Print | Cómo la encuentra el sistema |
| Corrimiento horizontal y vertical (mm) | Si la etiqueta sale corrida |
| Oscuridad (0 a 30) | Muy clara no se lee; muy oscura se empasta. 14 es la del sistema anterior |
| Velocidad (2 a 6) | Más lenta imprime más nítido. 2 es la más lenta |

Si una etiqueta sale corrida o clara, **se corrige acá**, no en Browser Print: estos ajustes van dentro de cada etiqueta que se manda a esa impresora.

- **Etiqueta de prueba:** guarda la ficha y manda una fila de prueba con esos ajustes.
- **Calibrar rollo:** la Zebra avanza algunas etiquetas en blanco para medir el rollo. Usalo cuando se cambia el rollo o la cinta y las etiquetas salen corridas.
- **Quitar:** saca la impresora. No se puede si tiene asignado un tipo de etiqueta: primero asigná otra.

---

## Gestión de la base de datos

Sirve para cargar de una vez los datos del sistema anterior: proveedores, el árbol de categorías, los productos, su stock en cada punto de venta y sus fotos.

### Entrar

Al tocar la tarjeta, el sistema pide una **segunda clave**, distinta de la tuya. La conoce solo quien administra el sistema. Con la clave correcta, la sección queda habilitada por unos minutos; el horario hasta el que dura se ve arriba. Al vencer, vuelve a pedirla. Con **Salir** la cerrás antes.

Si se equivoca la clave cinco veces seguidas, la sección queda bloqueada durante 15 minutos. Todos los intentos quedan registrados en la auditoría.

### Importar

Hay una tarjeta por cada importación. En cada una:

1. Elegí el archivo. Tiene que ser un **.xlsx** (si tenés un .xls viejo, abrilo en Excel y guardalo como .xlsx).
2. Tocá **Procesar** y confirmá.

Importá en este orden: **proveedores, categorías, productos y stock**. Los productos buscan su proveedor y su categoría por el nombre, y el stock busca el producto por su código, así que esos tienen que estar cargados antes.

**Si alguna fila tiene un problema, no se importa nada.** La tarjeta muestra la lista de errores con el número de fila del Excel ("Fila 12: el precio USD tiene que ser mayor a cero"). Corregí esas filas y volvé a subir el archivo.

Si sale bien, aparece un resumen: cuántos se crearon, cuántos se actualizaron y cuántos ya estaban igual.

**Se puede subir el mismo archivo más de una vez:** lo que ya existe no se duplica. Los nombres se comparan sin importar mayúsculas, tildes ni espacios de más.

### Qué lleva cada planilla

| Importación | Columnas | Si ya existe |
|---|---|---|
| Proveedores | A: nombre · B: valor del dólar | Se actualiza su dólar (y con él los precios de sus productos) |
| Categorías | A a E: niveles 1 a 5 · F: cuántos niveles tiene la fila · G: código de orden (por ejemplo 01.01.02) | Se reutiliza y, si cambió, se corrige su orden |
| Productos | A: código · B: descripción · C: SKU del proveedor · D: proveedor · E a I: niveles de la categoría · J: precio USD · K: stock inicial | Se actualizan descripción, SKU del proveedor, categoría y precio. El stock **no** se vuelve a sumar |

Sobre los productos:

- **Conservan su código** del sistema anterior, completado con ceros hasta cinco cifras: el 31 queda **00031**. La etiqueta es ese código con su último dígito de control.
- El **precio en pesos** se calcula con el dólar del proveedor, igual que en el alta de un producto.
- El **stock inicial** entra al Centro de Distribución.
- Si dos productos tienen la misma descripción, proveedor y categoría, el segundo queda con su código al final: "Aro de acero (1234)". Después lo podés renombrar desde la ficha del producto.
- La importación de productos **puede tardar unos minutos**. No cierres la pantalla hasta que aparezca el resumen.
- Cada producto va en la **última categoría** de su rama. Una fila con una categoría que tiene subcategorías da el error *"La categoría 'Aros' no es la última: elegí una subcategoría"*.

Sobre las categorías: si una fila crea una subcategoría debajo de una categoría que **ya tiene productos**, da el error *"'Aros › Plata 925' tiene 12 productos: pasalos a otra categoría antes de crearle subcategorías"*. Hacelo desde la pantalla de Categorías, que pregunta a dónde pasan.

### Actualizar stock

Carga el stock **actual** de cada producto en cada punto de venta, a partir del reporte "Productos por Pto. de Vta." del sistema anterior. Se usa en la tarjeta **"Actualizar stock"**, igual que las otras planillas.

Cómo tiene que ser la planilla:

- **Columna C:** el código del producto (el 31 es el producto **00031**).
- **Desde la columna E:** un punto de venta por columna, con su **código en la fila 1** (STC, MPO, MJK…). La lectura termina en la columna **TOTAL**, que no se usa.
- **Cada celda de cantidad es obligatoria** y tiene que ser un número entero.

Qué hace:

- La cantidad de la planilla **reemplaza** la que hay en el sistema, sea mayor o menor. No se suma.
- Cada cambio queda en el historial de movimientos de stock como un **ajuste**, con lo que había y lo que quedó.
- Los puntos de venta que **no están en la planilla** (por ejemplo, Productos Fallados) no se tocan.

Al terminar aparece un resumen: cuántos productos cambiaron, cuántos ya estaban igual y la lista de lo que **se salteó**, con el motivo:

- una columna con un código de punto de venta que **no existe** en el sistema (se importan las demás columnas);
- un código que **no es de ningún producto**;
- un producto de **stock infinito**, que no lleva cuenta;
- un producto **con variantes**: la planilla trae un total por producto y no hay cómo repartirlo entre ellas. Su stock se carga a mano en cada variante.

Lo salteado **no frena** el resto. En cambio, si falta una cantidad, no es un número, o un código está repetido, **no se cambia nada** y aparece la lista de errores con el número de fila.

**Se puede subir la misma planilla otra vez:** si el stock ya coincide, da "sin cambios".

### Importar fotos de productos

Las fotos no van en una planilla: se toman de una **carpeta** con las imágenes. Importalas después de los productos.

1. En la tarjeta **"Importar fotos de productos"**, tocá el botón para elegir la carpeta. El navegador te pide que elijas la **carpeta**, no un archivo, y puede preguntarte si querés subir sus archivos: aceptá.
2. Aparece cuántas imágenes tiene la carpeta. Tocá **Procesar** y confirmá.
3. Una barra muestra el avance ("Subiendo 1.240 de 7.649"). No cierres la pantalla hasta que termine.

Cómo se asocia cada imagen:

- El **nombre del archivo es el código del producto**: `00031.jpg` va al producto **00031**. También sirve sin los ceros (`31.jpg`) o con uno de más (`000031.jpg`).
- Se aceptan imágenes **JPG, PNG, GIF y WebP** de hasta 5 MB. Las subcarpetas no se leen.
- Si no hay ningún producto con ese código, o el nombre no es un número, esa imagen **se saltea** y se sigue con la próxima. Solo se suben las que tienen producto.
- La imagen se **agrega como una foto más** del producto, aunque ya tenga otras. Si es la primera, queda como principal. Un producto puede tener hasta 5 fotos: si ya tiene 5, se saltea.

Al terminar aparece un resumen: cuántas fotos se asociaron, cuántas ya estaban, cuántas no tenían producto y cuáles dieron error (por ejemplo, un archivo dañado). Un error en una imagen **no frena** las demás.

**Se puede volver a procesar la misma carpeta:** las imágenes que ya se importaron se reconocen y no se duplican. Si se corta a mitad de camino (se cae internet o vence el acceso de la segunda clave), volvé a entrar y procesá de nuevo: sigue con las que faltan.

> **Antes de importar en el servidor (Railway):** las fotos tienen que quedar guardadas en un **volumen**, o se borran con cada actualización del sistema. Quien administra el servidor tiene que crearlo antes de la primera importación (ver `.env.example`).

---

## Preguntas frecuentes

**Aparece "No hay conexión con el servidor. Revisá internet y probá de nuevo." ¿Qué pasó?**
El equipo no pudo hablar con el sistema: se cortó internet o el servidor no responde. Lo que estabas guardando **no se guardó**. Revisá la conexión (wifi o datos) y volvé a intentar. En una venta o un cambio desde el celular, el sistema se fija solo si quedó hecho apenas vuelve la conexión: no la cargues de nuevo.

**Un aviso dice "El campo '…' …". ¿Qué significa?**
Algún dato no tiene el formato que el sistema espera: el aviso dice cuál y qué le falta (por ejemplo, *"El campo 'cantidad' tiene que ser mayor a 0"*). Corregilo y volvé a guardar.

**Aparece "Ocurrió un error inesperado en el servidor".**
Es un problema del sistema, no de los datos que cargaste. Probá de nuevo; si sigue pasando, avisá a soporte con la pantalla y la hora en que pasó.

**Dice "Browser Print no responde en esta PC". ¿Qué hago?**
Fijate que esté el iconito de Zebra al lado del reloj. Si no está, abrí "Zebra Browser Print" desde el menú Inicio. Si se actualizó Windows o el navegador, puede que haya que volver a aceptar el aviso de seguridad de Browser Print.

**Browser Print responde, pero "no ve" una impresora.**
Revisá que la PC que la tiene conectada esté prendida y sin suspender, y que en Browser Print esté tildado **"Driver Search"** con tu usuario de Windows.

**Mandé a imprimir y no salió nada.**
Si la impresora no recibió la orden, el sistema lo avisa y esas etiquetas no se dan por impresas. Browser Print no las guarda para después: cuando la impresora vuelva a estar disponible, mandalas de nuevo.

**¿Cambiar la oscuridad o el corrimiento afecta las etiquetas ya impresas?**
No. Rige para lo que se imprima desde que se guarda la ficha.

**¿Qué pasa si se corta la importación a la mitad?**
No queda nada a medias: o se importa todo el archivo, o no se importa nada. Volvé a subirlo.

**Dice "La gestión de la base de datos no está configurada en el servidor".**
Falta cargar la segunda clave en la configuración del servidor. Avisale a quien administra el sistema.
