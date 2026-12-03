"""
Módulo de rutas del panel de Administración (`/admin`).

Centraliza todas las operaciones administrativas del sistema Beer House:
- Dashboard con métricas ejecutivas y últimos pedidos.
- CRUD completo de productos, variantes de presentación e inventario.
- CRUD de categorías con carga/eliminación de imágenes en Cloudinary.
- Gestión de pedidos, cambios de estado y cancelación con reembolso en PayPal.
- Administración de usuarios (cambio de rol y activación/desactivación).
- Edición del perfil propio del administrador.
- CRUD de ofertas promocionales y endpoint auxiliar de variantes.
- Registro de compras a proveedores (con incremento atómico de stock) y CRUD de proveedores.
- Módulo de reportes gerenciales y exportación en formato CSV.
"""

# Módulos estándar para logging, expresiones regulares, fechas y precisión decimal
import logging
import re
from flask import Blueprint, render_template, session, redirect, url_for, flash, request, abort, jsonify, Response, current_app
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
# Modelos de dominio del sistema
from app.models.producto import Producto, VarianteProducto
from app.models.categoria import Categoria
from app.models.pedido import Pedido, PedidoDetalle, ESTADO_CANCELADO
from app.models.pago import Pago, ESTADO_PAGO_COMPLETADO, ESTADO_PAGO_PENDIENTE, ESTADO_PAGO_CANCELADO
from app.services.pagos_paypal import cancelar_pedido_con_reembolso
from app.models.usuario import Usuario
from app.models.oferta import Oferta
from app.models.proveedor import Proveedor
from app.models.compra import Compra, CompraDetalle
from app.models.reporte import Reporte
# Utilidades de reportes, almacenamiento en la nube, correo y conexión a BD
from app.utils.reportes_utils import parsear_rango_fechas, elegir_agrupacion, generar_csv
from app.utils.cloudinary_utils import upload_image, delete_image, validar_archivo_imagen
from app.utils.email_service import send_order_status_update_email
from app.utils.db import get_connection

# Logger del módulo de administración
logger = logging.getLogger(__name__)

# Blueprint administrativo bajo el prefijo /admin
admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

# Constante del rol administrador en la tabla roles
# NOTA: Redefine `ID_ROL_ADMIN = 2` localmente en vez de importarla desde `app.utils.decoradores`.
ID_ROL_ADMIN = 2  # rol 'admin'

# Expresiones regulares para rechazar notación científica, negativos o más de 2 decimales antes de convertir números
REGEX_PRECIO = re.compile(r"^\d+(\.\d{1,2})?$")
REGEX_ENTERO = re.compile(r"^\d+$")


def _parsear_precio(valor_raw):
    """
    Valida y convierte un texto de precio en un número positivo con máximo 2 decimales.

    Parámetros: `valor_raw` (Any) texto numérico recibido por formulario o JSON.
    Retorna: `float > 0` si cumple el formato, o `None` si es inválido o menor/igual a cero.
    """
    texto = (valor_raw if isinstance(valor_raw, str) else str(valor_raw or "")).strip()
    if not texto or not REGEX_PRECIO.match(texto):
        return None
    valor = float(texto)
    if valor <= 0:
        return None
    return valor


def _parsear_entero_no_negativo(valor_raw):
    """
    Valida y convierte un texto en entero mayor o igual a cero (`>= 0`).

    Parámetros: `valor_raw` (Any) texto recibido por formulario o JSON.
    Retorna: `int >= 0` si solo contiene dígitos, o `None` en caso contrario.
    """
    texto = (valor_raw if isinstance(valor_raw, str) else str(valor_raw or "")).strip()
    if not texto or not REGEX_ENTERO.match(texto):
        return None
    return int(texto)


@admin_bp.before_request
def verificar_permisos_admin():
    """
    Protege de forma centralizada todas las rutas bajo `/admin/*` exigiendo rol Administrador.

    Parámetros: Ninguno (evalúa `session.get("id_rol")`).
    Retorna: Redirección al catálogo si no es administrador, o `None` si tiene permiso.
    """
    # Usar `before_request` en el blueprint evita olvidos de seguridad al crear nuevas rutas administrativas
    id_rol_session = session.get("id_rol")
    if id_rol_session != ID_ROL_ADMIN:
        logger.warning("Acceso denegado al panel de administración")
        flash("No tienes permisos de administrador.", "danger")
        return redirect(url_for("productos.catalogo"))


# =========================================================
# DASHBOARD
# =========================================================
@admin_bp.route("/dashboard")
def dashboard():
    """
    Muestra el tablero ejecutivo con métricas globales de ventas y los 6 pedidos más recientes.

    Parámetros: Ninguno.
    Retorna: Plantilla `admin/dashboard.html`.
    """
    metricas = Pedido.obtener_metricas_dashboard()
    ultimos_pedidos = Pedido.listar_todos()[:6]
    estados = Pedido.obtener_estados()

    return render_template(
        "admin/dashboard.html",
        metricas=metricas,
        ultimos_pedidos=ultimos_pedidos,
        estados=estados
    )


# =========================================================
# PRODUCTOS (CRUD)
# =========================================================
@admin_bp.route("/productos")
def productos():
    """
    Lista todos los productos (activos e inactivos) con conteo de presentaciones y stock total.

    Parámetros: Ninguno.
    Retorna: Plantilla `admin/productos/index.html`.
    """
    lista_productos = Producto.listar_admin()
    return render_template("admin/productos/index.html", productos=lista_productos)


@admin_bp.route("/productos/nuevo", methods=["GET", "POST"])
def nuevo_producto():
    """
    Crea un producto junto con su primera presentación comercial obligatoria e imagen opcional.

    Parámetros Form/Files (en POST): `categorias` (1-2 IDs), `nombre_producto`, `descripcion`, `marca`,
    `imagen_url` o `imagen_file`, `presentacion`, `precio`, `stock` y `sku`.
    Retorna: Plantilla `admin/productos/formulario.html` (GET o error) o redirección a `admin.productos`.
    """
    categorias = Categoria.listar()

    if request.method == "POST":
        categorias_seleccionadas = request.form.getlist("categorias")
        nombre_producto = request.form.get("nombre_producto", "").strip()
        descripcion = request.form.get("descripcion", "").strip() or None
        marca = request.form.get("marca", "").strip() or None
        imagen_url = request.form.get("imagen_url", "").strip() or None

        # Se limita entre 1 y 2 categorías para mantener ordenada la clasificación visual en las tarjetas del catálogo
        if not categorias_seleccionadas:
            flash("Selecciona al menos una categoría", "danger")
            return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        if len(categorias_seleccionadas) > 2:
            flash("Puedes seleccionar máximo 2 categorías", "danger")
            return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        if not nombre_producto:
            flash("El nombre del producto es obligatorio", "danger")
            return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        # Validamos la variante inicial ANTES de insertar el producto, porque en Beer House el precio y el stock
        # viven en `variantes_producto` y un producto sin variante no podría venderse ni mostrarse en el catálogo.
        presentacion = request.form.get("presentacion", "").strip()
        precio_raw = request.form.get("precio", "").strip()
        stock_raw = request.form.get("stock", "0").strip()
        if stock_raw == "":
            stock_raw = "0"
        sku = request.form.get("sku", "").strip() or None

        precio = _parsear_precio(precio_raw)
        if precio is None:
            flash("El precio debe ser mayor a cero y contener solo números válidos", "danger")
            return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        if not presentacion:
            flash("La presentación de la variante inicial es obligatoria", "danger")
            return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        stock = _parsear_entero_no_negativo(stock_raw)
        if stock is None:
            flash("El stock no puede ser negativo y debe contener solo números enteros", "danger")
            return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        # Las imágenes se suben a Cloudinary porque el sistema de archivos local de Render es efímero (se borra en cada deploy)
        imagen_public_id = None
        imagen_file = request.files.get("imagen_file")

        # TODO: Inconsistencia con `editar_producto`: aquí no se llama antes a `validar_archivo_imagen(imagen_file)`
        # para verificar extensión/MIME real antes de intentar subir el archivo a Cloudinary.
        if imagen_file and imagen_file.filename:
            cloudinary_result = upload_image(imagen_file, folder="beerhouse/productos")
            if cloudinary_result:
                imagen_url = cloudinary_result['secure_url']
                imagen_public_id = cloudinary_result['public_id']
            else:
                flash("Error al subir la imagen. Verifica que las credenciales de Cloudinary estén configuradas en .env", "danger")
                return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        try:
            lista_categorias = [int(cat) for cat in categorias_seleccionadas]
        except (ValueError, TypeError):
            flash("Categoría inválida", "danger")
            return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        id_producto = Producto.crear(
            nombre_producto=nombre_producto,
            descripcion=descripcion,
            marca=marca,
            imagen_url=imagen_url,
            imagen_public_id=imagen_public_id,
            lista_categorias=lista_categorias
        )

        # Compensación manual: como `Producto.crear` y `VarianteProducto.crear` abren transacciones separadas,
        # si falla la variante (ej. SKU duplicado) borramos el producto recién creado para no dejarlo huérfano.
        try:
            VarianteProducto.crear(
                id_producto=id_producto,
                presentacion=presentacion,
                precio=precio,
                stock=stock,
                sku=sku
            )
        except Exception as e:
            logger.exception("Error al crear la variante inicial del producto %s", id_producto)
            try:
                Producto.eliminar(id_producto)
            except Exception:
                logger.exception("No se pudo eliminar el producto huérfano %s", id_producto)
            if isinstance(e, ValueError):
                mensaje = str(e)
            else:
                mensaje = "No se pudo crear la variante (verifica que el SKU no esté repetido)"
            flash(f"El producto no se guardó: {mensaje}", "danger")
            return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)

        flash(f"Producto '{nombre_producto}' creado exitosamente", "success")
        return redirect(url_for("admin.productos"))

    return render_template("admin/productos/formulario.html", producto=None, categorias=categorias)


