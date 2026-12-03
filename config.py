"""
Configuración de la Aplicación Beer House
Maneja todas las variables de configuración y credenciales mediante variables de entorno.
"""

import os
import logging
from datetime import timedelta
from urllib.parse import urlparse, unquote
from dotenv import load_dotenv

# Cargar variables de entorno desde archivo .env (en local)
load_dotenv()

# Configurar logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def resolver_paypal_mode(modo=None):
    """
    Normaliza el modo de PayPal para evitar errores por mayúsculas o espacios.

    Parámetros:
        modo (str | None): Modo recibido manualmente; si es None, lee PAYPAL_MODE.
    Retorna:
        str: 'live' solo si se indicó explícitamente, o 'sandbox' para pruebas.
    """
    valor = modo if modo is not None else os.environ.get("PAYPAL_MODE", "sandbox")
    return "live" if str(valor or "").strip().lower() == "live" else "sandbox"


def resolver_paypal_api_base(modo=None, api_base=None):
    """
    Devuelve la URL base de la API de PayPal según PAYPAL_MODE,
    permitiendo sobreescribirla explícitamente con PAYPAL_API_BASE.

    Parámetros:
        modo (str | None): 'live' o 'sandbox'.
        api_base (str | None): URL personalizada opcional.
    Retorna:
        str: URL base de PayPal (sin barra final).
    """
    override = api_base if api_base is not None else os.environ.get("PAYPAL_API_BASE", "")
    if override and str(override).strip():
        return str(override).strip().rstrip("/")
    modo_efectivo = resolver_paypal_mode(modo)
    if modo_efectivo == "live":
        return "https://api-m.paypal.com"
    return "https://api-m.sandbox.paypal.com"


def resolver_db_config():
    """
    Resuelve la configuración de base de datos (TiDB Cloud / MySQL) desde variables de entorno:
      1. DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME (estándar principal)
      2. DATABASE_URL o MYSQL_URL (opcional)
      3. Respaldo compatible con DATABASE_* / MYSQL*

    Retorna:
        dict: Diccionario con host, port, user, password y database.
    """
    def env(*nombres, default=""):
        """Busca la primera variable de entorno que tenga valor."""
        for n in nombres:
            v = os.environ.get(n)
            if v not in (None, ""):
                return v
        return default

    # NOTA: Algunos servicios en la nube (como Railway o Render) entregan todo en una sola URL.
    # Si no se definieron variables DB_* directas pero sí DATABASE_URL, la desarmamos aquí.
    if not os.environ.get("DB_HOST"):
        url = os.environ.get("DATABASE_URL") or os.environ.get("MYSQL_URL")
        if url and url.startswith(("mysql://", "mysql+mysqlconnector://", "mysql+pymysql://")):
            p = urlparse(url)
            return {
                "host": p.hostname or "",
                "port": int(p.port or 4000),
                "user": unquote(p.username or ""),
                "password": unquote(p.password or ""),
                "database": (p.path or "/").lstrip("/"),
            }

    port_raw = env("DB_PORT", "DATABASE_PORT", "MYSQLPORT", default="3306")
    try:
        port = int(str(port_raw).strip())
    except (TypeError, ValueError):
        port = 3306

    return {
        "host": env("DB_HOST", "DATABASE_HOST", "MYSQLHOST", default="localhost"),
        "port": port,
        "user": env("DB_USER", "DATABASE_USER", "MYSQLUSER", default="root"),
        "password": env("DB_PASSWORD", "DATABASE_PASSWORD", "MYSQLPASSWORD", default=""),
        "database": env("DB_NAME", "DATABASE_NAME", "MYSQLDATABASE", default="beerhouse_db"),
    }


def _resolver_entero(nombre_env, default):
    """
    Lee una variable de entorno y la convierte a entero positivo.

    Parámetros:
        nombre_env (str): Nombre de la variable de entorno.
        default (int): Valor por defecto si no existe o no es válida.
    Retorna:
        int: Número entero positivo.
    """
    valor = os.environ.get(nombre_env, str(default))
    try:
        num = int(str(valor).strip())
        return num if num > 0 else default
    except (TypeError, ValueError):
        return default


def _obtener_secret_key():
    """
    Obtiene SECRET_KEY obligatoriamente desde os.environ['SECRET_KEY'],
    sin valor por defecto ni generación aleatoria, fallando con mensaje claro si falta.
    """
    try:
        clave = os.environ["SECRET_KEY"].strip()
    except KeyError as exc:
        raise RuntimeError(
            "La variable de entorno obligatoria 'SECRET_KEY' no está definida. "
            "Configúrala en tu archivo .env (desarrollo) o en el panel Environment de Render (producción)."
        ) from exc
    if not clave:
        raise RuntimeError(
            "La variable de entorno 'SECRET_KEY' está vacía. "
            "Define una clave secreta segura en .env o en el panel Environment de Render."
        )
    return clave


