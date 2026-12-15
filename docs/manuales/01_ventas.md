# Manual de usuario — Ventas

## ¿Para qué sirve este módulo?

El módulo de Ventas es el corazón del sistema. Desde acá se registran las ventas al cliente, se consulta el historial y se gestiona el turno del día. Tiene dos vistas: **desktop** para supervisores y dueños, y **mobile** para las vendedoras en el local.

---

## Vista mobile (celular del local)

### Pantalla de inicio

Al abrir la app desde el celular del local aparece la pantalla de inicio con:

- **Estado del turno**: muestra si el turno está abierto o no. Va primero porque sin turno abierto no se puede vender.
- **Alerta de venta sin concluir**: si hay una venta abierta que no se terminó de cobrar, aparece en rojo. Tocala para retomar. Solo aparece si esa venta tiene al menos un producto cargado.
- **Botón "Nueva venta"**: solo aparece si no tenés ninguna venta sin concluir. Si la tenés, el botón se oculta a propósito — para seguirla usás la alerta roja, así no se te ocurre arrancar una segunda venta antes de cerrar la primera. Si el local no tiene turno iniciado, el botón se ve **apagado** (gris, no responde) con el aviso *"Iniciá el turno para vender"*; lo mismo pasa con el botón del carrito de la barra inferior.
- Accesos rápidos: consulta de stock, recepción de mercadería, anulaciones, cambios, señas y venta de gift cards (según tu permiso — ver más abajo).

---

### Turno del día

El turno es el período de trabajo del local. Sin turno abierto **no se puede vender**.

#### Iniciar turno

1. En la pantalla de inicio, tocá el área del turno.
2. Se abre un panel con el campo **"Efectivo inicial en caja"**.
3. Ingresá el monto en efectivo que hay en caja al abrir.
4. Tocá **Confirmar**.

Apenas se inicia el turno (o te sumás a uno), el botón **"Nueva venta"** se habilita solo, sin recargar la pantalla.

#### Sumarse a un turno existente

Si otra vendedora ya abrió el turno del día:

1. Tocá el área del turno.
2. Aparece el panel con el nombre de quien lo abrió y la hora.
3. Tocá **"Unirme al Turno"**.

#### Cerrar turno

El cierre del turno incluye el arqueo de caja (ver módulo Caja).

1. Tocá **"Cerrar"** en el área del turno.
2. Seguí el proceso de arqueo.

> **Importante:** Si el turno del día anterior quedó sin cerrar, el sistema bloquea todas las operaciones hasta cerrarlo.

---

### Nueva venta

1. Tocá **"Nueva venta"** en la pantalla de inicio (o el botón del carrito en la barra de abajo). Si está apagado, primero iniciá el turno (o sumate al del día).
2. Se abre la pantalla de la **venta**: arriba, el campo para escanear o escribir el código; abajo, **"En el carrito"**, con lo que ya agregaste, el total y el botón **"Cerrar Venta"**. Todo se hace desde esta misma pantalla.

> **La venta se crea recién con el primer producto.** Si entrás y volvés sin agregar nada, no queda ninguna venta guardada y en el inicio no aparece el aviso de "venta sin concluir". Si escaneás un código que no existe, tampoco se crea la venta.

Si en el inicio aparece **"Tenés una venta sin concluir"**, tocalo: te lleva a esta misma pantalla, con los productos que ya tenía.

#### Agregar productos

- Escaneá la etiqueta con el lector o escribí el código y tocá la lupa.
- **Con la cámara**: tocá el **ícono de la cámara** al lado del campo y centrá el código cuadrado de la etiqueta dentro del recuadro. Apenas lo lee, el celular vibra, la cámara se cierra y el producto se busca solo.
- Aparece el producto con su foto, precio y stock en el local. Revisalo y tocá **"Agregar al carrito"**: se suma a la lista de abajo y el campo queda listo para el siguiente.
- Si no hay stock en el local, aparece un aviso en rojo y el botón dice **"Agregar igual"**. Al tocarlo, el sistema pregunta **"¿Agregar sin stock?"** y te pide que controles que el código sea el del producto que tenés en la mano (lo más común es un código mal escaneado). Si es correcto, tocá **"Agregar igual"**.

