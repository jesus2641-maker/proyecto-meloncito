-- ============================================================================
-- Beer House — Esquema principal de Base de Datos (MySQL / TiDB Cloud)
-- Propósito: Define las 19 tablas del sistema (usuarios, catálogo, carrito,
--            pedidos, ofertas, compras a proveedores, pagos PayPal y seguridad).
-- Se usa IF NOT EXISTS e INSERT IGNORE para poder ejecutarlo varias veces
-- sin borrar datos existentes (idempotente).
-- ============================================================================

-- Crea y selecciona la base de datos local por defecto.
-- NOTA: En producción (init_db) estas dos líneas se omiten para usar el DB_NAME del entorno.
CREATE DATABASE IF NOT EXISTS beerhouse_db;
USE beerhouse_db;

-- ----------------------------------------------------------------------------
-- Tabla: roles
-- Propósito: Catálogo de perfiles de acceso que controlan los permisos en Flask.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS roles (
    id_rol INT AUTO_INCREMENT PRIMARY KEY,
    nombre_rol VARCHAR(50) NOT NULL UNIQUE
);

-- NOTA: Los IDs son 1 (cliente), 2 (administrador) y 4 (trabajador); el ID 3 no se usa
-- por un cambio histórico de roles y los decoradores en Python validan estos IDs fijos.
INSERT IGNORE INTO roles (id_rol, nombre_rol) VALUES (1, 'cliente'), (2, 'administrador'), (4, 'trabajador');

-- ----------------------------------------------------------------------------
-- Tabla: usuarios
-- Propósito: Almacena cuentas de clientes, administradores y trabajadores.
--            Guarda la contraseña encriptada (hash) y la fecha de nacimiento
--            para verificar mayoría de edad (18+).
-- Relación:  id_rol -> roles(id_rol) (sin CASCADE para impedir borrar un rol en uso).
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS usuarios (
    id_usuario INT AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(100) NOT NULL,
    apellido VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    telefono VARCHAR(20),
    fecha_nacimiento DATE NULL,
    id_rol INT NOT NULL DEFAULT 1,
    activo BOOLEAN DEFAULT TRUE,
    fecha_registro DATETIME DEFAULT CURRENT_TIMESTAMP,
    -- Conecta cada usuario con su rol de permisos en la tabla roles
    FOREIGN KEY (id_rol) REFERENCES roles(id_rol)
);

-- ----------------------------------------------------------------------------
-- Tabla: direcciones
-- Propósito: Guarda una o varias direcciones de entrega por cada cliente.
-- Relación:  id_usuario -> usuarios(id_usuario) con ON DELETE CASCADE porque
--            las direcciones pertenecen únicamente a ese usuario.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS direcciones (
    id_direccion INT AUTO_INCREMENT PRIMARY KEY,
    id_usuario INT NOT NULL,
    alias VARCHAR(50),
    linea_direccion TEXT NOT NULL,
    ciudad VARCHAR(100) NOT NULL,
    departamento VARCHAR(100),
    codigo_postal VARCHAR(20),
    es_principal BOOLEAN DEFAULT FALSE,
    -- Si se elimina el usuario, se borran automáticamente sus direcciones guardadas
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON DELETE CASCADE
);

-- ----------------------------------------------------------------------------
-- Tabla: metodos_pago
-- Propósito: Registra los medios de pago preferidos del cliente (Efectivo,
--            Tarjeta enmascarada, PayPal, etc.) para agilizar el checkout.
-- Relación:  id_usuario -> usuarios(id_usuario) con ON DELETE CASCADE porque
--            los métodos guardados dependen de la cuenta del cliente.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS metodos_pago (
    id_metodo_pago INT AUTO_INCREMENT PRIMARY KEY,
    id_usuario INT NOT NULL,
    tipo VARCHAR(30) NOT NULL,
    detalle VARCHAR(100),
    es_predeterminado BOOLEAN DEFAULT FALSE,
    -- Al borrar un usuario se eliminan también sus métodos de pago asociados
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON DELETE CASCADE
);

-- ----------------------------------------------------------------------------
-- Tabla: categorias
-- Propósito: Clasifica el catálogo de licores (Whisky, Ron, Tequila, Vodka, etc.)
--            y guarda la referencia de imagen subida a Cloudinary.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS categorias (
    id_categoria INT AUTO_INCREMENT PRIMARY KEY,
    nombre_categoria VARCHAR(100) NOT NULL UNIQUE,
    descripcion TEXT,
    imagen_url TEXT,
    imagen_public_id VARCHAR(255)
);