@admin_bp.route("/productos/<int:id_producto>/editar", methods=["GET", "POST"])
def editar_producto(id_producto):
    """
    Actualiza la información general, categorías, imagen en Cloudinary y visibilidad de un producto.

    Parámetros: URL `id_producto` (int); Form/Files `categorias`, `nombre_producto`, `descripcion`, `marca`, `imagen_url`, `imagen_file`, `activo`.
    Retorna: Plantilla `admin/productos/formulario.html` (GET o error) o redirección a `admin.productos`.
    """
    producto = Producto.obtener_por_id(id_producto)
    if not producto:
        flash("Producto no encontrado", "danger")
        return redirect(url_for("admin.productos"))

    categorias = Categoria.listar()

    if request.method == "POST":
        categorias_seleccionadas = request.form.getlist("categorias")
        nombre_producto = request.form.get("nombre_producto", "").strip()
        descripcion = request.form.get("descripcion", "").strip() or None
        marca = request.form.get("marca", "").strip() or None
        imagen_url = request.form.get("imagen_url", "").strip() or None
        activo = 1 if request.form.get("activo") else 0

        if not categorias_seleccionadas:
            flash("Selecciona al menos una categoría", "danger")
            return render_template("admin/productos/formulario.html", producto=producto, categorias=categorias)

        if len(categorias_seleccionadas) > 2:
            flash("Puedes seleccionar máximo 2 categorías", "danger")
            return render_template("admin/productos/formulario.html", producto=producto, categorias=categorias)

        if not nombre_producto:
            flash("El nombre del producto es obligatorio", "danger")
            return render_template("admin/productos/formulario.html", producto=producto, categorias=categorias)

        # Primero subimos la nueva imagen y actualizamos MySQL; recién al final borramos la foto vieja en Cloudinary
        # para no dejar el producto sin imagen si algo falla a mitad de camino.
        imagen_anterior_public_id = producto.get('imagen_public_id')
        imagen_public_id = imagen_anterior_public_id
        imagen_file = request.files.get("imagen_file")
        subio_nueva_imagen = False

        if imagen_file and imagen_file.filename:
            img_ok, img_err = validar_archivo_imagen(imagen_file)
            if not img_ok:
                flash(img_err, "danger")
                return render_template("admin/productos/formulario.html", producto=producto, categorias=categorias)

            cloudinary_result = upload_image(imagen_file, folder="beerhouse/productos")
            if cloudinary_result:
                imagen_url = cloudinary_result['secure_url']
                imagen_public_id = cloudinary_result['public_id']
                subio_nueva_imagen = True
            else:
                flash("Error al subir la nueva imagen. Verifica que las credenciales de Cloudinary estén configuradas en .env", "danger")
                return render_template("admin/productos/formulario.html", producto=producto, categorias=categorias)

        try:
            lista_categorias = [int(cat) for cat in categorias_seleccionadas]
        except (ValueError, TypeError):
            flash("Categoría inválida", "danger")
            return render_template("admin/productos/formulario.html", producto=producto, categorias=categorias)

        Producto.actualizar(
            id_producto=id_producto,
            nombre_producto=nombre_producto,
            descripcion=descripcion,
            marca=marca,
            imagen_url=imagen_url,
            imagen_public_id=imagen_public_id,
            activo=activo,
            lista_categorias=lista_categorias
        )

        if subio_nueva_imagen and imagen_anterior_public_id and imagen_anterior_public_id != imagen_public_id:
            try:
                delete_image(imagen_anterior_public_id)
            except Exception:
                logger.exception(
                    "Producto %s actualizado, pero falló eliminar la imagen anterior (%s) en Cloudinary",
                    id_producto,
                    imagen_anterior_public_id,
                )

        flash(f"Producto '{nombre_producto}' actualizado correctamente", "success")
        return redirect(url_for("admin.productos"))

    return render_template("admin/productos/formulario.html", producto=producto, categorias=categorias)


@admin_bp.route("/productos/<int:id_producto>/toggle", methods=["POST"])
def toggle_producto(id_producto):
    """
    Oculta o reactiva un producto en la tienda sin perder su historial de ventas ni compras.

    Parámetros: URL `id_producto` (int).
    Retorna: Redirección a `admin.productos`.
    """
    Producto.toggle_activo(id_producto)
    flash("Estado del producto modificado", "info")
    return redirect(url_for("admin.productos"))


@admin_bp.route("/productos/<int:id_producto>/eliminar", methods=["POST"])
def eliminar_producto(id_producto):
    """
    Borra físicamente un producto únicamente si no aparece en pedidos, compras ni carritos.

    Parámetros: URL `id_producto` (int).
    Retorna: Redirección a `admin.productos` con mensaje de éxito o advertencia de integridad.
    """
    # Si ya tiene movimientos históricos, el modelo lanza `ValueError` sugiriendo desactivarlo en vez de borrarlo
    try:
        Producto.eliminar(id_producto)
        flash("Producto eliminado correctamente", "success")
    except ValueError as e:
        flash(str(e), "warning")
    except Exception:
        current_app.logger.exception("Error al eliminar el producto %s", id_producto)
        flash("No se pudo eliminar. Intenta de nuevo.", "danger")

    return redirect(url_for("admin.productos"))


# =========================================================
# VARIANTES DE PRODUCTO
# =========================================================
@admin_bp.route("/productos/<int:id_producto>/variantes")
def variantes_producto(id_producto):
    """
    Muestra y administra las distintas presentaciones (ej. 350ml, 750ml, Six-Pack) de un producto.

    Parámetros: URL `id_producto` (int).
    Retorna: Plantilla `admin/productos/variantes.html` o HTTP 404 si el producto no existe.
    """
    producto = Producto.obtener_por_id(id_producto)
    if not producto:
        abort(404)

    variantes = VarianteProducto.listar_por_producto(id_producto)
    return render_template("admin/productos/variantes.html", producto=producto, variantes=variantes)


@admin_bp.route("/productos/<int:id_producto>/variantes/nueva", methods=["POST"])
def nueva_variante(id_producto):
    """
    Añade una nueva presentación con precio, stock y SKU propio a un producto existente.

    Parámetros: URL `id_producto` (int); Form `presentacion`, `precio`, `stock`, `stock_minimo` y `sku`.
    Retorna: Redirección a `admin.variantes_producto`.
    """
    presentacion = request.form.get("presentacion", "").strip()
    precio_raw = request.form.get("precio", "").strip()
    stock_raw = request.form.get("stock", "0").strip()
    stock_minimo_raw = request.form.get("stock_minimo", "5").strip()
    sku = request.form.get("sku", "").strip() or None

    precio = _parsear_precio(precio_raw)
    stock = _parsear_entero_no_negativo(stock_raw if stock_raw != "" else "0")
    stock_minimo = _parsear_entero_no_negativo(stock_minimo_raw if stock_minimo_raw != "" else "5")

    if precio is None:
        flash("El precio debe ser mayor a cero y contener solo números válidos", "danger")
    elif not presentacion:
        flash("La presentación y un precio válido son obligatorios", "danger")
    elif stock is None or stock_minimo is None:
        flash("El stock no puede ser negativo y debe contener solo números enteros", "danger")
    else:
        try:
            VarianteProducto.crear(
                id_producto=id_producto,
                presentacion=presentacion,
                precio=precio,
                stock=stock,
                stock_minimo=stock_minimo,
                sku=sku
            )
            flash("Variante agregada correctamente", "success")
        except ValueError as e:
            flash(str(e), "danger")

    return redirect(url_for("admin.variantes_producto", id_producto=id_producto))