> Al confirmar la venta, el stock de ese producto en el local queda **en negativo**: es la señal para que se revise ese artículo en la próxima auditoría.

#### Quitar productos

- Cada unidad es un renglón propio: dos productos iguales son dos renglones.
- Tocá el **ícono de la papelera** del renglón para quitarlo.
- Si quitás el **último** producto, la venta se descarta sola (una venta sin productos no existe) con el aviso *"Venta descartada: no quedaban productos"*, y la pantalla queda lista para empezar otra.

#### Aplicar descuento

Si tenés permiso:

1. Tocá el **%** del renglón.
2. Elegí el **motivo** (es obligatorio). Si el motivo tiene un porcentaje fijo, se aplica ese; si no, elegilo de la lista.
3. Tocá **"Aplicar"**.

> **Descuento y promoción**: un producto que ya va gratis o con descuento por una promoción no admite otro descuento. En un **2x1** o **3x2**, si descontás uno de los productos que se pagan, ese producto sale del grupo y la promoción puede caerse o cubrir menos productos. Antes de aplicarlo, el sistema avisa: *"Si aplicás este descuento se pierde el 2x1: el total pasa de $38.000 a $56.000"*. Con **"Aplicar igual"** se aplica el descuento con el total nuevo; con **"Cancelar"** no se aplica y la promoción sigue como estaba.

#### Cobrar

1. En el carrito, tocá **"Cerrar Venta"**.
2. **Cliente** (opcional): buscalo por DNI, nombre o email. Si no está cargado, tocá **"+ Cliente nuevo"**, completá **apellido, nombre, email y DNI** (obligatorios) y, si los tenés, fecha de nacimiento y teléfono, y tocá **"Guardar y asociar"**: queda dado de alta y asociado a la venta, sin salir del cobro.
3. Seleccioná el medio de pago (efectivo, tarjeta, transferencia, etc.).
4. Si el pago es en cuotas, elegí el plan.
5. Si usás señas, podés aplicar el saldo disponible del cliente.
6. Ingresá el monto para cada medio si la venta es mixta.
7. Tocá **"Confirmar venta"**.

> El sistema descuenta el stock automáticamente al confirmar la venta.

#### Cancelar una venta en curso

Tocá la flecha de retorno. Si la venta ya tiene productos, queda guardada como "en curso" por si querés retomar (es la alerta roja del inicio). Para descartarla definitivamente, tocá **"Descartar la venta"** al pie del carrito o quitá todos sus productos. Si todavía no agregaste ningún producto, no hay nada que cancelar: la venta no llegó a crearse.

---

### Anular una venta desde el celular

Si tenés permiso, en la pantalla de inicio aparece la tarjeta **"Anulaciones"**.

1. Tocá **"Anulaciones"**.
2. Aparece la lista de ventas confirmadas del turno abierto en tu local.
3. Tocá la venta que querés anular.
4. Leé el aviso: la devolución de dinero (si corresponde) la maneja aparte una supervisora o el dueño — anular acá solo revierte el stock, los puntos del cliente y la seña usada.
5. Marcá el casillero **"Entendido"** (obligatorio) y, si querés, escribí un motivo.
6. Tocá **"Anular venta"**.

> **Importante:** Desde el celular solo se pueden anular ventas del **turno que está abierto ahora mismo**. Si la venta es de un turno ya cerrado, el sistema la rechaza — pedile a una supervisora o al dueño que la anule desde la computadora, donde no tienen ese límite.

> **Si la venta ya tuvo un cambio**, vuelve al stock lo que el cliente tiene ahora: los productos que no cambió y los que se llevó en el cambio. Lo que devolvió en el cambio no vuelve otra vez, porque ya volvió al stock con el cambio. Los puntos del cliente se ajustan igual: se le saca lo que esa compra le dejó después del cambio.
>
> Una venta que **se juntó con otro ticket en un mismo cambio** no se puede anular: lo que se llevó el cliente se pagó también con ese otro ticket. Y si una venta se anula mientras tiene un cambio sin terminar, ese cambio ya no se puede confirmar.

