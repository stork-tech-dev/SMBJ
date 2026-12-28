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
- **Con la cámara**: tocá el **ícono de la cámara** al lado del campo y centrá el código cuadrado de la etiqueta dentro del recuadro. Si el producto trae un **código de barras Code 39**, ponelo sobre la línea roja del medio, de lado a lado. Apenas lo lee, el celular vibra, la cámara se cierra y el producto se busca solo.
- Aparece el producto con su foto, precio y stock en el local. Revisalo y tocá **"Agregar al carrito"**: se suma a la lista de abajo y el campo queda listo para el siguiente.
- Si no hay stock en el local, aparece un aviso en rojo y el botón dice **"Agregar igual"**. Al tocarlo, el sistema pregunta **"¿Agregar sin stock?"** y te pide que controles que el código sea el del producto que tenés en la mano (lo más común es un código mal escaneado). Si es correcto, tocá **"Agregar igual"**.

> Al confirmar la venta, el stock de ese producto en el local queda **en negativo**: es la señal para que se revise ese artículo en la próxima auditoría.

#### Si el código no aparece

Cuando el sistema no encuentra el código, te dice por qué:

- **"Este código es de Mallorca"** (en Soleil) o **"Este código es de Soleil"** (en Mallorca): la etiqueta es de la otra marca. El sistema lo reconoce por la forma del código: Soleil usa **3 letras y 1 número** (por ejemplo, *AAB0*) y Mallorca **2 letras y 2 números** (*AB12*), seguidos de la variante y el dígito verificador.
- **"Ese código no corresponde a ningún producto"**: no es de ninguna de las dos marcas, o se tipeó mal. Revisá el código o volvé a escanearlo.

> Los **códigos viejos**, que son solo números, se usan igual en las dos marcas y no se pueden distinguir: si no aparecen, el mensaje es siempre el genérico.

El mismo aviso aparece al buscar un producto en la **consulta de stock**, en el **cambio**, en el **retiro de mercadería** y al **armar un envío** a otro local.

#### Quitar productos

- Cada unidad es un renglón propio: dos productos iguales son dos renglones.
- Tocá el **ícono de la papelera** del renglón para quitarlo.
- Si quitás el **último** producto, la venta se descarta sola (una venta sin productos no existe) con el aviso *"Venta descartada: no quedaban productos"*, y la pantalla queda lista para empezar otra.

#### Aplicar descuento

Si tenés permiso:

1. Tocá el **%** del renglón.
2. Elegí el **motivo** (es obligatorio). Si el motivo tiene un porcentaje fijo, se aplica ese; si no, elegilo de la lista.
3. Tocá **"Aplicar"**.

> **Promoción que empieza con el carrito armado**: si una promoción empieza (o se activa, o termina) mientras tenés un carrito abierto, se aplica (o se saca) sola cuando volvés al carrito: no hace falta agregar ni quitar nada. Si la promoción la elegiste a mano, se respeta mientras siga vigente. Si cambia justo al cobrar, el sistema avisa *"Empezó o terminó una promoción y el total de la venta cambió a $X: revisá el cobro"* y hay que volver a cargar los medios de pago.

> **Descuento y promoción**: un producto que ya va gratis o con descuento por una promoción no admite otro descuento. En un **2x1** o **3x2**, si descontás uno de los productos que se pagan, ese producto sale del grupo y la promoción puede caerse o cubrir menos productos. Antes de aplicarlo, el sistema avisa: *"Si aplicás este descuento se pierde el 2x1: el total pasa de $38.000 a $56.000"*. Con **"Aplicar igual"** se aplica el descuento con el total nuevo; con **"Cancelar"** no se aplica y la promoción sigue como estaba.

#### Cobrar

1. En el carrito, tocá **"Cerrar Venta"**.
2. **Cliente** (opcional): buscalo por DNI, nombre o email. Si no está cargado, tocá **"+ Cliente nuevo"**, completá **apellido, nombre, email y DNI** (obligatorios) y, si los tenés, fecha de nacimiento y teléfono, y tocá **"Guardar y asociar"**: queda dado de alta y asociado a la venta, sin salir del cobro.
3. Seleccioná el medio de pago (efectivo, tarjeta, transferencia, etc.).
4. Si el medio de pago tiene **planes de cuotas** cargados (por ejemplo, una tarjeta de crédito), aparecen solo esos planes y **hay que elegir uno**: sin plan no se puede confirmar la venta. Si el medio tiene un solo plan, ya viene elegido. Si ninguno de sus planes sirve para ese monto (porque piden un monto mínimo mayor), el sistema avisa y hay que cobrar con otro medio.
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
2. Aparece la lista de ventas confirmadas del turno abierto en tu local, y también las de antes que tuvieron un cambio en este turno.
3. Tocá la venta que querés anular.
4. Si la venta **tuvo cambios**, el sistema pregunta **"¿Anular el último cambio o la venta completa?"** (ver más abajo).
5. Leé cuánto se descuenta de la caja: es lo que le devolvés a la clienta.
6. Marcá el casillero **"Entendido"** (obligatorio) y, si querés, escribí un motivo.
7. Tocá **"Anular venta"** (o **"Anular el cambio"**).

