"""
Helper para controlar intentos fallidos de inicio de sesión (protección contra fuerza bruta).

Persiste los contadores en la tabla `login_intentos` de MySQL/TiDB usando la
combinación `(ip, email)` como clave única, de modo que el bloqueo se comparta
entre múltiples workers de Gunicorn y sobreviva reinicios del servidor.
"""

import logging
import math
import random
from datetime import datetime, timedelta, timezone

from app.utils.db import get_connection

logger = logging.getLogger(__name__)

# Número máximo de intentos fallidos consecutivos antes de activar el bloqueo temporal
MAX_ATTEMPTS = 5
# Duración del bloqueo temporal en segundos (300 s = 5 minutos)
BLOCK_TIME = 300  # 5 minutos en segundos
# Antigüedad máxima (en horas) antes de purgar registros obsoletos
CLEANUP_HOURS = 24


def _ahora_utc():
    """
    Devuelve la fecha/hora UTC actual sin `tzinfo` para almacenar en columnas `DATETIME` de MySQL.
    """
    # NOTA: Todas las lecturas y escrituras de este módulo comparan contra `_ahora_utc()` en Python,
    # evitando mezclar la hora local del servidor MySQL con UTC.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _normalizar_clave(ip, email):
    """
    Normaliza `ip` (máx. 45 caracteres para soportar IPv6) y `email` en minúsculas (máx. 150)
    para coincidir exactamente con las columnas de la tabla `login_intentos`.
    """
    ip_norm = str(ip or "").strip()[:45]
    email_norm = str(email or "").strip().lower()[:150]
    return ip_norm, email_norm


