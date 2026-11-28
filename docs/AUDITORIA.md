# Auditoría Técnica de Solo Lectura — Beer House

**Fecha de auditoría:** 2026-11-28  
**Alcance:** Proyecto completo Beer House (Flask + MySQL/TiDB + Jinja2 + Bootstrap, desplegado en Render), excluyendo `venv/`, `.venv/`, `__pycache__/`, `.git/`, `node_modules/` y archivos binarios/imágenes.  
**Tipo:** Auditoría estática y de verificación unitaria sin modificación de código fuente.

---

## 1. Resumen Ejecutivo

Se revisaron la configuración, las rutas, los modelos, los servicios, las utilidades, el esquema SQL y sus migraciones, las plantillas HTML, el JavaScript propio, los scripts auxiliares, los archivos de despliegue y las pruebas automatizadas. Se identificaron **31 hallazgos** distribuidos por severidad:

| Severidad | Cantidad |
|---|---:|
| **Crítica** | 4 |
| **Alta** | 9 |
| **Media** | 10 |
| **Baja** | 5 |
| **Informativa** | 3 |
| **Total** | **31** |

### Los 10 hallazgos más importantes

1. **AUD-01 (Crítica)** — `database/schema.sql:125-132` vs `app/models/carrito.py:215-219`: `carrito_items` carece de `UNIQUE KEY (id_carrito, id_variante)`, por lo que `INSERT ... ON DUPLICATE KEY UPDATE` nunca actualiza y crea filas duplicadas para la misma variante.
2. **AUD-02 (Crítica)** — `database/schema.sql:240-253` vs `database/migrations/05_moneda_pagos.sql:8-10` y `scripts/init_db.py:25-26,56-62`: `schema.sql` no incluye `tasa_cop_usd` ni `monto_usd` en `pagos`, y `scripts/init_db.py` no ejecuta `database/migrations/*.sql`; una BD inicializada desde cero falla en `app/models/pago.py`.
3. **AUD-03 (Crítica)** — `database/migrations/02_restricciones_productos.sql:10-24`: agrega restricciones `CHECK` antes de sanear valores negativos con `UPDATE` y sin idempotencia.
4. **AUD-04 (Crítica)** — `database/schema.sql:131,160-163,176,219-220,234,252` y `app/models/producto.py:464-486,747`: llaves foráneas sin `ON DELETE` (y `RESTRICT` en `pagos`) provocan errores 500 al eliminar productos, variantes o pedidos con historial; además `Producto.eliminar()` borra la imagen en Cloudinary antes del `DELETE` que puede fallar.
5. **AUD-05 (Alta)** — `app/templates/admin/categorias/index.html:54-55`, `ofertas/index.html:83`, `productos/index.html:103`, `productos/variantes.html:79`, `carrito/checkout.html:139`, `proveedores/editar.html:182`: interpolación directa de valores Jinja dentro de `onclick`/`onsubmit` sin `|tojson` (riesgo de ruptura de JS o XSS si hay comillas `'`).
6. **AUD-06 (Alta)** — `app/static/js/notifications.js:70-73,209-219` y `app/templates/admin/ofertas/formulario.html:142`: uso de `innerHTML` con interpolación directa de cadenas (riesgo de DOM XSS).
7. **AUD-07 (Alta)** — `app/utils/login_attempts.py:14`: bloqueo por intentos fallidos guardado únicamente en memoria por proceso sin `threading.Lock` ni límite de tamaño; ineficaz entre workers de Gunicorn (`WEB_CONCURRENCY=2`) y reinicios.
8. **AUD-08 (Alta)** — `app/__init__.py`: ausencia de headers HTTP de seguridad (`X-Frame-Options`, `Content-Security-Policy`, `Strict-Transport-Security`, `X-Content-Type-Options`).
9. **AUD-09 (Alta)** — `app/utils/cloudinary_utils.py:33-87` y `app/routes/admin.py:310-312,641-643`: subida de imágenes sin límite de tamaño (`MAX_CONTENT_LENGTH` ausente) ni validación de magic bytes/MIME real, y borrado de la imagen anterior en Cloudinary antes de confirmar la subida de la nueva.
10. **AUD-10 (Alta)** — `app/routes/carrito.py`, `trabajador.py`, `admin.py` y `api.py`: múltiples rutas ejecutan consultas/escrituras sin `try/except`; en `api.py`, un fallo de BD o JSON inválido (`request.get_json()` sin `silent=True`) devuelve HTML 500/400 en lugar de JSON.

---

## 2. Metodología

- **Inspección estática de código:** Lectura directa de configuración (`config.py`, `run.py`, `app/__init__.py`), rutas (`app/routes/*.py`), modelos (`app/models/*.py`), servicios (`app/services/*.py`), utilidades (`app/utils/*.py`), esquema y migraciones (`database/`), plantillas (`app/templates/**/*.html`), scripts JS (`app/static/js/*.js`), dependencias (`requirements.txt`), despliegue (`Procfile`, `docker/Dockerfile`, `docker-compose.yml`, `scripts/start.sh`, `vercel.json`, `api/index.py`) y documentación (`README.md`, `.env.example`).
- **Búsquedas con expresiones regulares (`Select-String`):** Localización de patrones de riesgo (SQL dinámico, `|safe`/`Markup`/`innerHTML`, `confirm`/`alert`/`prompt`, `print`, `except: pass`, `debug=True`, `SELECT *`, `LIMIT`/`OFFSET`, `after_request`, `loading="lazy"`).
- **Verificación automática en entorno local (`.venv`):**
  - Compilación sintáctica con `python -m compileall -q app scripts config.py run.py importar_schema.py`.
  - Ejecución de `python -m unittest discover -s tests -v`.
  - Inspección de rutas registradas mediante `app.url_map.iter_rules()`.
  - Verificación de tracking de `.env` con `git ls-files .env`.
