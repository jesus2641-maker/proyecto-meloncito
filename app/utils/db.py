"""
Gestión de conexiones a la base de datos MySQL / TiDB Cloud para Beer House.

Provee un punto único de obtención de conexiones (`get_connection`) respaldado por
un pool de conexiones (`MySQLConnectionPool`), tanto para peticiones HTTP de Flask
como para scripts CLI o tareas programadas.
"""

import logging
import os
import threading
import mysql.connector
import mysql.connector.pooling

from config import Config

# Logger del módulo para registrar errores de conexión o advertencias de configuración
logger = logging.getLogger(__name__)

# Pool de conexiones perezoso (se inicializa la primera vez que se necesita)
_pool = None
_pool_lock = threading.Lock()


def _resolver_pool_size():
    """
    Lee `DB_POOL_SIZE` desde las variables de entorno (por defecto 5 conexiones).
    Si el valor no es un entero positivo válido, retorna 5 de forma segura.
    """
    raw = os.getenv("DB_POOL_SIZE", "5")
    try:
        val = int(str(raw).strip())
        return val if val > 0 else 5
    except (TypeError, ValueError):
        return 5


def _advertir_pool_vs_threads(pool_size):
    """
    Advierte en el log si `DB_POOL_SIZE` es menor que `GUNICORN_THREADS`,
    porque en ese caso algunos hilos de peticiones HTTP podrían agotarlo.
    """
    raw_threads = os.getenv("GUNICORN_THREADS")
    if not raw_threads:
        return
    try:
        threads = int(str(raw_threads).strip())
    except (TypeError, ValueError):
        return
    if threads > 0 and pool_size < threads:
        logger.warning(
            "DB_POOL_SIZE (%s) es menor que GUNICORN_THREADS (%s); "
            "los hilos pueden quedar esperando conexiones del pool.",
            pool_size,
            threads,
        )


def _get_pool():
    """
    Obtiene o inicializa de forma perezosa (lazy) el pool de conexiones MySQL.
    Usa doble verificación con candado (`_pool_lock`) para que sea seguro en entornos multihilo.
    """
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                pool_size = _resolver_pool_size()
                _advertir_pool_vs_threads(pool_size)
                # `pool_reset_session=True` limpia variables/transacciones pendientes al devolver la conexión al pool.
                # NOTA: `mysql-connector-python` impone por defecto un máximo de 32 conexiones por pool;
                # si `DB_POOL_SIZE` supera 32, lanzará `PoolError`.
                _pool = mysql.connector.pooling.MySQLConnectionPool(
                    pool_name="beerhouse",
                    pool_size=pool_size,
                    pool_reset_session=True,
                    **Config.get_db_config(),
                )
    return _pool


def get_connection():
    """
    Devuelve una conexión activa a la base de datos (TiDB Cloud / MySQL con TLS)
    tomada del pool de conexiones `beerhouse`.

    Siempre obtiene una conexión del pool y valida que siga viva con `ping`
    antes de entregarla al llamador (sin guardarla en `flask.g` ni en estado global).
    El llamador debe cerrarla con `conn.close()` en un bloque `finally` para
    devolverla al pool.

    Returns:
        mysql.connector.pooling.PooledMySQLConnection: Conexión activa lista para crear cursores.

    Raises:
        mysql.connector.Error: Si falla la conexión con el servidor de base de datos.
    """
    try:
        pool = _get_pool()
        conn = pool.get_connection()
        try:
            # Comprobamos con `ping` que el servidor no haya cerrado la conexión por inactividad (ej. TiDB Cloud)
            conn.ping(reconnect=True, attempts=2, delay=1)
            return conn
        except Exception:
            # Si la conexión tomada del pool estaba caída y no reconectó, la descartamos y pedimos otra
            logger.debug("Conexión del pool inválida al hacer ping; solicitando otra", exc_info=True)
            try:
                conn.close()
            except Exception:
                pass
            conn = pool.get_connection()
            conn.ping(reconnect=True, attempts=2, delay=1)
            return conn
    except mysql.connector.Error:
        # Registramos el stacktrace completo para diagnóstico y propagamos el error
        logger.exception("Error al conectar a la base de datos")
        raise


def close_db(exception=None):
    """
    Hook de teardown de Flask mantenido por compatibilidad con `init_db_app`.

    Las conexiones se obtienen directamente del pool en cada llamada a
    `get_connection()` y se devuelven al pool cuando el llamador ejecuta
    `conn.close()` en su bloque `finally`.

    Args:
        exception (Exception | None): Excepción no capturada durante la petición
            (recibida por convención de Flask `teardown_appcontext`, no se utiliza).
    """
    return None


def init_db_app(app):
    """
    Registra el hook `close_db` en `teardown_appcontext` de la aplicación Flask.

    Args:
        app (flask.Flask): Instancia de la aplicación Flask.
    """
    app.teardown_appcontext(close_db)
