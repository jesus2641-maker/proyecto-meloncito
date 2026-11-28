-- ==============================================================================
-- Migración 07: Clave única en carrito_items (id_carrito, id_variante)
-- ==============================================================================
-- IMPORTANTE:
-- 1. Realiza un respaldo completo de la base de datos antes de ejecutar esta migración.
-- 2. Verifica previamente si el índice ya existe (MySQL no soporta IF NOT EXISTS en
--    ADD UNIQUE KEY):
--       SHOW INDEX FROM carrito_items WHERE Key_name = 'uq_carrito_variante';
-- 3. El ALTER TABLE ADD UNIQUE KEY fallará si aún existen filas duplicadas, por
--    eso debe ejecutarse DESPUÉS de la fusión transaccional.
-- ==============================================================================

-- a) Consulta de diagnóstico (solo lectura; muestra pares duplicados si existen)
SELECT id_carrito, id_variante, COUNT(*) AS filas
FROM carrito_items
GROUP BY id_carrito, id_variante
HAVING COUNT(*) > 1;

-- b) Fusión de duplicados dentro de una transacción: conserva el id_item menor y suma cantidades
START TRANSACTION;

UPDATE carrito_items ci
JOIN (
    SELECT id_carrito, id_variante, MIN(id_item) AS id_keep, SUM(cantidad) AS total
    FROM carrito_items
    GROUP BY id_carrito, id_variante
    HAVING COUNT(*) > 1
) d
  ON ci.id_carrito = d.id_carrito
 AND ci.id_variante = d.id_variante
 AND ci.id_item = d.id_keep
SET ci.cantidad = d.total;

DELETE ci
FROM carrito_items ci
JOIN (
    SELECT id_carrito, id_variante, MIN(id_item) AS id_keep
    FROM carrito_items
    GROUP BY id_carrito, id_variante
    HAVING COUNT(*) > 1
) d
  ON ci.id_carrito = d.id_carrito
 AND ci.id_variante = d.id_variante
 AND ci.id_item <> d.id_keep;

COMMIT;

-- c) Creación de la clave única para que ON DUPLICATE KEY UPDATE funcione correctamente
ALTER TABLE carrito_items
    ADD UNIQUE KEY uq_carrito_variante (id_carrito, id_variante);