---

### Vender una gift card

Desde la tarjeta **"Gift card"** de la pantalla de inicio (hace falta turno abierto, como en cualquier venta).

1. Ingresá el **monto** (en pesos enteros; puede haber un mínimo y un máximo configurados) y el **mail del comprador**: a ese mail llega la gift card en PDF.
2. Tocá **"Continuar"** y **confirmá con el cliente** el monto y el mail. Revisalo bien: si el mail está mal, la gift card no le llega.
3. Se abre la finalización de siempre: podés cargar el **cliente** (suma puntos por lo que paga), aplicar un **descuento** y cobrar con uno o varios medios de pago.
4. Al confirmar aparece **"Gift card vendida"** con el valor, lo cobrado y a qué mail se envió.

Lo que hay que saber:

- El PDF tiene el **código** y la **clave** para canjearla, el **vencimiento** (por defecto un año) y los términos y condiciones. La vendedora **no ve** el código ni la clave: solo los tiene el cliente.
- Una gift card se vende sola: no se puede mezclar con productos en la misma venta. Si tenés una venta de productos a medio hacer, primero terminala o cancelala (y al revés).
- El descuento baja lo que se cobra, **no** el valor de la gift card.
- Si el mail no llega (rebota o falla el envío), la campanita avisa a la vendedora, a las supervisoras y a la Cuenta Maestra, con un link para corregirlo.
- Anular la venta de una gift card lo puede hacer solo quien **administra gift cards** (supervisoras y dueños), y solo si todavía no se usó. Al anularla, el PDF deja de servir.

### Dejar una seña

1. En la pantalla de inicio, tocá **"Señas"**.
2. Buscá al cliente o tocá **"+ Cliente nuevo"** para cargarlo: **apellido, nombre, email y DNI** son obligatorios; fecha de nacimiento y teléfono, opcionales. Es el mismo formulario que al cobrar una venta.
3. Indicá el monto, el medio de pago y, si hace falta, una nota (por ejemplo, qué producto reserva).
4. Tocá **"Registrar seña"**.

En la pantalla **"Seña registrada"** podés mandarle al cliente el **comprobante en PDF**, con el logo de la empresa, el monto, el vencimiento, el medio de pago y la nota:

- **"Enviar comprobante al cliente"**: abre el menú de compartir del celular para mandarlo por WhatsApp, mail, etc. Aparece solo si el celular puede compartir archivos.
- **"Descargar comprobante (PDF)"**: lo guarda en el celular.

> Un cliente puede tener una sola seña vigente a la vez, y se necesita el turno abierto: la plata entra a la caja.

---

## Vista desktop (supervisores y dueños)

### Listado de ventas

Accedé desde el sidebar: **Ventas**.

La tabla muestra todas las ventas con sus columnas principales: número, fecha, local, vendedora, total y estado.

Los importes de cada venta se leen de izquierda a derecha:

| Columna | Qué es |
|---|---|
| Total | La suma a precios de lista |
| Descuento | Descuentos y promociones aplicados (— si no hubo) |
| Subtotal | Total menos descuento: lo vendido antes de financiar |
| Recargo | El recargo por pagar en cuotas (— si no hubo) |
| Importe final | Subtotal más recargo: lo que pagó el cliente |

La última columna, **Acciones**, tiene tres íconos; al pasar el mouse sobre cada uno se ve qué hace:

| Ícono | Acción |
|---|---|
| Ojo | **Ver** el detalle de la venta |
| Flechas | **Cambio**: inicia un cambio con el código de esa venta (solo si está confirmada y el código sigue activo) |
| Papelera roja | **Anular** la venta (solo confirmadas, y si tenés permiso) |

#### Filtros disponibles

