"""
Gestión de conexiones a la base de datos MySQL / TiDB Cloud para Beer House.

Provee un punto único de obtención de conexiones (`get_connection`) integrado con
el ciclo de vida de las peticiones HTTP de Flask (`flask.g` y `teardown_appcontext`),
además de soportar ejecución fuera de contexto web (scripts, tareas programadas).
"""

import logging
import os
import threading
import mysql.connector
import mysql.connector.pooling
from flask import g, has_app_context
from config import Config

# Logger del módulo para registrar errores de conexión o advertencias de cierre
logger = logging.getLogger(__name__)

# Pool de conexiones perezoso (se inicializa la primera vez que se necesita)
_pool = None
_pool_lock = threading.Lock()


def _resolver_pool_size():
    """Lee DB_POOL_SIZE desde el entorno (por defecto 5)."""
    raw = os.getenv("DB_POOL_SIZE", "5")
    try:
        val = int(str(raw).strip())
        return val if val > 0 else 5
    except (TypeError, ValueError):
        return 5


def _get_pool():
    """Obtiene o inicializa de forma perezosa el pool de conexiones MySQL."""
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = mysql.connector.pooling.MySQLConnectionPool(
                    pool_name="beerhouse",
                    pool_size=_resolver_pool_size(),
                    pool_reset_session=True,
                    **Config.get_db_config(),
                )
    return _pool


def get_connection():
    """
    Devuelve una conexión activa a la base de datos (TiDB Cloud / MySQL con TLS)
    desde el pool de conexiones `beerhouse`.

    Comportamiento según el contexto:
    - Dentro de un contexto de aplicación Flask (`has_app_context() == True`):
      reutiliza la conexión almacenada en `flask.g.db` si sigue viva (validada con
      `ping`); de lo contrario toma una del pool, la guarda en `g.db` y la registra
      en `g._db_connections` para devolverla al pool al finalizar la petición.
    - Fuera de un contexto Flask (por ejemplo, scripts CLI o cron jobs):
      toma una conexión del pool y la devuelve directamente (el llamador debe cerrarla
      para regresarla al pool).

    Returns:
        mysql.connector.pooling.PooledMySQLConnection: Conexión activa lista para crear cursores.

    Raises:
        mysql.connector.Error: Si falla la conexión con el servidor de base de datos.
    """
    try:
        # Verificamos si estamos ejecutando dentro de un AppContext de Flask
        # NOTA: `flask.g` dura solo lo que dura una petición HTTP; así reutilizamos la misma
        # conexión en varios modelos durante una sola página y vuelve al pool al terminar (close_db).
        if has_app_context():
            # Intentamos recuperar la conexión previamente cacheada en `g` para esta petición
            db_conn = g.get("db")
            if db_conn is not None:
                try:
                    db_conn.ping(reconnect=True, attempts=2, delay=1)
                    return db_conn
                except mysql.connector.Error:
                    # Si falla el ping, devolvemos/cerramos la referencia previa y tomamos otra del pool
                    logger.debug("Conexión g.db inválida al hacer ping; obteniendo otra del pool", exc_info=True)
                    try:
                        db_conn.close()
                    except Exception:
                        pass

            db_conn = _get_pool().get_connection()
            g.db = db_conn
            # Mantenemos una lista de todas las conexiones tomadas en este contexto
            # por si alguna se reemplazó tras fallar el ping
            conns = g.get("_db_connections")
            if conns is None:
                conns = []
                g._db_connections = conns
            conns.append(db_conn)
            return db_conn

        # Fuera de Flask (sin AppContext), tomamos una conexión del pool
        return _get_pool().get_connection()
    except mysql.connector.Error:
        # Registramos el stacktrace completo para diagnóstico y propagamos el error
        logger.exception("Error al conectar a la base de datos")
        raise


def close_db(exception=None):
    """
    Devuelve al pool la conexión (o conexiones) de base de datos asociadas a la petición actual.

    Se ejecuta automáticamente al finalizar cada petición o contexto de aplicación
    gracias al hook `app.teardown_appcontext(close_db)`. En un pool, `conn.close()`
    devuelve la conexión al pool en lugar de cerrar el socket TCP.

    Args:
        exception (Exception | None): Excepción no capturada durante la petición,
            recibida por convención de Flask `teardown_appcontext` (no se utiliza).
    """
    # Extraemos y eliminamos la referencia principal `g.db` si existía
    db_conn = g.pop("db", None)
    if db_conn is not None:
        try:
            db_conn.close()
        except Exception:
            # En teardown no debemos romper la respuesta si el cierre falla
            logger.debug("Error al devolver g.db al pool en teardown_appcontext", exc_info=True)

    # Recorremos cualquier otra conexión que haya quedado en `_db_connections`
    # (por ejemplo, si hubo reemplazos tras fallar el ping en la misma petición)
    conns = g.pop("_db_connections", None) or []
    for conn in conns:
        if conn is not db_conn:
            try:
                conn.close()
            except Exception:
                pass


def init_db_app(app):
    """
    Registra el cierre automático de conexión al finalizar el contexto de cada petición.

    Args:
        app (flask.Flask): Instancia de la aplicación Flask sobre la cual registrar
            la función `close_db` en `teardown_appcontext`.
    """
    app.teardown_appcontext(close_db)