> **Importante:** Desde el celular solo se puede anular lo del **turno que está abierto ahora mismo**: la venta, o el cambio, tiene que ser de ese turno. Si es de un turno ya cerrado, el sistema lo rechaza: pedile a una supervisora o al dueño que lo anule, porque no tienen ese límite.

#### Anular una venta que tuvo cambios

Al anular una venta con cambios, el sistema pregunta **"¿Anular el último cambio o la venta completa?"**:

- **Anular el último cambio** deshace solo ese cambio:
  - lo que la clienta se había llevado vuelve al stock;
  - lo que había devuelto sale otra vez, porque se lo vuelve a llevar;
  - los puntos vuelven a como estaban;
  - la caja descuenta la diferencia que se cobró.

  El ticket de ese cambio deja de servir, y el producto que había devuelto se puede volver a cambiar con el ticket original. Si hubo **varios cambios**, se anulan **de a uno, del último al primero**.
- **Anular la venta completa** deshace la venta y **todos** sus cambios: el stock queda como antes de la venta y la caja descuenta todo lo cobrado, es decir, la venta y las diferencias de los cambios.

*Ejemplo:* la venta V-000139 de $15.000 tuvo un cambio con $4.000 de diferencia.
- Si se anula **el cambio**, se le devuelven $4.000 y la clienta se queda con lo que compró.
- Si se anula **la venta completa**, se le devuelven $19.000.

> Una venta que **se juntó con otro ticket en un mismo cambio** no se puede anular completa, porque ese cambio se pagó también con el otro ticket. Primero anulá ese cambio solo y después la venta. Y si una venta se anula mientras tiene un cambio sin terminar, ese cambio ya no se puede confirmar.

#### De qué caja sale la plata

Lo que se le devuelve a la clienta sale de la **caja abierta en ese momento** en el local, por el **mismo medio con que se cobró**: lo cobrado en efectivo sale del efectivo y lo cobrado con tarjeta, de la tarjeta.

- El turno en que se hizo la venta, si ya se cerró, **no cambia**.
- Sin una caja abierta no se puede anular nada que haya cobrado plata: hay que iniciar el turno primero.
- Como con un retiro, **no se puede devolver más efectivo del que hay en la caja**. Si no alcanza, el sistema avisa cuánto hay que devolver y cuánto hay, y no anula nada. Al anular la venta completa se cuenta todo junto: la venta y las diferencias de sus cambios. Si un cambio se hizo en otro local, su diferencia sale de la caja de ese local.
- El cambio de una venta que ya se anuló no se puede anular: la anulación de la venta ya devolvió lo del cambio.
- Lo que se pagó con una seña no sale de la caja: vuelve al saldo de la seña.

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
- **Quién la hizo**: *"Vendió …"* con el nombre y apellido de la vendedora y, si se anuló, *"Anulada por … el …"* con quién la anuló y cuándo.

#### Anular una venta

Solo disponible para usuarios con permiso de anulación. Supervisoras y dueños pueden anular **cualquier** venta o cambio, sin límite de fecha ni de turno. Las vendedoras, en cambio, solo anulan lo del turno abierto (ver "Anular una venta desde el celular" más arriba).

1. En la fila de la venta, hacé clic en el ícono de papelera roja (al pasar el mouse dice **"Anular"**).
2. Si la venta tuvo cambios, elegí **"Anular el último cambio"** o **"Anular la venta completa"** (ver "Anular una venta que tuvo cambios").
3. Escribí el motivo y marcá **"Entendido"**.
4. Confirmá.

> La anulación **devuelve el stock** al local, y lo cobrado sale de la **caja abierta** del local por el mismo medio con que se cobró. Un turno ya cerrado no cambia (ver "De qué caja sale la plata").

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

El cliente puede hacer el cambio en **cualquier local**, aunque haya comprado en otro. El cambio queda en el local donde se hace: desde el celular de un local, el cambio se registra siempre en ese local, sea quien sea que lo haga, y la vendedora solo ve, confirma o cancela los cambios de ese local. Desde la computadora se elige el local.

