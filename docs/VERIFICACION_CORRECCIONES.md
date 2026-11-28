# Verificación de Correcciones — Beer House (AUD-01, AUD-04, AUD-05, AUD-08)

**Fecha:** 2026-11-28  
**Alcance:** Verificación estática, unitaria y de renderizado local sobre los cuatro bloques corregidos, sin modificar código de la aplicación ni ejecutar escrituras contra TiDB/producción.

---

## 1. Resumen

| Resultado | Cantidad |
|---|---:|
| **Pasa** | 12 |
| **Falla** | 0 *(4 suites de integración con BD quedaron separadas por falta de conexión de red al host TiDB/MySQL, no por fallo del código)* |
| **Pendiente (manual)** | 10 *(1 prueba Docker de Fase 2 + 9 ítems del checklist manual de Fase 3)* |

---

## 2. Tabla por Prueba

| ID | Descripción | Resultado | Evidencia |
|---|---|---|---|
| **V-01** | Compilación (`py_compile`) de `app/__init__.py`, `producto.py`, `carrito.py`, `admin.py`, `trabajador.py`, `api.py` | **Pasa** | `PY_COMPILE_EXIT=0` sin errores ni advertencias de sintaxis. |
| **V-02** | Pruebas unitarias completas (`unittest discover -s tests -v`) | **Pasa (unitarias)** / **Sin BD (integración)** | `Ran 68 tests in 0.104s`. **64 unitarias pasan** (`test_edad` 26/26, `test_validaciones` 13/13, `TestPayPalClientPuro` 8/8, `test_reportes` sin BD 17/17). **4 suites con BD fallan en `setUpClass`** (`TestModuloCompras`, `TestIntegracionPagosPayPal`, `TestIntegridadPedidos`, `TestReportesExclusionPagosPayPal`) por `InterfaceError: 2003` / `gaierror 11001` (sin acceso de red a MySQL/TiDB). |
| **V-03** | Headers HTTP en `/nosotros` sin HTTPS (`AUD-08`) | **Pasa** | `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `Strict-Transport-Security: None`, `Content-Security-Policy: None`. |
| **V-04** | Header HSTS en `/nosotros` con `base_url="https://proyecto-meloncito.onrender.com"` (`AUD-08`) | **Pasa** | `Strict-Transport-Security: max-age=31536000; includeSubDomains`, `Content-Security-Policy: None`. |
| **V-05** | Escape de caracteres especiales (`O'Brien "test" <tag> & co`) en las 6 plantillas corregidas (`AUD-05`) | **Pasa** | Renderizado en `test_request_context`: `raw_unescaped: False` y `native_confirm: False` en las 6 plantillas (`categorias/index.html`, `ofertas/index.html`, `productos/index.html`, `productos/variantes.html`, `proveedores/editar.html`, `carrito/checkout.html`). Único `return confirm(` restante en el repo: `app/templates/cuenta/detalle_pedido.html:42` (preexistente fuera de estos bloques). |
| **V-06** | Coincidencia entre llamadas `onclick`/`onsubmit` y definiciones JS (`AUD-05`) | **Pasa** | `Select-String` recursivo en `app/`: todas las llamadas (`this` o numérico) coinciden con la firma destino (`abrirModalEditar(btn)` en `categorias/index.html:153`, `confirmarEliminarCategoria(btn)` `:170`, `confirmarEliminarOferta(btn)` `ofertas/index.html:104`, `confirmarEliminarProducto(btn)` `productos/index.html:131`, `confirmarEliminarVariante(btn)` `productos/variantes.html:149`, `confirmarEliminarProveedor(form)` `proveedores/editar.html:201`, `seleccionarMetodoGuardado(elOrId, tipo)` `checkout.html:440`, `updateQuantity(itemId, change)` `ver.html:262`). Nota: `proveedores/index.html:364` define su propio método `abrirModalEditar(id, ...)` independiente. |
| **V-07** | Verificación de uso y orden `DELETE` → `delete_image` en `Producto.eliminar` y `VarianteProducto.eliminar` (`AUD-04`) | **Pasa** | `app/models/producto.py:466-520` y `:763-796`: ambos consultan `pedido_detalle`, `compra_detalle` y `carrito_items` antes del `DELETE`; `Producto.eliminar` hace `conn.commit()` en `:503` antes de `delete_image` en `:515`; ambos ejecutan `conn.rollback()` en `except Exception`. No hay caminos hacia `DELETE` sin verificación previa. |
| **V-08** | Manejo de `ValueError` y `Exception` en `eliminar_producto` y `eliminar_variante` (`AUD-04`) | **Pasa** | `app/routes/admin.py:371-380` y `:509-518`: ambos capturan `ValueError` (`flash(..., "warning")`) y `Exception` (`current_app.logger.exception(...)` + `flash("No se pudo eliminar. Intenta de nuevo.", "danger")`) y redirigen siempre. |
| **V-09** | Orden, `schema.sql` y `ON DUPLICATE KEY UPDATE` de Migración 07 (`AUD-01`) | **Pasa** | `database/migrations/07_carrito_unica.sql`: orden exacto (a) `SELECT` diagnóstico `:16-20`, (b) `START TRANSACTION` + `UPDATE` + `DELETE` + `COMMIT` `:23-47`, (c) `ALTER TABLE ... ADD UNIQUE KEY uq_carrito_variante` `:50-51` sin `IF NOT EXISTS`. `database/schema.sql:130` incluye `UNIQUE KEY uq_carrito_variante (id_carrito, id_variante)`. `app/models/carrito.py:215-219` usa `INSERT ... ON DUPLICATE KEY UPDATE cantidad = cantidad + %s`. |
| **V-10** | Análisis de riesgo de error MySQL 1093 en `07_carrito_unica.sql` | **Pasa (con observación)** | En MySQL 8.0 / 5.7 la subconsulta derivada con `GROUP BY`/`HAVING` en `JOIN (...) d` se materializa y no dispara error 1093; sin embargo, en motores/modos más estrictos o versiones antiguas existe riesgo preventivo (ver versión alternativa con tabla temporal en la sección 3). |
| **V-11** | Fase 2: Prueba de migración 07 en contenedor Docker MySQL 8 temporal | **Pendiente (manual)** | Docker CLI está instalado (`Docker version 29.7.2`), pero el daemon de Docker Desktop no está activo (`open //./pipe/docker_engine: The system cannot find the file specified`). |
| **V-12..V-20** | Fase 3: 9 pruebas manuales en navegador y BD real (a–i) | **Pendiente (manual)** | Requieren sesión real de navegador, consola DevTools y base de datos TiDB/MySQL conectada. |