@admin_bp.route("/variantes/<int:id_variante>/editar", methods=["POST"])
def editar_variante(id_variante):
    """
    Modifica presentación, precio, stock, umbral de alerta (`stock_minimo`) o SKU de una variante.

    Parámetros: URL `id_variante` (int); Form `id_producto`, `presentacion`, `precio`, `stock`, `stock_minimo`, `sku`.
    Retorna: Redirección a `admin.variantes_producto`.
    """
    # NOTA: Si `id_producto` llega vacío o ausente en el formulario, `url_for("admin.variantes_producto", id_producto=None)` lanzará `BuildError` (HTTP 500).
    id_producto = request.form.get("id_producto", type=int)
    presentacion = request.form.get("presentacion", "").strip()
    precio_raw = request.form.get("precio", "").strip()
    stock_raw = request.form.get("stock", "0").strip()
    stock_minimo_raw = request.form.get("stock_minimo", "5").strip()
    sku = request.form.get("sku", "").strip() or None

    precio = _parsear_precio(precio_raw)
    stock = _parsear_entero_no_negativo(stock_raw if stock_raw != "" else "0")
    stock_minimo = _parsear_entero_no_negativo(stock_minimo_raw if stock_minimo_raw != "" else "5")

    if precio is None:
        flash("El precio debe ser mayor a cero y contener solo números válidos", "danger")
    elif not presentacion:
        flash("Datos de variante inválidos", "danger")
    elif stock is None or stock_minimo is None:
        flash("El stock no puede ser negativo y debe contener solo números enteros", "danger")
    else:
        try:
            VarianteProducto.actualizar(
                id_variante=id_variante,
                presentacion=presentacion,
                precio=precio,
                stock=stock,
                stock_minimo=stock_minimo,
                sku=sku
            )
            flash("Variante actualizada correctamente", "success")
        except ValueError as e:
            flash(str(e), "danger")

    return redirect(url_for("admin.variantes_producto", id_producto=id_producto))


@admin_bp.route("/variantes/<int:id_variante>/eliminar", methods=["POST"])
def eliminar_variante(id_variante):
    """
    Elimina una presentación siempre que no sea la única del producto ni esté en pedidos/compras.

    Parámetros: URL `id_variante` (int); Form `id_producto` (int).
    Retorna: Redirección a `admin.variantes_producto`.
    """
    # NOTA: Igual que en `editar_variante`, depende de que `id_producto` venga en el formulario para construir el `url_for` final.
    id_producto = request.form.get("id_producto", type=int)
    try:
        VarianteProducto.eliminar(id_variante)
        flash("Variante eliminada", "info")
    except ValueError as e:
        flash(str(e), "warning")
    except Exception:
        current_app.logger.exception("Error al eliminar la variante %s", id_variante)
        flash("No se pudo eliminar. Intenta de nuevo.", "danger")

    return redirect(url_for("admin.variantes_producto", id_producto=id_producto))


# =========================================================
# INVENTARIO
# =========================================================
@admin_bp.route("/inventario")
def inventario():
    """
    Presenta el control general de existencias con alertas de agotados/bajos y filtros combinables.

    Parámetros query string (opcionales): `busqueda`, `categoria`, `estado_stock`, `bajo`, `ordenar_por`.
    Retorna: Plantilla `admin/inventario.html`.
    """
    busqueda = request.args.get("busqueda", "").strip() or None
    id_categoria = request.args.get("categoria", type=int)
    estado_stock = request.args.get("estado_stock") or None
    filtro_bajo = request.args.get("bajo", type=bool)
    ordenar_por = request.args.get("ordenar_por") or None

    inventario = VarianteProducto.obtener_inventario(
        filtro_bajo=filtro_bajo,
        busqueda=busqueda,
        id_categoria=id_categoria,
        estado_stock=estado_stock,
        ordenar_por=ordenar_por
    )
    alertas = VarianteProducto.obtener_alertas_stock()
    categorias = Categoria.listar()

    return render_template(
        "admin/inventario.html",
        inventario=inventario,
        alertas=alertas,
        categorias=categorias,
        busqueda=busqueda,
        id_categoria=id_categoria,
        estado_stock=estado_stock,
        filtro_bajo=filtro_bajo,
        ordenar_por=ordenar_por
    )


# =========================================================
# CATEGORÍAS
# =========================================================
@admin_bp.route("/categorias")
def categorias():
    """
    Lista las categorías registradas mostrando cuántos productos pertenecen a cada una.

    Parámetros: Ninguno.
    Retorna: Plantilla `admin/categorias/index.html`.
    """
    lista = Categoria.listar_con_conteo()
    return render_template("admin/categorias/index.html", categorias=lista)


@admin_bp.route("/categorias/nueva", methods=["POST"])
def nueva_categoria():
    """
    Crea una nueva categoría de catálogo con opción de subir imagen representativa a Cloudinary.

    Parámetros Form/Files: `nombre_categoria` (str), `descripcion` (str), `imagen_url` o `imagen_file`.
    Retorna: Redirección a `admin.categorias`.
    """
    nombre = request.form.get("nombre_categoria", "").strip()
    descripcion = request.form.get("descripcion", "").strip() or None
    imagen_url = request.form.get("imagen_url", "").strip() or None

    if not nombre:
        flash("El nombre de la categoría es obligatorio", "danger")
    else:
        try:
            imagen_public_id = None
            imagen_file = request.files.get("imagen_file")

            # TODO: Inconsistencia con `editar_categoria`: aquí no se invoca `validar_archivo_imagen(imagen_file)` antes de subir a Cloudinary.
            if imagen_file and imagen_file.filename:
                cloudinary_result = upload_image(imagen_file, folder="beerhouse/categorias")
                if cloudinary_result:
                    imagen_url = cloudinary_result['secure_url']
                    imagen_public_id = cloudinary_result['public_id']
                else:
                    flash("Error al subir la imagen. Verifica que las credenciales de Cloudinary estén configuradas en .env", "danger")
                    return redirect(url_for("admin.categorias"))

            Categoria.crear(nombre, descripcion, imagen_url, imagen_public_id)
            flash(f"Categoría '{nombre}' creada", "success")
        except Exception:
            # NOTA: Este `except Exception` general asume que cualquier fallo de BD se debe a nombre duplicado y no registra la traza en log.
            flash(f"Error al crear: ya existe una categoría con ese nombre", "danger")

    return redirect(url_for("admin.categorias"))