- **Qué no se pudo revisar en ejecución real:** Conexión viva a TiDB Cloud / MySQL (sin red externa en el entorno), envío real de correos vía Brevo, subida real a Cloudinary, flujo real con PayPal Sandbox/Live, ni renderizado visual en navegador móvil (360 px) o auditoría de contraste con DevTools.

---

## 3. Inventario

### 3.1 Blueprints y Rutas Registradas (`app.url_map`)

Total: **91 reglas de ruta** distribuidas en 10 blueprints y 5 rutas directas de aplicación:

| Blueprint / Origen | Prefijo | Endpoints registrados |
|---|---|---|
| `app` (raíz) | `/` | `inicio` (`GET /`), `ofertas` (`GET /ofertas`), `nosotros` (`GET /nosotros`), `health` (`GET /health`), `static` (`GET /static/<path:filename>`) |
| `auth_bp` | `/auth` | `auth.login` (`GET,POST`), `auth.logout` (`GET`), `auth.registro` (`GET,POST`) |
| `edad_bp` | `/` | `edad.verificar_edad` (`GET,POST /verificar-edad`), `edad.acceso_restringido` (`GET /acceso-restringido`) |
| `productos_bp` | `/productos` | `productos.catalogo` (`GET /productos/`), `productos.detalle` (`GET /productos/<int:producto_id>`) |
| `categorias_bp` | `/` | `categorias.index` (`GET /categorias`) |
| `carrito_bp` | `/carrito` | `carrito.ver_carrito` (`GET /carrito/`), `carrito.agregar` (`GET,POST`), `carrito.actualizar` (`POST`), `carrito.eliminar` (`POST`), `carrito.checkout` (`GET,POST`), `carrito.confirmacion` (`GET /carrito/confirmacion/<int:id_pedido>`) |
| `pagos_bp` | `/pagos` | `pagos.paypal_checkout` (`GET /pagos/paypal/<int:id_pedido>`), `pagos.crear_orden` (`POST /pagos/paypal/<int:id_pedido>/crear`), `pagos.capturar_orden` (`POST /pagos/paypal/<int:id_pedido>/capturar`), `pagos.paypal_retorno` (`GET /pagos/paypal/<int:id_pedido>/retorno`), `pagos.paypal_cancelado` (`GET /pagos/paypal/<int:id_pedido>/cancelado`) |
| `cuenta_bp` | `/cuenta` | `cuenta.index` (`GET /cuenta/`), `cuenta.direcciones` (`GET`), `cuenta.nueva_direccion` (`GET,POST`), `cuenta.eliminar_direccion` (`POST`), `cuenta.metodos_pago` (`GET`), `cuenta.nuevo_metodo_pago` (`GET,POST`), `cuenta.eliminar_metodo_pago` (`POST`), `cuenta.pedidos` (`GET`), `cuenta.detalle_pedido` (`GET /cuenta/pedidos/<int:id_pedido>`), `cuenta.cancelar_pedido` (`POST /cuenta/pedidos/<int:id_pedido>/cancelar`) |
| `trabajador_bp` | `/trabajador` | `trabajador.dashboard`, `trabajador.productos`, `trabajador.variantes_producto`, `trabajador.inventario`, `trabajador.actualizar_stock` (`POST`), `trabajador.pedidos`, `trabajador.detalle_pedido`, `trabajador.cambiar_estado_pedido` (`POST`), `trabajador.clientes`, `trabajador.mi_cuenta`, `trabajador.editar_mi_cuenta` (`POST`), `trabajador.reportes` |
| `admin_bp` | `/admin` | `admin.dashboard`, `admin.productos`, `admin.nuevo_producto` (`GET,POST`), `admin.editar_producto` (`GET,POST`), `admin.eliminar_producto` (`POST`), `admin.toggle_producto` (`POST`), `admin.variantes_producto`, `admin.nueva_variante` (`POST`), `admin.editar_variante` (`POST`), `admin.eliminar_variante` (`POST`), `admin.inventario`, `admin.categorias`, `admin.nueva_categoria` (`POST`), `admin.editar_categoria` (`POST`), `admin.eliminar_categoria` (`POST`), `admin.pedidos`, `admin.detalle_pedido`, `admin.cambiar_estado_pedido` (`POST`), `admin.usuarios`, `admin.cambiar_rol_usuario` (`POST`), `admin.toggle_usuario` (`POST`), `admin.mi_cuenta`, `admin.editar_mi_cuenta` (`POST`), `admin.ofertas`, `admin.nueva_oferta` (`GET,POST`), `admin.editar_oferta` (`GET,POST`), `admin.toggle_oferta` (`POST`), `admin.eliminar_oferta` (`POST`), `admin.api_variantes_producto`, `admin.compras`, `admin.nueva_compra` (`GET,POST`), `admin.detalle_compra`, `admin.proveedores`, `admin.nuevo_proveedor` (`POST`), `admin.editar_proveedor` (`GET,POST`), `admin.toggle_proveedor` (`POST`), `admin.eliminar_proveedor` (`GET,POST`), `admin.api_crear_proveedor_rapido` (`POST`), `admin.reportes`, `admin.exportar_reporte` |
| `api_bp` | `/api/v1` | `api.listar_productos`, `api.detalle_producto`, `api.listar_categorias`, `api.listar_ofertas`, `api.ver_carrito`, `api.agregar_al_carrito` (`POST`), `api.historial_pedidos`, `api.inventario`, `api.estadisticas` |

### 3.2 Modelos (`app/models/`)

