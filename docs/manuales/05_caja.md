# Manual de usuario — Caja y Turnos

## ¿Para qué sirve este módulo?

El módulo de Caja gestiona los turnos de trabajo del local, los retiros de efectivo y el arqueo al cierre del día. Sin turno abierto no se pueden registrar ventas.

---

## Turnos de trabajo

### ¿Qué es un turno?

Un turno es el período en que el local está operativo. Registra quién abrió la caja, con cuánto efectivo, y quiénes trabajaron durante el día. Al cerrar, genera el arqueo automáticamente.

### Iniciar un turno

Desde la pantalla de inicio del celular del local:

1. Tocá el área del turno (muestra "Sin turno activo").
2. Se abre el panel de apertura.
3. Revisá el **efectivo inicial en caja** (el dinero físico que hay al abrir). Viene completado con lo que se contó al cerrar el turno anterior del local; si contás otra cosa, corregilo.
4. Tocá **"Confirmar"**.

El turno queda abierto y podés empezar a vender.

#### Si el efectivo no coincide con el cierre anterior

Si el efectivo que ingresás es distinto de lo que se contó al cerrar el turno anterior, aparece un cartel en rojo: **"Estás generando un faltante de $…"** (hay menos plata) o **"…un sobrante de $…"** (hay más). Igual podés confirmar, pero antes volvé a contar.

Al confirmar, el sistema les manda una **notificación a los dueños** (la campanita del sistema) con el local, quién abrió el turno, lo que había al cierre anterior, lo que se declaró y la diferencia. Los importes van con el formato de acá: **$127.000** (y los centavos solo si los hay, **$127.000,50**).

### Unirte a un turno ya abierto

Si otra vendedora abrió el turno antes que vos:

1. Tocá el área del turno.
2. El panel muestra quién lo abrió y a qué hora.
3. Tocá **"Unirme al turno"**.

Quedás registrada como parte del turno sin modificar el efectivo inicial.

### Turno del día anterior sin cerrar

Si el turno anterior quedó abierto, el sistema **bloquea todas las operaciones** hasta cerrarlo. Aparece un aviso en rojo en la pantalla de inicio.

> Cerrá siempre el turno al terminar el día.

### Cómo se escriben los montos

En todos los montos de caja (efectivo inicial, retiros, novedades, cobro de joyero y cierre de turno) el número se muestra con **puntos de miles** mientras escribís: `125000` se ve **125.000**. Así es más difícil errarle por un cero.

Para los centavos usá la **coma** (`1.250,50`). Si tu teclado solo tiene punto, el punto que tipeás se toma como coma.

---

## Retiros de efectivo

Un retiro registra cuando se saca dinero de la caja antes del cierre (por ejemplo, para depositar en el banco o hacer un pago).

### Registrar un retiro

Requiere permiso de retiro de caja.

1. En el turno activo, buscá la opción **"Retiro de efectivo"**.
2. Ingresá el **monto** a retirar.
3. Seleccioná el **motivo** del retiro.
4. Si el retiro requiere autorización, indicá quién lo autorizó.
5. Confirmá.

El retiro queda registrado en el turno y se descuenta del efectivo esperado en el arqueo.

---

## Novedades de caja

Una novedad registra plata que entra o sale de la caja y que no es una venta ni un retiro de efectivo (por ejemplo, un pago a un proveedor en el momento o un ingreso extra). Si es una entrada o una salida lo define el **concepto** que elijas: se muestra en pantalla, pero no se edita.

### Registrar una novedad

Requiere permiso de caja y un turno abierto en el local.

1. En el celular, desde la pantalla de inicio, tocá **"Operaciones de caja"** y después **"Novedad"**.
2. Elegí el **concepto**.
3. Ingresá el **monto**.
4. En **"Autorizó"**, elegí de la lista quién aprobó el movimiento.
5. Si querés, agregá **notas**.
6. Tocá **"Registrar novedad"**.

### ¿Quiénes aparecen en "Autorizó"?

