"""
Módulo de rutas de la cuenta del cliente (`/cuenta`).

Gestiona el panel personal del usuario autenticado: resumen general,
administración de direcciones de envío, gestión de métodos de pago guardados,
consulta del historial y detalle de pedidos, y cancelación de pedidos pendientes
con pago PayPal pendiente.
"""

# Utilidades de Flask para blueprint, renderizado, sesión, peticiones, redirecciones, mensajes y 404
from flask import Blueprint, render_template, session, request, redirect, url_for, flash, abort, current_app
# Modelos de datos relacionados con la cuenta del cliente
from app.models.direccion import Direccion
from app.models.metodo_pago import MetodoPago
from app.models.pedido import Pedido, PedidoDetalle, ESTADO_PENDIENTE, ESTADO_CANCELADO
from app.models.pago import Pago, ESTADO_PAGO_PENDIENTE, ESTADO_PAGO_CANCELADO
# Servicio para expirar/cancelar automáticamente pedidos PayPal impagos vencidos
from app.services.pagos_paypal import cancelar_impagos_vencidos
# Decorador de autenticación obligatoria
from app.utils.decoradores import requiere_login
# Funciones de validación para direcciones y métodos de pago
from app.utils.validaciones import (
    validar_tipo_pago,
    validar_detalle_pago,
    validar_direccion,
)

# Blueprint de cuenta de cliente bajo el prefijo /cuenta
# TODO: Falta implementar en `/cuenta` una ruta para que el cliente edite su perfil o cambie su contraseña
# (esa funcionalidad sí existe para administrador en `/admin/mi-cuenta` y trabajador en `/trabajador/mi-cuenta`).
cuenta_bp = Blueprint("cuenta", __name__, url_prefix="/cuenta")


@cuenta_bp.route("/")
@requiere_login(mensaje="Debes iniciar sesión para acceder a tu cuenta")
def index():
    """
    Muestra el resumen de la cuenta del cliente (direcciones, métodos de pago y pedidos).

    Parámetros: Ninguno (toma `id_usuario` desde `session`).
    Retorna: Plantilla `cuenta/index.html`.
    """
    # Se ejecuta aquí de forma perezosa (sin cron externo) para liberar stock de órdenes PayPal vencidas al entrar
    cancelar_impagos_vencidos()
    id_usuario = session["id_usuario"]
    direcciones = Direccion.listar_por_usuario(id_usuario)
    metodos_pago = MetodoPago.listar_por_usuario(id_usuario)
    pedidos = Pedido.listar_por_usuario(id_usuario)
    return render_template(
        "cuenta/index.html",
        direcciones=direcciones,
        metodos_pago=metodos_pago,
        pedidos=pedidos
    )


# --- DIRECCIONES ---
@cuenta_bp.route("/direcciones")
@requiere_login()
def direcciones():
    """
    Lista todas las direcciones de entrega registradas por el cliente en sesión.

    Parámetros: Ninguno.
    Retorna: Plantilla `cuenta/direcciones.html`.
    """
    id_usuario = session["id_usuario"]
    direcciones = Direccion.listar_por_usuario(id_usuario)
    return render_template("cuenta/direcciones.html", direcciones=direcciones)


@cuenta_bp.route("/direcciones/nueva", methods=["GET", "POST"])
@requiere_login()
def nueva_direccion():
    """
    Registra una nueva dirección de envío para el cliente autenticado.

    Parámetros Form (en POST): `alias`, `linea_direccion`, `ciudad`, `departamento`, `codigo_postal`, `es_principal`.
    Retorna: Plantilla `cuenta/nueva_direccion.html` (GET o error) o redirección a `cuenta.direcciones`.
    """
    if request.method == "POST":
        id_usuario = session["id_usuario"]
        alias = request.form.get("alias", "").strip() or None
        linea_direccion = request.form.get("linea_direccion", "").strip()
        ciudad = request.form.get("ciudad", "").strip()
        departamento = request.form.get("departamento", "").strip() or None
        codigo_postal = request.form.get("codigo_postal", "").strip() or None
        es_principal = 1 if request.form.get("es_principal") else 0

        dir_ok, dir_err = validar_direccion(
            linea_direccion=linea_direccion,
            ciudad=ciudad,
            departamento=departamento,
            codigo_postal=codigo_postal,
            alias=alias,
        )
        if not dir_ok:
            flash(dir_err, "danger")
            return render_template("cuenta/nueva_direccion.html")

        Direccion.crear(
            id_usuario=id_usuario,
            linea_direccion=linea_direccion,
            ciudad=ciudad,
            departamento=departamento,
            codigo_postal=codigo_postal,
            alias=alias,
            es_principal=es_principal
        )
        flash("Dirección guardada correctamente", "success")
        return redirect(url_for("cuenta.direcciones"))

    return render_template("cuenta/nueva_direccion.html")