@admin_bp.route("/categorias/<int:id_categoria>/editar", methods=["POST"])
def editar_categoria(id_categoria):
    """
    Modifica nombre, descripción o imagen de una categoría limpiando la imagen previa en Cloudinary.

    Parámetros: URL `id_categoria` (int); Form/Files `nombre_categoria`, `descripcion`, `imagen_url`, `imagen_file`.
    Retorna: Redirección a `admin.categorias`.
    """
    categoria = Categoria.obtener_por_id(id_categoria)
    if not categoria:
        flash("Categoría no encontrada", "danger")
        return redirect(url_for("admin.categorias"))
    
    nombre = request.form.get("nombre_categoria", "").strip()
    descripcion = request.form.get("descripcion", "").strip() or None
    imagen_url = request.form.get("imagen_url", "").strip() or None

    if not nombre:
        flash("El nombre de categoría es obligatorio", "danger")
    else:
        try:
            # Subimos la nueva foto y actualizamos BD primero antes de destruir la foto anterior en Cloudinary
            imagen_anterior_public_id = categoria.get('imagen_public_id')
            imagen_public_id = imagen_anterior_public_id
            imagen_file = request.files.get("imagen_file")
            subio_nueva_imagen = False

            if imagen_file and imagen_file.filename:
                img_ok, img_err = validar_archivo_imagen(imagen_file)
                if not img_ok:
                    flash(img_err, "danger")
                    return redirect(url_for("admin.categorias"))

                cloudinary_result = upload_image(imagen_file, folder="beerhouse/categorias")
                if cloudinary_result:
                    imagen_url = cloudinary_result['secure_url']
                    imagen_public_id = cloudinary_result['public_id']
                    subio_nueva_imagen = True
                else:
                    flash("Error al subir la nueva imagen. Verifica que las credenciales de Cloudinary estén configuradas en .env", "danger")
                    return redirect(url_for("admin.categorias"))

            Categoria.actualizar(id_categoria, nombre, descripcion, imagen_url, imagen_public_id)

            if subio_nueva_imagen and imagen_anterior_public_id and imagen_anterior_public_id != imagen_public_id:
                try:
                    delete_image(imagen_anterior_public_id)
                except Exception:
                    logger.exception(
                        "Categoría %s actualizada, pero falló eliminar la imagen anterior (%s) en Cloudinary",
                        id_categoria,
                        imagen_anterior_public_id,
                    )

            flash("Categoría actualizada correctamente", "success")
        except Exception:
            # NOTA: Igual que en `nueva_categoria`, captura cualquier excepción asumiendo colisión de nombre único sin registrar log.
            flash("Error: el nombre ya pertenece a otra categoría", "danger")

    return redirect(url_for("admin.categorias"))


@admin_bp.route("/categorias/<int:id_categoria>/eliminar", methods=["POST"])
def eliminar_categoria(id_categoria):
    """
    Elimina una categoría únicamente si ningún producto la tiene asignada.

    Parámetros: URL `id_categoria` (int).
    Retorna: Redirección a `admin.categorias`.
    """
    # Impide dejar productos sin categoría en el catálogo cuando aún están asociados
    try:
        Categoria.eliminar(id_categoria)
        flash("Categoría eliminada", "info")
    except Exception:
        flash("No se puede eliminar una categoría que contiene productos vinculados", "warning")

    return redirect(url_for("admin.categorias"))


# =========================================================
# PEDIDOS
# =========================================================
@admin_bp.route("/pedidos")
def pedidos():
    """
    Lista todos los pedidos del sistema permitiendo filtrar por estado logístico.

    Parámetros query string (opcional): `estado` (str/int).
    Retorna: Plantilla `admin/pedidos/index.html`.
    """
    filtro_estado = request.args.get("estado")
    pedidos_lista = Pedido.listar_todos(filtro_estado=filtro_estado)
    estados = Pedido.obtener_estados()

    return render_template(
        "admin/pedidos/index.html",
        pedidos=pedidos_lista,
        estados=estados,
        filtro_actual=filtro_estado
    )


@admin_bp.route("/pedidos/<int:id_pedido>")
def detalle_pedido(id_pedido):
    """
    Muestra la ficha completa de un pedido, productos adquiridos e información de transacción PayPal.

    Parámetros: URL `id_pedido` (int).
    Retorna: Plantilla `admin/pedidos/detalle.html` o HTTP 404 si no existe.
    """
    pedido = Pedido.obtener_por_id(id_pedido)
    if not pedido:
        abort(404)

    detalles = PedidoDetalle.listar_por_pedido(id_pedido)
    estados = Pedido.obtener_estados()
    pago = Pago.obtener_por_pedido(id_pedido)

    return render_template(
        "admin/pedidos/detalle.html",
        pedido=pedido,
        detalles=detalles,
        estados=estados,
        pago=pago,
    )


@admin_bp.route("/pedidos/<int:id_pedido>/estado", methods=["POST"])
def cambiar_estado_pedido(id_pedido):
    """
    Actualiza el estado de un pedido; si se cancela y tenía cobro PayPal completado, tramita reembolso automático.

    Parámetros: URL `id_pedido` (int); Form `id_estado` (int) y `next` (str, opcional).
    Retorna: Redirección segura a `next` o a `admin.pedidos`.
    """
    from app.utils.validaciones import ruta_segura
    id_estado = request.form.get("id_estado", type=int)
    default_url = url_for("admin.pedidos")
    # Previene ataques Open Redirect validando que `next` apunte a una ruta interna
    next_url = ruta_segura(request.form.get("next"), fallback=default_url)

    if id_estado:
        try:
            pedido = Pedido.obtener_por_id(id_pedido)
            if not pedido:
                flash("Pedido no encontrado", "danger")
                return redirect(next_url)

            # Solo el Administrador puede cancelar pedidos porque si el pago ya fue capturado en PayPal,
            # primero se debe reembolsar el dinero vía API de PayPal antes de cancelar y devolver stock;
            # si el reembolso falla, NO se cancela el pedido para no dejar al cliente sin pedido ni dinero.
            if id_estado == ESTADO_CANCELADO:
                pago = Pago.obtener_por_pedido(id_pedido)
                if pago and pago.get("estado") == ESTADO_PAGO_COMPLETADO:
                    try:
                        cancelar_pedido_con_reembolso(id_pedido)
                        flash(f"Pedido #{id_pedido} cancelado y pago de PayPal reembolsado exitosamente", "success")
                        return redirect(next_url)
                    except Exception as e:
                        logger.exception("Error al reembolsar pago para pedido %s: %s", id_pedido, e)
                        flash(f"No se pudo cancelar el pedido porque el reembolso en PayPal falló: {e}", "danger")
                        return redirect(next_url)
                elif pago and pago.get("estado") == ESTADO_PAGO_PENDIENTE:
                    Pedido.actualizar_estado(id_pedido, ESTADO_CANCELADO)
                    Pago.marcar(id_pedido, ESTADO_PAGO_CANCELADO)
                    flash(f"Pedido #{id_pedido} cancelado y stock liberado", "success")
                    return redirect(next_url)

            estados_info = Pedido.obtener_estados()
            nombre_estado = next((e.get('nombre_estado') or e.get('nombre') for e in estados_info if e['id_estado'] == id_estado), "Desconocido")

            Pedido.actualizar_estado(id_pedido, id_estado)

            # El fallo de correo SMTP no debe abortar el cambio de estado ya aplicado en BD
            try:
                usuario = Usuario.obtener_por_id(pedido['id_usuario'])
                send_order_status_update_email(
                    usuario['email'],
                    usuario['nombre'],
                    id_pedido,
                    nombre_estado
                )
            except Exception:
                logger.exception("Error al enviar correo de actualización de estado")

            flash(f"Estado del pedido #{id_pedido} actualizado exitosamente", "success")
        except ValueError as e:
            flash(str(e), "danger")
        except Exception as e:
            flash(f"Error al actualizar el estado: {str(e)}", "danger")

    return redirect(next_url)


# =========================================================
# USUARIOS
# =========================================================
@admin_bp.route("/usuarios")
def usuarios():
    """
    Lista todas las cuentas registradas junto con el catálogo de roles del sistema.

    Parámetros: Ninguno.
    Retorna: Plantilla `admin/usuarios/index.html`.
    """
    lista = Usuario.listar_todos()
    roles = Usuario.obtener_roles()
    return render_template("admin/usuarios/index.html", usuarios=lista, roles=roles)


@admin_bp.route("/usuarios/<int:id_usuario>/rol", methods=["POST"])
def cambiar_rol_usuario(id_usuario):
    """
    Cambia el perfil de permisos (Cliente, Administrador o Trabajador) de un usuario.

    Parámetros: URL `id_usuario` (int); Form `id_rol` (int).
    Retorna: Redirección a `admin.usuarios`.
    """
    # TODO: A diferencia de `toggle_usuario`, aquí no se impide `id_usuario == session.get("id_usuario")`,
    # por lo que un administrador podría quitarse su propio rol por accidente y perder acceso al panel.
    id_rol = request.form.get("id_rol", type=int)
    if id_rol:
        Usuario.actualizar_rol(id_usuario, id_rol)
        flash("Rol del usuario actualizado", "success")

    return redirect(url_for("admin.usuarios"))


