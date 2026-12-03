"""
Rutas de Pagos con PayPal - Integración Sandbox / Live.

Maneja la vista de pago (`/pagos/paypal/<id_pedido>`), la creación de órdenes en
la API Orders v2 de PayPal, la captura de la transacción autorizada, el retorno
y la cancelación desde la pasarela externa.
"""

# Módulos estándar para variables de entorno y logging
import os
import logging
# Utilidades de Flask para blueprint, errores, mensajes, JSON, redirecciones, vistas y sesión
from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

# Configuración global y modelos/constantes de pagos y pedidos
from config import Config
from app.models.pago import (
    ESTADO_PAGO_CANCELADO,
    ESTADO_PAGO_COMPLETADO,
    ESTADO_PAGO_REEMBOLSADO,
    Pago,
)
from app.models.pedido import (
    ESTADO_CANCELADO,
    ESTADO_CONFIRMADO,
    Pedido,
    PedidoDetalle,
)
# Servicios de negocio para el ciclo de vida de pagos PayPal
from app.services.pagos_paypal import (
    cancelar_impagos_vencidos,
    capturar_pago,
    iniciar_pago,
)
# Decorador de sesión, servicio de correo y cliente PayPal
from app.utils.decoradores import requiere_login
from app.utils.email_service import enviar_confirmacion_pedido_por_id
from app.utils.paypal_client import PayPalError, paypal_configurado

# Logger del módulo de pagos
logger = logging.getLogger(__name__)

# Blueprint de pagos bajo el prefijo /pagos
pagos_bp = Blueprint("pagos", __name__, url_prefix="/pagos")


def _obtener_base_url():
    """
    Obtiene el dominio base configurado para construir URLs absolutas tras volver de PayPal.

    Parámetros: Ninguno (lee variable de entorno `BASE_URL` o `Config.BASE_URL`).
    Retorna: `str` con la URL base sin `/` al final (por defecto `http://localhost:5000`).
    """
    # NOTA: Si `BASE_URL` difiere del host real donde abrió sesión el usuario (ej. `127.0.0.1` vs `localhost`),
    # redirigir a `BASE_URL` cambiará de origen y el navegador no enviará la cookie de sesión de Flask.
    base = os.getenv("BASE_URL") or getattr(Config, "BASE_URL", None) or "http://localhost:5000"
    return str(base).strip().rstrip("/")


@pagos_bp.route("/paypal/<int:id_pedido>", methods=["GET"])
@requiere_login(mensaje="Inicia sesión para realizar el pago")
def paypal_checkout(id_pedido):
    """
    Muestra la pantalla de pago con los botones oficiales de PayPal para un pedido reservado.

    Parámetros: URL `id_pedido` (int) del pedido perteneciente al usuario en sesión.
    Retorna: Plantilla `pagos/paypal.html`, redirección si ya se pagó/canceló, o HTTP 404 si es ajeno.
    """
    # Limpiamos antes cualquier pedido vencido para no permitir pagar una orden cuyo tiempo de reserva expiró
    cancelar_impagos_vencidos()

    id_usuario = session.get("id_usuario")
    pedido = Pedido.obtener_por_id(id_pedido)

    # Se devuelve 404 (y no 403) para no revelar a terceros si un ID de pedido existe o no (anti-IDOR)
    if not pedido or int(pedido["id_usuario"]) != int(id_usuario):
        abort(404)

    pago = Pago.obtener_por_pedido(id_pedido)

    # Evita cobros duplicados si el usuario recarga la pestaña después de haber pagado
    if int(pedido["id_estado"]) == ESTADO_CONFIRMADO or (
        pago and pago.get("estado") == ESTADO_PAGO_COMPLETADO
    ):
        return redirect(url_for("carrito.confirmacion", id_pedido=id_pedido))

    if int(pedido["id_estado"]) == ESTADO_CANCELADO or (
        pago and pago.get("estado") in (ESTADO_PAGO_CANCELADO, ESTADO_PAGO_REEMBOLSADO)
    ):
        flash(
            "Este pedido fue cancelado o el tiempo para realizar el pago ha expirado.",
            "warning",
        )
        return redirect(url_for("productos.catalogo"))

    detalles = PedidoDetalle.listar_por_pedido(id_pedido)
    paypal_activo = paypal_configurado()

    # PayPal no opera en pesos colombianos (COP), así que mostramos y cobramos el equivalente en USD
    from app.utils.moneda import cop_a_usd, obtener_tasa_cop_usd
    try:
        tasa_actual = obtener_tasa_cop_usd()
    except ValueError:
        tasa_actual = None

    # Se respeta la tasa congelada al crear el pedido para que el monto en USD no cambie a mitad del pago
    tasa_usada = (pago.get("tasa_cop_usd") if pago and pago.get("tasa_cop_usd") else tasa_actual)
    monto_usd = None
    if tasa_usada:
        try:
            monto_usd = cop_a_usd(pedido["total"], tasa_usada)
        except Exception:
            monto_usd = None

    return render_template(
        "pagos/paypal.html",
        pedido=pedido,
        detalles=detalles,
        pago=pago,
        paypal_client_id=Config.PAYPAL_CLIENT_ID,
        paypal_currency=Config.PAYPAL_CURRENCY,
        paypal_activo=paypal_activo,
        tasa_cop_usd=tasa_usada,
        monto_usd=monto_usd,
    )


