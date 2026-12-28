# Manual de usuario — Gestión de Stock

## ¿Para qué sirve este módulo?

El módulo de Stock permite consultar el inventario, registrar ingresos y bajas de mercadería, definir mínimos de reposición, realizar auditorías de conteo físico y gestionar los remitos (transferencias entre locales).

Accedé desde el sidebar: **Gestión de Stock**.

---

## Consulta de stock

Mostrá el stock disponible de todos los artículos en cada ubicación.

### Filtros disponibles

| Filtro | Cómo funciona |
|---|---|
| Texto libre | Busca por código de etiqueta, SKU o descripción. En la descripción busca cada palabra por separado, en cualquier orden |
| Categoría | Filtra por rama del árbol de categorías |
| Proveedor | Filtra por proveedor |
| Local | Filtra por punto de venta (si tenés acceso a varios) |

### Exportar

Hacé clic en **"Exportar XLS"** para descargar el listado en Excel.

### Desde el celular del local

En el celular, tocá **"Consultar stock"** en la pantalla de inicio (o **"Stock"** en la barra inferior). Buscá por código, SKU o descripción, o tocá el **ícono de la cámara** para leer el código cuadrado de la etiqueta (centralo dentro del recuadro) o un código de barras Code 39 (ponelo sobre la línea roja del medio).

En la descripción no hace falta escribirla completa ni en orden: se buscan **todas las palabras que escribas, en cualquier orden** y sin importar tildes ni mayúsculas. Por ejemplo, **"cruz equilibrio"** encuentra "Anillo Cruz del Equilibrio". Si escribís una palabra que el producto no tiene ("cruz plata"), no aparece.

Cada producto se muestra así:

- **Arriba**: la descripción y, a la derecha, el **precio**. Si el producto tiene un descuento corriendo, el precio de lista aparece tachado y el nuevo en verde.
- **Debajo**: la **categoría y el material** del producto, y su código.
- **A la derecha**: la foto y las **unidades disponibles** (en rojo si está por debajo del mínimo; justo en el mínimo, no).

Los productos aparecen **de mayor a menor stock** en tu local. Los que tienen **0** no se muestran, salvo que haya stock en otra sucursal: en ese caso aparecen con el 0 y debajo **"+Suc"** en azul, avisándote que si marcás "Ver todos los locales" vas a ver dónde hay.

Por defecto se ve solo el stock de **tu local**. Marcá **"Ver todos los locales"** para saber dónde más hay: esos aparecen debajo, bajo el título **"Otras Sucursales"**, con el nombre del local al lado del código. En los productos de tu propio local el nombre no se muestra, porque ya sabés dónde están.

Con **"Filtros"** podés acotar por categoría, eligiendo nivel por nivel.

#### Si no sos vendedora (supervisora, dueño, etc.)

Depende de si tu usuario tiene un **Punto de Venta asignado** (se carga en **Usuarios**):

- **Con Punto de Venta asignado**: la pantalla funciona igual que para la vendedora. "Tu local" es **el del celular** desde el que estás consultando, aunque tu usuario tenga asignado otro: es desde ese local que se vende.
- **Sin Punto de Venta asignado** (por ejemplo, el dueño): se ven **todos los locales a la vez**, solo los productos que **tienen stock**, con el nombre del local en cada uno. No aparece "Ver todos los locales" y no se pueden agregar productos al carrito desde esta pantalla.

#### Agregar un producto al carrito desde la consulta

No hace falta filtrar: **deslizá la fila del producto hacia un costado** (izquierda o derecha). Aparece un fondo azul con **"Agregar"** y, al soltar, el sistema pregunta **"¿Agregar al carrito?"** mostrando el producto y su precio:

- **Agregar**: lo suma al carrito y te deja en la consulta de stock, en el mismo lugar de la lista. Las unidades disponibles de ese producto bajan en 1.
- **Cancelar**: no agrega nada.

Si la deslizás poco, la fila vuelve a su lugar sin preguntar. Solo se pueden deslizar los productos de **tu local**: los de otras sucursales no se agregan desde acá.

Si el producto está **en 0**, igual se puede agregar: la pregunta pasa a ser **"¿Agregar sin stock?"**, con un aviso para que controles que el código sea el del producto que tenés en la mano. Al confirmar la venta, el stock queda en negativo.

Si la búsqueda deja un solo producto de tu local y está en 0, el botón dice **"Agregar igual (sin stock)"** y pasa por la misma confirmación. Con varios productos, el botón agrega solo los que tienen stock; los que están en 0 se agregan de a uno, deslizándolos.

---

## Movimientos de stock

Registrá ingresos (entrada de mercadería) y bajas (pérdida, rotura, robo, etc.).

Accedé desde: **Gestión de Stock → Movimientos**.

### Registrar un ingreso

1. Hacé clic en **"+ Nuevo movimiento"**.
2. Seleccioná tipo: **Ingreso**.
3. Elegí el local de destino.
4. Escaneá o ingresá los códigos de los artículos.
5. Indicá la cantidad de cada uno.
6. Hacé clic en **"Confirmar"**.

### Registrar una baja