### Los tipos de cambio

| Tipo | Cuándo se usa | Qué hace falta |
|---|---|---|
| Cambio común | El cliente trae un producto de una compra, **también si lo compró en una promoción** (2x1, 3x2 o de porcentaje) | El código de cambio del ticket |
| Cambio por falla | El producto está fallado y no hay ticket a mano | Elegir un **autorizador** de la lista |
| Gift card virtual | El cliente trae una gift card nuestra (el PDF que le llegó por mail) | El **código** y la **clave** del PDF |
| Gift card física | El cliente canjea una gift card de cartón/plástico | Nada: vale un monto fijo |
| Gift card de plataforma | El cliente compró en una plataforma de regalos | Elegir la **plataforma** y cargar el **monto consumido** |

Los tres canjes de gift card no devuelven productos: el cliente solo elige qué se lleva (ver "Canjear una gift card" más abajo). La física y la de plataforma aparecen solo si están habilitadas en Configuración → Gift cards.

> **Importante:** El código de cambio es el que el sistema generó al confirmar la venta original (4 caracteres, anotado en el ticket que se llevó el cliente; los de antes de octubre de 2026 tienen 8 y siguen sirviendo). También sirve el código del ticket de un **cambio anterior**, para volver a cambiar lo que el cliente se llevó (ver más abajo). El plazo habitual es de 30 días (se configura en Ajustes) — si pasó, el sistema avisa pero **no bloquea**: se puede seguir igual.

### Paso a paso

1. Elegí el **tipo de cambio**.
2. Si es común: ingresá el **código de cambio** del ticket.
   Si es por falla: elegí de la lista quién **autoriza** el cambio (ver más abajo quién puede aparecer ahí).
3. Indicá qué producto(s) devuelve el cliente, buscándolos por código o nombre, y tocá **"Agregar"** en el que corresponde. En el celular también podés leer la etiqueta con el **ícono de la cámara**.
   - Cada resultado muestra el **nombre completo** con la variante (por ejemplo "Solitario — Talle 12"), la **foto**, el código, el precio y el **stock en el local**. Se ven de a 10: si hay más, tocá **"Ver más resultados"**.
   - Si te equivocaste de producto, tocá el **tacho** al lado para quitarlo. Mientras el cambio no se confirmó, se puede quitar cualquier producto, en lo que devuelve y en lo que se lleva. Si un producto entró en una promoción de esa compra, aparece con una marca (**2x1**, **3x2** o **Promo %**): su valor final depende de lo que se lleve el cliente (ver más abajo).
4. Indicá qué producto(s) nuevo(s) se lleva, de la misma forma: buscalo, tocá **"Agregar"**, y si te equivocaste, quitalo con el **tacho**. La diferencia se actualiza en el momento.
   - Si un producto no tiene stock en el local, el sistema pregunta **"¿Agregar sin stock?"** y te pide que controles que el código sea el del producto que tenés en la mano, igual que en una venta. Si es correcto, tocá **"Agregar igual"**: el cambio se puede confirmar y el stock de ese producto queda en negativo, para que se revise en una auditoría.
5. El sistema muestra la **diferencia**:
   - Si el cliente se lleva algo más caro, paga la diferencia con el medio de pago que elijas. Esa plata **entra a la caja del turno** por ese medio: aparece en Movimientos de caja y la cuenta el arqueo del cierre. Por eso, para cobrar una diferencia **tiene que haber un turno abierto** en el local.
   - La diferencia se paga **en un pago, nunca en cuotas**: efectivo, débito, Mercado Pago o tarjeta de crédito en un pago. Los medios que solo existen en cuotas (por ejemplo, Go Cuotas) no aparecen en la lista.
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

**Si la clienta vuelve con el ticket original.** El ticket original sigue sirviendo para los productos que todavía no cambió. Lo que se llevó en cada cambio, en cambio, se cambia con el **código nuevo** de ese cambio. Al cargar el ticket original, la ventana de cambios anteriores muestra en cada cambio el **código nuevo** que dio. Con el botón **"Seguir con …"** se carga ese código sin tener que tipearlo.

*Ejemplo:* el ticket PMA6 tenía un aro y un dije.
- En un cambio devolvió el dije y se llevó un anillo: código nuevo JJVD.
- Otro día, con el mismo PMA6, cambió el aro por otro anillo: código nuevo X7A3.
- Si vuelve con PMA6 para cambiar uno de los anillos, la ventana muestra los dos cambios con JJVD y X7A3. Tocá **"Seguir con JJVD"** o **"Seguir con X7A3"** según el anillo.