-- ----------------------------------------------------------------------------
-- Tabla: productos
-- Propósito: Ficha general de cada bebida (nombre, marca, imagen, estado activo).
--            El precio y el stock NO van aquí sino en variantes_producto porque
--            un mismo licor puede venderse en varias presentaciones (750ml, 1L).
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS productos (
    id_producto INT AUTO_INCREMENT PRIMARY KEY,
    nombre_producto VARCHAR(150) NOT NULL,
    descripcion VARCHAR(100),
    marca VARCHAR(100),
    imagen_url TEXT,
    imagen_public_id VARCHAR(255),
    activo BOOLEAN DEFAULT TRUE,
    fecha_creacion DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- ----------------------------------------------------------------------------
-- Tabla: productos_categorias
-- Propósito: Tabla puente (muchos-a-muchos) que permite asignar varias
--            categorías a un mismo producto y viceversa.
-- Relaciones:
--   - id_producto -> productos(id_producto) ON DELETE CASCADE
--   - id_categoria -> categorias(id_categoria) ON DELETE CASCADE
--   Se usa CASCADE para limpiar la asociación automáticamente si se borra
--   el producto o la categoría, sin afectar la otra tabla.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS productos_categorias (
    id_producto INT NOT NULL,
    id_categoria INT NOT NULL,
    -- Llave primaria compuesta para evitar vincular dos veces la misma categoría al producto
    PRIMARY KEY (id_producto, id_categoria),
    FOREIGN KEY (id_producto) REFERENCES productos(id_producto) ON DELETE CASCADE,
    FOREIGN KEY (id_categoria) REFERENCES categorias(id_categoria) ON DELETE CASCADE
);

-- ----------------------------------------------------------------------------
-- Tabla: variantes_producto
-- Propósito: Define cada presentación comercial vendible de un producto
--            (ej. botella 750ml vs 1L), con su propio precio, SKU y stock.
--            Se usa DECIMAL(10,2) para evitar errores de redondeo en dinero.
-- Relación:  id_producto -> productos(id_producto) ON DELETE CASCADE para que,
--            si un producto sin historial se elimina, se borren sus variantes.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS variantes_producto (
    id_variante INT AUTO_INCREMENT PRIMARY KEY,
    id_producto INT NOT NULL,
    presentacion VARCHAR(100) NOT NULL,
    precio DECIMAL(10,2) NOT NULL,
    stock INT NOT NULL DEFAULT 0,
    stock_minimo INT DEFAULT 5,
    sku VARCHAR(50),
    -- Conecta la presentación con su producto padre
    FOREIGN KEY (id_producto) REFERENCES productos(id_producto) ON DELETE CASCADE
);

-- ----------------------------------------------------------------------------
-- Tabla: carritos
-- Propósito: Cabecera del carrito de compras persistente en BD (máximo 1 por
--            usuario gracias a UNIQUE en id_usuario).
-- Relación:  id_usuario -> usuarios(id_usuario) ON DELETE CASCADE.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS carritos (
    id_carrito INT AUTO_INCREMENT PRIMARY KEY,
    id_usuario INT NOT NULL UNIQUE,
    fecha_actualizacion DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    -- Si se borra el usuario, su carrito temporal deja de tener sentido y se elimina
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario) ON DELETE CASCADE
);

-- ----------------------------------------------------------------------------
-- Tabla: carrito_items
-- Propósito: Ítems agregados al carrito antes de confirmar la compra.
--            La llave única uq_carrito_variante evita filas duplicadas de la
--            misma variante en un carrito (permite sumar cantidad con ON DUPLICATE KEY).
-- Relaciones:
--   - id_carrito -> carritos(id_carrito) ON DELETE CASCADE (vacía ítems si se borra el carrito).
--   - id_variante -> variantes_producto(id_variante) (restringe borrar variantes en uso).
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS carrito_items (
    id_item INT AUTO_INCREMENT PRIMARY KEY,
    id_carrito INT NOT NULL,
    id_variante INT NOT NULL,
    cantidad INT NOT NULL DEFAULT 1,
    UNIQUE KEY uq_carrito_variante (id_carrito, id_variante),
    FOREIGN KEY (id_carrito) REFERENCES carritos(id_carrito) ON DELETE CASCADE,
    FOREIGN KEY (id_variante) REFERENCES variantes_producto(id_variante)
);

