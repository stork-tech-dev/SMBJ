# Manual de usuario — Ajustes

## ¿Para qué sirve este módulo?

Ajustes reúne los parámetros que cambian el comportamiento de todo el sistema y la configuración de las impresoras de etiquetas. Es **exclusivo de la Cuenta Maestra**.

Accedé desde el sidebar: **Ajustes** (abajo de todo). Se abre una página con tres tarjetas:

- **Parámetros generales:** precios, descuentos, señas, puntos y plazos de cambio.
- **Impresoras:** las impresoras Zebra de etiquetas, qué rollo imprime cada una y sus ajustes.
- **Gestión de la base de datos:** carga masiva de proveedores, categorías y productos desde planillas de Excel.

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

Sirve para cargar de una vez los datos del sistema anterior: proveedores, el árbol de categorías y los productos con su stock.

### Entrar

Al tocar la tarjeta, el sistema pide una **segunda clave**, distinta de la tuya. La conoce solo quien administra el sistema. Con la clave correcta, la sección queda habilitada por unos minutos; el horario hasta el que dura se ve arriba. Al vencer, vuelve a pedirla. Con **Salir** la cerrás antes.

Si se equivoca la clave cinco veces seguidas, la sección queda bloqueada durante 15 minutos. Todos los intentos quedan registrados en la auditoría.

### Importar

Hay una tarjeta por cada importación. En cada una:

1. Elegí el archivo. Tiene que ser un **.xlsx** (si tenés un .xls viejo, abrilo en Excel y guardalo como .xlsx).
2. Tocá **Procesar** y confirmá.

Importá en este orden: **proveedores, categorías y productos**. Los productos buscan su proveedor y su categoría por el nombre, así que esos tienen que estar cargados antes.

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

---

## Preguntas frecuentes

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