| Filtro | Cómo funciona |
|---|---|
| Número | Busca por número exacto o parcial |
| Estado | Dropdown: todas / confirmada / anulada |
| Fecha desde / hasta | Rango de fechas |
| Local | Filtra por punto de venta (si tenés acceso a varios) |

Tocá **Buscar** para aplicar los filtros, y **Limpiar filtros** para resetearlos.

#### Ver detalle de una venta

Hacé clic en el ícono de ojo (👁) en la fila. Se abre un panel lateral con:

- Datos de cabecera: número, fecha, vendedora, local.
- Ítems vendidos: descripción, variante, cantidad, precio unitario, descuento, total.
- Medios de pago usados.
- Historial de cambios (si fue anulada).

#### Anular una venta

Solo disponible para usuarios con permiso de anulación. Supervisoras y dueños pueden anular **cualquier** venta, sin límite de fecha ni de turno — a diferencia de las vendedoras, que desde el celular solo anulan ventas del turno actual (ver "Anular una venta desde el celular" más arriba).

1. En la fila de la venta, hacé clic en el ícono de papelera roja (al pasar el mouse dice **"Anular"**).
2. Escribí el motivo y marcá que entendiste el aviso sobre la devolución de dinero.
3. Confirmá.

> La anulación **devuelve el stock** al local. No modifica el turno de caja.
>
> Si la venta ya tuvo un cambio, vuelve lo que el cliente tiene ahora, no lo que compró (ver "Anular una venta desde el celular").

## Gift cards (computadora)

En **Ventas → Gift cards** se ven todas las gift cards: vendidas y de regalo. Los filtros (origen, estado, local, vendedora, mail y fechas) se aplican con **"Buscar"**.

Los estados son: **Pendiente de cobro** (venta sin terminar), **Activa**, **Usada**, **Vencida** y **Anulada**.

Al abrir una gift card se ven sus datos, los **envíos** del mail (enviado, entregado, rebotado o con error) y el **historial** de todo lo que le pasó. Del código solo se muestran los últimos caracteres; la clave nunca.

Quien administra gift cards puede, mientras esté activa:

- **Reenviar el PDF**: manda el mismo PDF otra vez al mismo mail. Sirve cuando el cliente lo perdió.
- **Corregir el mail**: manda la gift card a otro mail con un **código y una clave nuevos**; el PDF anterior deja de servir.
- **Anular**: el PDF deja de servir en el acto. La devolución de dinero, si corresponde, se arregla aparte.

### Emitir una gift card de regalo (solo Cuenta Maestra)

Con **"Emitir gift card de regalo"** se manda una gift card sin cobrarla (un sorteo, una atención a una clienta). Se carga el **monto**, el **mail** y el **motivo del regalo**, y se confirma en un segundo paso. Llega igual que una vendida. Si su mail rebota, avisa solo a la Cuenta Maestra.

### Reportes de Gift Cards

En **Reportes → Reportes de Gift Cards**, cada uno con exportación a Excel:

- **Gift cards emitidas**: una fila por gift card emitida en las fechas elegidas, con su estado, el valor y lo cobrado, y subtotales por estado y por origen.
- **Gift cards sin usar**: las activas que no vencieron, por mes de vencimiento. Es mercadería que todavía se debe.
- **Claves mal puestas**: cada clave incorrecta, con fecha, local y usuario.
- **Mails repetidos**: mails que recibieron más de una gift card en las fechas elegidas.

---

## Cambios de producto

### ¿Para qué sirve?

Permite que un cliente devuelva uno o varios productos y se lleve otros distintos, calculando automáticamente cuánto hay que cobrarle o reconocerle de diferencia. Se accede desde la tarjeta o el menú **"Cambios"**, tanto en el celular del local como en la computadora.

### Los tipos de cambio

