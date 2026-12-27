# Manual de usuario — Usuarios y Roles

## ¿Para qué sirve este módulo?

El módulo de Usuarios y Roles permite dar de alta a las personas que usan el sistema, asignarles un rol y ajustar sus permisos individuales si es necesario.

Accedé desde el sidebar: **Usuarios**.

---

## Roles del sistema

Cada usuario tiene un **rol** que define qué puede ver y qué puede hacer. Los roles base del sistema son:

| Rol | Descripción |
|---|---|
| Cuenta Maestra | Acceso total. Gestiona roles, configuración y todo lo demás. |
| Supervisor | Acceso amplio: ventas, stock, compras, usuarios. Sin configuración de medios de pago. |
| Vendedora | Registra ventas en el local. Acceso limitado. |
| Depósito | Gestiona movimientos de stock y remitos en el Centro de Distribución. |

> La Cuenta Maestra puede crear roles adicionales desde **Configuración → Roles**.

---

## Listado de usuarios

La tabla muestra todos los usuarios del sistema.

### Filtros disponibles

| Filtro | Cómo funciona |
|---|---|
| Nombre | Búsqueda parcial en nombre completo |
| Usuario | Búsqueda parcial en nombre de usuario |
| Email | Búsqueda parcial en email |
| Rol | Filtra por rol asignado |
| Local | Filtra por punto de venta asignado |
| Estado | Todos / Activos / Inactivos |

---

## Dar de alta un usuario

1. Hacé clic en **"+ Nuevo usuario"**.
2. Completá el formulario:

### Campos del formulario

| Campo | Obligatorio | Descripción |
|---|---|---|
| Nombre completo | Sí | Nombre que aparece en el sistema |
| Usuario (username) | Sí | Nombre de inicio de sesión |
| Contraseña | Sí | Contraseña inicial (el usuario puede cambiarla) |
| Rol | Sí | Rol que define los permisos base |
| Email | No | Para notificaciones |
| Fecha de nacimiento | No | Opcional, informativo |
| Celular | No | Opcional, informativo |
| Punto de venta asignado | No | Local donde trabaja (necesario para vendedoras). Dueño y Cuenta Maestra no llevan |

3. Hacé clic en **"Crear"**.

> Si el usuario va a trabajar en un local específico, **asignale el punto de venta**. Sin esta asignación, el sistema no sabe a qué local pertenece y no puede abrir turnos ni ver stock del local.

> Los usuarios **Dueño** y **Cuenta Maestra** nunca tienen punto de venta: trabajan sobre todos los locales. Al elegir el rol Dueño, el campo se vacía y queda bloqueado.

---

## Editar un usuario

1. En el listado, hacé clic en el ícono de edición ✏️.
2. Modificá los campos necesarios.
3. Guardá los cambios.

> No se puede cambiar el nombre de usuario (username). Si hace falta cambiarlo, crear un nuevo usuario.

> A un usuario **Dueño** o **Cuenta Maestra** no se le puede cambiar el rol: el campo aparece bloqueado. Sí se puede pasar a otro usuario **a** Dueño; en ese caso pierde el punto de venta que tenía.

---

## Autorizador de cambios y novedades de caja (solo Cuenta Maestra)

Al editar un usuario, la Cuenta Maestra ve un casillero adicional: **"Autorizador de cambios y novedades de caja"**.

Marcarlo agrega a esa persona a la lista de autorizadores. Esa misma lista aparece en dos lugares:

- **Cambio por falla** (módulo de Ventas): se elige quién autoriza el cambio, porque no hay ticket (ver el manual de Ventas).
- **Novedades de caja** (celular del local): es la lista que se despliega en el campo **"Autorizó"**, con el texto *"Elegí quién autorizó"* (ver el manual de Caja y Turnos).

Puede ser cualquier rol, no hace falta que sea Supervisor o Dueño.

### Cómo habilitar a un autorizador

1. Entrá desde la computadora con la **Cuenta Maestra**.
2. Andá a **Configuración → Usuarios**.
3. Abrí el usuario para **editarlo**. Al crear un usuario nuevo el casillero todavía no está: primero guardalo y después editalo.
4. Tildá **"Autorizador de cambios y novedades de caja"** y guardá.
5. Fijate que el usuario esté **activo**: los usuarios inactivos no aparecen en la lista aunque tengan el casillero tildado.

Para sacar a alguien de la lista, destildá el casillero (o desactivá al usuario).