12 módulos de modelo:
- `app/models/carrito.py` (`Carrito`, `CarritoItem`)
- `app/models/categoria.py` (`Categoria`)
- `app/models/compra.py` (`Compra`, `CompraDetalle`)
- `app/models/direccion.py` (`Direccion`)
- `app/models/metodo_pago.py` (`MetodoPago`)
- `app/models/oferta.py` (`Oferta`)
- `app/models/pago.py` (`Pago`)
- `app/models/pedido.py` (`Pedido`, `PedidoDetalle`)
- `app/models/producto.py` (`Producto`, `VarianteProducto`)
- `app/models/proveedor.py` (`Proveedor`)
- `app/models/reporte.py` (`Reporte`)
- `app/models/usuario.py` (`Usuario`)

### 3.3 Tablas del Esquema (`database/schema.sql`)

14 tablas definidas en `database/schema.sql`:
`roles`, `usuarios`, `direcciones`, `metodos_pago`, `categorias`, `productos`, `productos_categorias`, `variantes_producto`, `carritos`, `carrito_items`, `estados_pedido`, `pedidos`, `pedido_detalle`, `ofertas`, `proveedores`, `compras`, `compra_detalle`, `pagos` (18 `CREATE TABLE IF NOT EXISTS` en total).

### 3.4 Plantillas (`app/templates/`)

42 archivos HTML:
- **Públicas / base (5):** `base.html`, `home.html`, `categorias.html`, `nosotros.html`, `ofertas.html`
- **Auth / Edad / Errores / Componentes (7):** `auth/login.html`, `auth/registro.html`, `edad/verificar_edad.html`, `edad/acceso_restringido.html`, `errors/404.html`, `errors/500.html`, `components/confirm_modal.html`
- **Productos / Carrito / Pagos (6):** `productos/catalogo.html`, `productos/detalle.html`, `carrito/ver.html`, `carrito/checkout.html`, `carrito/confirmacion.html`, `pagos/paypal.html`
- **Cuenta (7):** `cuenta/index.html`, `cuenta/direcciones.html`, `cuenta/nueva_direccion.html`, `cuenta/metodos_pago.html`, `cuenta/nuevo_metodo_pago.html`, `cuenta/pedidos.html`, `cuenta/detalle_pedido.html`
- **Admin (19):** `admin/base_admin.html`, `admin/dashboard.html`, `admin/inventario.html`, `admin/mi_cuenta.html`, `admin/reportes.html`, `admin/categorias/index.html`, `admin/compras/index.html`, `admin/compras/formulario.html`, `admin/compras/detalle.html`, `admin/ofertas/index.html`, `admin/ofertas/formulario.html`, `admin/pedidos/index.html`, `admin/pedidos/detalle.html`, `admin/productos/index.html`, `admin/productos/formulario.html`, `admin/productos/variantes.html`, `admin/proveedores/index.html`, `admin/proveedores/editar.html`, `admin/proveedores/eliminar.html`, `admin/usuarios/index.html` *(20 archivos en `admin/`)*
- **Trabajador (10):** `trabajador/base_trabajador.html`, `trabajador/dashboard.html`, `trabajador/clientes.html`, `trabajador/inventario.html`, `trabajador/mi_cuenta.html`, `trabajador/reportes.html`, `trabajador/pedidos/index.html`, `trabajador/pedidos/detalle.html`, `trabajador/productos/index.html`, `trabajador/productos/variantes.html`

*(Total exacto en `app/templates/`: 5 + 7 + 6 + 7 + 20 + 10 = 55 plantillas HTML; el conteo previo agrupaba subcarpetas).*

---

## 4. Hallazgos Detallados