1. Hacé clic en **"+ Nuevo movimiento"**.
2. Seleccioná tipo: **Baja**.
3. Elegí el motivo de la baja (rotura, vencimiento, robo, etc.).
4. Escaneá o ingresá los artículos afectados con su cantidad.
5. Hacé clic en **"Confirmar"**.

> Los motivos de baja se configuran desde **Configuración → Motivos de baja**.

> **Quién da de baja:** solo quien tiene el permiso **"Baja de stock"**. La vendedora **nunca da de baja**: lo que está fallado o se perdió lo manda al depósito con un remito, y el depósito decide. Sin ese permiso, la pantalla de stock mínimo y bajas no se abre (vuelve al inicio con el aviso *"No tenés permiso para entrar a esta pantalla"*) y el servidor rechaza la baja aunque se intente por otro camino.

> **Ingresos:** registrar un ingreso de mercadería del proveedor pide permiso de **Compras**. La mercadería entra al sistema por una compra, no desde un local.

---

## Mínimos de stock

Definí la cantidad mínima que debe haber de cada artículo. Cuando el stock cae por debajo del mínimo, el sistema lo indica visualmente.

Accedé desde: **Gestión de Stock → Mínimos**.

### Definir un mínimo

1. Buscá el artículo en el listado.
2. Hacé clic en el campo **"Mínimo"** de la fila.
3. Ingresá la cantidad mínima deseada.
4. Guardá con Enter o moviendo el foco a otro campo.

---

## Auditorías de inventario

Una auditoría es un conteo físico del stock para verificar que lo que dice el sistema coincide con lo que hay en la estantería.

Accedé desde: **Gestión de Stock → Auditorías**.

### Crear una auditoría

1. Hacé clic en **"+ Nueva auditoría"**.
2. Seleccioná el local a auditar.
3. Opcionalmente filtrá por categoría.
4. Hacé clic en **"Crear"**.

Se genera una auditoría en estado **"En curso"** con todos los artículos del local.

### Cargar el conteo

1. Abrí la auditoría en estado "En curso".
2. Por cada artículo, ingresá la cantidad contada físicamente.
3. Podés escanear el código del artículo para ubicarlo rápido en la lista.
4. Guardá mientras avanzás — el conteo no se pierde si salís y volvés.

### Cerrar la auditoría

1. Cuando terminaste de contar todos los artículos, hacé clic en **"Finalizar conteo"**.
2. El sistema muestra cuántos códigos tienen diferencia entre el stock del sistema y lo contado.
3. Confirmá el cierre. **El stock se ajusta a lo contado** y ya no se pueden cargar más códigos.

> **Quién cierra:** contar lo puede hacer quien tiene **"Auditoría de inventario"** (por ejemplo, la vendedora). Pero cerrar el conteo ajusta el stock —también lo baja—, así que lo hace quien tiene **"Aprobación de auditoría de inventario"**: el depósito (Distribución), el Dueño o la Cuenta Maestra. Quien solo cuenta ve el aviso *"El conteo lo cierra el depósito, que ajusta el stock"* en lugar del botón.

### Exportar resultados

Desde la auditoría cerrada, hacé clic en **"Exportar XLS"** para descargar el informe completo con diferencias.

---

## Remitos (transferencias entre locales)

Un remito registra la transferencia de mercadería entre dos locales. El stock sale del origen **cuando se arma el envío** y entra al destino cuando se confirma la recepción.

Estados de un remito: **Pendiente** (armado, sin despachar) → **En camino** (despachado) → **Confirmado** o **Con diferencia** (recibido). Si no llega a recibirse, puede quedar **Cancelado** o **Rechazado** (ver más abajo): en los dos casos la mercadería vuelve al stock del origen.

### Desde desktop

Accedé desde: **Gestión de Stock → Remitos**.

#### Armar un envío (origen)

1. Hacé clic en **"+ Armar envío"**.
2. Elegí el local de **origen** y el de **destino**.
3. Escaneá o ingresá los códigos de los artículos a enviar, y presioná **Enter** o **"Agregar"** para sumar cada uno a la lista.
4. Ajustá las cantidades si es necesario.
5. Agregá notas si hace falta.
6. Hacé clic en **"Crear remito"**.

El stock sale del origen en este momento.

#### Despachar un remito

Un remito armado queda en estado **"Pendiente"** hasta que se despacha (la mercadería sale físicamente).

1. En el listado, buscá el remito en estado "Pendiente".
2. Hacé clic en **"Despachar"**.
3. El sistema genera el PDF del remito para imprimir y enviar con la mercadería. Se puede reimprimir cuando haga falta, también meses después: el PDF se arma en el momento con los datos del remito, así que nunca se pierde. Una vez recibido, incluye lo recibido y quién lo recibió.

#### Confirmar la recepción (destino)

1. En el listado, buscá el remito en estado "En camino". Un remito **pendiente** (sin despachar) no se puede recibir: primero tiene que despacharse.
2. Hacé clic en **"Recibir"**.
3. **Ingresá el número del remito** (el que dice el papel que vino con la mercadería): completo (*R-000011*) o solo sus **últimos 4 dígitos** (*0011*). Este es el campo de confirmación obligatorio.
4. Revisá las cantidades recibidas — vienen pre-cargadas con lo enviado. Modificá si recibiste menos.
5. Agregá notas si hay observaciones.
6. Hacé clic en **"Confirmar recepción"**.