@admin_bp.route("/usuarios/<int:id_usuario>/toggle", methods=["POST"])
def toggle_usuario(id_usuario):
    """
    Activa o bloquea el inicio de sesión de un usuario sin borrar su historial de pedidos.

    Parámetros: URL `id_usuario` (int).
    Retorna: Redirección a `admin.usuarios`.
    """
    # Evita que el administrador en sesión bloquee su propia cuenta y deje el sistema sin administración
    if id_usuario == session.get("id_usuario"):
        flash("No puedes desactivar tu propia cuenta de administrador", "warning")
    else:
        Usuario.toggle_activo(id_usuario)
        flash("Estado del usuario modificado", "info")

    return redirect(url_for("admin.usuarios"))


# =========================================================
# MI CUENTA ADMIN
# =========================================================
@admin_bp.route("/mi-cuenta")
def mi_cuenta():
    """
    Muestra el formulario de datos personales del administrador autenticado.

    Parámetros: Ninguno.
    Retorna: Plantilla `admin/mi_cuenta.html` o redirección si falta sesión.
    """
    id_usuario = session.get("id_usuario")
    if not id_usuario:
        return redirect(url_for("auth.login"))
    
    usuario = Usuario.obtener_por_id(id_usuario)
    if not usuario:
        flash("Usuario no encontrado", "danger")
        return redirect(url_for("admin.dashboard"))
    
    return render_template("admin/mi_cuenta.html", usuario=usuario)


@admin_bp.route("/mi-cuenta/editar", methods=["POST"])
def editar_mi_cuenta():
    """
    Actualiza nombre, apellido, teléfono, correo y opcionalmente contraseña del administrador.

    Parámetros Form: `nombre`, `apellido`, `telefono`, `email`, `contraseña_actual` y `contraseña_nueva`.
    Retorna: Redirección a `admin.mi_cuenta`.
    """
    from app.utils.validaciones import (
        validar_telefono_colombiano,
        validar_email,
        validar_password,
        NOMBRE_REGEX,
    )

    id_usuario = session.get("id_usuario")
    if not id_usuario:
        return redirect(url_for("auth.login"))
    
    nombre = request.form.get("nombre", "").strip()
    apellido = request.form.get("apellido", "").strip()
    telefono_raw = request.form.get("telefono", "").strip()
    email = request.form.get("email", "").strip()
    contraseña_actual = request.form.get("contraseña_actual", "").strip()
    contraseña_nueva = request.form.get("contraseña_nueva", "").strip()
    
    if not nombre or not apellido or not email:
        flash("Nombre, apellido y correo son obligatorios", "danger")
        return redirect(url_for("admin.mi_cuenta"))

    if len(nombre) < 2 or len(nombre) > 50 or not NOMBRE_REGEX.match(nombre):
        flash("El nombre debe tener entre 2 y 50 caracteres y solo puede contener letras y espacios", "danger")
        return redirect(url_for("admin.mi_cuenta"))

    if len(apellido) < 2 or len(apellido) > 50 or not NOMBRE_REGEX.match(apellido):
        flash("El apellido debe tener entre 2 y 50 caracteres y solo puede contener letras y espacios", "danger")
        return redirect(url_for("admin.mi_cuenta"))

    if not validar_email(email):
        flash("Ingresa un correo electrónico válido", "danger")
        return redirect(url_for("admin.mi_cuenta"))

    if telefono_raw:
        valido_tel, msg_tel, tel_normalizado = validar_telefono_colombiano(telefono_raw)
        if not valido_tel:
            flash(msg_tel, "danger")
            return redirect(url_for("admin.mi_cuenta"))
        telefono = tel_normalizado
    else:
        telefono = None
    
    # Requiere validar la contraseña actual para impedir secuestro de cuenta si la sesión quedó abierta
    if contraseña_nueva:
        valido_pass, msg_pass = validar_password(contraseña_nueva)
        if not valido_pass:
            flash(msg_pass, "danger")
            return redirect(url_for("admin.mi_cuenta"))

        if not contraseña_actual:
            flash("Debes ingresar tu contraseña actual para cambiarla", "danger")
            return redirect(url_for("admin.mi_cuenta"))
        
        usuario = Usuario.obtener_por_id(id_usuario)
        if not Usuario.verificar_contraseña(contraseña_actual, usuario['password_hash']):
            flash("La contraseña actual es incorrecta", "danger")
            return redirect(url_for("admin.mi_cuenta"))

    try:
        existente = Usuario.obtener_por_email(email)
        if existente and int(existente["id_usuario"]) != int(id_usuario):
            flash("Ese correo electrónico ya está registrado por otro usuario", "danger")
            return redirect(url_for("admin.mi_cuenta"))

        # TODO: Igual que en `trabajador.editar_mi_cuenta`, al cambiar `nombre` en BD no se refresca `session["nombre"]`.
        if contraseña_nueva:
            Usuario.actualizar(
                id_usuario=id_usuario,
                nombre=nombre,
                apellido=apellido,
                telefono=telefono,
                email=email,
                contraseña=contraseña_nueva
            )
            flash("Perfil y contraseña actualizados correctamente", "success")
        else:
            Usuario.actualizar(
                id_usuario=id_usuario,
                nombre=nombre,
                apellido=apellido,
                telefono=telefono,
                email=email
            )
            flash("Perfil actualizado correctamente", "success")
    except Exception as err:
        err_str = str(err).lower()
        if "duplicate" in err_str or "1062" in err_str:
            flash("Ese correo electrónico ya está registrado por otro usuario", "danger")
        else:
            logger.exception("Error al actualizar perfil de admin: %s", err)
            flash("No se pudo actualizar el perfil. Intenta de nuevo.", "danger")
    
    return redirect(url_for("admin.mi_cuenta"))


# =========================================================
# OFERTAS
# =========================================================
@admin_bp.route("/ofertas")
def ofertas():
    """
    Lista todas las ofertas promocionales (vigentes, futuras, inactivas o expiradas).

    Parámetros: Ninguno.
    Retorna: Plantilla `admin/ofertas/index.html`.
    """
    lista_ofertas = Oferta.listar_todas()
    return render_template("admin/ofertas/index.html", ofertas=lista_ofertas)