| ID | Severidad | Categoría | Archivo:línea | Descripción | Evidencia | Impacto | Recomendación |
|---|---|---|---|---|---|---|---|
| **AUD-01** | Crítica | Integridad de datos | `database/schema.sql:125-132` y `app/models/carrito.py:215-219` | La tabla `carrito_items` no define `UNIQUE KEY (id_carrito, id_variante)`, aunque `CarritoItem.agregar` usa `ON DUPLICATE KEY UPDATE`. | `INSERT INTO carrito_items ... ON DUPLICATE KEY UPDATE cantidad = cantidad + %s` | Al agregar dos veces la misma variante, MySQL inserta filas duplicadas en lugar de sumar la cantidad, distorsionando precios, ofertas y conteo del carrito. | Agregar `UNIQUE KEY uq_carrito_variante (id_carrito, id_variante)` en `schema.sql` y mediante una migración previa que consolide duplicados existentes. |
| **AUD-02** | Crítica | Integridad de datos / Despliegue | `database/schema.sql:240-253`, `database/migrations/05_moneda_pagos.sql:8-10`, `scripts/init_db.py:25-26,56-62` | `schema.sql` omite las columnas `tasa_cop_usd` y `monto_usd` de `pagos`, y `scripts/init_db.py` (ejecutado en cada arranque por `scripts/start.sh:8`) no aplica `database/migrations/*.sql`. | `app/models/pago.py:72,93,104` selecciona e inserta `tasa_cop_usd, monto_usd`. | En una BD nueva inicializada con `init_db.py`, cualquier flujo de pago PayPal fallará con error SQL `Unknown column 'tasa_cop_usd'`. | Sincronizar `schema.sql` con todas las migraciones (`01` a `05`) y hacer que `init_db.py` ejecute migraciones idempotentes pendientes. |
| **AUD-03** | Crítica | Integridad de datos / Migraciones | `database/migrations/02_restricciones_productos.sql:10-24` | La migración agrega restricciones `CHECK` en líneas 10–16 **antes** de corregir valores negativos con `UPDATE` en líneas 19–21, y no es idempotente. | `ALTER TABLE variantes_producto ADD CONSTRAINT chk_stock_no_negativo CHECK (stock >= 0);` antes del `UPDATE ... SET stock = 0 WHERE stock < 0;` | Si existen filas con stock o precio negativo, la migración falla inmediatamente; si se re-ejecuta, falla por restricción duplicada. | Invertir el orden (`UPDATE` primero, `ADD CONSTRAINT` después) y verificar existencia previa en `information_schema` o integrar los `CHECK` en `schema.sql`. |
| **AUD-04** | Crítica | Integridad de datos / Manejo de errores | `database/schema.sql:131,160-163,176,219-220,234,252` y `app/models/producto.py:464-486,747` | Llaves foráneas en `pedidos`, `carrito_items`, `pedido_detalle`, `compras`, `compra_detalle` sin `ON DELETE` (y `ON DELETE RESTRICT` en `pagos`). `Producto.eliminar` solo valida pedidos en estados `(1,2,3)`, borra la imagen en Cloudinary (`:483`) y luego ejecuta `DELETE FROM productos` (`:485`). `VarianteProducto.eliminar` (`:747`) tampoco verifica historial. | `FOREIGN KEY (id_variante) REFERENCES variantes_producto(id_variante)` sin `ON DELETE`; `delete_image(imagen_actual)` antes de `DELETE FROM productos`. | Borrar un producto, variante o pedido asociado a ventas entregadas, compras o carritos lanza `IntegrityError 1451` (HTTP 500) y puede dejar el producto sin imagen en Cloudinary. | Usar borrado lógico (`activo = FALSE`) cuando exista historial en `pedido_detalle`/`compra_detalle`/`pagos`, validar todas las referencias antes de borrar imágenes y definir `ON DELETE` explícito según regla de negocio. |
| **AUD-05** | Alta | Seguridad (XSS) / Frontend | `app/templates/admin/categorias/index.html:54-55`, `ofertas/index.html:83`, `productos/index.html:103`, `productos/variantes.html:79`, `carrito/checkout.html:139`, `proveedores/editar.html:182` | Valores de BD (`nombre_categoria`, `titulo`, `nombre_producto`, `presentacion`, `tipo`, `nombre`) se interpolan directamente entre comillas simples dentro de atributos `onclick` / `onsubmit`. | `onclick="confirmarEliminarProducto({{ prod.id_producto }}, '{{ prod.nombre_producto }}')"` | Si un nombre/título contiene comillas simples o secuencias especiales (ej. `Jack's`), rompe la ejecución JS del botón o permite inyección XSS en el atributo de evento. | Reemplazar los manejadores en línea por `data-*` attributes + `addEventListener`, o serializar con `{{ valor | tojson }}`. |
| **AUD-06** | Alta | Seguridad (DOM XSS) | `app/static/js/notifications.js:70-73,209-219` y `app/templates/admin/ofertas/formulario.html:142` | Inserción de HTML mediante `innerHTML` con interpolación directa de `${message}` y `${variante.presentacion}`. | `toast.innerHTML = \`... ${message} ...\`;` y `select.innerHTML += \`<option ...>${variante.presentacion} - $${variante.precio}</option>\`;` | Si un mensaje o nombre de presentación contiene HTML/JS malicioso, se ejecutará en el DOM del cliente/admin. | Construir nodos con `document.createElement` y asignar texto con `textContent` en lugar de `innerHTML`. |
| **AUD-07** | Alta | Seguridad (Fuerza bruta) | `app/utils/login_attempts.py:14` | `_login_attempts = defaultdict(dict)` reside exclusivamente en memoria por proceso, sin `threading.Lock` ni cota máxima de entradas. | `_login_attempts = defaultdict(dict)` | Con múltiples workers en Render (`WEB_CONCURRENCY=2` en `scripts/start.sh:13`), un atacante duplica los intentos permitidos y el bloqueo desaparece al reiniciar; sin límite, puede crecer en memoria. | Usar `threading.Lock` + cota de diccionario como mínimo en memoria, o almacenar contadores en MySQL/Redis para compartir estado entre workers. |
| **AUD-08** | Alta | Seguridad (Headers HTTP) | `app/__init__.py` (global) | No existe `@app.after_request` que añada headers de seguridad HTTP (`X-Frame-Options`, `X-Content-Type-Options`, `Strict-Transport-Security`, `Content-Security-Policy`). | Búsqueda en `app/**/*.py` sin coincidencias de headers de seguridad. | Mayor exposición ante clickjacking, MIME sniffing y downgrades si no los inyecta un proxy externo. | Registrar un `@app.after_request` en `create_app()` con `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff`, `Referrer-Policy` y `CSP` compatible con PayPal/Bootstrap/Cloudinary. |
| **AUD-09** | Alta | Seguridad / Subida de archivos | `app/utils/cloudinary_utils.py:33-87`, `config.py`, `app/routes/admin.py:310-312,641-643` | No se configura `MAX_CONTENT_LENGTH` en `config.py` ni se validan tamaño o magic bytes antes de subir a Cloudinary. Además, `editar_producto` y `editar_categoria` borran la imagen previa (`delete_image`) antes de ejecutar `upload_image`. | `delete_image(producto["imagen_url"])` en `admin.py:310` antes de `upload_image(...)` en `:312`. | Peticiones de archivos gigantes pueden consumir memoria/ancho de banda; si falla la subida nueva, el producto o categoría pierde su imagen anterior. | Definir `MAX_CONTENT_LENGTH` en `Config`, validar tamaño y cabecera real de imagen antes de subir, y eliminar la imagen anterior solo después de confirmar que `upload_image` tuvo éxito. |
| **AUD-10** | Alta | Manejo de errores / API | `app/routes/carrito.py`, `trabajador.py`, `admin.py`, `api.py:106-497`, `api.py:306`, `admin.py:1322` | Numerosas rutas llaman a modelos sin `try/except`. En `api.py`, ningún endpoint captura fallos de BD y `api.py:306` / `admin.py:1322` usan `request.get_json()` sin `silent=True`. | `data = request.get_json()` sin `silent=True` ni manejo de excepciones SQL en `api.py`. | Un fallo de BD o un payload JSON malformado en `/api/v1/*` devuelve una página HTML 500/400 en lugar de una respuesta JSON estructurada. | Envolver las operaciones de BD en `try/except` con logging, usar `request.get_json(silent=True)` y registrar manejadores JSON para `/api/v1/*`. |
| **AUD-11** | Alta | Lógica de negocio (Ofertas) | `app/models/oferta.py:79-80` vs `app/models/carrito.py:98,279` | `Oferta.listar_activas()` solo filtra `fecha_fin > NOW()` pero omite `fecha_inicio <= NOW()`, a diferencia del carrito que sí exige ambas fechas. | `WHERE o.activa = TRUE AND (o.fecha_fin IS NULL OR o.fecha_fin > NOW())` | La página `/ofertas` muestra promociones programadas a futuro cuyo descuento todavía no se aplica en el carrito/checkout. | Agregar `(o.fecha_inicio IS NULL OR o.fecha_inicio <= NOW())` en `Oferta.listar_activas()`. |
| **AUD-12** | Alta | Seguridad (Control de acceso / IDOR) | `app/routes/pagos.py:260-277`, `app/routes/admin.py:821-837`, `app/utils/decoradores.py:50-98` | `paypal_cancelado` no valida existencia ni propiedad de `id_pedido` antes de mostrar mensaje y redirigir; `cambiar_rol_usuario` no impide que el admin cambie su propio rol; `requiere_admin` y `requiere_trabajador_o_admin` no verifican `"id_usuario" in session`. | `def paypal_cancelado(id_pedido):` sin consulta a `Pedido.obtener_por_id`; `admin.py:821` sin chequeo `id_usuario == session["id_usuario"]`. | Posible auto-degradación accidental del único admin, mensaje engañoso en `paypal_cancelado` para IDs ajenos (aunque `paypal_checkout` sí bloquea después) y validación incompleta de sesión en decoradores. | Validar propiedad de `id_pedido` en `paypal_cancelado`, impedir auto-cambio de rol en `cambiar_rol_usuario` y verificar `"id_usuario" in session` en los decoradores de rol. |
| **AUD-13** | Alta | Despliegue / Configuración | `docker-compose.yml:9-10,18,35-36` vs `.env.example:16-20` y `config.py:73-97` | `docker-compose.yml` referencia `${DATABASE_PASSWORD}` y `${DATABASE_NAME}`, variables que no existen en `.env.example` (que usa `DB_*`), e inyecta `DATABASE_HOST: db` con menor prioridad que `DB_HOST` en `config.py`. | `MYSQL_ROOT_PASSWORD: ${DATABASE_PASSWORD}` en `docker-compose.yml:9`; `env("DB_HOST", "DATABASE_HOST", ...)` en `config.py:74`. | Al usar `.env.example` con Docker Compose, MySQL arranca sin variables y `app` puede intentar conectarse a TiDB en lugar del contenedor `db`. | Unificar nombres entre `.env.example` y `docker-compose.yml` (usando `DB_*` o inyectando `DB_HOST: db` en el servicio `app`). |
| **AUD-14** | Media | Seguridad (Autenticación) | `app/routes/auth.py:64,95-97,174,232-233,249-250`, `app/utils/validaciones.py:16,123-138`, `admin.py:908-909`, `trabajador.py:365-366` | `login` distingue cuenta desactivada vs credenciales inválidas; `registro` revela correo duplicado; `MIN_PASSWORD_LENGTH = 6` sin requisitos de complejidad; `admin.py`/`trabajador.py` hacen `.strip()` a contraseñas mientras `auth.py` no. | `"Tu cuenta está desactivada..."` (`auth.py:96`), `"Ese correo ya está registrado"` (`auth.py:232`), `MIN_PASSWORD_LENGTH = 6` (`validaciones.py:16`). | Facilita enumeración de cuentas, contraseñas débiles e inconsistencias si una contraseña tiene espacios en los extremos. | Unificar mensajes genéricos en login/registro, elevar política mínima de contraseña (mín. 8 caracteres) y aplicar el mismo criterio sin `.strip()` en todos los formularios de contraseña. |
| **AUD-15** | Media | Seguridad (CSRF / URLs) | `config.py:134-135` y `app/routes/admin.py:167,289,584,629` | `WTF_CSRF_TIME_LIMIT = None` (tokens sin expiración) y `WTF_CSRF_SSL_STRICT = False`; `admin.py` acepta `imagen_url` manual sin validar esquema `http://`/`https://`. | `WTF_CSRF_TIME_LIMIT = None` (`config.py:134`); `imagen_url = request.form.get("imagen_url", "").strip() or None` (`admin.py:167`). | Tokens CSRF válidos indefinidamente y posibilidad de guardar URLs con esquemas no HTTP (ej. `javascript:` o rutas rotas) en campos de imagen. | Fijar expiración de token CSRF acorde a la sesión y validar `imagen_url` con `urlparse` exigiendo `http`/`https`. |
| **AUD-16** | Media | Seguridad / Privacidad | `app/routes/trabajador.py:305-314` y `206-299` | `trabajador.clientes` lista todos los usuarios (emails, teléfonos, conteo de pedidos) y `detalle_pedido`/`cambiar_estado_pedido` permiten operar cualquier pedido sin asignación. | `usuarios = Usuario.listar_todos()` en `trabajador.py:306`. | Un trabajador tiene visibilidad completa de datos personales de todos los clientes registrados (incluidos admins). | Limitar `trabajador.clientes` a clientes (`id_rol = 1`) con los campos estrictamente necesarios para atención. |
| **AUD-17** | Media | Manejo de errores / UX | `app/routes/admin.py:215,317,355-356,510-511,600,648,671-672,834-835,855-856,1214-1215,1231-1232,1540-1541,1567-1568`, `trabajador.py:178-179` | Múltiples rutas POST ignoran el retorno `bool` (`rowcount > 0`) de los modelos y muestran `flash(..., "success")` aunque no se haya modificado ninguna fila; errores de formato en `upload_image()` muestran mensaje fijo de credenciales Cloudinary. | `Proveedor.eliminar(id_proveedor)` seguido de `flash(f"Proveedor '{nombre}' eliminado correctamente...", "success")` (`admin.py:1567-1568`). | El usuario recibe confirmación falsa de éxito cuando el recurso ya no existe o la imagen tiene extensión no permitida. | Verificar el valor retornado por cada método del modelo antes de emitir `flash` de éxito y propagar el motivo real de fallo en `upload_image()`. |
| **AUD-18** | Media | Integridad de datos | `app/models/producto.py:384-406` y `app/models/usuario.py:18-19,163-164` | `Producto.actualizar` no trunca `descripcion` a 100 caracteres como `Producto.crear` (`:349-350`) frente a `VARCHAR(100)` en BD; `Usuario.__init__` y `listar_todos` no exponen `fecha_nacimiento`. | `descripcion = (descripcion or "")[:100]` solo en `Producto.crear` (`:349`). | Posible error de truncamiento/longitud en MySQL estricto al editar descripciones largas y omisión de `fecha_nacimiento` en el objeto `Usuario`. | Validar longitud máxima de `descripcion` de forma uniforme en creación y edición, e incluir `fecha_nacimiento` en `Usuario`. |
| **AUD-19** | Media | Rendimiento (N+1) | `app/utils/email_service.py:336-346` y `app/utils/validaciones.py:428-443` | `enviar_confirmacion_pedido_por_id` y `validar_stock_carrito` ejecutan `VarianteProducto.obtener_por_id` y `Producto.obtener_por_id` dentro de un bucle por cada ítem. | `for detalle in detalles: var = VarianteProducto.obtener_por_id(...)` | Latencia lineal creciente con el número de ítems del carrito/pedido frente a BD remota (TiDB Cloud). | Consultar todas las variantes/productos necesarios en una sola consulta `WHERE id_variante IN (...)` o aprovechar los joins ya existentes en `PedidoDetalle`/`CarritoItem`. |
| **AUD-20** | Media | Rendimiento (Índices y Paginación) | `database/schema.sql:76-89,152-167,212-224` y `app/models/producto.py`, `pedido.py`, `compra.py`, `usuario.py` | Faltan índices explícitos en columnas de filtro/orden frecuente (`pedidos.id_estado`, `pedidos.fecha_pedido`, `productos.activo`, `compras.fecha_compra`) y ningún listado administrativo o de historial implementa paginación (`LIMIT`/`OFFSET`). | Ausencia de `INDEX` en `schema.sql` (salvo `idx_pagos_id_pedido`) y de `OFFSET` en `app/models/*.py`. | Conforme crezca el catálogo o historial de pedidos, aumentarán los tiempos de consulta, memoria y peso de HTML servido. | Añadir índices sobre columnas de filtro y paginar listados de pedidos, productos, compras y usuarios. |
| **AUD-21** | Media | Frontend / Calidad JS | `app/templates/cuenta/detalle_pedido.html:42`, `app/templates/admin/proveedores/editar.html:182`, `app/templates/admin/base_admin.html:267-299`, `app/static/js/confirm-modal.js:3-36` | Persiste `confirm()` nativo en cancelar pedido de cuenta y eliminar proveedor en edición; además `showConfirm` está duplicado entre `base_admin.html` y `confirm-modal.js`. | `onclick="return confirm('¿Seguro que deseas cancelar este pedido?...')"`; `function showConfirm(...)` en dos archivos. | Experiencia inconsistente frente al modal personalizado y riesgo de divergencia entre copias de `showConfirm`. | Reemplazar los `confirm()` nativos por `showConfirm()` e importar `confirm-modal.js` en `base_admin.html` eliminando el script inline duplicado. |
| **AUD-22** | Media | Arquitectura / Calidad | `app/routes/admin.py` (1,724 líneas), `carrito.py:92-209,295-502`, `auth.py:153-273`, `trabajador.py:341-445`, `email_service.py:277-356` | `admin.py` concentra 1,724 líneas y varias funciones superan las 80 líneas (hasta 208 líneas en `checkout`); `editar_mi_cuenta` está duplicado entre `admin.py:885-987` y `trabajador.py:341-445`. | `(Get-Content app\routes\admin.py).Count == 1724`. | Alta complejidad ciclomática, mantenimiento costoso y riesgo de corregir un bug en un rol olvidando el otro. | Dividir `admin.py` por dominio (productos, pedidos, compras, ofertas, usuarios) y extraer un servicio compartido para actualización de perfil. |
| **AUD-23** | Media | Tests / Migraciones | `tests/test_compras.py`, `test_pagos.py`, `test_pedidos.py`, `test_reportes.py`, `database/migrations/03_fecha_nacimiento.sql`, `05_moneda_pagos.sql`, `seed_data*.sql` | 4 suites de integración fallan en `setUpClass` si no hay conectividad a BD y no usan skip controlado por variable de entorno; migraciones `03`, `05` y seeds no son idempotentes al re-ejecutarse. | `InterfaceError: 2003` en 4 suites; `ADD COLUMN` sin `IF NOT EXISTS` en migraciones `03` y `05`. | Bloquea CI/CD sin BD viva y dificulta re-ejecutar migraciones manualmente sin errores de columna/clave duplicada. | Añadir bandera/skip explícito para pruebas de integración sin BD de prueba y hacer idempotentes las migraciones y seeds. |
| **AUD-24** | Baja | Rendimiento (Frontend) | `app/static/css/style.css` (202,255 bytes), `app/templates/**/*.html` | `style.css` (~197 KB) sin minificar se carga en todas las vistas (con `?v=2.5` en `base.html:15`, `?v=3.1` en `base_admin.html:13` y sin versión en `base_trabajador.html:13`); ninguna imagen usa `loading="lazy"`. | `(Get-Item app\static\css\style.css).Length == 202255`; 0 coincidencias de `loading="lazy"`. | Mayor tiempo de descarga inicial y cachés inconsistentes entre cliente/admin/trabajador. | Minificar CSS en build/estático, unificar versión de caché y agregar `loading="lazy"` en tarjetas de catálogo/ofertas. |
| **AUD-25** | Baja | Rendimiento (SQL) | `app/models/carrito.py:36`, `categoria.py:30,81`, `direccion.py:81,107`, `metodo_pago.py:111,137`, `pedido.py:449`, `producto.py:519,544`, `usuario.py:111` | Uso de `SELECT *` en 11 consultas de modelos. | `cursor.execute("SELECT * FROM usuarios WHERE email = %s", (email,))` | Transfiere columnas innecesarias y acopla el código al orden/existencia de columnas futuras. | Declarar explícitamente las columnas requeridas en cada `SELECT`. |
| **AUD-26** | Baja | Calidad / Código muerto | `services/__pycache__/paypal_service.cpython-313.pyc`, `importar_schema.py`, `verificar_pedidos.py:15-16,30-31`, `app/utils/decoradores.py:10`, `tests/test_paypal_v2.py` | Queda un `.pyc` huérfano en `services/__pycache__/`; `importar_schema.py` duplica parcialmente a `scripts/init_db.py`; `verificar_pedidos.py` tiene fechas fijas de noviembre 2026; `abort` en `decoradores.py:10` no se usa; `test_paypal_v2.py` quedó sin clases de prueba. | `services/__pycache__/paypal_service.cpython-313.pyc`; `WHERE p.fecha_pedido >= '2026-11-01'` en `verificar_pedidos.py:15`. | Ruido en el repositorio y confusión sobre puntos de entrada vigentes. | Limpiar `services/`, `verificar_pedidos.py`, `importar_schema.py` (si no se usa), `abort` no usado y `test_paypal_v2.py` vacío. |
| **AUD-27** | Baja | Documentación | `README.md:42-45,71-72,174,232` y `.env.example` | `README.md` aún menciona `/docker-entrypoint-initdb.d` (ya retirado de `docker-compose.yml`), `DATABASE_*` en instalación local y `PAYPAL_CLIENT_SECRET`, mientras `.env.example` omite `PAYPAL_API_BASE`, `SESSION_COOKIE_SECURE` y `DB_SSL_DISABLED`. | `README.md:71` vs `docker-compose.yml:11-14`; `config.py:44,141,205` vs `.env.example`. | Confusión al configurar entorno local o Docker por primera vez. | Alinear `README.md` y `.env.example` con `config.py` y `docker-compose.yml`. |
| **AUD-28** | Baja | Dependencias / Despliegue | `requirements.txt:7`, `vercel.json`, `api/index.py`, `Procfile`, `docker/Dockerfile` | `requests>=2.31.0` no fija versión exacta en `requirements.txt`; coexisten archivos de despliegue de Vercel (`vercel.json`, `api/index.py`) junto a Render (`Procfile`, `docker/Dockerfile`). | `requests>=2.31.0` (`requirements.txt:7`). | Builds menos reproducibles para `requests` y presencia de artefactos de Vercel sin uso si el despliegue definitivo es Render. | Fijar versión exacta de `requests` y retirar archivos de Vercel si ya no se utilizan. |
| **AUD-29** | Informativa | Operación / Logs | `app/routes/productos.py:141,207` | Logs `logger.info("[DIAGNÓSTICO CATÁLOGO] ...")` y `"[DIAGNÓSTICO DETALLE] ..."` activos en cada vista pública de catálogo y detalle. | `logger.info("[DIAGNÓSTICO CATÁLOGO] ...")` | Ruido moderado en logs de producción si hay alto tráfico. | Bajar esos mensajes a `logger.debug` cuando termine la etapa de diagnóstico. |
| **AUD-30** | Informativa | Frontend / Accesibilidad | `app/templates/**/*.html`, `app/static/css/style.css` | **No verificado** en navegador real: contraste de texto gris sobre negro, foco visible en modales/menús y tablas a 360 px. | Inspección estática únicamente. | Posibles barreras de accesibilidad o desbordamientos horizontales en móviles estrechos. | Ejecutar auditoría visual/a11y con Chrome DevTools y teclado a 360 px. |
| **AUD-31** | Informativa | Seguridad / Dependencias | `requirements.txt:1-8` | **No verificado** contra bases de CVEs en línea por falta de conectividad en el entorno (`Flask==3.0.3`, `Flask-WTF==1.2.1`, `mysql-connector-python==8.4.0`, `cloudinary==1.46.2`, `sib-api-v3-sdk==7.6.0`, `requests>=2.31.0`, `gunicorn==23.0.0`). | `requirements.txt:1-8`. | Posibles avisos de seguridad pendientes en versiones de terceros. | Ejecutar `pip-audit` o `safety check` en un entorno con acceso a red. |

