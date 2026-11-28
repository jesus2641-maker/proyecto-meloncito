-- ==============================================================================
-- Migración 02: Restricciones de productos y variantes
-- ==============================================================================
-- ADVERTENCIA: Realiza un respaldo completo de la base de datos antes de ejecutar
-- esta migración. No fija un nombre de base de datos (no usa `USE ...`): se
-- ejecuta sobre la base configurada en la conexión activa.
--
-- Método de idempotencia:
--   - Si se ejecuta mediante `python -m scripts.init_db`, el script consulta
--     `information_schema.TABLE_CONSTRAINTS` antes de cada `ADD CONSTRAINT` y
--     omite automáticamente las restricciones que ya existan.
--   - Si se ejecuta manualmente en cliente MySQL/TiDB, verifica previamente qué
--     restricciones existen con:
--       SELECT CONSTRAINT_NAME
--       FROM information_schema.TABLE_CONSTRAINTS
--       WHERE TABLE_SCHEMA = DATABASE()
--         AND TABLE_NAME = 'variantes_producto'
--         AND CONSTRAINT_NAME IN (
--             'chk_stock_no_negativo',
--             'chk_stock_minimo_no_negativo',
--             'chk_precio_no_negativo'
--         );
--     Ejecuta únicamente los `ALTER TABLE ... ADD CONSTRAINT` faltantes.
-- ==============================================================================

-- 1. Corregir valores negativos existentes antes de crear restricciones CHECK
UPDATE variantes_producto SET stock = 0 WHERE stock < 0;
UPDATE variantes_producto SET stock_minimo = 0 WHERE stock_minimo < 0;
UPDATE variantes_producto SET precio = 0 WHERE precio < 0;

-- 2. Truncar descripciones existentes que excedan 100 caracteres antes de acortar la columna
UPDATE productos SET descripcion = LEFT(descripcion, 100) WHERE CHAR_LENGTH(descripcion) > 100;

-- 3. Cambiar descripcion a VARCHAR(100)
ALTER TABLE productos MODIFY COLUMN descripcion VARCHAR(100);

-- 4. Agregar restricción CHECK para stock (no negativo)
ALTER TABLE variantes_producto ADD CONSTRAINT chk_stock_no_negativo CHECK (stock >= 0);

-- 5. Agregar restricción CHECK para stock_minimo (no negativo)
ALTER TABLE variantes_producto ADD CONSTRAINT chk_stock_minimo_no_negativo CHECK (stock_minimo >= 0);

-- 6. Agregar restricción CHECK para precio (no negativo)
ALTER TABLE variantes_producto ADD CONSTRAINT chk_precio_no_negativo CHECK (precio >= 0);