Los usuarios **activos** que la Cuenta Maestra habilitó como **"Autorizador de cambios y novedades de caja"** desde Configuración → Usuarios. Es la misma lista que se usa para autorizar los cambios por falla. El paso a paso para habilitar a alguien está en el manual de Usuarios y Roles, en la sección *"Autorizador de cambios y novedades de caja"*.

### Reporte de novedades

En **Reportes → Reportes de Caja → Novedades de caja** se ven todas las novedades agrupadas por turno, con el subtotal de entradas, salidas y neto de cada turno y del período. Cada turno dice quién lo abrió y quién lo cerró, con nombre y apellido.

Se filtra por **Desde** y **Hasta** (las dos fechas incluidas) y por local. Al entrar, el rango va del **1° del mes en curso a hoy**; "Limpiar filtros" vuelve a ese rango. Cada turno muestra su fecha y su horario. **"Exportar a Excel"** baja lo mismo que se ve, con una columna de fecha.

---

## Retiro de mercadería de empleadas

Una empleada se lleva un producto que se le descuenta del sueldo, con el descuento de empleada. No es una venta: **no toca la caja** ni el arqueo, pero sí descuenta el stock del local y genera un **código de cambio** (por si el producto es para regalo).

### Registrar un retiro

Desde el celular, en **Operaciones de caja → Retiro de mercadería**:

1. **Empleada:**
   - **De esta empresa:** elegila de la lista desplegable. Solo aparecen los usuarios **activos** del sistema: si no está en la lista o está dada de baja, no se puede guardar el retiro.
   - **De la otra empresa:** tocá **"Es de la otra empresa"** y cargá su **nombre y apellido** y su **DNI**, los dos obligatorios. El DNI tiene que ser un número de **7 u 8 dígitos** (podés escribirlo con puntos: *30.111.222*). Si no, aparece *"El DNI tiene que ser un número de 7 u 8 dígitos"*.
2. **Producto:** escaneá o tipeá el código. Se ve la foto y el stock del local.
3. **Confirmar:** revisá el precio de lista, el descuento y lo que se descuenta del sueldo, y tocá **"Confirmar retiro"**.

> Si la empleada es **de la otra empresa**, antes de guardar aparece el cartel: *"Esta empleada es de la otra empresa y el sistema no puede verificarla. Si no la conocés, consultá con la supervisora antes de entregar la mercadería"*. Tocá **"La conozco, registrar"** para seguir, o **Cancelar** para no registrar nada.

Al terminar se muestra el **código de cambio**: anotalo si el producto es para regalo.

---

## Movimientos de caja (celular)

Muestra todo lo que entró y salió de la caja en cada turno del día, para controlar el recorrido antes de cerrar. Requiere permiso de caja.

1. En el celular, tocá **"Caja"** en la barra inferior.
2. Elegí el **día** (por defecto, hoy).

Los turnos se muestran del más reciente al más antiguo: el **turno en curso aparece primero** y, si ese día hubo turnos anteriores, quedan debajo (bajá para verlos).

El **turno en curso** se ve siempre completo. Los **turnos cerrados** aparecen **colapsados**: solo se ve su horario. Para ver el detalle, tocá la **flecha** de la derecha; tocala de nuevo para ocultarlo.

Cada turno aparece como una tarjeta con su horario, **quién lo abrió y quién lo cerró** (con nombre y apellido; si sigue abierto dice *"Sin cerrar"*) y tres secciones bien separadas:

- **Saldo inicial**: el efectivo con el que se abrió la caja, con la hora de apertura. Va aparte y en negro (no en verde) porque no es una venta ni plata que entró durante el turno: es con lo que se arrancó.
- **Ventas y movimientos**: cada venta, seña, cobro de joyero, diferencia cobrada en un cambio (*"Cambio #N — diferencia"*), novedad y retiro de efectivo, en orden de hora, con su medio de pago. Al lado del medio de pago aparece el **nombre y apellido** de quien hizo cada movimiento: la vendedora en las ventas, quien cobró la diferencia en los cambios, quien registró la seña, el cobro de joyero o la novedad, y quien hizo el retiro de efectivo. Los ingresos se ven en verde con "+", los egresos en rojo con "−". La parte de una venta pagada con seña aparece en gris con la leyenda *"no suma"*, porque esa plata ya entró cuando se dejó la seña. Las **ventas anuladas** siguen apareciendo, en **rojo** y con el importe tachado y la leyenda *"anulada · no suma"*: así se ve que la venta existió y se anuló, pero esa plata no cuenta en la caja. Dicen además **quién la anuló**.
  - Si la venta, o el cambio, **se anula en otro turno**, en el turno en que se cobró sigue sumando, porque esa plata entró ahí. En el turno en que se anuló aparece como egreso en rojo: *"Devolución de la venta V-…"* o *"Devolución del cambio #N"*, por el mismo medio con que se cobró. Así **un turno ya cerrado no cambia**, y lo devuelto sale de la caja abierta.
- **Totales**: lo que entró y salió durante el turno, **sin el saldo inicial**:
  - Una **barra de colores** que muestra qué parte de los ingresos entró por cada medio de pago.
  - Debajo, la lista de **ingresos por medio de pago** (efectivo, tarjetas, transferencias, etc.), de mayor a menor, cada uno con su color. Cada medio tiene siempre el mismo color, en cualquier turno o día.
  - **Ingresos del turno** (la suma de los medios), **egresos del turno** y, destacado abajo, el **efectivo esperado en caja**, que es lo que tendría que dar el arqueo al cerrar.

> Los ingresos del turno **no** incluyen el saldo inicial (se ve aparte, arriba). El **efectivo esperado en caja** sí lo incluye, porque es toda la plata que tiene que haber en la caja. Lo pagado con seña tampoco suma en los ingresos: esa plata ya entró el día que se dejó la seña.

### Ver el detalle de una venta

Las ventas de la lista tienen una flechita (›): tocá una para abrir su detalle. Se abre un panel desde abajo con:

- Número de venta, fecha y hora, cliente (si tiene) y promoción aplicada.
- Los **productos**, igual que en el carrito: descripción, categoría y código (SKU), promoción o descuento con su motivo, y el precio final (con el de lista tachado si hubo descuento).
- **Subtotal**, **descuentos y promociones**, **recargo por cuotas** (si hubo) y **total**.
- Los **pagos**: cada medio de pago con su monto y las cuotas, si las hubo.
- El **código de cambio** (tachado si ya se usó) y los **puntos sumados**.

Para cerrarlo tocá la **✕**. Es solo de consulta: desde acá no se modifica la venta.

> Para ver el detalle hace falta también permiso de **Ventas** para ver. Las señas, novedades, retiros y cobros de joyero no tienen detalle.

---

## Reporte de movimientos de caja (computadora)

En **Reportes → Reportes de Caja → Movimientos de caja por turno** se ve lo mismo que en el celular, pero de todos los locales (o del que elijas en **Local**) para el día que indiques en **Fecha**.

- **Arriba, el total del día por medio de pago**: lo que entró por cada medio (efectivo, tarjetas, transferencias, etc.) sumando **todos los turnos** del día, con la misma barra de colores del celular y, al pie, los **ingresos del día**. No incluye los saldos iniciales de los turnos.
- **Debajo, cada turno colapsado**: se ve el turno (local y horario), cuántos movimientos tiene y sus totales —ingresos, egresos y efectivo esperado en caja—. Para ver los movimientos uno por uno, hacé clic en la **flecha** al lado del turno; otro clic los oculta.
- **Ventas anuladas**: se listan en rojo, con el importe tachado, y no suman en los totales (igual que en el celular). El detalle dice quién la anuló.
- **Quién**: cada turno dice quién lo abrió y quién lo cerró, y cada movimiento tiene una columna con el nombre y apellido de quien lo hizo (la vendedora, quien cobró la diferencia del cambio, quien registró la seña, el cobro de joyero o la novedad, o quien hizo el retiro).

