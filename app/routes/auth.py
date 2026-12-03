"""
Módulo de autenticación de usuarios (login, registro y cierre de sesión).

Gestiona el acceso al sistema mediante sesiones de Flask, validación de
credenciales con hash seguro (Werkzeug), protección contra fuerza bruta
(límite de intentos por IP y correo), registro de clientes mayores de edad,
envío de correo de bienvenida y redirección según el rol asignado.
"""

# Módulos estándar para logging de errores y cálculo de tiempos de bloqueo
import logging
import math
# Utilidades de Flask para blueprint, plantillas, peticiones HTTP, redirecciones, sesión y mensajes flash
from flask import Blueprint, render_template, request, redirect, url_for, session, flash
# Funciones de Werkzeug para hashing y verificación segura de contraseñas
from werkzeug.security import generate_password_hash, check_password_hash
# Modelo de usuario para consultas y creación en base de datos
from app.models.usuario import Usuario
# Validadores de formato, contraseñas, fecha de nacimiento (18+), nombres y teléfono colombiano
from app.utils.validaciones import (
    validar_email, validar_password, MIN_PASSWORD_LENGTH,
    validar_fecha_nacimiento, fecha_maxima_nacimiento,
    NOMBRE_REGEX, validar_telefono_colombiano
)
# Servicio de envío de correo electrónico de bienvenida
from app.utils.email_service import send_welcome_email
# Control de intentos fallidos de inicio de sesión (anti-fuerza bruta)
from app.utils.login_attempts import check_login_attempt, record_failed_attempt, reset_login_attempts, get_remaining_time
# Función auxiliar para establecer la cookie de mayoría de edad tras registrarse
from app.routes.edad import marcar_mayor_edad

# Logger del módulo de autenticación
logger = logging.getLogger(__name__)

# IDs de roles definidos en la base de datos
# NOTA: Estas constantes duplican las de `app.utils.decoradores`; conviene importarlas de un solo lugar.
# Permisos por rol: Cliente (1) compra, Admin (2) control total, Trabajador (4) operación de pedidos y stock.
ID_ROL_CLIENTE = 1
ID_ROL_ADMIN = 2
ID_ROL_TRABAJADOR = 4

# Blueprint de autenticación bajo el prefijo /auth
auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """
    Autentica usuarios y crea su sesión según el rol asignado.

    Parámetros Form (en POST): `email` (str) y `password` (str).
    Retorna: Plantilla `auth/login.html` (GET o fallo) o redirección al panel del rol (POST exitoso).
    """
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        # Gracias a ProxyFix en `create_app()`, `remote_addr` trae la IP real del cliente y no la del proxy de Render
        ip = request.remote_addr

        # Validamos formato antes de consultar BD para descartar entradas malformadas sin gastar conexiones
        if not validar_email(email):
            flash("Ingresa un correo electrónico válido", "danger")
            return render_template("auth/login.html")

        # Bloqueo temporal por par (IP, correo) para frenar ataques de fuerza bruta sobre una cuenta
        if not check_login_attempt(ip, email):
            remaining_time = get_remaining_time(ip, email)
            if remaining_time < 60:
                tiempo_texto = "menos de 1 minuto"
            else:
                minutos = math.ceil(remaining_time / 60)
                tiempo_texto = f"{minutos} minuto" if minutos == 1 else f"{minutos} minutos"
            flash(f"Demasiados intentos. Intenta de nuevo en {tiempo_texto}.", "danger")
            return render_template("auth/login.html")

        try:
            usuario = Usuario.obtener_por_email(email)
        except Exception as e:
            logger.error("Error al obtener usuario en login: %s", e)
            flash("Error de conexión al servidor. Intenta de nuevo más tarde.", "danger")
            return render_template("auth/login.html")

        # Mensaje único ("Correo o contraseña incorrectos") para no revelar si el correo existe (evita enumeración)
        if usuario and check_password_hash(usuario["password_hash"], password):
            # Las cuentas inactivas no se borran por historial de pedidos, pero se les bloquea el ingreso aquí
            if not usuario.get("activo"):
                flash("Tu cuenta está desactivada. Contacta al administrador.", "danger")
                return render_template("auth/login.html")

            # Se limpia `session` antes de asignar datos para prevenir ataques de fijación de sesión (Session Fixation)
            session.clear()
            session.permanent = True
            session["id_usuario"] = usuario["id_usuario"]
            session["nombre"] = usuario["nombre"]
            session["id_rol"] = usuario["id_rol"]
            reset_login_attempts(ip, email)
            flash("Sesión iniciada correctamente", "success")

            # Cada rol aterriza directamente en su espacio de trabajo principal
            if usuario["id_rol"] == ID_ROL_ADMIN:
                return redirect(url_for("admin.dashboard"))
            elif usuario["id_rol"] == ID_ROL_TRABAJADOR:
                return redirect(url_for("trabajador.dashboard"))
            else:  # Cliente
                return redirect(url_for("productos.catalogo"))

        record_failed_attempt(ip, email)
        flash("Correo o contraseña incorrectos", "danger")

    return render_template("auth/login.html")


def validar_nombre_apellido(valor, campo="nombre"):
    """
    Verifica longitud (2-50), ausencia de espacios extremos y que solo contenga letras/espacios.

    Parámetros: `valor` (str) texto a revisar; `campo` (str) `"nombre"` o `"apellido"`.
    Retorna: Tupla `(es_valido: bool, mensaje_error: str | None)`.
    """
    etiqueta = "El nombre" if campo == "nombre" else "El apellido"
    if not valor or not valor.strip():
        return False, f"{etiqueta} es obligatorio"
    if valor.startswith(" ") or valor.endswith(" "):
        return False, f"{etiqueta} no debe tener espacios al inicio ni al final"
    if len(valor) < 2:
        return False, f"{etiqueta} debe tener al menos 2 caracteres"
    if len(valor) > 50:
        return False, f"{etiqueta} no puede tener más de 50 caracteres"
    if not NOMBRE_REGEX.match(valor):
        return False, f"{etiqueta} solo puede contener letras y espacios"
    return True, None