class Config:
    """Clase de configuración principal de la aplicación Flask."""

    # Entorno de ejecución ('production' activa cookies seguras HTTPS)
    APP_ENV = (os.environ.get("APP_ENV") or os.environ.get("FLASK_ENV") or "development").strip().lower()
    IS_PRODUCTION = APP_ENV == "production"

    # Clave secreta obligatoria para sesiones y CSRF (nunca aleatoria al importar)
    SECRET_KEY = _obtener_secret_key()

    # URL base de la aplicación (en local: http://localhost:5000, en Render: https://tu-app.onrender.com)
    BASE_URL = (os.environ.get("BASE_URL") or "http://localhost:5000").strip().rstrip("/")

    # Flask-WTF CSRF Configuration
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = None
    WTF_CSRF_SSL_STRICT = False
    TEMPLATES_AUTO_RELOAD = not IS_PRODUCTION

    # Session Configuration
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_PRODUCTION
    PERMANENT_SESSION_LIFETIME = timedelta(hours=2)

    # Database Configuration (TiDB Cloud / MySQL)
    _DB = resolver_db_config()
    DB_HOST = _DB["host"]
    DB_PORT = _DB["port"]
    DB_USER = _DB["user"]
    DB_PASSWORD = _DB["password"]
    DB_NAME = _DB["database"]
    DB_SSL_CA = (os.environ.get("DB_SSL_CA") or "").strip() or None

    # Alias por compatibilidad interna
    DATABASE_HOST = DB_HOST
    DATABASE_PORT = DB_PORT
    DATABASE_USER = DB_USER
    DATABASE_PASSWORD = DB_PASSWORD
    DATABASE_NAME = DB_NAME

    # Cloudinary Configuration
    CLOUDINARY_CLOUD_NAME = os.environ.get("CLOUDINARY_CLOUD_NAME")
    CLOUDINARY_API_KEY = os.environ.get("CLOUDINARY_API_KEY")
    CLOUDINARY_API_SECRET = os.environ.get("CLOUDINARY_API_SECRET")

    # Brevo Configuration
    BREVO_API_KEY = os.environ.get("BREVO_API_KEY")
    BREVO_SENDER_EMAIL = os.environ.get("BREVO_SENDER_EMAIL")
    BREVO_SENDER_NAME = os.environ.get("BREVO_SENDER_NAME")

    # PayPal Configuration (Sandbox / Live)
    PAYPAL_CLIENT_ID = (os.environ.get("PAYPAL_CLIENT_ID") or "").strip()
    PAYPAL_SECRET = (os.environ.get("PAYPAL_SECRET") or os.environ.get("PAYPAL_CLIENT_SECRET") or "").strip()
    PAYPAL_CLIENT_SECRET = PAYPAL_SECRET
    PAYPAL_MODE = resolver_paypal_mode()
    PAYPAL_CURRENCY = (os.environ.get("PAYPAL_CURRENCY", "USD") or "USD").strip().upper() or "USD"
    PAYPAL_API_BASE = resolver_paypal_api_base(PAYPAL_MODE)
    PAGO_EXPIRA_MINUTOS = _resolver_entero("PAGO_EXPIRA_MINUTOS", 30)

    # Tasa de conversión: pesos colombianos (COP) por 1 dólar (USD)
    TASA_COP_USD = float(os.environ.get("TASA_COP_USD", "0") or "0")

    @staticmethod
    def get_db_config():
        """
        Construye el diccionario de conexión para mysql-connector-python.
        Habilita TLS/SSL por defecto (ssl_disabled=False), requerido por TiDB Cloud.
        Si se define DB_SSL_CA, utiliza ese certificado CA.
        """
        db = resolver_db_config()
        cfg = {
            "host": db["host"],
            "port": db["port"],
            "user": db["user"],
            "password": db["password"],
            "database": db["database"],
            "connect_timeout": 10,
            "ssl_disabled": False,
        }

        ssl_ca = (os.environ.get("DB_SSL_CA") or "").strip()
        if ssl_ca:
            cfg["ssl_ca"] = ssl_ca
            cfg["ssl_verify_cert"] = True

        if os.environ.get("DB_SSL_DISABLED", os.environ.get("DATABASE_SSL_DISABLED", "")).lower() in ("1", "true"):
            cfg["ssl_disabled"] = True

        return cfg