| Tipo | Cuándo se usa | Qué hace falta |
|---|---|---|
| Cambio común | El cliente trae un producto de una compra normal | El código de cambio del ticket |
| Cambio de promoción | El producto devuelto se compró en una promo (2x1, 3x2) | El código de cambio del ticket |
| Cambio por falla | El producto está fallado y no hay ticket a mano | Elegir un **autorizador** de la lista |
| Gift card virtual | El cliente trae una gift card nuestra (el PDF que le llegó por mail) | El **código** y la **clave** del PDF |
| Gift card física | El cliente canjea una gift card de cartón/plástico | Nada: vale un monto fijo |
| Gift card de plataforma | El cliente compró en una plataforma de regalos | Elegir la **plataforma** y cargar el **monto consumido** |

Los tres canjes de gift card no devuelven productos: el cliente solo elige qué se lleva (ver "Canjear una gift card" más abajo). La física y la de plataforma aparecen solo si están habilitadas en Configuración → Gift cards.

> **Importante:** El código de cambio es el que el sistema generó al confirmar la venta original (4 caracteres, anotado en el ticket que se llevó el cliente; los de antes de octubre de 2026 tienen 8 y siguen sirviendo). También sirve el código del ticket de un **cambio anterior**, para volver a cambiar lo que el cliente se llevó (ver más abajo). El plazo habitual es de 30 días (se configura en Ajustes) — si pasó, el sistema avisa pero **no bloquea**: se puede seguir igual.

### Paso a paso

1. Elegí el **tipo de cambio**.
2. Si es común o de promoción: ingresá el **código de cambio** del ticket.
   Si es por falla: elegí de la lista quién **autoriza** el cambio (ver más abajo quién puede aparecer ahí).
3. Indicá qué producto(s) devuelve el cliente, buscándolos por código o nombre. En el celular también podés leer la etiqueta con el **ícono de la cámara**.
4. Indicá qué producto(s) nuevo(s) se lleva, de la misma forma.
   - Si un producto no tiene stock en el local, el sistema pregunta **"¿Agregar sin stock?"** y te pide que controles que el código sea el del producto que tenés en la mano, igual que en una venta. Si es correcto, tocá **"Agregar igual"**: el cambio se puede confirmar y el stock de ese producto queda en negativo, para que se revise en una auditoría.
5. El sistema muestra la **diferencia**:
   - Si el cliente se lleva algo más caro, paga la diferencia con el medio de pago que elijas. Esa plata **entra a la caja del turno** por ese medio: aparece en Movimientos de caja y la cuenta el arqueo del cierre. Por eso, para cobrar una diferencia **tiene que haber un turno abierto** en el local.
   - Si se lleva algo más barato, la diferencia queda **a favor del cliente pero no se le devuelve en dinero** — puede usarla para llevarse más productos en el momento, o la pierde. No mueve la caja.
6. Confirmá. El sistema entrega un **código de cambio nuevo** para los productos que se lleva, por si en el futuro los quiere cambiar también.

#### El aviso al ingresar el código

Apenas cargás el código del ticket, el sistema revisa la historia de esos productos y, si hay algo para saber, muestra un **aviso** (es solo informativo: tocás **"Entendido"** y seguís):

- **Si los productos ya se cambiaron antes**: aparece cada cambio anterior, del más viejo al más nuevo, con la **fecha**, el **local**, qué **devolvió** y qué **se llevó**, cada producto con su código y su foto. Así se ve, por ejemplo, que el collar que trae hoy lo había cambiado el mes pasado por un anillo.
- **Si el ticket pasó el plazo**: dice cuántos días pasaron desde la venta (o desde el cambio que dio ese ticket) y cuál es el plazo habitual.

Si es la primera vez que se cambian esos productos y el ticket está en plazo, no aparece ningún aviso.

#### Volver a cambiar lo que se llevó en un cambio

El código que entrega un cambio al confirmarse sirve como ticket para un cambio nuevo: el cliente puede volver a cambiar lo que se llevó, todas las veces que haga falta.

- Se hace como **cambio común**.
- Lo que devuelve vale **lo mismo que valía en ese cambio** (el precio de ese día).
- El plazo cuenta desde el día de ese cambio.
- Los puntos del cliente se ajustan sobre su compra original.
- Si la venta original se anuló, los tickets de sus cambios ya no sirven. Y una venta cuyo cambio ya se volvió a cambiar **no se puede anular**.