---

## 3. Hallazgos Nuevos Encontrados Durante la Verificación

| ID | Severidad | Descripción | Evidencia |
|---|---|---|---|
| **VER-01** | **Baja** | Si se envía `POST /admin/variantes/<id_variante>/eliminar` sin el campo `id_producto` en el formulario, `id_producto` vale `None` y `redirect(url_for("admin.variantes_producto", id_producto=id_producto))` lanzará `BuildError` al construir la URL. | `app/routes/admin.py:508,518` |
| **VER-02** | **Informativa** | Riesgo preventivo de **Error 1093 de MySQL** (`You can't specify target table 'carrito_items' for update in FROM clause`) si `07_carrito_unica.sql` se ejecutara en una versión antigua o modo sin materialización de tabla derivada. En MySQL 8.0 la consulta derivada con `GROUP BY`/`HAVING` se materializa, pero usar una `TEMPORARY TABLE` elimina por completo el riesgo. | `database/migrations/07_carrito_unica.sql:25-45` |

### Propuesta preventiva con tabla temporal para `07_carrito_unica.sql` (solo referencia, NO aplicada)

```sql
START TRANSACTION;

CREATE TEMPORARY TABLE tmp_carrito_duplicados AS
SELECT id_carrito, id_variante, MIN(id_item) AS id_keep, SUM(cantidad) AS total
FROM carrito_items
GROUP BY id_carrito, id_variante
HAVING COUNT(*) > 1;

UPDATE carrito_items ci
JOIN tmp_carrito_duplicados d
  ON ci.id_carrito = d.id_carrito
 AND ci.id_variante = d.id_variante
 AND ci.id_item = d.id_keep
SET ci.cantidad = d.total;

DELETE ci
FROM carrito_items ci
JOIN tmp_carrito_duplicados d
  ON ci.id_carrito = d.id_carrito
 AND ci.id_variante = d.id_variante
 AND ci.id_item <> d.id_keep;

DROP TEMPORARY TABLE tmp_carrito_duplicados;

COMMIT;
```

---

## 4. Checklist Manual para el Usuario (Fase 3)

**Preparación:** base de datos de pruebas (o copia de producción con respaldo previo); sesión activa de `admin` y de `trabajador`.

- [ ] **a) Categorías:** crear una categoría `"O'Brien"` con descripción que incluya comillas dobles (`"`). Editarla y confirmar que el modal muestra los datos completos. Eliminarla con el modal. Confirmar cero errores en consola (F12).
- [ ] **b) Ofertas:** abrir `/admin/ofertas`, editar y eliminar una oferta cuyo título tenga apóstrofe (`'`).
- [ ] **c) Productos:** eliminar un producto sin pedidos/compras/carritos (debe borrarse) y uno con historial (debe mostrar advertencia `warning` y sugerir desactivarlo, sin error 500).
- [ ] **d) Variantes:** eliminar una variante sin historial (debe borrarse) y una con historial (advertencia `warning`, sin 500).
- [ ] **e) Proveedores:** editar y eliminar un proveedor sin compras; confirmar que aparece el modal `showConfirm()` y que pulsar **"Cancelar"** no elimina el registro.
- [ ] **f) Checkout:** seleccionar un método de pago guardado y confirmar que el formulario envía correctamente el método seleccionado.
- [ ] **g) Carrito:** después de hacer respaldo y aplicar `database/migrations/07_carrito_unica.sql`, agregar la misma variante dos veces y verificar que aparece una sola fila con la cantidad sumada.
- [ ] **h) Headers en producción:** en DevTools → pestaña *Network*, verificar que la respuesta de inicio en Render incluya `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy` y `Strict-Transport-Security`.
- [ ] **i) Consola del navegador:** confirmar que no aparecen excepciones de JavaScript en ninguna de las páginas anteriores.

---

## 5. Riesgos Abiertos Antes de Desplegar

1. **Migración 07 aún sin aplicar en BD:** Mientras no se respalde la BD y se ejecute `database/migrations/07_carrito_unica.sql`, `carrito_items` seguirá permitiendo filas duplicadas para una misma variante.
2. **Pruebas de integración sin ejecutar:** Las 4 suites que dependen de TiDB/MySQL no pudieron correr desde este entorno sin red; conviene ejecutarlas contra la BD de pruebas antes de promover a producción.
3. **Respaldo obligatorio previo a migración:** Verificar con `SHOW INDEX FROM carrito_items WHERE Key_name = 'uq_carrito_variante';` si el índice ya existe antes de correr el `ALTER TABLE`.