@cuenta_bp.route("/direcciones/eliminar", methods=["POST"])
@requiere_login()
def eliminar_direccion():
    """
    Elimina una dirección guardada si pertenece al usuario y no está vinculada a pedidos históricos.

    Parámetros Form: `id_direccion` (int).
    Retorna: Redirección a `cuenta.direcciones` con mensaje flash.
    """
    id_usuario = session["id_usuario"]
    id_direccion = request.form.get("id_direccion", type=int)

    if id_direccion is None:
        flash("No se recibió la dirección a eliminar. Intenta de nuevo.", "danger")
        return redirect(url_for("cuenta.direcciones"))

    # Validamos pertenencia para evitar que un usuario borre direcciones ajenas cambiando el ID en el HTML (anti-IDOR)
    direccion = Direccion.obtener_por_id(id_direccion)
    if not direccion or direccion["id_usuario"] != id_usuario:
        flash("No se encontró la dirección o no te pertenece.", "warning")
        return redirect(url_for("cuenta.direcciones"))

    # No se borran direcciones ligadas a pedidos previos porque rompería la llave foránea y el historial de entrega
    if Direccion.esta_en_uso(id_direccion):
        flash(
            "Esta dirección ya está asociada a un pedido y no se puede eliminar. Puedes agregar una nueva dirección y marcarla como principal.",
            "warning",
        )
        return redirect(url_for("cuenta.direcciones"))

    try:
        eliminado = Direccion.eliminar(id_direccion, id_usuario)
        if eliminado:
            flash("Dirección eliminada correctamente", "info")
        else:
            flash("No se encontró la dirección o no te pertenece.", "warning")
    except Exception:
        current_app.logger.exception("Error al eliminar dirección %s", id_direccion)
        flash("No se pudo eliminar la dirección. Intenta de nuevo.", "danger")

    return redirect(url_for("cuenta.direcciones"))


# --- MÉTODOS DE PAGO ---
@cuenta_bp.route("/metodos-pago")
@requiere_login()
def metodos_pago():
    """
    Lista los métodos de pago guardados por el cliente autenticado.

    Parámetros: Ninguno.
    Retorna: Plantilla `cuenta/metodos_pago.html`.
    """
    id_usuario = session["id_usuario"]
    metodos = MetodoPago.listar_por_usuario(id_usuario)
    return render_template("cuenta/metodos_pago.html", metodos_pago=metodos)


@cuenta_bp.route("/metodos-pago/nuevo", methods=["GET", "POST"])
@requiere_login()
def nuevo_metodo_pago():
    """
    Guarda un nuevo método de pago preferido en la cuenta del cliente.

    Parámetros Form (en POST): `tipo` (str), `detalle` (str, opcional) y `es_predeterminado` (checkbox).
    Retorna: Plantilla `cuenta/nuevo_metodo_pago.html` (GET o error) o redirección a `cuenta.metodos_pago`.
    """
    if request.method == "POST":
        id_usuario = session["id_usuario"]
        tipo = request.form.get("tipo", "").strip()
        detalle = request.form.get("detalle", "").strip() or None
        es_predeterminado = 1 if request.form.get("es_predeterminado") else 0

        # NOTA: Aquí se valida con `validar_tipo_pago` (acepta tipos adicionales como Tarjeta/Transferencia),
        # mientras que `/carrito/checkout` filtra con `TIPOS_PAGO_CHECKOUT` (solo Efectivo contra entrega y PayPal),
        # por lo que un método guardado aquí puede no aparecer disponible al momento de pagar.
        tipo_ok, tipo_err = validar_tipo_pago(tipo)
        if not tipo_ok:
            flash(tipo_err, "danger")
            return render_template("cuenta/nuevo_metodo_pago.html")

        det_ok, det_err = validar_detalle_pago(detalle)
        if not det_ok:
            flash(det_err, "danger")
            return render_template("cuenta/nuevo_metodo_pago.html")

        MetodoPago.crear(
            id_usuario=id_usuario,
            tipo=tipo,
            detalle=detalle,
            es_predeterminado=es_predeterminado
        )
        flash("Método de pago guardado correctamente", "success")
        return redirect(url_for("cuenta.metodos_pago"))

    return render_template("cuenta/nuevo_metodo_pago.html")