#### Si el cliente trae más de un ticket

Se pueden juntar varios tickets en un mismo cambio: **lo que devuelve de todos se suma**, y la diferencia se calcula contra ese total. Así, con dos tickets de $1.000 y $500 puede llevarse algo de $2.000 pagando solo $500.

- **En el celular**: después de cargar el primer ticket, tocá **"+ Agregar otro ticket"** e ingresá el código. Cada ticket aparece con sus productos para tildar qué devuelve, y abajo se ve cuánto suma lo devuelto. Un ticket cargado por error se saca con **"Quitar"**.
- **En la computadora**: en el primer paso agregá cada código con **"+ Agregar"**; ya en "Ítems devueltos", podés sumar otro con **"+ Agregar ticket"**.

Reglas:

- Todos los tickets van con el **mismo tipo de cambio** (común o promoción). Un código de retiro de mercadería de empleada o el ticket de un cambio anterior se pueden sumar en un cambio común.
- Tienen que ser compras **del mismo cliente**. Una compra sin cliente se puede juntar con cualquiera.
- El aviso de plazo vencido sale por cada ticket que lo pasó (avisa, no bloquea).

### Cómo se calcula lo que vale el producto devuelto

- **Cambio común**: se reconoce el precio de lista al momento de la compra original (no lo que el cliente pagó con descuentos).
- **Cambio de promoción**: se **rearma la promoción** (2x1 o 3x2). Se juntan lo que el cliente se queda del ticket y lo que se lleva, y se vuelve a aplicar la misma promoción del ticket: en cada grupo se paga lo más caro. La diferencia es lo que sale ese rearmado menos lo que el cliente ya pagó por esas unidades.

  *Ejemplo:* en un 2x1 el cliente compró un anillo de $1.000 y uno de $500 (que le salió gratis), y pagó $1.000. Devuelve el de $500:
  - si se lleva uno de $700, el 2x1 queda en $1.000 + $700 y paga el más caro, $1.000. Como ya lo pagó, **no hay diferencia**;
  - si se lleva uno de $1.200, queda en $1.200 + $1.000 y paga $1.200: **$200 de diferencia**.

  Si devuelve el que pagó ($1.000) y se lleva uno de $800, queda en $800 + $500 y paga $800: hay $200 a favor del cliente, que no se devuelven en dinero.

  Dos reglas más:
  - **El producto nuevo tiene que estar en la misma promoción** (su categoría o producto tiene que estar en el alcance). Si no está, el sistema no lo deja agregar: para llevarse otra cosa hay que hacer un cambio común.
  - La promoción se respeta **aunque ya haya vencido o esté apagada**: vale la que tenía el ticket.
  - Es un cambio **uno por uno**: entran en la promoción tantos productos nuevos como unidades de la promo se devuelven (los más caros). Si se lleva más, los de más se cobran a precio completo.

  El ticket tiene que haber tenido un 2x1 o un 3x2. Si se juntan varios tickets, tienen que ser de la misma promoción.
- **Cambio por falla**: se reconoce el precio de venta **actual** del producto, sin importar cuánto costaba antes.

### Canjear una gift card

1. Elegí el tipo de gift card:
   - **Gift card virtual**: leé el código del PDF con el **ícono de la cámara** (sirve el código de barras cuadrado o el QR), o tipealo (por ejemplo `GCS 4TR8 2MWA`). Si el código es válido aparece el campo **Clave**: pedile al cliente los 6 números de su PDF y tocá **"Validar"**.
   - **Gift card física**: se ve cuánto vale. No lleva código.
   - **Gift card de plataforma**: elegí la **plataforma** e ingresá el **monto consumido**.