> Este casillero solo lo ve y lo puede tocar la Cuenta Maestra. Ningún otro rol puede cambiar quién autoriza.

> **Si la lista sale vacía en el celular**, revisá:
> - Que haya al menos un usuario con el casillero tildado.
> - Que ese usuario esté activo.
> - Que la persona que está usando el celular tenga permiso de **Ventas** para crear: sin ese permiso la lista no se carga.

---

## Activar y desactivar usuarios

Un usuario inactivo no puede iniciar sesión.

- **Desactivar**: en el listado, usá el switch de Estado de la fila.
- El usuario mantiene todo su historial; solo pierde acceso al sistema.

---

## Permisos individuales

Cada usuario hereda los permisos de su rol. Si necesitás ajustar permisos para una persona en particular sin cambiarle el rol:

1. Abrí el detalle del usuario (ícono de ojo 👁).
2. Hacé clic en **"Permisos"**.
3. Ves el árbol de permisos: para cada módulo, podés ver si el permiso viene del rol o si está sobreescrito individualmente.
4. Activá o desactivá los permisos que necesitás ajustar.
5. Hacé clic en **"Guardar"**.

Los cambios individuales tienen prioridad sobre los del rol.

### Qué tipos de permiso hay

Por módulo, se puede configurar:

| Permiso | Qué permite |
|---|---|
| Ver | Consultar y leer datos del módulo |
| Crear | Dar de alta registros nuevos |
| Editar | Modificar registros existentes |
| Eliminar | Borrar o anular registros |

Algunos módulos tienen **permisos específicos** adicionales, como autorizar retiros de caja o confirmar cambios de precio.

---

## Historial de accesos

Podés ver cuándo y desde dónde inició sesión cada usuario:

1. Abrí el detalle del usuario.
2. Hacé clic en **"Historial de accesos"**.
3. Filtrá por fecha o resultado (exitoso / fallido).

---

## Una sola sesión por usuario

Cada usuario puede tener **una sola sesión abierta a la vez**, en cualquier rol (también Cuenta Maestra).

Si alguien intenta entrar con un usuario que ya está usándose en otra computadora o celular, el login muestra **"Ya hay una sesión abierta en otro dispositivo"** (no "contraseña incorrecta") y ofrece el botón **"Cerrar la otra sesión y entrar"**:

- Si lo tocás, la otra sesión se corta: quien esté en ese dispositivo sale del sistema en su próximo movimiento. Queda registrado en la auditoría.
- Si no, podés cerrar sesión en el otro dispositivo y volver a intentar.

Una sesión que quedó abierta en una compu que se apagó o se olvidó se libera sola a los **30 minutos sin uso**. Volver a entrar desde el **mismo** navegador no pregunta nada.

El aviso aparece solo con la contraseña correcta: a quien no la sabe, el sistema no le dice si el usuario está conectado. En el **Historial de accesos**, ese intento figura como fallido con el detalle *"Sesión abierta en otro dispositivo"*.

---

## Vendedores en un equipo sin local asignado

Un usuario con perfil **Vendedor** solo puede trabajar desde un equipo (computadora o celular) **aprobado y asignado a un local**. Si entra desde un navegador que no está registrado, que está desactivado o que todavía no tiene local, el sistema no le muestra el menú ni ninguna pantalla: solo el inicio, con el aviso **"Dispositivo no asignado para ese perfil. Validar con los administradores"**. Si intenta abrir otra dirección, vuelve al inicio.

Para habilitarlo, un administrador tiene que activar ese equipo y asignarle el local desde la administración de dispositivos. Los demás perfiles (Supervisor, Dueño, Cuenta Maestra, etc.) pueden entrar desde cualquier equipo.

---

## Gestión de roles (Cuenta Maestra)

Solo la Cuenta Maestra puede crear y editar roles.

Accedé desde **Configuración → Roles**.

### Crear un rol

1. Hacé clic en **"+ Nuevo rol"**.
2. Ingresá nombre y descripción.
3. Hacé clic en **"Crear"**.

El rol nuevo arranca **sin ningún permiso**. Hay que configurarlos antes de asignarlo.

### Configurar los permisos de un rol

1. En el listado de roles, hacé clic en **"Permisos"**.
2. Se muestra el árbol de módulos y recursos.
3. Activá los permisos que debe tener el rol.
4. Hacé clic en **"Guardar"**.

**Cómo se leen los permisos:**