def _validar_datos_oferta(form_data, oferta_existente=None):
    """
    Valida producto, descuento (0.01–100%), vigencia temporal y recalcula el precio final en servidor.

    Parámetros: `form_data` (ImmutableMultiDict) campos del formulario; `oferta_existente` (dict | None) en edición.
    Retorna: Tupla `(datos_validados: dict | None, mensaje_error: str | None)`.
    """
    id_producto = form_data.get("id_producto", type=int)
    id_variante = form_data.get("id_variante", type=int) or None
    descuento_raw = (form_data.get("descuento_porcentaje") or "").strip()
    titulo = (form_data.get("titulo") or "").strip()
    descripcion = (form_data.get("descripcion") or "").strip() or None
    fecha_inicio_raw = (form_data.get("fecha_inicio") or "").strip()
    fecha_fin_raw = (form_data.get("fecha_fin") or "").strip()

    if not id_producto or not titulo:
        return None, "El producto, descuento y título son obligatorios"

    if not descuento_raw:
        return None, "El porcentaje de descuento debe ser un número válido entre 0.01 y 100"

    # Se usa `Decimal` con `ROUND_HALF_UP` en lugar de `float` para evitar errores de redondeo en dinero
    try:
        descuento_dec = Decimal(descuento_raw)
    except InvalidOperation:
        return None, "El porcentaje de descuento debe ser un número válido entre 0.01 y 100"

    if not descuento_dec.is_finite() or descuento_dec <= Decimal("0") or descuento_dec > Decimal("100"):
        return None, "El porcentaje de descuento debe ser un número válido entre 0.01 y 100"

    descuento_dec = descuento_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    # El servidor ignora cualquier `precio_oferta` enviado desde el navegador y lo calcula con el precio real en BD
    precio_oferta = None
    variantes = None
    if id_variante:
        variante = VarianteProducto.obtener_por_id(id_variante)
        if not variante or int(variante["id_producto"]) != int(id_producto):
            return None, "La variante seleccionada no pertenece al producto indicado"
        precio_oferta = Oferta.calcular_precio_oferta(variante["precio"], descuento_dec)
    elif oferta_existente is not None:
        if oferta_existente.get("id_variante") and int(id_producto) != int(oferta_existente["id_producto"]):
            return None, "No puedes cambiar el producto de una oferta asociada a una variante de otro producto"
        # NOTA: Si se edita una oferta sin `id_variante` cambiando `descuento_porcentaje`, aquí conserva `precio_actual` en vez de recalcularlo.
        precio_actual = oferta_existente.get("precio_oferta")
        precio_oferta = Decimal(str(precio_actual)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if precio_actual is not None else Decimal("0.00")
    else:
        variantes = VarianteProducto.listar_por_producto(id_producto)
        if not variantes:
            return None, "El producto no tiene presentaciones con precio"

    fecha_inicio = None
    if fecha_inicio_raw:
        try:
            fecha_inicio = datetime.strptime(fecha_inicio_raw, "%Y-%m-%dT%H:%M")
        except ValueError:
            return None, "El formato de la fecha de inicio es inválido (usa AAAA-MM-DD HH:MM)"

    fecha_fin = None
    if fecha_fin_raw:
        try:
            fecha_fin = datetime.strptime(fecha_fin_raw, "%Y-%m-%dT%H:%M")
        except ValueError:
            return None, "El formato de la fecha de fin es inválido (usa AAAA-MM-DD HH:MM)"

    ahora = datetime.now()
    if fecha_fin is not None:
        if fecha_inicio is not None and fecha_fin <= fecha_inicio:
            return None, "La fecha de fin debe ser posterior a la fecha de inicio"

        # Si el admin edita solo el título de una oferta histórica ya vencida, permitimos guardar sin obligar a cambiar `fecha_fin`
        fecha_fin_original = oferta_existente.get("fecha_fin") if oferta_existente else None
        ya_vencida = bool(fecha_fin_original and fecha_fin_original <= ahora)
        misma_fecha_fin = bool(
            fecha_fin_original and fecha_fin == fecha_fin_original.replace(second=0, microsecond=0)
        )
        if fecha_fin <= ahora and not (ya_vencida and misma_fecha_fin):
            return None, "La fecha de fin debe ser posterior a la fecha actual"

    return {
        "id_producto": id_producto,
        "id_variante": id_variante,
        "variantes": variantes,
        "descuento_porcentaje": descuento_dec,
        "precio_oferta": precio_oferta,
        "titulo": titulo,
        "descripcion": descripcion,
        "fecha_inicio": fecha_inicio,
        "fecha_fin": fecha_fin,
    }, None


@admin_bp.route("/ofertas/nueva", methods=["GET", "POST"])
def nueva_oferta():
    """
    Registra una promoción para una variante puntual o para todas las presentaciones de un producto.

    Parámetros Form (en POST): `id_producto`, `id_variante` (opcional), `descuento_porcentaje`, `titulo`, `descripcion`, `fecha_inicio`, `fecha_fin`.
    Retorna: Plantilla `admin/ofertas/formulario.html` (GET o error) o redirección a `admin.ofertas`.
    """
    productos = Producto.listar_admin()
    
    if request.method == "POST":
        datos, error = _validar_datos_oferta(request.form)
        if error:
            flash(error, "danger")
            return render_template("admin/ofertas/formulario.html", oferta=None, productos=productos, form_data=request.form)

        try:
            # Si no eligió una presentación específica, genera una oferta individual por cada variante del producto
            if datos["id_variante"]:
                Oferta.crear(
                    datos["id_producto"],
                    datos["id_variante"],
                    datos["descuento_porcentaje"],
                    datos["precio_oferta"],
                    datos["titulo"],
                    datos["descripcion"],
                    datos["fecha_inicio"],
                    datos["fecha_fin"],
                )
                if datos["precio_oferta"] == Decimal("0.00"):
                    flash("Aviso: con 100% de descuento el precio de oferta quedó en $0.00.", "warning")
                flash(f"Oferta '{datos['titulo']}' creada", "success")
            else:
                Oferta.crear_por_variantes(
                    datos["id_producto"],
                    datos["variantes"],
                    datos["descuento_porcentaje"],
                    datos["titulo"],
                    datos["descripcion"],
                    datos["fecha_inicio"],
                    datos["fecha_fin"],
                )
                if datos["descuento_porcentaje"] == Decimal("100.00"):
                    flash("Aviso: con 100% de descuento el precio de oferta quedó en $0.00.", "warning")
                flash(f"Oferta '{datos['titulo']}' creada para {len(datos['variantes'])} presentaciones", "success")
            return redirect(url_for("admin.ofertas"))
        except Exception as e:
            flash(f"Error al crear oferta: {str(e)}", "danger")
            return render_template("admin/ofertas/formulario.html", oferta=None, productos=productos, form_data=request.form)

    return render_template("admin/ofertas/formulario.html", oferta=None, productos=productos)


@admin_bp.route("/ofertas/<int:id_oferta>/editar", methods=["GET", "POST"])
def editar_oferta(id_oferta):
    """
    Edita porcentaje de descuento, textos, estado activo y fechas de vigencia de una oferta.

    Parámetros: URL `id_oferta` (int); Form campos de oferta más checkbox `activa`.
    Retorna: Plantilla `admin/ofertas/formulario.html` (GET o error) o redirección a `admin.ofertas`.
    """
    oferta = Oferta.obtener_por_id(id_oferta)
    if not oferta:
        flash("Oferta no encontrada", "danger")
        return redirect(url_for("admin.ofertas"))

    productos = Producto.listar_admin()

    if request.method == "POST":
        datos, error = _validar_datos_oferta(request.form, oferta_existente=oferta)
        if error:
            flash(error, "danger")
            return render_template("admin/ofertas/formulario.html", oferta=oferta, productos=productos, form_data=request.form)

        activa = 1 if request.form.get("activa") else 0

        try:
            Oferta.actualizar(
                id_oferta,
                datos["id_producto"],
                datos["id_variante"],
                datos["descuento_porcentaje"],
                datos["precio_oferta"],
                datos["titulo"],
                datos["descripcion"],
                activa,
                datos["fecha_inicio"],
                datos["fecha_fin"],
            )
            if datos["precio_oferta"] == Decimal("0.00"):
                flash("Aviso: con 100% de descuento el precio de oferta quedó en $0.00.", "warning")
            flash(f"Oferta '{datos['titulo']}' actualizada", "success")
            return redirect(url_for("admin.ofertas"))
        except Exception as e:
            flash(f"Error al actualizar oferta: {str(e)}", "danger")
            return render_template("admin/ofertas/formulario.html", oferta=oferta, productos=productos, form_data=request.form)

    return render_template("admin/ofertas/formulario.html", oferta=oferta, productos=productos)


@admin_bp.route("/ofertas/<int:id_oferta>/toggle", methods=["POST"])
def toggle_oferta(id_oferta):
    """
    Pausa o reactiva manualmente una promoción sin alterar sus fechas programadas.

    Parámetros: URL `id_oferta` (int).
    Retorna: Redirección a `admin.ofertas`.
    """
    Oferta.toggle_activa(id_oferta)
    flash("Estado de la oferta modificado", "info")
    return redirect(url_for("admin.ofertas"))


@admin_bp.route("/ofertas/<int:id_oferta>/eliminar", methods=["POST"])
def eliminar_oferta(id_oferta):
    """
    Elimina definitivamente una oferta promocional de la base de datos.

    Parámetros: URL `id_oferta` (int).
    Retorna: Redirección a `admin.ofertas`.
    """
    try:
        Oferta.eliminar(id_oferta)
        flash("Oferta eliminada", "info")
    except Exception as e:
        flash(f"Error al eliminar oferta: {str(e)}", "danger")
    
    return redirect(url_for("admin.ofertas"))


# Endpoint interno consumido por JavaScript en el formulario de ofertas al cambiar el producto seleccionado
@admin_bp.route("/api/productos/<int:id_producto>/variantes")
def api_variantes_producto(id_producto):
    """
    Devuelve en JSON las presentaciones y precios de un producto para poblar selectores dinámicos.

    Parámetros: URL `id_producto` (int).
    Retorna: Arreglo JSON `[{"id_variante", "presentacion", "precio"}, ...]`.
    """
    variantes = VarianteProducto.listar_por_producto(id_producto)
    return jsonify([{
        'id_variante': v['id_variante'],
        'presentacion': v['presentacion'],
        'precio': float(v['precio'])
    } for v in variantes])


# =========================================================
# COMPRAS (HISTORIAL Y REGISTRO)
# =========================================================
@admin_bp.route("/compras")
def compras():
    """
    Muestra el historial de entradas de mercancía a bodega y el total invertido en proveedores.

    Parámetros: Ninguno.
    Retorna: Plantilla `admin/compras/index.html`.
    """
    lista_compras = Compra.listar_todas()
    metricas = Compra.obtener_metricas()
    return render_template("admin/compras/index.html", compras=lista_compras, metricas=metricas)


@admin_bp.route("/compras/nueva", methods=["GET", "POST"])
def nueva_compra():
    """
    Registra una factura de compra a proveedor e incrementa de forma atómica el stock de cada variante.

    Parámetros Body JSON o Form (en POST): `id_proveedor`, `fecha_compra` (opcional) y líneas con `id_variante`, `cantidad` y `precio_unitario`.
    Retorna: Plantilla `admin/compras/formulario.html` (GET), JSON si fue AJAX o redirección a `admin.detalle_compra`.
    """
    proveedores = Proveedor.listar(activos_solo=True)

    # TODO: Como un producto puede tener hasta 2 categorías en `productos_categorias`, este `LEFT JOIN` sin `GROUP BY`
    # duplica en `variantes_catalogo` aquellas variantes cuyo producto pertenece a 2 categorías.
    conn = get_connection()
    cursor = None
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT v.id_variante, v.id_producto, v.presentacion, v.precio, v.stock, v.sku,
                   p.nombre_producto, p.marca, c.nombre_categoria
            FROM variantes_producto v
            JOIN productos p ON v.id_producto = p.id_producto
            LEFT JOIN productos_categorias pc ON p.id_producto = pc.id_producto
            LEFT JOIN categorias c ON pc.id_categoria = c.id_categoria
            WHERE p.activo = TRUE
            ORDER BY p.nombre_producto ASC, v.presentacion ASC
        """)
        variantes_catalogo = cursor.fetchall()
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()

    if request.method == "POST":
        id_usuario = session.get("id_usuario")
        if not id_usuario:
            flash("Sesión no válida para registrar compras", "danger")
            return redirect(url_for("auth.login"))

        # Soporta envío dinámico por `fetch` (JSON) y envío clásico de arreglos HTML (`id_variante[]`)
        if request.is_json:
            data = request.get_json()
            id_proveedor = data.get("id_proveedor")
            fecha_compra = data.get("fecha_compra")
            raw_items = data.get("items", [])
        else:
            id_proveedor = request.form.get("id_proveedor", type=int)
            fecha_compra = request.form.get("fecha_compra")

            variantes_ids = request.form.getlist("id_variante[]") or request.form.getlist("id_variante")
            cantidades = request.form.getlist("cantidad[]") or request.form.getlist("cantidad")
            precios = request.form.getlist("precio_unitario[]") or request.form.getlist("precio_unitario")

            raw_items = []
            for v_id, cant, prec in zip(variantes_ids, cantidades, precios):
                if v_id and str(v_id).strip():
                    raw_items.append({
                        "id_variante": v_id,
                        "cantidad": cant,
                        "precio_unitario": prec
                    })

            logger.debug("Recibidos %s items en el formulario de nueva compra", len(raw_items))

        if not fecha_compra:
            fecha_compra = datetime.now()

        try:
            items_validados = []
            for idx, item in enumerate(raw_items, start=1):
                cant_val = _parsear_entero_no_negativo(item.get("cantidad"))
                if cant_val is None or cant_val <= 0:
                    raise ValueError(f"Fila {idx}: La cantidad debe ser un número entero mayor a cero.")
                precio_val = _parsear_precio(item.get("precio_unitario"))
                if precio_val is None:
                    raise ValueError(f"Fila {idx}: El precio de compra unitario debe ser mayor a cero y contener solo números válidos.")
                items_validados.append({
                    "id_variante": item.get("id_variante"),
                    "cantidad": cant_val,
                    "precio_unitario": precio_val
                })

            # Se usa transacción única para que si falla cualquier fila, no se sume stock parcial en bodega
            id_compra = Compra.crear_con_transaccion(
                id_proveedor=id_proveedor,
                id_usuario=id_usuario,
                fecha_compra=fecha_compra,
                items=items_validados
            )
            flash(f"Compra #{id_compra} registrada exitosamente. El inventario ha sido actualizado.", "success")
            
            if request.is_json:
                return jsonify({"success": True, "redirect_url": url_for("admin.detalle_compra", id_compra=id_compra)})
            
            return redirect(url_for("admin.detalle_compra", id_compra=id_compra))

        except ValueError as ve:
            flash(str(ve), "danger")
            if request.is_json:
                return jsonify({"success": False, "error": str(ve)}), 400
        except Exception as e:
            flash(f"Error inesperado al registrar la compra: {str(e)}", "danger")
            if request.is_json:
                return jsonify({"success": False, "error": str(e)}), 500

    return render_template(
        "admin/compras/formulario.html",
        proveedores=proveedores,
        variantes=variantes_catalogo
    )


@admin_bp.route("/compras/<int:id_compra>")
def detalle_compra(id_compra):
    """
    Muestra el comprobante interno de una compra a proveedor con sus cantidades y costos unitarios.

    Parámetros: URL `id_compra` (int).
    Retorna: Plantilla `admin/compras/detalle.html` o redirección si no existe.
    """
    compra = Compra.obtener_por_id(id_compra)
    if not compra:
        flash("Compra no encontrada", "danger")
        return redirect(url_for("admin.compras"))

    detalles = CompraDetalle.listar_por_compra(id_compra)
    return render_template("admin/compras/detalle.html", compra=compra, detalles=detalles)


# =========================================================
# CRUD PROVEEDORES (CONECTADO A BD)
# =========================================================
@admin_bp.route("/proveedores", methods=["GET"])
def proveedores():
    """
    Lista y filtra proveedores calculando indicadores de activos e inactivos.

    Parámetros query string (opcional): `busqueda` (str).
    Retorna: Plantilla `admin/proveedores/index.html`.
    """
    busqueda = request.args.get("busqueda", "").strip() or None
    lista_proveedores = Proveedor.listar(activos_solo=False, busqueda=busqueda)
    
    total_proveedores = len(lista_proveedores)
    total_activos = sum(1 for p in lista_proveedores if p["activo"])
    total_inactivos = total_proveedores - total_activos

    return render_template(
        "admin/proveedores/index.html",
        proveedores=lista_proveedores,
        busqueda=busqueda or "",
        total_proveedores=total_proveedores,
        total_activos=total_activos,
        total_inactivos=total_inactivos
    )


@admin_bp.route("/proveedores/nuevo", methods=["POST"])
def nuevo_proveedor():
    """
    Da de alta un proveedor nuevo desde el módulo de proveedores.

    Parámetros Form: `nombre` (str, obligatorio) e `identificacion` (str, NIT/RUT opcional).
    Retorna: Redirección a `admin.proveedores`.
    """
    nombre = request.form.get("nombre", "").strip()
    identificacion = request.form.get("identificacion", "").strip() or None

    # TODO: Inconsistencia con `api_crear_proveedor_rapido`: aquí (y en `editar_proveedor`) no se valida `validar_nombre_comercial(nombre)`.
    if not nombre:
        flash("El nombre del proveedor es obligatorio.", "danger")
    else:
        try:
            nuevo_id = Proveedor.crear(nombre, identificacion)
            flash(f"Proveedor '{nombre}' (#PROV-{nuevo_id:03d}) registrado con éxito.", "success")
        except Exception as e:
            flash(f"Error al registrar proveedor: {str(e)}", "danger")

    return redirect(url_for("admin.proveedores"))


@admin_bp.route("/proveedores/<int:id_proveedor>/editar", methods=["GET", "POST"])
def editar_proveedor(id_proveedor):
    """
    Edita nombre, NIT/identificación y estado de un proveedor mostrando sus últimas 10 compras.

    Parámetros: URL `id_proveedor` (int); Form (en POST) `nombre`, `identificacion` y `activo`.
    Retorna: Plantilla `admin/proveedores/editar.html` o redirección a `admin.proveedores`.
    """
    proveedor = Proveedor.obtener_por_id(id_proveedor)
    if not proveedor:
        flash("Proveedor no encontrado en el sistema.", "danger")
        return redirect(url_for("admin.proveedores"))

    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()
        identificacion = request.form.get("identificacion", "").strip() or None
        activo = True if request.form.get("activo") in ["1", "true", "on"] else False

        if not nombre:
            flash("El nombre del proveedor es obligatorio.", "danger")
        else:
            try:
                Proveedor.actualizar(id_proveedor, nombre, identificacion, activo=activo)
                flash(f"Proveedor '{nombre}' actualizado correctamente.", "success")
                return redirect(url_for("admin.proveedores"))
            except Exception as e:
                flash(f"Error al actualizar proveedor: {str(e)}", "danger")

    # Se muestran las últimas 10 compras en la misma vista para dar contexto antes de desactivar o editar al proveedor
    conn = get_connection()
    cursor = None
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT c.id_compra, c.fecha_compra, c.total,
                   COUNT(cd.id_detalle_compra) as total_items,
                   COALESCE(SUM(cd.cantidad), 0) as total_unidades
            FROM compras c
            LEFT JOIN compra_detalle cd ON c.id_compra = cd.id_compra
            WHERE c.id_proveedor = %s
            GROUP BY c.id_compra, c.fecha_compra, c.total
            ORDER BY c.fecha_compra DESC
            LIMIT 10
        """, (id_proveedor,))
        compras_asociadas = cursor.fetchall()
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()

    return render_template(
        "admin/proveedores/editar.html",
        proveedor=proveedor,
        compras_asociadas=compras_asociadas
    )