-- ----------------------------------------------------------------------------
-- Tabla: estados_pedido
-- Propósito: Catálogo del ciclo de vida de un pedido desde su creación hasta
--            la entrega o cancelación.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS estados_pedido (
    id_estado INT AUTO_INCREMENT PRIMARY KEY,
    nombre_estado VARCHAR(50) NOT NULL UNIQUE
);

-- Estados fijos referenciados por ID en los modelos de pedidos y pagos
INSERT IGNORE INTO estados_pedido (id_estado, nombre_estado) VALUES
(1, 'pendiente'),
(2, 'confirmado'),
(3, 'en camino'),
(4, 'entregado'),
(5, 'cancelado');

-- ----------------------------------------------------------------------------
-- Tabla: pedidos
-- Propósito: Cabecera de cada orden de venta realizada por un cliente.
-- Relaciones (sin ON DELETE CASCADE para proteger el historial contable de ventas):
--   - id_usuario -> usuarios(id_usuario): quién compró.
--   - id_direccion -> direcciones(id_direccion): a dónde se envía.
--   - id_metodo_pago -> metodos_pago(id_metodo_pago): con qué medio pagó.
--   - id_estado -> estados_pedido(id_estado): estado actual del despacho.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pedidos (
    id_pedido INT AUTO_INCREMENT PRIMARY KEY,
    id_usuario INT NOT NULL,
    id_direccion INT NOT NULL,
    id_metodo_pago INT NOT NULL,
    id_estado INT NOT NULL DEFAULT 1,
    total DECIMAL(10,2) NOT NULL,
    fecha_pedido DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario),
    FOREIGN KEY (id_direccion) REFERENCES direcciones(id_direccion),
    FOREIGN KEY (id_metodo_pago) REFERENCES metodos_pago(id_metodo_pago),
    FOREIGN KEY (id_estado) REFERENCES estados_pedido(id_estado)
);

-- ----------------------------------------------------------------------------
-- Tabla: pedido_detalle
-- Propósito: Líneas de productos comprados dentro de un pedido. Guarda
--            precio_unitario histórico para que futuros cambios de precio en
--            el catálogo no alteren facturas pasadas.
-- Relaciones:
--   - id_pedido -> pedidos(id_pedido) ON DELETE CASCADE (si se borra cabecera, borra líneas).
--   - id_variante -> variantes_producto(id_variante) (impide borrar variantes ya vendidas).
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pedido_detalle (
    id_detalle INT AUTO_INCREMENT PRIMARY KEY,
    id_pedido INT NOT NULL,
    id_variante INT NOT NULL,
    cantidad INT NOT NULL,
    precio_unitario DECIMAL(10,2) NOT NULL,
    FOREIGN KEY (id_pedido) REFERENCES pedidos(id_pedido) ON DELETE CASCADE,
    FOREIGN KEY (id_variante) REFERENCES variantes_producto(id_variante)
);

-- ----------------------------------------------------------------------------
-- Tabla: ofertas
-- Propósito: Promociones temporales o permanentes con porcentaje de descuento
--            aplicadas a un producto completo o a una variante específica.
-- Relaciones:
--   - id_producto -> productos(id_producto) ON DELETE CASCADE
--   - id_variante -> variantes_producto(id_variante) ON DELETE CASCADE
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ofertas (
    id_oferta INT AUTO_INCREMENT PRIMARY KEY,
    id_producto INT NOT NULL,
    id_variante INT,
    descuento_porcentaje DECIMAL(5,2) NOT NULL,
    precio_oferta DECIMAL(10,2) NOT NULL,
    titulo VARCHAR(150) NOT NULL,
    descripcion TEXT,
    activa BOOLEAN DEFAULT TRUE,
    fecha_inicio DATETIME,
    fecha_fin DATETIME,
    fecha_creacion DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_producto) REFERENCES productos(id_producto) ON DELETE CASCADE,
    FOREIGN KEY (id_variante) REFERENCES variantes_producto(id_variante) ON DELETE CASCADE
);