2. Aparece el **valor** de la gift card (y, en la virtual, hasta cuándo vale). Tocá **"Continuar"**.
3. Agregá los productos que se lleva, igual que en cualquier cambio.
4. Si se lleva **más** de lo que vale la gift card, paga la diferencia (entra a la caja del turno). Si se lleva **menos**, el sistema avisa *"Sobran $X que se pierden: ofrecele algo más a la clienta"*: lo que sobra no se devuelve ni queda guardado.
5. Confirmá. Como en todo cambio, se entrega un **código de cambio** por si después quiere cambiar lo que se llevó.

Reglas de la gift card virtual:

- Se usa **una sola vez** y por el total. Una usada, vencida o anulada no se puede canjear: el sistema dice por qué.
- Si la clave está mal, el sistema avisa y queda registrado. Quien pone **5 claves mal en 10 minutos** tiene que esperar 30 segundos para volver a probar.
- El canje no suma puntos al cliente.
- En el arqueo del turno aparece una línea informativa **"Gift cards canjeadas"**: no es plata que entró a la caja.

### El autorizador del cambio por falla

Como un cambio por falla no tiene ticket, alguien tiene que responsabilizarse de aprobarlo. Por eso se elige de una lista de personas habilitadas como **autorizadores** — esa lista la administra la Cuenta Maestra desde el módulo de Usuarios, con el casillero **"Autorizador de cambios y novedades de caja"** (ver el manual de Usuarios y Roles). Es la misma lista que aparece en el campo "Autorizó" de las novedades de caja. Si no aparece nadie en la lista, avisale a la Cuenta Maestra para que habilite al menos una persona.

---

## Preguntas frecuentes

**El cliente dice que no le llegó la gift card. ¿Qué hago?**
Que revise el correo no deseado. Si no está, una supervisora puede buscarla en Ventas → Gift cards: si el mail está mal escrito, lo corrige (sale con código y clave nuevos); si está bien, reenvía el PDF.

**¿Se puede usar una gift card en dos compras?**
No. Se usa una sola vez y por el total; si se lleva menos de lo que vale, lo que sobra se pierde. Por eso conviene ofrecerle algo más.

**Toco el ícono de la cámara y aparece un aviso en lugar de la cámara. ¿Qué pasa?**
El aviso dice el motivo. *"Permiso de cámara denegado"*: el navegador tiene bloqueada la cámara para el sistema; habilitala desde el candado de la barra de direcciones. *"La cámara necesita que el sistema esté en https"*: el celular entra al sistema por una dirección sin https, y el navegador no deja usar la cámara así; avisale al administrador. Mientras tanto, el código se puede tipear a mano.

**¿Puedo vender si no hay turno abierto?**
No. Sin turno iniciado el botón "Nueva venta" queda apagado y el sistema no deja abrir ni cobrar una venta. Si cerraron el turno mientras tenías una venta a medio cobrar, tampoco vas a poder confirmarla hasta que se abra un turno nuevo.

**¿Qué pasa si se va la señal de internet mientras cobro?**
La venta queda guardada como "en curso" hasta que vuelva la conexión.

**¿Puedo cambiar el medio de pago después de confirmar?**
No. Las ventas confirmadas solo se pueden anular y volver a registrar.

**¿Puedo anular desde el celular una venta de ayer?**
Solo si el turno de ayer sigue abierto (no se cerró). Si ya se cerró el turno, esa venta solo la puede anular una supervisora o el dueño desde la computadora.

**¿Qué pasa si el cambio de un producto tarda varios días y el precio subió?**
Para cambio común y de promoción no importa: lo del ticket se toma al precio de lista **del día de la compra original** (en el de promoción, lo nuevo va a su precio actual al rearmar la promo). Para cambio por falla y gift card física sí importa, porque ahí se usa el precio **actual**.

**¿Por qué en la computadora el código se revisa apenas lo agrego?**
Para avisarte en el momento si no existe, si ya se usó, o si esos productos ya se cambiaron antes o el ticket pasó el plazo. Antes recién te enterabas al tocar "Iniciar".

**¿El cliente puede pedir que le devuelvan la diferencia en efectivo si le queda a favor?**
No. Si la diferencia queda a favor del cliente, se la puede usar para llevarse más productos en el momento, pero no se devuelve en dinero.