- **Cada recurso se decide por su propia casilla.** Tener el permiso general de un módulo no habilita sus recursos. Por ejemplo, la vendedora tiene **"Stock: crear"** para mandar remitos, y eso **no** la habilita a dar de baja: para eso hace falta **"Baja de stock: crear"**, que el Vendedor no tiene (la vendedora nunca da de baja; lo fallado lo manda al depósito).
- **El servidor controla cada permiso.** Esconder un botón no alcanza: si alguien intenta hacer algo sin permiso, por la pantalla o directo contra el sistema, se le rechaza.
- **Las pantallas tampoco se abren sin permiso.** Quien escribe la dirección de una pantalla que no le corresponde vuelve al inicio con el aviso *"No tenés permiso para entrar a esta pantalla"*.
- **El rol Vendedor solo usa la versión de celular**: inicio, venta, consulta de stock, anulaciones, caja, señas, remitos, cambios y cierre de turno. Aunque tenga permiso de ver ventas, productos o stock (lo necesita para que el celular funcione), no entra a las pantallas de escritorio como Reportes, el listado de Productos o los resúmenes de ventas: vuelve a su inicio con el aviso. Lo mismo vale si alguien pide los datos directo al sistema (por ejemplo, el listado completo de clientes): al perfil Vendedor solo le responde lo que usa el celular, como el buscador de clientes al cobrar.
- **Cerrar una auditoría de inventario** pide **"Aprobación de auditoría de inventario"**, aparte de contar.
- **Marcar revisado un remito recibido con diferencia** pide **"Revisión de diferencias de remitos"**. Lo tienen de entrada Dueño y Distribución.
- **La campanita de notificaciones** la tienen el Dueño, Distribución y la Cuenta Maestra. Al Dueño y a la Cuenta Maestra les llegan las diferencias de caja; a Distribución y a la Cuenta Maestra, los remitos recibidos con diferencia. No se configura desde los permisos: va con el rol.
- Los **reportes** se habilitan con **"Reportes: ver"**. Ya no hay casillas por reporte suelto: no las controlaba nadie.

### Desactivar un rol

Los roles no se pueden borrar si tienen usuarios asignados. Se desactivan para que no se puedan asignar a nuevos usuarios.

---

## Reportes de Productividad

Muestran cuánto hizo cada usuario en un período. Están en **Reportes → Reportes de Productividad** y requieren permiso de **Reportes** para ver.

Los dos se filtran por **Desde** y **Hasta** (las dos fechas incluidas). Al entrar, el rango va del **1° del mes en curso a hoy**; "Limpiar filtros" vuelve a ese rango. Aparece una fila por cada usuario que tuvo actividad, ordenados por nombre, con una fila de **Total** al final. **"Exportar a Excel"** baja lo mismo que se ve.

### Centro de Distribución

| Columna | Qué cuenta |
|---|---|
| Productos | Productos nuevos que dio de alta, contados como **unidades para vender**: un producto sin talles cuenta 1; uno con 3 talles cuenta 3 |
| Remitos | Remitos que envió **desde el Centro de Distribución** (los envíos entre locales no cuentan) |
| Unidades remitidas | Unidades que llevaban esos remitos |

### Vendedores

Además de las fechas, se puede filtrar por **local**.

| Columna | Qué cuenta |
|---|---|
| Ventas | Ventas confirmadas (no cuentan las anuladas ni las que quedaron sin cobrar) |
| Unidades | Productos vendidos en esas ventas |
| Importe | Total de esas ventas, más la diferencia que cobró en sus cambios |
| Señas / Importe señas | Señas que registró y su monto |
| Cambios | Cambios confirmados (también los que quedaron a favor de la clienta) |
| Importe cambios | Diferencia que pagó la clienta en esos cambios. Ya está sumada en "Importe". La diferencia a favor de la clienta no suma |

---

## Preguntas frecuentes

**¿Puedo asignar el mismo usuario a varios locales?**
No. Cada usuario tiene un único local asignado. Si trabaja en varios locales, necesita un usuario por local.

**¿Qué pasa si desactivo a un usuario con turno abierto?**
El turno queda abierto hasta que alguien con permiso lo cierre. El usuario desactivado no puede hacer nada más.

**¿Puedo borrar un usuario?**
No. Los usuarios se desactivan para preservar el historial de ventas y acciones. Un usuario desactivado no puede iniciar sesión.

**¿Qué es la Clave Especial?**
La Cuenta Maestra tiene una clave especial separada de la contraseña de login. Se usa para autorizar operaciones críticas desde el sistema. Solo la Cuenta Maestra la tiene.