#### Si el cliente trae más de un ticket

Se pueden juntar varios tickets en un mismo cambio: **lo que devuelve de todos se suma**, y la diferencia se calcula contra ese total. Así, con dos tickets de $1.000 y $500 puede llevarse algo de $2.000 pagando solo $500.

- **En el celular**: después de cargar el primer ticket, tocá **"+ Agregar otro ticket"** e ingresá el código. Cada ticket aparece con sus productos para tildar qué devuelve, y abajo se ve cuánto suma lo devuelto. Un ticket cargado por error se saca con **"Quitar"**.
- **En la computadora**: en el primer paso agregá cada código con **"+ Agregar"**; ya en "Ítems devueltos", podés sumar otro con **"+ Agregar ticket"**.

Reglas:

- Un código de retiro de mercadería de empleada o el ticket de un cambio anterior se pueden sumar en un cambio común. Se pueden juntar tickets de promociones distintas: cada producto se valúa con la promoción de su compra.
- Tienen que ser compras **del mismo cliente**. Una compra sin cliente se puede juntar con cualquiera.
- El aviso de plazo vencido sale por cada ticket que lo pasó (avisa, no bloquea).

### Cómo se calcula lo que vale el producto devuelto

- **Cambio común**: se reconoce el precio de lista al momento de la compra original (no lo que el cliente pagó con descuentos).
- **Productos que se compraron en una promoción**: no hace falta elegir nada, se cambian como **cambio común** y el sistema se da cuenta solo de qué productos del ticket entraron en la promoción. Se mira si lo que se lleva el cliente **estaba en esa misma promoción** tal como era el día de la compra (aunque después se haya editado, apagado o vencido). Cuenta cualquier producto de las categorías de la promo, aunque se haya cargado después de la compra.
  - **Si estaba**: el producto devuelto vale el **100% de su precio de lista** del día de la compra.
  - **Si no estaba**: en un **2x1** vale el **50%** de su lista, y en un **3x2** el **66%**. En una promoción de **porcentaje** (por ejemplo, 20%), vale **lo que pagó**: si compró algo de $10.000 con 20%, vale $8.000.

  *Ejemplo:* en un 2x1 compró un anillo de $40.000 y uno de $12.000, y pagó $40.000. Devuelve el de $12.000:
  - si se lleva uno de $15.000 que también estaba en el 2x1, el devuelto vale $12.000 y paga **$3.000**;
  - si se lleva uno de $15.000 que no estaba en la promo, el devuelto vale $6.000 (el 50%) y paga **$9.000**.

  Algunas reglas más:
  - Vale solo para los productos que **entraron** en la promoción. En un 2x1 con tres productos, el tercero (que pagó entero) se cambia como una compra común: vale su precio de lista.
  - Si devuelve varios productos de la promoción, cada uno se empareja **uno a uno** con lo que se lleva: el devuelto más caro con el producto nuevo más caro que estaba en la promo, y así. Los que no tienen pareja valen el 50%, el 66% o lo que pagó.
  - Si devuelve **todos** los productos de la promoción y se lleva **menos** productos de los que devolvió, se le reconoce como máximo **lo que pagó**. *Ejemplo:* devuelve los dos del 2x1 de arriba y se lleva uno solo de $52.000: se le reconocen $40.000 y paga $12.000.
  - Lo que se lleva se cobra a **precio de lista**, sin las promociones que haya ese día.
  - **La promoción pasa a lo que se lleva.** Si cambia un producto de la promoción por otro de la misma promo (o por el mismo producto), el nuevo queda con esa promoción. Si más adelante lo vuelve a cambiar, se valúa con las mismas reglas: por algo de la promo vale completo; por otra cosa, vale con el descuento de la promo. *Ejemplo:* la joya de $12.000 del 2x1 cambiada directo por una de $15.000 fuera de la promo paga $9.000. Si primero la cambia por una de $15.000 de la promo (paga $3.000) y después esa por la de afuera, paga $6.000 más: en total, los mismos $9.000.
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

#### La diferencia cobrada en los reportes

Lo que la clienta paga de diferencia en un cambio es una venta: entra en la caja del turno y suma en los reportes, igual que el ticket de una venta.