-- ----------------------------------------------------------------------------
-- Tabla: proveedores
-- Propósito: Empresas distribuidoras a las que Beer House les compra inventario.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS proveedores (
    id_proveedor INT AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(150) NOT NULL,
    identificacion VARCHAR(50) NULL,
    activo BOOLEAN DEFAULT TRUE,
    fecha_registro DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- ----------------------------------------------------------------------------
-- Tabla: compras
-- Propósito: Cabecera de entradas de mercancía al inventario registradas por
--            el administrador cuando llega pedido de un proveedor.
-- Relaciones (sin CASCADE para conservar soporte de auditoría de inventario):
--   - id_proveedor -> proveedores(id_proveedor): empresa que vendió la mercancía.
--   - id_usuario -> usuarios(id_usuario): administrador que registró la entrada.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS compras (
    id_compra INT AUTO_INCREMENT PRIMARY KEY,
    id_proveedor INT NOT NULL,
    id_usuario INT NOT NULL,
    fecha_compra DATETIME NOT NULL,
    total DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    fecha_registro DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_proveedor) REFERENCES proveedores(id_proveedor),
    FOREIGN KEY (id_usuario) REFERENCES usuarios(id_usuario)
);

-- ----------------------------------------------------------------------------
-- Tabla: compra_detalle
-- Propósito: Detalle por variante de cada compra a proveedor (unidades que
--            ingresan al stock y costo unitario pagado).
-- Relaciones:
--   - id_compra -> compras(id_compra) ON DELETE CASCADE.
--   - id_variante -> variantes_producto(id_variante) (conserva trazabilidad de stock).
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS compra_detalle (
    id_detalle_compra INT AUTO_INCREMENT PRIMARY KEY,
    id_compra INT NOT NULL,
    id_variante INT NOT NULL,
    cantidad INT NOT NULL,
    precio_unitario DECIMAL(12,2) NOT NULL,
    subtotal DECIMAL(12,2) NOT NULL,
    FOREIGN KEY (id_compra) REFERENCES compras(id_compra) ON DELETE CASCADE,
    FOREIGN KEY (id_variante) REFERENCES variantes_producto(id_variante)
);

-- ----------------------------------------------------------------------------
-- Tabla: pagos
-- Propósito: Registra las transacciones electrónicas con PayPal (Orders v2),
--            incluyendo IDs externos de orden/captura, conversión COP -> USD
--            y estado del cobro o reembolso.
-- Relación:  id_pedido -> pedidos(id_pedido) ON DELETE RESTRICT para impedir
--            que se elimine un pedido que tiene registros financieros asociados.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS pagos (
    id_pago INT AUTO_INCREMENT PRIMARY KEY,
    id_pedido INT NOT NULL,
    proveedor VARCHAR(20) NOT NULL DEFAULT 'paypal',
    paypal_order_id VARCHAR(64) NULL UNIQUE,
    paypal_capture_id VARCHAR(64) NULL,
    monto DECIMAL(10,2) NOT NULL,
    moneda CHAR(3) NOT NULL,
    tasa_cop_usd DECIMAL(10,2) NULL,
    monto_usd DECIMAL(10,2) NULL,
    estado ENUM('pendiente','completado','fallido','cancelado','reembolsado') NOT NULL DEFAULT 'pendiente',
    fecha_creacion DATETIME DEFAULT CURRENT_TIMESTAMP,
    fecha_actualizacion DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_pagos_id_pedido (id_pedido),
    FOREIGN KEY (id_pedido) REFERENCES pedidos(id_pedido) ON DELETE RESTRICT
);

-- ----------------------------------------------------------------------------
-- Tabla: login_intentos
-- Propósito: Controla intentos fallidos de login por combinación (IP, email)
--            para bloquear ataques de fuerza bruta durante 5 minutos.
--            Se guarda en BD (y no en memoria) para compartir el bloqueo entre
--            varios workers de Gunicorn en producción.
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS login_intentos (
    id_intento INT AUTO_INCREMENT PRIMARY KEY,
    ip VARCHAR(45) NOT NULL,
    email VARCHAR(150) NOT NULL,
    intentos INT NOT NULL DEFAULT 1,
    ultimo_intento DATETIME NOT NULL,
    bloqueado_hasta DATETIME NULL,
    UNIQUE KEY uq_login_ip_email (ip, email)
);