@admin_bp.route("/proveedores/<int:id_proveedor>/toggle", methods=["POST"])
def toggle_proveedor(id_proveedor):
    """
    Alterna el estado activo/inactivo de un proveedor para ocultarlo en nuevas compras sin borrar historial.

    Parámetros: URL `id_proveedor` (int).
    Retorna: Redirección a `admin.proveedores`.
    """
    try:
        Proveedor.toggle_activo(id_proveedor)
        flash("Estado del proveedor modificado.", "info")
    except Exception as e:
        flash(f"Error al cambiar estado del proveedor: {str(e)}", "danger")

    return redirect(url_for("admin.proveedores"))


@admin_bp.route("/proveedores/<int:id_proveedor>/eliminar", methods=["GET", "POST"])
def eliminar_proveedor(id_proveedor):
    """
    Pide confirmación (GET) y elimina un proveedor (POST) solo si no registra compras previas.

    Parámetros: URL `id_proveedor` (int).
    Retorna: Plantilla `admin/proveedores/eliminar.html` (GET) o redirección (POST).
    """
    proveedor = Proveedor.obtener_por_id(id_proveedor)
    if not proveedor:
        flash("Proveedor no encontrado.", "danger")
        return redirect(url_for("admin.proveedores"))

    if request.method == "POST":
        # Si ya tiene facturas de compra ligadas, el modelo lanza `ValueError` para cuidar la trazabilidad contable
        try:
            Proveedor.eliminar(id_proveedor)
            flash(f"Proveedor '{proveedor['nombre']}' eliminado correctamente del sistema.", "info")
            return redirect(url_for("admin.proveedores"))
        except ValueError as ve:
            flash(str(ve), "danger")
            return redirect(url_for("admin.editar_proveedor", id_proveedor=id_proveedor))
        except Exception as e:
            flash(f"Error al eliminar proveedor: {str(e)}", "danger")
            return redirect(url_for("admin.proveedores"))

    return render_template("admin/proveedores/eliminar.html", proveedor=proveedor)



