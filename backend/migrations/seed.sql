-- ============================================================================
-- SEED INICIAL — Soleil / Mallorca
-- ============================================================================
-- Se ejecuta DESPUÉS de `alembic upgrade head`.
--
-- El script es idempotente: correrlo dos veces no duplica nada.
--
-- Los bloques que dependen de tablas del módulo 02 (roles, usuarios) están
-- protegidos con `to_regclass`: si esas tablas todavía no existen, el
-- bloque se saltea con un aviso. Volver a correr este mismo archivo
-- después de aplicar las migraciones del módulo 02 crea la Cuenta Maestra.
-- ============================================================================


-- ----------------------------------------------------------------------------
-- 1. Configuración del sistema (fila única)
--
-- `redondeo` es el múltiplo al que se lleva HACIA ARRIBA el precio de venta
-- en pesos: precio_usd × dolar_actual del proveedor, con CEIL al múltiplo.
-- En 1000, un costo de 7.462 se vende a 8.000. Es un valor de negocio
-- definido con el cliente, no un default técnico: el salto entre escalones
-- es de mil pesos y define el margen, así que no conviene cambiarlo sin
-- consultarlo.
--
-- El WHERE NOT EXISTS hace que este INSERT solo corra en una instalación
-- vacía: volver a ejecutar el seed nunca pisa una configuración ya cargada.
-- ----------------------------------------------------------------------------
INSERT INTO configuracion_sistema
    (redondeo, descuento_maximo, metodo_descuento, letra_empresa, updated_at, updated_by)
SELECT 1000.00, 30.00, 'encadenado', 'S', NOW(), NULL
WHERE NOT EXISTS (SELECT 1 FROM configuracion_sistema);


-- ----------------------------------------------------------------------------
-- 2. Motivos de baja de stock
-- ----------------------------------------------------------------------------
INSERT INTO motivos_baja (nombre, activo)
VALUES
    ('Rotura',  TRUE),
    ('Robo',    TRUE),
    ('Muestra', TRUE),
    ('Merma',   TRUE)
ON CONFLICT (nombre) DO NOTHING;


-- ----------------------------------------------------------------------------
-- 3. Roles del sistema (módulo 02)
-- ----------------------------------------------------------------------------
DO $$
BEGIN
    IF to_regclass('public.roles') IS NULL THEN
        RAISE NOTICE 'Tabla roles inexistente todavía: se saltea la carga de roles. '
                     'Volver a correr seed.sql después de las migraciones del módulo 02.';
        RETURN;
    END IF;

    INSERT INTO roles (nombre, descripcion, es_sistema, activo, created_at, updated_at)
    VALUES
        ('cuenta_maestra', 'Acceso total al sistema',                    TRUE, TRUE, NOW(), NOW()),
        ('dueno',          'Dueño: gestión completa del negocio',        TRUE, TRUE, NOW(), NOW()),
        ('supervisor',     'Supervisa vendedores y operación diaria',    TRUE, TRUE, NOW(), NOW()),
        ('vendedor',       'Operación de punto de venta',                TRUE, TRUE, NOW(), NOW()),
        ('distribucion',   'Depósito, remitos y transferencias',         TRUE, TRUE, NOW(), NOW()),
        ('auditor',        'Solo lectura de auditoría y reportes',       TRUE, TRUE, NOW(), NOW())
    ON CONFLICT (nombre) DO NOTHING;
END;
$$;


-- ----------------------------------------------------------------------------
-- 4. Usuario Cuenta Maestra (módulo 02)
-- ----------------------------------------------------------------------------
-- Usuario:    admin
-- Contraseña: Admin1234!   (bcrypt, cost 12)
--
-- El cambio obligatorio en el primer login se detecta por
-- `ultimo_acceso IS NULL`: mientras siga en NULL, el login redirige a la
-- pantalla de cambio de contraseña. Solo se marca al completar el cambio.
--
-- CAMBIAR ESTA CONTRASEÑA ANTES DE PONER EL SISTEMA EN PRODUCCIÓN.
-- ----------------------------------------------------------------------------
DO $$
DECLARE
    v_rol_id BIGINT;
