#!/bin/sh
# Script de arranque para producción en contenedores (Docker, Railway o Render).
# `set -e` detiene el arranque inmediatamente si falla la inicialización de la BD.
set -e

# Crea tablas y carga datos iniciales si la BD está vacía (idempotente).
# Desactívalo con RUN_DB_INIT=0 si gestionas la BD por fuera.
if [ "${RUN_DB_INIT:-1}" = "1" ]; then
  python -m scripts.init_db
fi

# Formato compacto de logs de acceso HTTP (IP, método/ruta, estado y tiempo en microsegundos)
DEFAULT_ACCESS_FORMAT='%(h)s "%(r)s" %(s)s %(D)sµs'

# Reemplaza el proceso shell por Gunicorn usando el patrón Application Factory `app:create_app()`
exec gunicorn "app:create_app()" \
  --bind "0.0.0.0:${PORT:-5000}" \
  --workers "${WEB_CONCURRENCY:-2}" \
  --threads "${GUNICORN_THREADS:-4}" \
  --timeout "${GUNICORN_TIMEOUT:-60}" \
  --access-logfile - --access-logformat "${GUNICORN_ACCESS_FORMAT:-$DEFAULT_ACCESS_FORMAT}" --error-logfile -