def check_login_attempt(ip, email):
    """
    Verifica si la combinación IP+email está bloqueada por demasiados intentos fallidos.

    Si el tiempo de bloqueo (`BLOCK_TIME`) ya transcurrió desde el último intento,
    limpia automáticamente el registro y permite intentar de nuevo. Ante cualquier
    fallo de conexión a la BD, falla de forma segura permitiendo el intento.

    Args:
        ip (str): Dirección IP del cliente que intenta autenticarse.
        email (str): Correo electrónico ingresado en el formulario de login.

    Returns:
        bool: `True` si puede intentar iniciar sesión, `False` si está bloqueado.
    """
    ip_norm, email_norm = _normalizar_clave(ip, email)
    ahora = _ahora_utc()
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT intentos, ultimo_intento, bloqueado_hasta
            FROM login_intentos
            WHERE ip = %s AND email = %s
            LIMIT 1
            """,
            (ip_norm, email_norm),
        )
        fila = cursor.fetchone()
        if not fila:
            return True

        ultimo = fila["ultimo_intento"]
        bloqueado_hasta = fila.get("bloqueado_hasta")

        # Si ya expiró la ventana de bloqueo, limpiamos el registro y permitimos intentar
        ventana_expirada = (ahora - ultimo) > timedelta(seconds=BLOCK_TIME)
        bloqueo_expirado = bloqueado_hasta is not None and ahora >= bloqueado_hasta
        if ventana_expirada or bloqueo_expirado:
            cursor.execute(
                "DELETE FROM login_intentos WHERE ip = %s AND email = %s",
                (ip_norm, email_norm),
            )
            conn.commit()
            return True

        if int(fila["intentos"] or 0) >= MAX_ATTEMPTS:
            return False

        return True
    except Exception as exc:
        logger.warning("No se pudo consultar login_intentos para %s (continuando login): %s", email_norm, exc)
        return True
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


def record_failed_attempt(ip, email):
    """
    Registra un intento fallido de inicio de sesión para la combinación IP+email.

    Si la ventana anterior ya expiró, reinicia el contador en 1; de lo contrario,
    incrementa el contador, actualiza `ultimo_intento` y fija `bloqueado_hasta`
    al alcanzar `MAX_ATTEMPTS`. Ocasionalmente limpia registros mayores a 24 horas.

    Args:
        ip (str): Dirección IP del cliente.
        email (str): Correo electrónico utilizado en el intento fallido.
    """
    ip_norm, email_norm = _normalizar_clave(ip, email)
    ahora = _ahora_utc()
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        # Limpieza ocasional (~5% de intentos fallidos) de registros antiguos (>24 h)
        if random.random() < 0.05:
            limite = ahora - timedelta(hours=CLEANUP_HOURS)
            cursor.execute(
                "DELETE FROM login_intentos WHERE ultimo_intento < %s",
                (limite,),
            )

        cursor.execute(
            """
            SELECT intentos, ultimo_intento
            FROM login_intentos
            WHERE ip = %s AND email = %s
            LIMIT 1
            """,
            (ip_norm, email_norm),
        )
        fila = cursor.fetchone()

        if fila and (ahora - fila["ultimo_intento"]) <= timedelta(seconds=BLOCK_TIME):
            nuevos_intentos = int(fila["intentos"] or 0) + 1
            bloqueado_hasta = (
                ahora + timedelta(seconds=BLOCK_TIME)
                if nuevos_intentos >= MAX_ATTEMPTS
                else None
            )
            cursor.execute(
                """
                UPDATE login_intentos
                SET intentos = %s, ultimo_intento = %s, bloqueado_hasta = %s
                WHERE ip = %s AND email = %s
                """,
                (nuevos_intentos, ahora, bloqueado_hasta, ip_norm, email_norm),
            )
        else:
            cursor.execute(
                """
                INSERT INTO login_intentos (ip, email, intentos, ultimo_intento, bloqueado_hasta)
                VALUES (%s, %s, 1, %s, NULL)
                ON DUPLICATE KEY UPDATE
                    intentos = 1,
                    ultimo_intento = VALUES(ultimo_intento),
                    bloqueado_hasta = NULL
                """,
                (ip_norm, email_norm, ahora),
            )

        conn.commit()
    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        logger.warning("No se pudo registrar intento fallido en login_intentos para %s: %s", email_norm, exc)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


def reset_login_attempts(ip, email):
    """
    Reinicia (elimina) el contador de intentos fallidos cuando el login es exitoso.

    Args:
        ip (str): Dirección IP del cliente.
        email (str): Correo electrónico autenticado correctamente.
    """
    ip_norm, email_norm = _normalizar_clave(ip, email)
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM login_intentos WHERE ip = %s AND email = %s",
            (ip_norm, email_norm),
        )
        conn.commit()
    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        logger.warning("No se pudo reiniciar login_intentos para %s: %s", email_norm, exc)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


def get_remaining_time(ip, email):
    """
    Obtiene el tiempo restante de bloqueo en segundos para una combinación IP+email.

    Args:
        ip (str): Dirección IP del cliente.
        email (str): Correo electrónico bloqueado.

    Returns:
        int: Segundos restantes redondeados hacia arriba (`0` si no está bloqueado).
    """
    ip_norm, email_norm = _normalizar_clave(ip, email)
    ahora = _ahora_utc()
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT intentos, ultimo_intento, bloqueado_hasta
            FROM login_intentos
            WHERE ip = %s AND email = %s
            LIMIT 1
            """,
            (ip_norm, email_norm),
        )
        fila = cursor.fetchone()
        if not fila or int(fila["intentos"] or 0) < MAX_ATTEMPTS:
            return 0

        bloqueado_hasta = fila.get("bloqueado_hasta")
        if bloqueado_hasta is not None:
            remaining = (bloqueado_hasta - ahora).total_seconds()
        else:
            elapsed = (ahora - fila["ultimo_intento"]).total_seconds()
            remaining = BLOCK_TIME - elapsed

        return max(0, math.ceil(remaining))
    except Exception as exc:
        logger.warning("No se pudo consultar tiempo de bloqueo en login_intentos para %s: %s", email_norm, exc)
        return 0
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()