BEGIN
    IF to_regclass('public.usuarios') IS NULL THEN
        RAISE NOTICE 'Tabla usuarios inexistente todavía: se saltea la Cuenta Maestra. '
                     'Volver a correr seed.sql después de las migraciones del módulo 02.';
        RETURN;
    END IF;

    SELECT id INTO v_rol_id FROM roles WHERE nombre = 'cuenta_maestra';

    INSERT INTO usuarios
        (username, email, password_hash, nombre, rol_id, activo,
         clave_especial_hash, created_at, updated_at, ultimo_acceso)
    SELECT
        'admin',
        NULL,
        '$2b$12$vqnJys9FDtGASzhHslS2QezvhXmIq5EVGtws/4GqN65si5A/jF4r.',
        'Cuenta Maestra',
        v_rol_id,
        TRUE,
        NULL,
        NOW(),
        NOW(),
        NULL
    WHERE NOT EXISTS (SELECT 1 FROM usuarios WHERE username = 'admin');
END;
$$;


-- ----------------------------------------------------------------------------
-- 4b. Permisos base de los roles del sistema (módulo 02)
-- ----------------------------------------------------------------------------
-- Una fila por (rol, módulo) con recurso=NULL = permiso general del módulo,
-- más filas puntuales por recurso donde hace falta acceso granular.
--
-- La Cuenta Maestra igual tiene acceso total resuelto en código
-- (`resolver_permiso`), pero se le cargan las filas para que el árbol de
-- permisos de la UI muestre la realidad y no todo en falso.
--
-- Los módulos que no aparecen para un rol quedan sin fila = sin acceso.
--
-- Es el estado COMPLETO de una instalación nueva. Las migraciones que tocan
-- permisos (0027 Caja, 0033 remitos de la vendedora, 0024/0028 promociones,
-- 0058 recursos, 0063 revisar remitos, 0069 gift cards) actualizan los roles
-- que ya existen; en una base nueva corren antes que este seed, no encuentran
-- roles y no hacen nada. Por eso lo que dejaron va también acá;
-- tests/test_seed.py controla esas reglas sobre una instalación nueva.
-- ----------------------------------------------------------------------------
DO $$
BEGIN
    IF to_regclass('public.rol_permisos') IS NULL THEN
        RAISE NOTICE 'Tabla rol_permisos inexistente todavía: se saltean los permisos. '
                     'Volver a correr seed.sql después de las migraciones del módulo 02.';
        RETURN;
    END IF;

    -- Permisos generales por módulo (recurso = NULL).
    INSERT INTO rol_permisos (rol_id, modulo, recurso, puede_ver, puede_crear, puede_editar, puede_eliminar)
    SELECT r.id, p.modulo, NULL, p.ver, p.crear, p.editar, p.eliminar
    FROM (VALUES
        -- rol,             módulo,           ver,   crear, editar, eliminar
        ('cuenta_maestra', 'clientes',        TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'proveedores',     TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'productos',       TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'compras',         TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'ventas',          TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'facturacion',     TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'tesoreria',       TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'reportes',        TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'configuracion',   TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'auditoria',       TRUE,  FALSE, FALSE, FALSE),
        ('cuenta_maestra', 'usuarios',        TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'dispositivos',    TRUE,  TRUE,  TRUE,  TRUE),
        ('cuenta_maestra', 'stock',           TRUE,  TRUE,  TRUE,  TRUE),

        ('dueno',          'clientes',        TRUE,  TRUE,  TRUE,  TRUE),
        ('dueno',          'proveedores',     TRUE,  TRUE,  TRUE,  TRUE),
        ('dueno',          'productos',       TRUE,  TRUE,  TRUE,  TRUE),
        ('dueno',          'compras',         TRUE,  TRUE,  TRUE,  TRUE),
        ('dueno',          'ventas',          TRUE,  TRUE,  TRUE,  TRUE),
        ('dueno',          'facturacion',     TRUE,  TRUE,  TRUE,  TRUE),
        ('dueno',          'tesoreria',       TRUE,  TRUE,  TRUE,  TRUE),
        ('dueno',          'reportes',        TRUE,  FALSE, FALSE, FALSE),
        -- crear habilitado: el Dueño da de alta puntos de venta (sesión 03b).
        ('dueno',          'configuracion',   TRUE,  TRUE,  TRUE,  FALSE),
        ('dueno',          'auditoria',       FALSE, FALSE, FALSE, FALSE),
        ('dueno',          'usuarios',        TRUE,  TRUE,  TRUE,  FALSE),
        ('dueno',          'dispositivos',    TRUE,  TRUE,  TRUE,  TRUE),
        -- El Dueño administra el stock: define mínimos, aprueba auditorías y
        -- mantiene los motivos de baja. Los tres cuelgan de 'editar'.
        ('dueno',          'stock',           TRUE,  TRUE,  TRUE,  TRUE),

        ('supervisor',     'clientes',        TRUE,  TRUE,  TRUE,  FALSE),
        ('supervisor',     'proveedores',     TRUE,  FALSE, FALSE, FALSE),
        ('supervisor',     'productos',       TRUE,  FALSE, FALSE, FALSE),
        ('supervisor',     'ventas',          TRUE,  TRUE,  TRUE,  FALSE),
        ('supervisor',     'facturacion',     TRUE,  TRUE,  FALSE, FALSE),
        ('supervisor',     'tesoreria',       TRUE,  FALSE, FALSE, FALSE),
        ('supervisor',     'reportes',        FALSE, FALSE, FALSE, FALSE),
        ('supervisor',     'usuarios',        TRUE,  TRUE,  TRUE,  FALSE),
        -- Abre, se une y cierra el turno (0027); retiro y arqueo, por recurso.
        ('supervisor',     'caja',            TRUE,  TRUE,  FALSE, FALSE),
        ('supervisor',     'dispositivos',    TRUE,  FALSE, FALSE, FALSE),
        -- Consulta todo el stock; lo que puede hacer va por recursos.
        ('supervisor',     'stock',           TRUE,  FALSE, FALSE, FALSE),

        ('vendedor',       'clientes',        TRUE,  TRUE,  FALSE, FALSE),
        ('vendedor',       'productos',       TRUE,  FALSE, FALSE, FALSE),
        ('vendedor',       'ventas',          TRUE,  TRUE,  FALSE, FALSE),
        ('vendedor',       'facturacion',     TRUE,  TRUE,  FALSE, FALSE),
        ('vendedor',       'reportes',        FALSE, FALSE, FALSE, FALSE),
        -- Abre y se une al turno de su local (0027).
        ('vendedor',       'caja',            TRUE,  TRUE,  FALSE, FALSE),
        -- Solo el stock del local de su dispositivo: el filtro no lo pone el
        -- permiso sino `get_device_scope()`. 'crear' para armar y mandar
        -- remitos desde su local (0033); dar de baja es otro recurso, y no lo
        -- tiene.
        ('vendedor',       'stock',           TRUE,  TRUE,  FALSE, FALSE),

        ('distribucion',   'productos',       TRUE,  FALSE, TRUE,  FALSE),
        -- Distribución hace el ABM de proveedores y cambia su dólar (sesión 03).
        ('distribucion',   'proveedores',     TRUE,  TRUE,  TRUE,  FALSE),
        ('distribucion',   'compras',         TRUE,  TRUE,  FALSE, FALSE),
        ('distribucion',   'dispositivos',    TRUE,  FALSE, FALSE, FALSE),
        -- 'crear' es el lado saliente del CD: ingresos de proveedor, armado
        -- y despacho de remitos.
        ('distribucion',   'stock',           TRUE,  TRUE,  FALSE, FALSE),

        ('auditor',        'auditoria',       TRUE,  FALSE, FALSE, FALSE),
        ('auditor',        'reportes',        TRUE,  FALSE, FALSE, FALSE),
        ('auditor',        'usuarios',        TRUE,  FALSE, FALSE, FALSE),
        ('auditor',        'stock',           TRUE,  FALSE, FALSE, FALSE)
    ) AS p(rol, modulo, ver, crear, editar, eliminar)
    JOIN roles r ON r.nombre = p.rol
    ON CONFLICT (rol_id, modulo, recurso) DO NOTHING;

    -- Permisos por recurso específico. Desde la 0058 cada recurso lo decide
    -- su propia fila: el permiso general del módulo NO lo habilita. La
    -- Cuenta Maestra los tiene todos (también por código).
    INSERT INTO rol_permisos (rol_id, modulo, recurso, puede_ver, puede_crear, puede_editar, puede_eliminar)
    SELECT r.id, p.modulo, p.recurso, p.ver, p.crear, p.editar, p.eliminar
    FROM (VALUES
        -- rol,          módulo,          recurso,                     ver,   crear, editar, eliminar
        ('cuenta_maestra', 'proveedores', 'dolar.cambio_masivo',       FALSE, FALSE, TRUE,  FALSE),
        ('cuenta_maestra', 'caja',        'caja.arqueo',               FALSE, TRUE,  FALSE, FALSE),
        ('cuenta_maestra', 'caja',        'caja.retiro',               FALSE, TRUE,  FALSE, FALSE),
        ('cuenta_maestra', 'ventas',      'venta.descuento',           FALSE, TRUE,  FALSE, FALSE),
        ('cuenta_maestra', 'ventas',      'venta.anular',              FALSE, FALSE, FALSE, TRUE),
        ('cuenta_maestra', 'ventas',      'giftcard.administrar',      FALSE, FALSE, TRUE,  FALSE),
        ('cuenta_maestra', 'stock',       'stock.baja',                FALSE, TRUE,  FALSE, FALSE),
        ('cuenta_maestra', 'stock',       'stock.auditoria',           FALSE, TRUE,  FALSE, FALSE),
        ('cuenta_maestra', 'stock',       'stock.auditoria_aprobar',   FALSE, FALSE, TRUE,  FALSE),
        ('cuenta_maestra', 'stock',       'stock.remito_recepcion',    FALSE, FALSE, TRUE,  FALSE),
        ('cuenta_maestra', 'stock',       'stock.remito_revisar',      FALSE, FALSE, TRUE,  FALSE),
        ('cuenta_maestra', 'stock',       'stock.motivos_baja',        FALSE, FALSE, TRUE,  FALSE),
        ('cuenta_maestra', 'configuracion', 'configuracion.promociones', TRUE, FALSE, TRUE,  FALSE),

        -- Dueño: administra el negocio y el stock (aprueba auditorías,
        -- motivos de baja, revisa remitos con diferencia).
        ('dueno',        'proveedores',   'dolar.cambio_masivo',       FALSE, FALSE, TRUE,  FALSE),
        ('dueno',        'ventas',        'venta.descuento',           FALSE, TRUE,  FALSE, FALSE),
        ('dueno',        'ventas',        'venta.anular',              FALSE, FALSE, FALSE, TRUE),
        ('dueno',        'ventas',        'giftcard.administrar',      FALSE, FALSE, TRUE,  FALSE),
        ('dueno',        'stock',         'stock.baja',                FALSE, TRUE,  FALSE, FALSE),
        ('dueno',        'stock',         'stock.auditoria',           FALSE, TRUE,  FALSE, FALSE),
        ('dueno',        'stock',         'stock.auditoria_aprobar',   FALSE, FALSE, TRUE,  FALSE),
        ('dueno',        'stock',         'stock.remito_recepcion',    FALSE, FALSE, TRUE,  FALSE),
        ('dueno',        'stock',         'stock.remito_revisar',      FALSE, FALSE, TRUE,  FALSE),
        ('dueno',        'stock',         'stock.motivos_baja',        FALSE, FALSE, TRUE,  FALSE),
        ('dueno',        'configuracion', 'configuracion.promociones', TRUE,  FALSE, TRUE,  FALSE),

        -- Supervisor: el local. Arqueo y retiro de caja, descuentos,
        -- anulaciones, gift cards y promociones; baja, conteo y recepción de
        -- remitos en su local.
        ('supervisor',   'caja',          'caja.arqueo',               FALSE, TRUE,  FALSE, FALSE),
        ('supervisor',   'caja',          'caja.retiro',               FALSE, TRUE,  FALSE, FALSE),
        ('supervisor',   'ventas',        'venta.descuento',           FALSE, TRUE,  FALSE, FALSE),
        ('supervisor',   'ventas',        'venta.anular',              FALSE, FALSE, FALSE, TRUE),
        ('supervisor',   'ventas',        'giftcard.administrar',      FALSE, FALSE, TRUE,  FALSE),
        ('supervisor',   'stock',         'stock.baja',                FALSE, TRUE,  FALSE, FALSE),
        ('supervisor',   'stock',         'stock.auditoria',           FALSE, TRUE,  FALSE, FALSE),
        ('supervisor',   'stock',         'stock.remito_recepcion',    FALSE, FALSE, TRUE,  FALSE),
        ('supervisor',   'configuracion', 'configuracion.promociones', TRUE,  TRUE,  TRUE,  FALSE),

        -- Vendedor: cierra su turno y registra retiros (con el código de
        -- quien retira), descuenta y anula (solo lo de su turno abierto: el
        -- alcance lo aplica el código, ver ventas.exigir_turno_abierto_si_es_vendedor).
        -- Cuenta y recibe remitos en su local. NO da de baja (0058): la fila
        -- va en FALSE para que el "No" se vea en la pantalla de roles.
        ('vendedor',     'caja',          'caja.arqueo',               FALSE, TRUE,  FALSE, FALSE),
        ('vendedor',     'caja',          'caja.retiro',               FALSE, TRUE,  FALSE, FALSE),
        ('vendedor',     'ventas',        'venta.descuento',           FALSE, TRUE,  FALSE, FALSE),
        ('vendedor',     'ventas',        'venta.anular',              FALSE, FALSE, FALSE, TRUE),
        ('vendedor',     'stock',         'stock.baja',                FALSE, FALSE, FALSE, FALSE),
        ('vendedor',     'stock',         'stock.auditoria',           FALSE, TRUE,  FALSE, FALSE),
        ('vendedor',     'stock',         'stock.remito_recepcion',    FALSE, FALSE, TRUE,  FALSE),

        -- Distribución: el CD. Dólar de proveedores, bajas, conteos y su
        -- aprobación, y revisar los remitos recibidos con diferencia.
        ('distribucion', 'proveedores',   'dolar.cambio_masivo',       FALSE, FALSE, TRUE,  FALSE),
        ('distribucion', 'stock',         'stock.baja',                FALSE, TRUE,  FALSE, FALSE),
        ('distribucion', 'stock',         'stock.auditoria',           FALSE, TRUE,  FALSE, FALSE),
        ('distribucion', 'stock',         'stock.auditoria_aprobar',   FALSE, FALSE, TRUE,  FALSE),
        ('distribucion', 'stock',         'stock.remito_revisar',      FALSE, FALSE, TRUE,  FALSE),

        -- Auditor: cuenta stock, no lo aprueba.
        ('auditor',      'stock',         'stock.auditoria',           FALSE, TRUE,  FALSE, FALSE)
    ) AS p(rol, modulo, recurso, ver, crear, editar, eliminar)
    JOIN roles r ON r.nombre = p.rol
    ON CONFLICT (rol_id, modulo, recurso) DO NOTHING;
END;
$$;


-- ----------------------------------------------------------------------------
-- 5. Registro de auditoría del seed
-- ----------------------------------------------------------------------------
-- usuario_id NULL = acción del sistema (Principio 3).
INSERT INTO auditoria (usuario_id, accion, entidad, entidad_id, estado_nuevo, ip_origen, timestamp)
SELECT
    NULL,
    'sistema.seed',
    'configuracion_sistema',
    NULL,
    jsonb_build_object('detalle', 'Carga de datos iniciales ejecutada'),
    NULL,
    NOW()
WHERE NOT EXISTS (SELECT 1 FROM auditoria WHERE accion = 'sistema.seed');