@auth_bp.route("/registro", methods=["GET", "POST"])
def registro():
    """
    Registra una nueva cuenta de cliente validando mayoría de edad (18+) y contraseña segura.

    Parámetros Form (en POST): `nombre`, `apellido`, `email`, `password`, `telefono` (opcional) y `fecha_nacimiento`.
    Retorna: Plantilla `auth/registro.html` (GET o con errores) o redirección a `auth.login` con cookie 18+.
    """
    # Calcula hoy menos 18 años para limitar el selector `<input type="date">` también en el frontend
    fecha_max = fecha_maxima_nacimiento()

    if request.method == "POST":
        # No aplicamos `.strip()` aún a nombre/apellido para detectar y avisar si escribieron espacios al inicio/final
        nombre_raw = request.form.get("nombre", "")
        apellido_raw = request.form.get("apellido", "")
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        telefono_raw = request.form.get("telefono", "").strip()
        fecha_nacimiento_texto = request.form.get("fecha_nacimiento", "")

        # Acumulamos todos los errores juntos para mostrarlos de una sola vez sin hacer reintentar campo por campo
        errores = {}

        valido_nombre, msg_nombre = validar_nombre_apellido(nombre_raw, "nombre")
        if not valido_nombre:
            errores["nombre"] = msg_nombre

        valido_apellido, msg_apellido = validar_nombre_apellido(apellido_raw, "apellido")
        if not valido_apellido:
            errores["apellido"] = msg_apellido

        if telefono_raw:
            valido_tel, msg_tel, tel_normalizado = validar_telefono_colombiano(telefono_raw)
            if not valido_tel:
                errores["telefono"] = msg_tel
            else:
                telefono = tel_normalizado
        else:
            telefono = None

        if not email:
            errores["email"] = "El correo electrónico es obligatorio"
        elif not validar_email(email):
            errores["email"] = "Ingresa un correo electrónico válido (ej. usuario@dominio.com)"

        # Validación obligatoria en backend por ley colombiana (no basta con el atributo `max` del HTML)
        fecha_valida, mensaje_fecha, fecha_nacimiento = validar_fecha_nacimiento(fecha_nacimiento_texto)
        if not fecha_valida:
            errores["fecha_nacimiento"] = mensaje_fecha

        password_valida, mensaje_password = validar_password(password)
        if not password_valida:
            errores["password"] = mensaje_password

        if errores:
            return render_template(
                "auth/registro.html",
                min_password=MIN_PASSWORD_LENGTH,
                fecha_max=fecha_max,
                form_data=request.form,
                errores=errores
            )

        nombre = nombre_raw.strip()
        apellido = apellido_raw.strip()

        try:
            if Usuario.obtener_por_email(email):
                errores["email"] = "Ese correo ya está registrado"
                return render_template(
                    "auth/registro.html",
                    min_password=MIN_PASSWORD_LENGTH,
                    fecha_max=fecha_max,
                    form_data=request.form,
                    errores=errores
                )

            # Nunca guardamos contraseñas en texto plano; Werkzeug aplica PBKDF2/scrypt con sal aleatoria
            password_hash = generate_password_hash(password)
            Usuario.crear(nombre, apellido, email, password_hash, telefono, fecha_nacimiento=fecha_nacimiento)
        except Exception as err:
            # Captura condición de carrera (código 1062 Duplicate entry) si dos registros usan el mismo email a la vez
            logger.exception("Error al registrar usuario: %s", err)
            err_str = str(err).lower()
            if "duplicate" in err_str or "1062" in err_str:
                errores["email"] = "Ese correo electrónico ya se encuentra registrado"
            elif "connect" in err_str or "2003" in err_str or "access denied" in err_str:
                flash("No fue posible conectar con la base de datos para registrar la cuenta. Verifica que el servidor de base de datos esté activo.", "danger")
            else:
                flash("Ocurrió un error al procesar el registro. Intenta nuevamente.", "danger")
            return render_template(
                "auth/registro.html",
                min_password=MIN_PASSWORD_LENGTH,
                fecha_max=fecha_max,
                form_data=request.form,
                errores=errores
            )

        # El fallo del servidor de correo no debe revertir una cuenta que ya quedó creada en MySQL
        try:
            send_welcome_email(email, nombre)
        except Exception:
            logger.exception("Error al enviar correo de bienvenida")

        flash("Cuenta creada, ya puedes iniciar sesión", "success")
        # Como ya comprobó ser mayor de 18 con su fecha de nacimiento, marcamos la cookie para no pedirla otra vez
        return marcar_mayor_edad(redirect(url_for("auth.login")))

    return render_template("auth/registro.html", min_password=MIN_PASSWORD_LENGTH, fecha_max=fecha_max)


# TODO: Cambiar `/logout` a método `POST` con token CSRF para impedir cierres de sesión forzados desde enlaces externos o etiquetas `<img>`.
@auth_bp.route("/logout")
def logout():
    """
    Cierra la sesión activa del usuario borrando sus datos de sesión.

    Parámetros: Ninguno.
    Retorna: Redirección al formulario `auth.login`.
    """
    session.clear()
    return redirect(url_for("auth.login"))