@pagos_bp.route("/paypal/<int:id_pedido>/crear", methods=["POST"])
@requiere_login()
def crear_orden(id_pedido):
    """
    Crea la orden de cobro en PayPal Orders v2 cuando el cliente abre el popup de pago.

    Parámetros: URL `id_pedido` (int); llamada vía `fetch` desde el JS SDK de PayPal.
    Retorna: JSON `{"id": order_id}` (200) o JSON `{"error": ...}` (400/500/502).
    """
    id_usuario = session.get("id_usuario")
    try:
        # El monto se calcula en el servidor desde la BD para que nadie pueda alterarlo en el navegador
        order_id = iniciar_pago(id_usuario, id_pedido)
        return jsonify({"id": order_id}), 200
    except ValueError as e:
        logger.warning("Error de validación al crear orden para pedido %s: %s", id_pedido, e)
        return jsonify({"error": str(e)}), 400
    except PayPalError as e:
        logger.exception("Error de PayPal al crear orden para pedido %s: %s", id_pedido, e)
        # Diferenciamos error de datos (4xx -> 400) de caída/fallo en servidores de PayPal (502 Bad Gateway)
        status_code = 400 if e.status_code and 400 <= e.status_code < 500 else 502
        return jsonify({"error": e.mensaje or "Error de comunicación con PayPal"}), status_code
    except Exception:
        logger.exception("Error no controlado al iniciar pago para pedido %s", id_pedido)
        return jsonify({"error": "No se pudo iniciar el pago con PayPal"}), 500


@pagos_bp.route("/paypal/<int:id_pedido>/capturar", methods=["POST"])
@requiere_login()
def capturar_orden(id_pedido):
    """
    Ejecuta el cobro definitivo (capture) tras la aprobación del comprador en el popup de PayPal.

    Parámetros:
      - URL `id_pedido` (int).
      - Body JSON `{"orderID": "..."}` (también acepta `"order_id"`).
    Retorna: JSON con `ok` y `redirect` (200), `reintentar: True` si la tarjeta fue rechazada (422), o error (400/500/502).
    """
    id_usuario = session.get("id_usuario")
    data = request.get_json(silent=True) or {}
    order_id = data.get("orderID") or data.get("order_id")

    if not order_id:
        return jsonify({"ok": False, "error": "orderID es requerido"}), 400

    try:
        resultado = capturar_pago(id_usuario, id_pedido, order_id)

        # HTTP 422 permite al frontend reiniciar el popup de PayPal para elegir otra tarjeta sin perder el pedido
        if resultado.get("reintentar"):
            return jsonify({
                "ok": False,
                "reintentar": True,
                "codigo": resultado.get("codigo"),
                "error": resultado.get("mensaje") or "Medio de pago rechazado por PayPal. Puedes reintentar con otra tarjeta.",
            }), 422

        # En PayPal el correo de confirmación se envía recién aquí porque antes el pedido aún no estaba pagado
        enviar_confirmacion_pedido_por_id(id_pedido, id_usuario)
        redirect_url = f"{_obtener_base_url()}{url_for('carrito.confirmacion', id_pedido=id_pedido)}"
        return jsonify({
            "ok": True,
            "reintentar": False,
            "redirect": redirect_url,
        }), 200
    except ValueError as e:
        logger.warning("Error de validación al capturar pago para pedido %s: %s", id_pedido, e)
        return jsonify({"ok": False, "error": str(e)}), 400
    except PayPalError as e:
        logger.exception("Error de PayPal al capturar orden %s: %s", order_id, e)
        status_code = 400 if e.status_code and 400 <= e.status_code < 500 else 502
        return jsonify({"ok": False, "error": e.mensaje or "Error al procesar la captura con PayPal"}), status_code
    except Exception:
        logger.exception("Error no controlado al capturar pago para pedido %s", id_pedido)
        return jsonify({"ok": False, "error": "No se pudo completar el pago con PayPal"}), 500


@pagos_bp.route("/paypal/<int:id_pedido>/retorno", methods=["GET"])
@requiere_login()
def paypal_retorno(id_pedido):
    """
    Procesa el retorno por redirección completa cuando PayPal no usa popup sino ventana completa.

    Parámetros: URL `id_pedido` (int) y query param `token` (ID de la orden en PayPal).
    Retorna: Redirección a la confirmación del pedido si captura el pago, o de vuelta a `paypal_checkout`.
    """
    base_url = _obtener_base_url()
    token_orden = (request.args.get("token") or "").strip()
    id_usuario = session.get("id_usuario")

    if token_orden and id_usuario:
        try:
            resultado = capturar_pago(id_usuario, id_pedido, token_orden)
            if not resultado.get("reintentar"):
                enviar_confirmacion_pedido_por_id(id_pedido, id_usuario)
                return redirect(f"{base_url}{url_for('carrito.confirmacion', id_pedido=id_pedido)}")
            # NOTA: Si `resultado.get("reintentar")` es True (medio rechazado), redirige abajo sin mensaje `flash` explicando el rechazo.
        except Exception as e:
            logger.warning("Error al procesar retorno de PayPal para pedido %s: %s", id_pedido, e)
            flash("No se pudo confirmar automáticamente el pago. Intenta nuevamente.", "warning")

    return redirect(f"{base_url}{url_for('pagos.paypal_checkout', id_pedido=id_pedido)}")


@pagos_bp.route("/paypal/<int:id_pedido>/cancelado", methods=["GET"])
@requiere_login()
def paypal_cancelado(id_pedido):
    """
    Recibe al comprador cuando cierra o cancela voluntariamente la ventana de PayPal.

    Parámetros: URL `id_pedido` (int).
    Retorna: Redirección a `pagos.paypal_checkout` manteniendo la reserva temporal del pedido.
    """
    # No se cancela el pedido en BD aquí para darle oportunidad al cliente de volver a intentar el pago
    base_url = _obtener_base_url()
    flash("Cancelaste el proceso de pago en PayPal. Tu pedido sigue reservado.", "warning")
    return redirect(f"{base_url}{url_for('pagos.paypal_checkout', id_pedido=id_pedido)}")
