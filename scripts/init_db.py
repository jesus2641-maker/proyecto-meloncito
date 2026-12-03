"""
Inicializa la base de datos en cualquier MySQL (local, docker, Railway...).

Ejecuta database/schema.sql y, si la tabla `categorias` está vacía,
database/seed_data.sql. Es idempotente: se puede correr en cada despliegue.

Ignora las líneas `CREATE DATABASE` / `USE ...` de los .sql para trabajar
siempre sobre la base configurada (en Railway se llama `railway`, no
`beerhouse_db`).

Uso:
    python -m scripts.init_db            # schema + seed si está vacía
    python -m scripts.init_db --no-seed  # solo schema
"""

import re
import sys
from pathlib import Path

import mysql.connector

from config import Config

RAIZ = Path(__file__).resolve().parent.parent
SCHEMA = RAIZ / "database" / "schema.sql"
SEED = RAIZ / "database" / "seed_data.sql"
MIGRATIONS_DIR = RAIZ / "database" / "migrations"

_IGNORAR = re.compile(r"^\s*(CREATE\s+DATABASE|USE)\b", re.IGNORECASE)
_RE_ALTER_TABLE = re.compile(r"^\s*ALTER\s+TABLE\s+`?([A-Za-z0-9_]+)`?\s+(.*)$", re.IGNORECASE | re.DOTALL)
_RE_ADD_COLUMN = re.compile(r"\bADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([A-Za-z0-9_]+)`?", re.IGNORECASE)
_RE_ADD_CONSTRAINT = re.compile(r"\bADD\s+CONSTRAINT\s+`?([A-Za-z0-9_]+)`?", re.IGNORECASE)
_RE_ADD_UNIQUE = re.compile(r"\bADD\s+UNIQUE\s+(?:KEY|INDEX)\s+`?([A-Za-z0-9_]+)`?", re.IGNORECASE)


def _columna_existe(cursor, db_name: str, tabla: str, columna: str) -> bool:
    """Consulta `information_schema.COLUMNS` para saber si una columna ya existe en la tabla."""
    cursor.execute(
        """
        SELECT 1
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND COLUMN_NAME = %s
        LIMIT 1
        """,
        (db_name, tabla, columna),
    )
    return cursor.fetchone() is not None


def _restriccion_existe(cursor, db_name: str, tabla: str, nombre: str) -> bool:
    """Consulta `information_schema.TABLE_CONSTRAINTS` para saber si una FK/constraint ya existe."""
    cursor.execute(
        """
        SELECT 1
        FROM information_schema.TABLE_CONSTRAINTS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND CONSTRAINT_NAME = %s
        LIMIT 1
        """,
        (db_name, tabla, nombre),
    )
    return cursor.fetchone() is not None


def _indice_existe(cursor, db_name: str, tabla: str, indice: str) -> bool:
    """Consulta `information_schema.STATISTICS` para saber si un índice único ya fue creado."""
    cursor.execute(
        """
        SELECT 1
        FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND INDEX_NAME = %s
        LIMIT 1
        """,
        (db_name, tabla, indice),
    )
    return cursor.fetchone() is not None


def _debe_omitir_alter(cursor, db_name: str, sql: str) -> bool:
    """
    Verifica en `information_schema` si un `ALTER TABLE ... ADD` ya fue aplicado.
    Esto es necesario porque MySQL 8 no soporta `ADD COLUMN IF NOT EXISTS` en todas sus variantes,
    permitiendo reejecutar las migraciones en cada despliegue sin fallar por duplicados.
    """
    if not db_name:
        return False
    m = _RE_ALTER_TABLE.match(sql)
    if not m:
        return False
    tabla = m.group(1)
    cuerpo = m.group(2)

    cols = _RE_ADD_COLUMN.findall(cuerpo)
    if cols and all(_columna_existe(cursor, db_name, tabla, c) for c in cols):
        return True

    constraints = _RE_ADD_CONSTRAINT.findall(cuerpo)
    if constraints and all(_restriccion_existe(cursor, db_name, tabla, c) for c in constraints):
        return True

    uniques = _RE_ADD_UNIQUE.findall(cuerpo)
    if uniques and all(_indice_existe(cursor, db_name, tabla, u) for u in uniques):
        return True

    return False


def leer_sentencias(ruta: Path):
    """Devuelve las sentencias del archivo sin comentarios ni CREATE DATABASE/USE."""
    lineas = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        if linea.strip().startswith("--") or _IGNORAR.match(linea):
            continue
        lineas.append(linea)
    # Los .sql del proyecto no tienen ';' dentro de cadenas ni DELIMITER,
    # así que separar por ';' es seguro.
    return [s.strip() for s in "\n".join(lineas).split(";") if s.strip()]


def ejecutar_archivo(cursor, ruta: Path, db_name: str = None):
    """
    Lee todas las sentencias SQL de `ruta` y las ejecuta en orden, omitiendo
    los `ALTER TABLE` que ya estén aplicados en `db_name`.
    """
    sentencias = leer_sentencias(ruta)
    ejecutadas = 0
    for sql in sentencias:
        if db_name and _debe_omitir_alter(cursor, db_name, sql):
            continue
        try:
            cursor.execute(sql)
            # Consumimos filas pendientes si la sentencia devolvió un resultset (evita `Unread result found`)
            if cursor.with_rows:
                cursor.fetchall()
            ejecutadas += 1
        except mysql.connector.Error as err:
            raise RuntimeError(
                f"Error ejecutando {ruta.name}: {err}"
            ) from err
    print(f"  ✔ {ruta.name}: {ejecutadas}/{len(sentencias)} sentencias ejecutadas")


def main():
    """
    Conecta al servidor MySQL configurado, aplica `schema.sql`, carga `seed_data.sql`
    solo cuando la tabla `categorias` está vacía (salvo `--no-seed`) y ejecuta todas
    las migraciones ordenadas alfabéticamente desde `database/migrations/`.
    """
    cfg = Config.get_db_config()
    print(f"Conectando a {cfg['host']}:{cfg['port']}/{cfg['database']} ...")
    conn = mysql.connector.connect(**cfg)
    try:
        cur = conn.cursor()
        ejecutar_archivo(cur, SCHEMA, db_name=cfg["database"])
        conn.commit()

        if "--no-seed" not in sys.argv:
            cur.execute("SELECT COUNT(*) FROM categorias")
            if cur.fetchone()[0] == 0:
                ejecutar_archivo(cur, SEED, db_name=cfg["database"])
                conn.commit()
            else:
                print("  • Ya hay datos, se omite el seed")

        if MIGRATIONS_DIR.exists():
            for migracion in sorted(MIGRATIONS_DIR.glob("*.sql")):
                ejecutar_archivo(cur, migracion, db_name=cfg["database"])
                conn.commit()
        cur.close()
    finally:
        conn.close()
    print("Base de datos lista.")


if __name__ == "__main__":
    main()