**"Exportar a Excel"** baja el reporte completo, con el total del día por medio de pago en las primeras filas quién abrió y cerró cada turno y la columna **Quién** en cada movimiento.

---

## Cierre de turno y arqueo

El cierre del turno incluye un **arqueo de caja**: comparación entre lo que el sistema esperaba recaudar y lo que la vendedora declara que hay físicamente.

### Cerrar el turno

1. En la pantalla de inicio, tocá **"Cerrar turno"** (o el área del turno).
2. Se abre la pantalla de arqueo.
3. El sistema muestra el **monto esperado** por cada medio de pago, calculado a partir de las ventas del turno, las señas y cobros de joyero recibidos y las **diferencias que pagaron los clientes en los cambios** (cada una en el medio con que se pagó).
4. Para cada medio, ingresá el **monto que contás físicamente**:
   - Efectivo: contá los billetes.
   - Tarjetas / transferencias: el sistema muestra el total esperado como referencia (son informativos, no se ingresan manualmente).
5. El sistema calcula automáticamente la **diferencia** (monto declarado − monto esperado).
6. Tocá **"Confirmar cierre"**.

El turno queda cerrado y el arqueo queda registrado.

### ¿Qué pasa con las diferencias?

Las diferencias (sobrante o faltante) quedan registradas en el sistema para revisión del supervisor o dueño. No se ajustan automáticamente.

---

## Vista desktop — Listado de turnos

Accedé desde el sidebar: **Caja**.

La tabla muestra todos los turnos con:

| Columna | Qué muestra |
|---|---|
| Fecha | Fecha y hora de apertura |
| Local | Punto de venta |
| Quien abrió | Usuario que inició el turno |
| Estado | Abierto / Cerrado |

### Ver el detalle de un turno

Hacé clic en el ícono de ojo (👁) para ver:

- Lista de vendedoras que participaron.
- Retiros de efectivo registrados.
- Resultado del arqueo: esperado vs. declarado por medio de pago, y diferencias.

---

## Preguntas frecuentes

**¿Puedo vender sin turno?**
No. El sistema requiere un turno activo para registrar ventas.

**¿Varias vendedoras pueden trabajar en el mismo turno?**
Sí. Cada una se une al turno con "Unirme al turno". Todas las ventas quedan registradas bajo el mismo turno del día.

**Si quedó una venta sin terminar al cerrar la caja, ¿en qué turno queda?**
En el turno en el que se cobra. Si el carrito quedó abierto al cerrar y la venta se termina de cobrar en el turno siguiente, esa plata aparece en el arqueo y en el reporte de caja del turno nuevo, no en el que ya se cerró. Desde el celular, se puede anular en ese turno nuevo.

**¿Qué pasa si me equivoco en el efectivo inicial?**
Una vez confirmado no se puede cambiar. El sistema registra el monto declarado al abrir; si hubo un error, anotalo en las notas del turno.

**En el arqueo aparece "Gift cards canjeadas". ¿Hay que contarlas?**
No. Es una línea informativa con lo que se canjeó con gift cards en el turno: esa plata entró cuando se vendieron, no ahora. Lo que el cliente pagó de diferencia en un canje sí entra a la caja, por el medio de pago que usó.

**¿El arqueo ajusta el stock o las ventas?**
No. El arqueo solo registra las diferencias de caja. No modifica ningún otro dato.

**¿Por qué no aparece nadie en "Autorizó" al cargar una novedad?**
Porque no hay ningún usuario activo habilitado como autorizador, o porque tu usuario no tiene permiso de Ventas para crear. Pedile a la Cuenta Maestra que habilite al menos a una persona (manual de Usuarios y Roles) o que revise tus permisos.

**¿Puedo ver el arqueo de otro local?**
Solo si tenés permiso de supervisor o superior. Las vendedoras solo ven y cierran el turno de su propio local: desde el celular de un local no se puede ver ni cerrar la caja de otro, aunque se cambie la dirección de la página.
