"""
Verificación de mayoría de edad (18+) para visitantes.

Módulo encargado de gestionar el filtro legal de edad antes de permitir la
navegación por el catálogo de bebidas alcohólicas.

Rutas:
  GET/POST /verificar-edad    Pantalla de confirmación de edad
  GET      /acceso-restringido  Página para quien indica ser menor de edad

La confirmación se guarda en la cookie `mayor_edad`. El @app.before_request que
obliga a pasar por esta pantalla está en create_app (app/__init__.py).
"""

# Blueprint y utilidades de Flask para renderizado, peticiones HTTP, redirecciones y configuración
from flask import Blueprint, render_template, request, redirect, url_for, current_app
# Constante de edad mínima permitida y validador de URLs internas seguras (evita Open Redirect)
from app.utils.validaciones import EDAD_MINIMA, ruta_segura

# Definición del blueprint de verificación de edad (sin prefijo URL)
edad_bp = Blueprint("edad", __name__)

# Nombre de la cookie que indica que el visitante confirmó ser mayor de edad
COOKIE_MAYOR_EDAD = "mayor_edad"
# Duración de la cookie en segundos: 30 días * 24 horas * 60 minutos * 60 segundos
DURACION_COOKIE_MAYOR_EDAD = 30 * 24 * 60 * 60


def marcar_mayor_edad(respuesta):
    """
    Adjunta la cookie de confirmación de mayoría de edad (18+) a una respuesta HTTP.

    Parámetros: `respuesta` (flask.Response) respuesta de redirección o vista.
    Retorna: El mismo `flask.Response` con la cookie `mayor_edad=1` por 30 días.
    """
    # Se usa cookie (y no `session`) para recordar la confirmación 30 días en visitantes sin cuenta;
    # NOTA: La cookie guarda "1" sin firma criptográfica (es declarativa para navegación), mientras que
    # para comprar se exige cuenta registrada donde sí se valida `fecha_nacimiento` en servidor.
    respuesta.set_cookie(
        COOKIE_MAYOR_EDAD,
        "1",
        max_age=DURACION_COOKIE_MAYOR_EDAD,
        httponly=True,
        samesite="Lax",
        secure=current_app.config.get("SESSION_COOKIE_SECURE", False),
    )
    return respuesta


@edad_bp.route("/verificar-edad", methods=["GET", "POST"])
def verificar_edad():
    """
    Muestra y procesa el filtro legal de mayoría de edad (Ley 124 de 1994 en Colombia).

    Parámetros:
      - Query/Form `next` (str, opcional): ruta interna a la que iba el visitante.
      - Form `respuesta` (str, en POST): `"mayor"` o `"menor"`.
    Retorna: Plantilla `edad/verificar_edad.html` (GET) o redirección al destino / restricción (POST).
    """
    if request.method == "POST":
        # `ruta_segura` impide ataques Open Redirect si alguien altera `next` con un dominio externo
        destino = ruta_segura(request.form.get("next") or request.args.get("next"))
        eleccion = request.form.get("respuesta")

        if eleccion == "mayor":
            return marcar_mayor_edad(redirect(destino))

        if eleccion == "menor":
            return redirect(url_for("edad.acceso_restringido"))

        # Si el POST llega vacío o manipulado, recarga el filtro conservando la ruta original `next`
        return redirect(url_for("edad.verificar_edad", next=destino))

    destino = ruta_segura(request.args.get("next"))
    return render_template(
        "edad/verificar_edad.html",
        destino=destino,
        edad_minima=EDAD_MINIMA,
    )


@edad_bp.route("/acceso-restringido")
def acceso_restringido():
    """
    Muestra aviso legal bloqueando la entrada cuando el visitante declara ser menor de 18 años.

    Parámetros: Ninguno.
    Retorna: Plantilla `edad/acceso_restringido.html` sin asignar cookie de mayoría de edad.
    """
    return render_template("edad/acceso_restringido.html", edad_minima=EDAD_MINIMA)
