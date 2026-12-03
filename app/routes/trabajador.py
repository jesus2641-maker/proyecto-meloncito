"""
Módulo de rutas del panel operativo para Trabajadores (`/trabajador`).

Proporciona las vistas y acciones permitidas al personal operativo (rol trabajador
y también accesible para administradores):
- Dashboard con métricas básicas y últimos pedidos.
- Consulta de productos y variantes en modo solo lectura.
- Gestión de inventario (filtros, alertas de stock y actualización de cantidades).
- Gestión operativa de pedidos (listado, detalle y cambio de estados básicos,
  restringiendo la cancelación exclusivamente al administrador).
- Consulta de clientes en modo solo lectura.
- Edición de perfil propio (`/mi-cuenta`) y reporte de inventario crítico.
"""

# Módulos estándar para logging y expresiones regulares de validación numérica
import logging
import re
# Utilidades de Flask para blueprint, plantillas, sesión, redirecciones, mensajes y peticiones
from flask import Blueprint, render_template, session, redirect, url_for, flash, request
# Modelos de negocio consultados/modificados por el trabajador
from app.models.producto import Producto, VarianteProducto
from app.models.pedido import Pedido, ESTADO_CANCELADO
from app.models.pago import Pago
from app.models.usuario import Usuario
from app.models.categoria import Categoria
from app.models.reporte import Reporte
# Decoradores y utilidades de notificación por correo
# NOTA: `requiere_trabajador_o_admin` se importa pero no se usa porque todo el blueprint se protege con `before_request`.
from app.utils.decoradores import requiere_trabajador_o_admin
from app.utils.email_service import send_order_status_update_email

# Logger del módulo de trabajador
logger = logging.getLogger(__name__)

# Blueprint del panel trabajador bajo el prefijo /trabajador
trabajador_bp = Blueprint("trabajador", __name__, url_prefix="/trabajador")


@trabajador_bp.before_request
def verificar_permisos_trabajador():
    """
    Intercepta todas las peticiones a `/trabajador/*` para validar rol operativo.

    Parámetros: Ninguno (lee `session["id_rol"]`).
    Retorna: Redirección al catálogo si es cliente o visitante, o `None` si es Trabajador o Admin.
    """
    # Se usa `before_request` a nivel de blueprint para no olvidar poner el decorador de rol en ninguna ruta nueva;
    # el Admin también tiene paso permitido para supervisar la vista operativa del empleado.
    from app.utils.decoradores import ID_ROL_TRABAJADOR, ID_ROL_ADMIN
    if session.get("id_rol") not in [ID_ROL_TRABAJADOR, ID_ROL_ADMIN]:
        flash("No tienes permisos para acceder a esta sección", "danger")
        return redirect(url_for("productos.catalogo"))


# =========================================================
# DASHBOARD TRABAJADOR
# =========================================================
@trabajador_bp.route("/dashboard")
def dashboard():
    """
    Muestra el resumen diario de operación y los 5 pedidos más recientes.

    Parámetros: Ninguno.
    Retorna: Plantilla `trabajador/dashboard.html`.
    """
    metricas = Pedido.obtener_metricas_dashboard()
    ultimos_pedidos = Pedido.listar_todos()[:5]
    estados = Pedido.obtener_estados()

    return render_template(
        "trabajador/dashboard.html",
        metricas=metricas,
        ultimos_pedidos=ultimos_pedidos,
        estados=estados
    )


# =========================================================
# PRODUCTOS (SOLO LECTURA)
# =========================================================
@trabajador_bp.route("/productos")
def productos():
    """
    Lista el catálogo completo en modo consulta (sin botones de creación ni borrado).

    Parámetros: Ninguno.
    Retorna: Plantilla `trabajador/productos/index.html`.
    """
    # El trabajador necesita ver precios y estados incluso de productos inactivos, pero no puede alterar precios ni catálogo
    lista_productos = Producto.listar_admin()
    return render_template("trabajador/productos/index.html", productos=lista_productos)