@cuenta_bp.route("/metodos-pago/eliminar", methods=["POST"])
@requiere_login()
def eliminar_metodo_pago():
    """
    Elimina un método de pago del cliente si no ha sido utilizado en pedidos anteriores.

    Parámetros Form: `id_metodo_pago` (int).
    Retorna: Redirección a `cuenta.metodos_pago`.
    """
    id_usuario = session["id_usuario"]
    id_metodo = request.form.get("id_metodo_pago", type=int)

    if id_metodo is None:
        flash("No se recibió el método de pago a eliminar. Intenta de nuevo.", "danger")
        return redirect(url_for("cuenta.metodos_pago"))

    metodo = MetodoPago.obtener_por_id(id_metodo)
    if not metodo or metodo["id_usuario"] != id_usuario:
        flash("No se encontró el método de pago o no te pertenece.", "warning")
        return redirect(url_for("cuenta.metodos_pago"))

    # Igual que en direcciones, se preserva la integridad referencial de facturas/pedidos históricos
    if MetodoPago.esta_en_uso(id_metodo):
        flash(
            "Este método de pago ya está asociado a un pedido y no se puede eliminar. Puedes agregar otro método y dejarlo como predeterminado.",
            "warning",
        )
        return redirect(url_for("cuenta.metodos_pago"))

    try:
        eliminado = MetodoPago.eliminar(id_metodo, id_usuario)
        if eliminado:
            flash("Método de pago eliminado correctamente", "info")
        else:
            flash("No se encontró el método de pago o no te pertenece.", "warning")
    except Exception:
        current_app.logger.exception("Error al eliminar método de pago %s", id_metodo)
        flash("No se pudo eliminar el método de pago. Intenta de nuevo.", "danger")

    return redirect(url_for("cuenta.metodos_pago"))


# --- PEDIDOS ---
@cuenta_bp.route("/pedidos")
@requiere_login()
def pedidos():
    """
    Lista el historial de pedidos del cliente autenticado.

    Parámetros: Ninguno.
    Retorna: Plantilla `cuenta/pedidos.html`.
    """
    cancelar_impagos_vencidos()
    id_usuario = session["id_usuario"]
    pedidos = Pedido.listar_por_usuario(id_usuario)
    return render_template("cuenta/pedidos.html", pedidos=pedidos)


@cuenta_bp.route("/pedidos/<int:id_pedido>")
@requiere_login()
def detalle_pedido(id_pedido):
    """
    Muestra los productos comprados, dirección y estado de pago de un pedido propio.

    Parámetros: URL `id_pedido` (int).
    Retorna: Plantilla `cuenta/detalle_pedido.html` o HTTP 404 si no existe o pertenece a otro usuario.
    """
    id_usuario = session["id_usuario"]
    pedido = Pedido.obtener_por_id(id_pedido)

    # Responde 404 en vez de 403 para ocultar la existencia de pedidos de otros clientes
    if not pedido or int(pedido["id_usuario"]) != int(id_usuario):
        abort(404)

    detalles = PedidoDetalle.listar_por_pedido(id_pedido)
    pago = Pago.obtener_por_pedido(id_pedido)
    return render_template(
        "cuenta/detalle_pedido.html",
        pedido=pedido,
        detalles=detalles,
        pago=pago,
    )


@cuenta_bp.route("/pedidos/<int:id_pedido>/cancelar", methods=["POST"])
@requiere_login()
def cancelar_pedido(id_pedido):
    """
    Permite al cliente cancelar su pedido pendiente cuando aún no ha completado el pago en PayPal.

    Parámetros: URL `id_pedido` (int).
    Retorna: Redirección a `cuenta.detalle_pedido` devolviendo el stock reservado al inventario.
    """
    id_usuario = session["id_usuario"]
    pedido = Pedido.obtener_por_id(id_pedido)

    if not pedido or int(pedido["id_usuario"]) != int(id_usuario):
        abort(404)

    pago = Pago.obtener_por_pedido(id_pedido)

    # El cliente no puede autogestionar reembolsos de PayPal ya cobrados (eso requiere al Admin);
    # NOTA: Como los pedidos "Efectivo contra entrega" no crean fila en la tabla `pagos` (`pago` es `None`),
    # la condición `not pago` impide que el cliente cancele por su cuenta un pedido contra entrega aún pendiente.
    if int(pedido["id_estado"]) != ESTADO_PENDIENTE or not pago or pago.get("estado") != ESTADO_PAGO_PENDIENTE:
        flash("Solo puedes cancelar pedidos pendientes que tengan un pago pendiente.", "warning")
        return redirect(url_for("cuenta.detalle_pedido", id_pedido=id_pedido))

    try:
        Pedido.actualizar_estado(id_pedido, ESTADO_CANCELADO)
        Pago.marcar(id_pedido, ESTADO_PAGO_CANCELADO)
        flash("Tu pedido ha sido cancelado exitosamente y el stock ha sido liberado.", "info")
    except Exception as e:
        # NOTA: Exponer `e` directamente en `flash` puede mostrar detalles técnicos internos al cliente.
        flash(f"No se pudo cancelar el pedido: {e}", "danger")

    return redirect(url_for("cuenta.detalle_pedido", id_pedido=id_pedido))