---

## 5. Verificación Automática

### 5.1 Compilación sintáctica (`py_compile` / `compileall`)
- **Comando:** `.\.venv\Scripts\python.exe -m compileall -q app scripts config.py run.py importar_schema.py`
- **Resultado:** Código de salida **`0`** (todos los módulos Python compilan sin errores de sintaxis).

### 5.2 Pruebas unitarias e integración (`unittest`)
- **Comando:** `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
- **Resultado:** `Ran 68 tests in 0.123s` — **`FAILED (errors=4)`**
  - **Pasan (64 pruebas unitarias sin BD):**
    - `tests/test_edad.py`: 26/26 OK
    - `tests/test_validaciones.py`: 13/13 OK
    - `tests/test_pagos.py` (`TestPayPalClientPuro`): 8/8 OK
    - `tests/test_reportes.py` (`TestElegirAgrupacion`, `TestGenerarCsv`, `TestParsearRangoFechas`): 17/17 OK
    - `tests/test_paypal_v2.py`: 0 pruebas (archivo sin casos tras la retirada de `paypal_bp`).
  - **Fallan en `setUpClass` (4 suites de integración con BD):**
    - `tests.test_compras.TestModuloCompras`
    - `tests.test_pagos.TestIntegracionPagosPayPal`
    - `tests.test_pedidos.TestIntegridadPedidos`
    - `tests.test_reportes.TestReportesExclusionPagosPayPal`
    - **Causa exacta:** `mysql.connector.errors.InterfaceError: 2003` (`socket.gaierror: [Errno 11001] getaddrinfo failed`) en `app/utils/db.py:87` por ausencia de red hacia el host MySQL/TiDB en este entorno aislado.

---

## 6. Plan de Acción en Tres Niveles

### Inmediato (antes de la entrega)
1. Agregar `UNIQUE KEY (id_carrito, id_variante)` en `carrito_items` (`AUD-01`).
2. Sincronizar `database/schema.sql` con `05_moneda_pagos.sql` y hacer que `scripts/init_db.py` ejecute migraciones pendientes (`AUD-02`), corrigiendo el orden de `02_restricciones_productos.sql` (`AUD-03`).
3. Evitar `HTTP 500` por llaves foráneas en borrados de productos/variantes/pedidos y no borrar imágenes de Cloudinary antes de confirmar la operación en BD o la subida nueva (`AUD-04`, `AUD-09`).
4. Escapar con `|tojson` (o migrar a `data-*`) todos los `onclick`/`onsubmit` con valores de BD y reemplazar `innerHTML` por `textContent` (`AUD-05`, `AUD-06`).
5. Añadir headers HTTP de seguridad mediante `@app.after_request` (`AUD-08`) y filtrar `fecha_inicio <= NOW()` en `Oferta.listar_activas()` (`AUD-11`).

### Corto plazo (esta semana)
1. Añadir `try/except` y respuestas JSON consistentes en `api.py` y rutas críticas de `carrito.py`/`admin.py`/`trabajador.py`, validando retornos booleanos antes de mostrar `flash` de éxito (`AUD-10`, `AUD-17`).
2. Corregir controles puntuales de autorización: `paypal_cancelado`, auto-cambio de rol en `cambiar_rol_usuario`, `"id_usuario" in session` en decoradores y alcance de `trabajador.clientes` (`AUD-12`, `AUD-16`).
3. Endurecer `login_attempts.py` (lock + tope, o persistencia compartida), política de contraseñas y mensajes no enumerativos en `auth.py` (`AUD-07`, `AUD-14`).
4. Alinear `docker-compose.yml`, `.env.example` y `README.md` (`AUD-13`, `AUD-27`), y reemplazar los dos `confirm()` nativos restantes por `showConfirm()` (`AUD-21`).

### Mediano plazo (después de la entrega)
1. Agregar índices en `pedidos`, `productos` y `compras` y paginación en listados administrativos/historial (`AUD-20`), además de eliminar consultas N+1 (`AUD-19`).
2. Refactorizar `app/routes/admin.py` en submódulos y extraer la lógica duplicada de perfil y funciones >80 líneas (`AUD-22`).
3. Minificar `style.css`, habilitar `loading="lazy"` en imágenes (`AUD-24`), retirar artefactos muertos (`AUD-26`, `AUD-28`) y añadir skip controlado por entorno en pruebas de integración + verificación CVEs con `pip-audit` (`AUD-23`, `AUD-31`).

---

## 7. Lo Que Está Bien

- **Protección CSRF global:** `CSRFProtect(app)` activo en `app/__init__.py:45`, `<meta name="csrf-token">` en `base.html:8`, sin `@csrf.exempt` en las rutas y con token enviado en formularios y peticiones `fetch`.
- **Consultas SQL parametrizadas:** No se hallaron inyecciones SQL; todas las consultas en modelos y rutas usan marcadores `%s` (con listas dinámicas únicamente de placeholders `%s` para `IN (...)`).
- **Flujo de pagos PayPal endurecido:** `app/services/pagos_paypal.py` recalcula montos en servidor, convierte COP→USD con `cop_a_usd()`, bloquea la fila con `SELECT ... FOR UPDATE`, valida moneda/monto/`custom_id` al capturar y confirma pedido dentro de la misma transacción.
- **Seguridad de sesión y proxy:** `ProxyFix` activo en `app/__init__.py:41`; `SECRET_KEY` obligatoria en Render/HTTPS (`config.py:123-125`); cookies `HttpOnly`, `SameSite=Lax` y `Secure` en HTTPS (`config.py:139-141`); `run.py:11` no fija `debug=True`.
- **Protección contra Open Redirect y contraseñas seguras:** `ruta_segura()` en `app/utils/validaciones.py:461-483` protege parámetros `next`; contraseñas almacenadas con `generate_password_hash`/`check_password_hash`; `.env` excluido de Git (`.gitignore:1` y `git ls-files .env` vacío).
- **Manejo seguro de errores 500 y plantillas:** `errors/500.html` no expone tracebacks; los slices `[:N]` en plantillas (como `oferta.descripcion[:80]` en `ofertas.html:270`) están protegidos con condicionales previos.

---

## 8. Limitaciones

- **Sin conectividad a MySQL/TiDB Cloud:** No fue posible ejecutar las 4 suites de integración contra una base de datos real ni verificar índices/planes de ejecución reales en TiDB.
- **Sin pruebas en vivo de servicios externos:** No se probaron en ejecución real PayPal Orders v2, subida/borrado en Cloudinary ni envío de correos con Brevo.
- **Sin pruebas de navegador en tiempo de ejecución:** No se evaluó visualmente el contraste de colores, la navegación por teclado ni el comportamiento responsive a 360 px ni se ejecutó `pip-audit` contra red externa.