@trabajador_bp.route("/productos/<int:id_producto>/variantes")
def variantes_producto(id_producto):
    """
    Muestra las presentaciones, precios y SKU de un producto en modo solo lectura.

    Parámetros: URL `id_producto` (int).
    Retorna: Plantilla `trabajador/productos/variantes.html` o redirección si no existe.
    """
    producto = Producto.obtener_por_id(id_producto)
    # NOTA: Inconsistencia menor frente a `admin.variantes_producto` (que responde `abort(404)`): aquí redirige con `flash`.
    if not producto:
        flash("Producto no encontrado", "danger")
        return redirect(url_for("trabajador.productos"))

    variantes = VarianteProducto.listar_por_producto(id_producto)
    return render_template("trabajador/productos/variantes.html", producto=producto, variantes=variantes)


# =========================================================
# INVENTARIO (LECTURA Y ACTUALIZACIÓN DE STOCK)
# =========================================================
@trabajador_bp.route("/inventario")
def inventario():
    """
    Consulta el inventario físico filtrando por búsqueda, categoría, nivel de stock u orden.

    Parámetros query string (opcionales): `busqueda`, `categoria`, `estado_stock`, `bajo`, `ordenar_por`.
    Retorna: Plantilla `trabajador/inventario.html` con listado y alertas de agotados/críticos.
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
        "trabajador/inventario.html",
        inventario=inventario,
        alertas=alertas,
        categorias=categorias,
        busqueda=busqueda,
        id_categoria=id_categoria,
        estado_stock=estado_stock,
        filtro_bajo=filtro_bajo,
        ordenar_por=ordenar_por
    )


@trabajador_bp.route("/inventario/actualizar", methods=["POST"])
def actualizar_stock():
    """
    Ajusta las existencias físicas de una presentación tras conteo en bodega.

    Parámetros Form: `id_variante` (int) y `stock` (entero >= 0).
    Retorna: Redirección a `trabajador.inventario`.
    """
    id_variante = request.form.get("id_variante", type=int)
    stock_raw = request.form.get("stock", "").strip()

    # Validamos con regex `^\d+$` para rechazar decimales, signos negativos o letras antes de convertir a `int`
    if not id_variante or not stock_raw or not re.match(r"^\d+$", stock_raw):
        flash("El stock no puede ser negativo y debe contener solo números enteros", "danger")
        return redirect(url_for("trabajador.inventario"))

    nuevo_stock = int(stock_raw)

    VarianteProducto.actualizar_stock(id_variante, nuevo_stock)
    flash("Stock actualizado correctamente", "success")
    return redirect(url_for("trabajador.inventario"))


# =========================================================
# PEDIDOS (VER Y CAMBIAR ESTADO)
# =========================================================
@trabajador_bp.route("/pedidos")
def pedidos():
    """
    Lista todos los pedidos recibidos permitiendo filtrarlos por su estado logístico.

    Parámetros query string (opcional): `estado` (str/int).
    Retorna: Plantilla `trabajador/pedidos/index.html`.
    """
    filtro_estado = request.args.get("estado")
    pedidos_lista = Pedido.listar_todos(filtro_estado=filtro_estado)
    estados = Pedido.obtener_estados()

    return render_template(
        "trabajador/pedidos/index.html",
        pedidos=pedidos_lista,
        estados=estados,
        filtro_actual=filtro_estado
    )


@trabajador_bp.route("/pedidos/<int:id_pedido>")
def detalle_pedido(id_pedido):
    """
    Muestra la guía operativa de un pedido (productos a alistar, dirección y pago).

    Parámetros: URL `id_pedido` (int).
    Retorna: Plantilla `trabajador/pedidos/detalle.html` o redirección si el ID no existe.
    """
    pedido = Pedido.obtener_por_id(id_pedido)
    # NOTA: A diferencia de `admin.detalle_pedido` (que usa `abort(404)`), aquí redirige con mensaje `flash`.
    if not pedido:
        flash("Pedido no encontrado", "danger")
        return redirect(url_for("trabajador.pedidos"))

    from app.models.pedido import PedidoDetalle
    detalles = PedidoDetalle.listar_por_pedido(id_pedido)
    estados = Pedido.obtener_estados()
    pago = Pago.obtener_por_pedido(id_pedido)
    return render_template(
        "trabajador/pedidos/detalle.html",
        pedido=pedido,
        detalles=detalles,
        estados=estados,
        pago=pago,
    )


@trabajador_bp.route("/pedidos/<int:id_pedido>/estado", methods=["POST"])
def cambiar_estado_pedido(id_pedido):
    """
    Avanza el estado de despacho de un pedido (Confirmado, En camino, Entregado) sin permitir cancelación.

    Parámetros: URL `id_pedido` (int); Form `id_estado` (int) y `next` (str, opcional).
    Retorna: Redirección segura a `next` o a `trabajador.pedidos`.
    """
    from app.utils.validaciones import ruta_segura
    id_estado = request.form.get("id_estado", type=int)
    default_url = url_for("trabajador.pedidos")
    # `ruta_segura` evita que el parámetro oculto `next` redirija fuera del dominio de Beer House
    next_url = ruta_segura(request.form.get("next"), fallback=default_url)

    if not id_estado:
        flash("Estado inválido", "danger")
        return redirect(next_url)

    # El trabajador NO puede cancelar pedidos porque una cancelación puede implicar devolución de dinero real
    # en PayPal (`cancelar_pedido_con_reembolso`) y reversión contable de stock, facultad exclusiva del Admin.
    if id_estado == ESTADO_CANCELADO:
        flash("No tienes permisos para cancelar pedidos. Contacta al administrador.", "warning")
        return redirect(next_url)

    try:
        pedido = Pedido.obtener_por_id(id_pedido)
        if not pedido:
            flash("Pedido no encontrado", "danger")
            return redirect(next_url)

        estados_info = Pedido.obtener_estados()
        nombre_estado = next(
            (e.get("nombre_estado") or e.get("nombre") for e in estados_info if e["id_estado"] == id_estado),
            "Desconocido",
        )

        Pedido.actualizar_estado(id_pedido, id_estado)

        # El fallo en el servidor de correo no debe deshacer el cambio de estado ya guardado en MySQL
        try:
            usuario = Usuario.obtener_por_id(pedido["id_usuario"])
            send_order_status_update_email(
                usuario["email"],
                usuario["nombre"],
                id_pedido,
                nombre_estado,
            )
        except Exception:
            logger.exception("Error al enviar correo de actualización de estado")

        flash("Estado del pedido actualizado", "success")
    except ValueError as e:
        flash(str(e), "danger")
    except Exception as e:
        # NOTA: Falta `logger.exception` aquí y se expone `str(e)` directamente en el mensaje flash.
        flash(f"Error al actualizar el estado: {str(e)}", "danger")

    return redirect(next_url)


# =========================================================
# CLIENTES (SOLO LECTURA)
# =========================================================
@trabajador_bp.route("/clientes")
def clientes():
    """
    Muestra el directorio de usuarios registrados en modo consulta para soporte de entregas.

    Parámetros: Ninguno.
    Retorna: Plantilla `trabajador/clientes.html`.
    """
    # TODO: `Usuario.listar_todos()` devuelve todos los usuarios del sistema (incluyendo administradores
    # y otros trabajadores), no únicamente las cuentas con rol cliente (`id_rol = 1`).
    lista_clientes = Usuario.listar_todos()
    return render_template("trabajador/clientes.html", clientes=lista_clientes)


# =========================================================
# MI CUENTA
# =========================================================
@trabajador_bp.route("/mi-cuenta")
def mi_cuenta():
    """
    Muestra el formulario con los datos personales del trabajador en sesión.

    Parámetros: Ninguno.
    Retorna: Plantilla `trabajador/mi_cuenta.html` o redirección si la sesión no es válida.
    """
    id_usuario = session.get("id_usuario")
    if not id_usuario:
        return redirect(url_for("auth.login"))

    usuario = Usuario.obtener_por_id(id_usuario)
    if not usuario:
        flash("Usuario no encontrado", "danger")
        return redirect(url_for("trabajador.dashboard"))

    return render_template("trabajador/mi_cuenta.html", usuario=usuario)


@trabajador_bp.route("/mi-cuenta/editar", methods=["POST"])
def editar_mi_cuenta():
    """
    Actualiza datos de contacto y opcionalmente la contraseña del propio trabajador.

    Parámetros Form: `nombre`, `apellido`, `telefono`, `email`, `contraseña_actual` y `contraseña_nueva`.
    Retorna: Redirección a `trabajador.mi_cuenta`.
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
        return redirect(url_for("trabajador.mi_cuenta"))

    if len(nombre) < 2 or len(nombre) > 50 or not NOMBRE_REGEX.match(nombre):
        flash("El nombre debe tener entre 2 y 50 caracteres y solo puede contener letras y espacios", "danger")
        return redirect(url_for("trabajador.mi_cuenta"))

    if len(apellido) < 2 or len(apellido) > 50 or not NOMBRE_REGEX.match(apellido):
        flash("El apellido debe tener entre 2 y 50 caracteres y solo puede contener letras y espacios", "danger")
        return redirect(url_for("trabajador.mi_cuenta"))

    if not validar_email(email):
        flash("Ingresa un correo electrónico válido", "danger")
        return redirect(url_for("trabajador.mi_cuenta"))

    if telefono_raw:
        valido_tel, msg_tel, tel_normalizado = validar_telefono_colombiano(telefono_raw)
        if not valido_tel:
            flash(msg_tel, "danger")
            return redirect(url_for("trabajador.mi_cuenta"))
        telefono = tel_normalizado
    else:
        telefono = None

    # Exigimos la contraseña actual antes de cambiarla para proteger la cuenta si dejó el computador desbloqueado
    if contraseña_nueva:
        valido_pass, msg_pass = validar_password(contraseña_nueva)
        if not valido_pass:
            flash(msg_pass, "danger")
            return redirect(url_for("trabajador.mi_cuenta"))

        if not contraseña_actual:
            flash("Debes ingresar tu contraseña actual para cambiarla", "danger")
            return redirect(url_for("trabajador.mi_cuenta"))

        usuario = Usuario.obtener_por_id(id_usuario)
        if not Usuario.verificar_contraseña(contraseña_actual, usuario["password_hash"]):
            flash("La contraseña actual es incorrecta", "danger")
            return redirect(url_for("trabajador.mi_cuenta"))

    try:
        existente = Usuario.obtener_por_email(email)
        if existente and int(existente["id_usuario"]) != int(id_usuario):
            flash("Ese correo electrónico ya está registrado por otro usuario", "danger")
            return redirect(url_for("trabajador.mi_cuenta"))

        # TODO: Al guardar un nuevo `nombre`, no se actualiza `session["nombre"]`, por lo que el saludo en la barra superior conserva el nombre anterior hasta cerrar sesión.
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
            logger.exception("Error al actualizar perfil de trabajador: %s", err)
            flash("No se pudo actualizar el perfil. Intenta de nuevo.", "danger")

    return redirect(url_for("trabajador.mi_cuenta"))


# =========================================================
# REPORTES (SOLO INVENTARIO CRÍTICO)
# =========================================================
@trabajador_bp.route("/reportes")
def reportes():
    """
    Muestra el reporte operativo de reposición (variantes con stock menor o igual al mínimo).

    Parámetros: Ninguno.
    Retorna: Plantilla `trabajador/reportes.html` sin exponer métricas financieras de ventas/compras.
    """
    # A diferencia de `/admin/reportes`, aquí solo se expone faltante de bodega y no ingresos ni márgenes
    inventario_critico = Reporte.inventario_critico()
    return render_template("trabajador/reportes.html", inventario_critico=inventario_critico)