- **"Resumen por punto de venta"**: suma en el total del local y en el porcentaje de su medio de pago. La columna **"Dif. cambios"** muestra cuánto fue.
- **"Resumen diario consolidado"**: suma en el total del turno en que se cobró, igual que en el arqueo, con su columna **"Dif. cambios"**.
- **"Productividad de vendedores"**: suma en el "Importe" de quien hizo el cambio, y aparte en **"Importe cambios"**.
- Los **Excel** de los tres reportes traen la misma columna.
- La diferencia **a favor de la clienta** (que no se le devuelve) no suma ni resta. Un cambio que no se confirmó tampoco suma, y uno anulado deja de sumar.
- Los cambios de ventas que se anularon antes de que existiera "Anular el cambio" figuran como **anulados**, con el motivo "Anulado con la venta, antes de que se pudieran anular los cambios". Dejan de sumar en los reportes de ventas, pero en la caja su diferencia sigue en el turno donde se cobró, porque en ese momento no se devolvió por caja. En Movimientos de caja aparecen como "anulado con la venta, sin devolución por caja".

#### Productos dados de baja en un cambio

El cliente **puede devolver** un producto que ya se dio de baja: es mercadería que vuelve. Lo que **no puede es llevarse** uno dado de baja: no aparece en la búsqueda y, si se escanea, el sistema avisa *"'Anillo X' está dado de baja: no se puede cambiar"*.

#### Cambio por el mismo producto: no paga el aumento

Si el cliente se lleva **el mismo producto** que devuelve (el mismo código, u otra variante: otro talle u otro color), **no paga diferencia aunque el precio haya subido**. Vale para todos los tipos de cambio.

- Va **uno a uno**: cada producto que se lleva sirve para uno solo de los que devuelve. Si devuelve dos anillos iguales y se lleva uno, uno no paga el aumento y el otro se cuenta como siempre.
- Si además se lleva **otros productos**, esos se cobran como en cualquier cambio. *Ejemplo:* devuelve un anillo que compró a $10.000 y hoy vale $13.000, y se lleva el mismo anillo en otro talle más un aro de $7.000: paga solo los **$7.000** del aro.
- Si el precio **bajó**, no pierde nada: se le reconoce lo de siempre y la diferencia queda a su favor.
- Si el producto era de una **promoción**, la unidad que se cambia por la misma no paga el aumento, y el resto de la promoción se calcula con las reglas de arriba.
- En el resumen de la diferencia aparece el aviso **"N productos se cambian por el mismo: no pagan el aumento"**.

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
Mientras cargás productos y pagos, la venta queda guardada como "en curso" y la retomás cuando vuelve la conexión.

**¿Y si se corta justo al tocar "Finalizar"?**
Puede que la venta haya quedado confirmada aunque el celular no llegó a enterarse. El sistema muestra **"Se cortó internet. Estamos viendo si la venta quedó hecha…"** y vuelve a preguntar solo, apenas vuelve la conexión. **No la cargues de nuevo.**
- Si quedó confirmada, aparece la pantalla **"Venta confirmada"** con el código de cambio para el ticket.
- Si no llegó, te avisa **"La venta no llegó a confirmarse"**: revisá y tocá **Finalizar** de nuevo.
- Si la conexión tarda más de dos minutos en volver, te avisa que abras la pantalla de nuevo cuando haya internet: ahí te muestra si la venta quedó hecha.

Con los **cambios** pasa lo mismo: si quedó confirmado, vas a la pantalla del cambio listo con su código.

**¿Puedo cambiar el medio de pago después de confirmar?**
No. Las ventas confirmadas solo se pueden anular y volver a registrar.

**¿Puedo anular desde el celular una venta de ayer?**
Solo si el turno de ayer sigue abierto (no se cerró). Si ya se cerró el turno, esa venta solo la puede anular una supervisora o el dueño desde la computadora.

**¿Qué pasa si el cambio de un producto tarda varios días y el precio subió?**
Si se lleva **el mismo producto** (u otro talle o color), no paga el aumento. Si se lleva otra cosa: en un cambio común lo del ticket se toma al precio de lista **del día de la compra original** (o un porcentaje de ese precio, si se compró en una promoción), y lo nuevo va a su precio actual. En el cambio por falla, lo devuelto se valúa con el precio **actual**.

**¿Por qué en la computadora el código se revisa apenas lo agrego?**
Para avisarte en el momento si no existe, si ya se usó, o si esos productos ya se cambiaron antes o el ticket pasó el plazo. Antes recién te enterabas al tocar "Iniciar".

**¿El cliente puede pedir que le devuelvan la diferencia en efectivo si le queda a favor?**
No. Si la diferencia queda a favor del cliente, se la puede usar para llevarse más productos en el momento, pero no se devuelve en dinero.