Si las cantidades recibidas difieren de las enviadas, el remito queda **"Con diferencia: a revisar"** y les llega un aviso (la **campanita** de notificaciones) al stock central (usuarios con rol Distribución) y a la Cuenta Maestra. El aviso dice el número del remito, de qué local a cuál, quién lo recibió y, por cada producto con diferencia, cuánto se mandó y cuánto llegó.

#### Revisar una diferencia (stock central)

Un remito con diferencia sigue figurando **"a revisar"** hasta que alguien del stock central lo revisa. Para encontrarlos, filtrá el listado por **"Con diferencia: a revisar"**.

1. Hacé clic en **"Revisar"** en ese remito (o abrí el detalle y tocá **"Marcar revisado"**).
2. Escribí **qué pasó** con la diferencia (es obligatorio). Por ejemplo: *"faltaron 2, quedaron en el depósito y van en el próximo envío"*.
3. Confirmá con **"Marcar revisado"**.

El remito pasa a **"Con diferencia (revisado)"**, y el detalle muestra quién lo revisó y la nota. Revisar **no mueve stock**: la recepción ya dejó cada local con lo que realmente tiene. Hace falta el permiso **"Revisión de diferencias de remitos"** (lo tienen de entrada Dueño y Distribución).

> Quien recibió el remito **no puede revisar su propia diferencia**: la tiene que revisar otra persona del stock central. Por eso, a quien lo recibió no le aparece el botón **"Revisar"** en ese remito. La **Cuenta Maestra** y los **dueños** sí pueden revisar lo que recibieron ellos.

#### Cancelar un envío (origen)

Si un envío se armó mal o ya no hay que mandarlo, quien lo armó lo puede cancelar mientras **no se haya recibido** (pendiente o en camino).

1. En el listado, hacé clic en **"Cancelar"** en ese remito.
2. Escribí el **motivo** (es obligatorio).
3. Confirmá con **"Cancelar envío"**.

La mercadería **vuelve al stock del origen** y el remito queda **"Cancelado"**. En el detalle y en el PDF queda quién lo canceló, cuándo y por qué. Un remito cancelado ya no se despacha ni se recibe.

#### Rechazar un envío (depósito)

El depósito puede rechazar lo que le mandó un local, por ejemplo si llegó fallado o no es lo pedido. Solo se rechaza un envío **ya despachado** (en camino); uno que el local todavía no despachó lo cancela el local.

1. En el listado, hacé clic en **"Rechazar"** en ese remito.
2. Escribí el **motivo** (es obligatorio).
3. Confirmá con **"Rechazar envío"**.

La mercadería **vuelve al stock del local** y el remito queda **"Rechazado"**, con quién lo rechazó, cuándo y por qué. Rechazar requiere el permiso de recepción de remitos.

### Desde mobile (celular del local)

En el celular del local, accedé a **Remitos** desde la pantalla de inicio.

La pantalla mobile muestra tres secciones:

**1. Pendientes de recibir**: remitos en camino hacia tu local. Tocá **"Recibir"** para confirmar la recepción.

**2. Armados sin despachar**: remitos que creaste pero aún no salieron. Tocá **"Despachar"** cuando la mercadería se va, o **"Cancelar"** si se armó mal (te pide el motivo y la mercadería vuelve a tu local). Lo que mandaste y sigue en camino también se puede cancelar desde "Pendientes de recibir".

**3. Historial reciente**: remitos confirmados, con diferencia, cancelados o rechazados. Tocá cualquiera para ver el detalle (si se canceló o rechazó, muestra quién y por qué).

#### Armar un envío desde mobile

1. Tocá el botón flotante **"+ Armar envío"**.
2. Elegí origen y destino.
3. Escaneá los artículos con la cámara del celular (el **ícono de la cámara** al lado del campo) o tipeá el código, y tocá **"Agregar"** (o Enter en el teclado). El artículo se suma a la lista recién ahí: escanear o tipear solo completa el campo.
4. Confirmá.

---

## Preguntas frecuentes

**¿Qué pasa con el stock cuando anulo una venta?**
El stock vuelve automáticamente al local donde se realizó la venta.

**¿Puedo transferir stock al depósito central?**
Sí, los remitos funcionan entre cualquier par de locales, incluido el Centro de Distribución.

**¿La auditoría ajusta el stock automáticamente?**
Sí, al cerrarla: el stock de cada código contado queda igual a lo contado. Por eso el cierre lo hace quien tiene el permiso de **Aprobación de auditoría de inventario**, y no quien contó.

**¿Qué significa "Con diferencia" en un remito?**
Que la cantidad recibida no coincide con la enviada. Le llega un aviso al stock central y a la Cuenta Maestra, y el remito queda **"a revisar"** hasta que alguien del stock central lo marca revisado con una nota de qué pasó (ver "Revisar una diferencia").