@admin_bp.route("/api/proveedores/rapido", methods=["POST"])
def api_crear_proveedor_rapido():
    """
    Crea un proveedor desde el modal emergente de Nueva Compra sin abandonar ni perder la factura en curso.

    Parámetros Body JSON o Form: `nombre` (str) e `identificacion` (str, opcional).
    Retorna: JSON con `id_proveedor` creado (200) o mensaje de validación/error (400/500).
    """
    from app.utils.validaciones import validar_nombre_comercial

    data = request.get_json() if request.is_json else request.form
    nombre = (data.get("nombre") or "").strip()
    identificacion = (data.get("identificacion") or "").strip() or None

    if not nombre:
        return jsonify({"success": False, "error": "El nombre del proveedor es obligatorio"}), 400

    nombre_valido, error_msg = validar_nombre_comercial(nombre)
    if not nombre_valido:
        return jsonify({"success": False, "error": error_msg}), 400

    try:
        nuevo_id = Proveedor.crear(nombre, identificacion)
        return jsonify({
            "success": True,
            "id_proveedor": nuevo_id,
            "nombre": nombre,
            "identificacion": identificacion or ""
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# =========================================================
# REPORTES Y EXPORTACIÓN CSV
# =========================================================
# Lista blanca de reportes válidos para descarga evitando rutas arbitrarias
TIPOS_EXPORTACION_VALIDOS = ("ventas", "productos", "inventario", "compras")


@admin_bp.route("/reportes")
def reportes():
    """
    Genera el panel gerencial de analítica: ventas por período, top productos, inventario y compras vs ventas.

    Parámetros query string (opcionales): `desde` (AAAA-MM-DD) y `hasta` (AAAA-MM-DD).
    Retorna: Plantilla `admin/reportes.html`.
    """
    desde_str = request.args.get("desde")
    hasta_str = request.args.get("hasta")
    desde, hasta, error = parsear_rango_fechas(desde_str, hasta_str)

    if error:
        flash(error, "warning")

    # Ajusta automáticamente la granularidad del gráfico (día/semana/mes) para que no se sature en rangos largos
    agrupar = elegir_agrupacion(desde, hasta)
    resumen = Reporte.resumen_ventas(desde, hasta)
    ventas_periodo = Reporte.ventas_por_periodo(desde, hasta, agrupar)
    top_productos = Reporte.productos_mas_vendidos(desde, hasta)
    inv_critico = Reporte.inventario_critico()
    val_inventario = Reporte.valor_inventario()
    flujo_periodo = Reporte.compras_vs_ventas(desde, hasta)

    return render_template(
        "admin/reportes.html",
        desde=desde.isoformat(),
        hasta=hasta.isoformat(),
        agrupar=agrupar,
        resumen=resumen,
        ventas_periodo=ventas_periodo,
        top_productos=top_productos,
        inventario_critico=inv_critico,
        valor_inventario=val_inventario,
        compras_vs_ventas=flujo_periodo
    )


@admin_bp.route("/reportes/exportar/<tipo>")
def exportar_reporte(tipo):
    """
    Descarga como archivo `.csv` cualquiera de los reportes gerenciales filtrados por fecha.

    Parámetros: URL `tipo` (`ventas`, `productos`, `inventario` o `compras`); Query `desde` y `hasta`.
    Retorna: Descarga HTTP `text/csv` con codificación `utf-8-sig` o HTTP 404 si `tipo` no es válido.
    """
    if tipo not in TIPOS_EXPORTACION_VALIDOS:
        abort(404)

    desde_str = request.args.get("desde")
    hasta_str = request.args.get("hasta")
    desde, hasta, _ = parsear_rango_fechas(desde_str, hasta_str)

    if tipo == "ventas":
        agrupar = elegir_agrupacion(desde, hasta)
        datos = Reporte.ventas_por_periodo(desde, hasta, agrupar)
        encabezados = ["Período", "Pedidos", "Total vendido"]
        filas = [[d["periodo"], d["pedidos"], d["total"]] for d in datos]
    elif tipo == "productos":
        datos = Reporte.productos_mas_vendidos(desde, hasta)
        encabezados = ["Producto", "Unidades vendidas", "Ingresos"]
        filas = [[d["producto"], d["unidades"], d["ingresos"]] for d in datos]
    elif tipo == "inventario":
        datos = Reporte.inventario_critico()
        encabezados = ["Producto", "Presentación", "SKU", "Stock actual", "Stock mínimo", "Faltante"]
        filas = [
            [d["producto"], d["presentacion"], d["sku"] or "", d["stock"], d["stock_minimo"], d["faltante"]]
            for d in datos
        ]
    else:  # compras
        datos = Reporte.compras_vs_ventas(desde, hasta)
        encabezados = ["Desde", "Hasta", "Ventas", "Compras", "Flujo del período", "Número de compras"]
        filas = [[
            desde.isoformat(),
            hasta.isoformat(),
            datos["ventas"],
            datos["compras"],
            datos["diferencia"],
            datos["num_compras"]
        ]]

    # `utf-8-sig` antepone el BOM para que Microsoft Excel en Windows abra tildes y 'ñ' sin caracteres rotos
    contenido_csv = generar_csv(encabezados, filas).encode("utf-8-sig")
    nombre_archivo = f"beerhouse_{tipo}_{desde.isoformat()}_{hasta.isoformat()}.csv"

    return Response(
        contenido_csv,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={nombre_archivo}"
        }
    )


