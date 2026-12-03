"""
API REST interna Beer House — v1
Base URL: /api/v1/

Endpoints públicos (no requieren autenticación):
  GET /api/v1/productos              Lista de productos con variantes y filtros
  GET /api/v1/productos/<id>         Detalle de un producto
  GET /api/v1/categorias             Lista de categorías con conteo de productos
  GET /api/v1/ofertas                Ofertas vigentes

Endpoints protegidos (requieren sesión Flask):
  GET  /api/v1/carrito               Items del carrito del usuario autenticado
  POST /api/v1/carrito/agregar       Agregar producto al carrito (requiere header X-CSRFToken además de sesión)
  GET  /api/v1/cuenta/pedidos        Historial de pedidos del cliente

Endpoints exclusivos admin/trabajador:
  GET  /api/v1/inventario            Stock actual de todas las variantes
  GET  /api/v1/estadisticas          Métricas generales del negocio (solo administrador)
"""

# Utilidades de Flask para blueprint, serialización JSON, lectura de peticiones y sesión
from flask import Blueprint, jsonify, request, session
# Tipos numéricos y temporales usados para serialización segura
from decimal import Decimal
import datetime
# Constantes de roles administrativos y operativos del sistema
from app.utils.decoradores import ID_ROL_ADMIN, ID_ROL_TRABAJADOR

# Blueprint de la API REST versión 1 bajo el prefijo /api/v1
api_bp = Blueprint("api", __name__, url_prefix="/api/v1")


# ── Helpers ──────────────────────────────────────────────────────────────────
# Se centralizan respuestas con sobre `{"ok": bool, ...}` para que cualquier cliente consumidor tenga un contrato uniforme.

# NOTA: La función auxiliar `_serializar` está definida pero no se invoca en ninguna ruta del módulo
# (cada endpoint convierte manualmente `Decimal` a `float` y fechas con `.isoformat()`).
def _serializar(obj):
    """
    Convierte tipos de MySQL (`Decimal`, `datetime`, `date`) a primitivos compatibles con JSON.

    Parámetros: `obj` (Any) valor a convertir.
    Retorna: `float` o cadena ISO-8601 (`str`); lanza `TypeError` si no está soportado.
    """
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    raise TypeError(f"Tipo no serializable: {type(obj)}")


def _ok(data, status=200):
    """
    Envuelve datos exitosos en el formato estándar `{"ok": True, "data": ...}`.

    Parámetros: `data` (Any) contenido a serializar; `status` (int) código HTTP (por defecto 200).
    Retorna: Tupla `(flask.Response, int)`.
    """
    return jsonify({"ok": True, "data": data}), status


def _error(mensaje, status=400):
    """
    Envuelve mensajes de fallo en el formato estándar `{"ok": False, "error": ...}`.

    Parámetros: `mensaje` (str) explicación del error; `status` (int) código HTTP (por defecto 400).
    Retorna: Tupla `(flask.Response, int)`.
    """
    return jsonify({"ok": False, "error": mensaje}), status


def _requiere_sesion():
    """
    Comprueba si la petición incluye una sesión autenticada de Flask (en lugar de redirigir al login HTML).

    Parámetros: Ninguno.
    Retorna: `bool` (`True` si `id_usuario` existe en `session`).
    """
    # En una API REST no se usa `@requiere_login` porque ese decorador redirige a HTML (302) en vez de responder JSON 401
    return "id_usuario" in session


def _requiere_admin_o_trabajador():
    """
    Comprueba si el usuario autenticado pertenece al personal interno (Admin o Trabajador).

    Parámetros: Ninguno.
    Retorna: `bool` (`True` si el rol en sesión es administrador o trabajador).
    """
    return session.get("id_rol") in (ID_ROL_ADMIN, ID_ROL_TRABAJADOR)


# ── Productos ─────────────────────────────────────────────────────────────────

@api_bp.route("/productos")
def listar_productos():
    """
    Lista en JSON los productos activos agrupando sus presentaciones.

    Parámetros query string (opcionales): `q` (str, texto de búsqueda) y `categoria` (int, ID de categoría).
    Retorna: JSON `200 OK` con la lista de productos y su arreglo `variantes`.
    """
    from app.models.producto import Producto

    busqueda = request.args.get("q", "").strip() or None
    categoria = request.args.get("categoria", type=int)

    filas = Producto.listar_con_variantes(busqueda=busqueda, categoria=categoria)

    # Agrupamos las filas del JOIN en una sola ficha JSON por producto con lista anidada `variantes`
    productos = {}
    for fila in filas:
        pid = fila["id_producto"]
        if pid not in productos:
            productos[pid] = {
                "id_producto":      pid,
                "nombre_producto":  fila["nombre_producto"],
                "descripcion":      fila["descripcion"],
                "marca":            fila["marca"],
                "imagen_url":       fila["imagen_url"],
                "categorias":       fila.get("categorias", ""),
                "variantes":        []
            }
        productos[pid]["variantes"].append({
            "id_variante":   fila["id_variante"],
            "presentacion":  fila["presentacion"],
            "precio":        float(fila["precio"]) if fila["precio"] else 0,
            "stock":         fila["stock"]
        })

    return _ok(list(productos.values()))


@api_bp.route("/productos/<int:id_producto>")
def detalle_producto(id_producto):
    """
    Devuelve en JSON el detalle de un producto y todas sus presentaciones.

    Parámetros: URL `id_producto` (int).
    Retorna: JSON `200 OK` con el producto o `404` si no existe.
    """
    from app.models.producto import Producto, VarianteProducto

    # NOTA: Aquí no se valida `producto.get("activo")`, por lo que `GET /api/v1/productos/<id>`
    # expone productos inactivos/ocultos que sí están excluidos en `GET /api/v1/productos`.
    producto = Producto.obtener_por_id(id_producto)
    if not producto:
        return _error("Producto no encontrado", 404)

    variantes = VarianteProducto.listar_por_producto(id_producto)
    variantes_serializadas = []
    for v in variantes:
        variantes_serializadas.append({
            "id_variante":  v["id_variante"],
            "presentacion": v["presentacion"],
            "precio":       float(v["precio"]) if v["precio"] else 0,
            "stock":        v["stock"],
            "sku":          v.get("sku")
        })

    return _ok({
        "id_producto":     producto["id_producto"],
        "nombre_producto": producto["nombre_producto"],
        "descripcion":     producto["descripcion"],
        "marca":           producto["marca"],
        "imagen_url":      producto["imagen_url"],
        "variantes":       variantes_serializadas
    })


# ── Categorías ────────────────────────────────────────────────────────────────

@api_bp.route("/categorias")
def listar_categorias():
    """
    Devuelve en JSON todas las categorías junto con la cantidad de productos en cada una.

    Parámetros: Ninguno.
    Retorna: JSON `200 OK` con el arreglo de categorías.
    """
    from app.models.categoria import Categoria

    categorias = Categoria.listar_con_conteo()
    return _ok(categorias)


# ── Ofertas ───────────────────────────────────────────────────────────────────

@api_bp.route("/ofertas")
def listar_ofertas():
    """
    Lista en JSON únicamente las promociones activas y dentro de su fecha de vigencia.

    Parámetros: Ninguno.
    Retorna: JSON `200 OK` con ofertas vigentes serializadas.
    """
    from app.models.oferta import Oferta

    ofertas = Oferta.listar_activas()
    resultado = []
    for o in ofertas:
        # MySQL devuelve `Decimal` y `datetime`, así que se convierten a `float` e ISO-8601 para JSON estándar
        resultado.append({
            "id_oferta":        o["id_oferta"],
            "titulo":           o.get("titulo") or o.get("nombre_oferta", ""),
            "descripcion":      o.get("descripcion"),
            "descuento":        float(o["descuento"]) if o.get("descuento") else None,
            "precio_oferta":    float(o["precio_oferta"]) if o.get("precio_oferta") else None,
            "precio_original":  float(o["precio_original"]) if o.get("precio_original") else None,
            "nombre_producto":  o.get("nombre_producto"),
            "presentacion":     o.get("presentacion"),
            "imagen_url":       o.get("imagen_url"),
            "fecha_inicio":     o["fecha_inicio"].isoformat() if o.get("fecha_inicio") else None,
            "fecha_fin":        o["fecha_fin"].isoformat() if o.get("fecha_fin") else None,
        })

    return _ok(resultado)


# ── Carrito (requiere sesión) ─────────────────────────────────────────────────

@api_bp.route("/carrito")
def ver_carrito():
    """
    Consulta en JSON los productos actuales del carrito del usuario autenticado.

    Parámetros: Ninguno (requiere sesión activa).
    Retorna: JSON `200 OK` con `id_carrito`, `items` y `total`, o `401` si no inició sesión.
    """
    if not _requiere_sesion():
        return _error("No autenticado", 401)

    from app.models.carrito import Carrito

    carrito = Carrito.obtener_o_crear(session["id_usuario"])
    items = Carrito.obtener_items(carrito["id_carrito"])

    items_serializados = []
    total = 0
    for item in items:
        # TODO: Inconsistencia con `app/routes/carrito.py`: aquí se calcula siempre con `item["precio"]`
        # ignorando `item.get("precio_oferta")`, por lo que la API devuelve un total distinto al carrito web si hay ofertas.
        subtotal = float(item["precio"]) * item["cantidad"]
        total += subtotal
        items_serializados.append({
            "id_item":         item["id_item"],
            "id_variante":     item["id_variante"],
            "nombre_producto": item["nombre_producto"],
            "presentacion":    item["presentacion"],
            "cantidad":        item["cantidad"],
            "precio_unitario": float(item["precio"]),
            "subtotal":        subtotal
        })

    return _ok({
        "id_carrito": carrito["id_carrito"],
        "items":      items_serializados,
        "total":      total
    })


@api_bp.route("/carrito/agregar", methods=["POST"])
def agregar_al_carrito():
    """
    Agrega por API una presentación y cantidad al carrito del cliente en sesión.

    Parámetros Body JSON: `{"id_variante": int, "cantidad": int}` (además de cabecera `X-CSRFToken`).
    Retorna: JSON `201 Created` si agrega, o error `400`/`401`/`404`.
    """
    if not _requiere_sesion():
        return _error("No autenticado", 401)

    data = request.get_json()
    if not data:
        return _error("Se requiere body JSON")

    id_variante = data.get("id_variante")
    cantidad = data.get("cantidad", 1)

    # En Python `isinstance(True, int)` es True; por eso descartamos explícitamente `bool` antes de validar `int`
    if not id_variante:
        return _error("Se requiere id_variante")
    if isinstance(cantidad, bool) or not isinstance(cantidad, int) or cantidad < 1:
        return _error("La cantidad debe ser un entero mayor a 0")

    from app.models.producto import VarianteProducto, Producto
    from app.models.carrito import Carrito, CarritoItem

    variante = VarianteProducto.obtener_por_id(id_variante)
    if not variante:
        return _error("La variante del producto no existe", 404)

    producto = Producto.obtener_por_id(variante["id_producto"])
    if not producto or not producto.get("activo"):
        return _error("Este producto no está disponible", 400)

    stock_actual = int(variante.get("stock") or 0)
    if stock_actual <= 0:
        return _error(f"El producto '{producto['nombre_producto']}' ({variante['presentacion']}) no está disponible por falta de stock", 400)

    carrito = Carrito.obtener_o_crear(session["id_usuario"])
    cantidad_en_carrito = CarritoItem.obtener_cantidad(carrito["id_carrito"], id_variante)
    if cantidad_en_carrito + cantidad > stock_actual:
        disponibles = max(stock_actual - cantidad_en_carrito, 0)
        return _error(f"Stock insuficiente. Solo quedan {disponibles} unidad(es) disponible(s)", 400)

    CarritoItem.agregar(carrito["id_carrito"], id_variante, cantidad)

    return _ok({"mensaje": "Producto agregado al carrito"}, 201)


# ── Pedidos del cliente (requiere sesión) ──────────────────────────────────────

@api_bp.route("/cuenta/pedidos")
def historial_pedidos():
    """
    Devuelve en JSON el historial de pedidos del usuario autenticado.

    Parámetros: Ninguno (usa `session["id_usuario"]`).
    Retorna: JSON `200 OK` con sus pedidos o `401` si no ha iniciado sesión.
    """
    if not _requiere_sesion():
        return _error("No autenticado", 401)

    from app.models.pedido import Pedido

    pedidos = Pedido.listar_por_usuario(session["id_usuario"])
    resultado = []
    for p in pedidos:
        resultado.append({
            "id_pedido":    p["id_pedido"],
            "total":        float(p["total"]) if p.get("total") else 0,
            "fecha_pedido": p["fecha_pedido"].isoformat() if p.get("fecha_pedido") else None,
            "estado":       p["nombre_estado"]
        })

    return _ok(resultado)


# ── Inventario (admin/trabajador) ─────────────────────────────────────────────

@api_bp.route("/inventario")
def inventario():
    """
    Consulta en JSON el stock de todas las variantes de productos activos (solo personal interno).

    Parámetros: Ninguno (requiere rol Admin o Trabajador en sesión).
    Retorna: JSON `200 OK` con el inventario y alerta de stock, o `403 Forbidden`.
    """
    if not _requiere_admin_o_trabajador():
        return _error("Acceso denegado", 403)

    from app.utils.db import get_connection

    conn = get_connection()
    cursor = None
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT p.id_producto, p.nombre_producto, p.marca,
                   v.id_variante, v.presentacion, v.precio, v.stock, v.sku
            FROM productos p
            JOIN variantes_producto v ON v.id_producto = p.id_producto
            WHERE p.activo = TRUE
            ORDER BY p.nombre_producto, v.presentacion
        """)
        rows = cursor.fetchall()
    finally:
        if cursor is not None:
            cursor.close()
        conn.close()

    resultado = []
    for r in rows:
        # NOTA: Usa umbral fijo `<= 5` en lugar de comparar contra la columna `v.stock_minimo` configurada en cada variante.
        resultado.append({
            "id_producto":     r["id_producto"],
            "nombre_producto": r["nombre_producto"],
            "marca":           r["marca"],
            "id_variante":     r["id_variante"],
            "presentacion":    r["presentacion"],
            "precio":          float(r["precio"]) if r["precio"] else 0,
            "stock":           r["stock"],
            "sku":             r.get("sku"),
            "alerta_stock":    r["stock"] <= 5  # True si stock crítico
        })

    return _ok(resultado)


# ── Estadísticas (solo admin) ─────────────────────────────────────────────────

@api_bp.route("/estadisticas")
def estadisticas():
    """
    Entrega en JSON los indicadores gerenciales del negocio (exclusivo para Administrador).

    Parámetros: Ninguno (requiere `id_rol == ID_ROL_ADMIN`).
    Retorna: JSON `200 OK` con ventas, estados, top 5 productos, usuarios y stock crítico, o `403`.
    """
    # Información financiera sensible (ingresos totales): restringida únicamente al Administrador
    if session.get("id_rol") != ID_ROL_ADMIN:
        return _error("Acceso denegado — solo administrador", 403)

    from app.utils.db import get_connection

    conn = get_connection()
    cursor = None
    try:
        cursor = conn.cursor(dictionary=True)

        # TODO: Tanto `ventas_totales` como `top_productos` suman todos los registros de `pedidos`
        # sin excluir los pedidos cancelados (`id_estado = ESTADO_CANCELADO`), inflando las cifras reales.
        cursor.execute("""
            SELECT COUNT(*) AS total_pedidos,
                   COALESCE(SUM(total), 0) AS ventas_totales
            FROM pedidos
        """)
        ventas = cursor.fetchone()

        cursor.execute("""
            SELECT es.nombre_estado, COUNT(*) AS cantidad
            FROM pedidos pe
            JOIN estados_pedido es ON pe.id_estado = es.id_estado
            GROUP BY es.nombre_estado
        """)
        estados = cursor.fetchall()

        cursor.execute("""
            SELECT p.nombre_producto, v.presentacion,
                   SUM(pd.cantidad) AS unidades_vendidas,
                   SUM(pd.cantidad * pd.precio_unitario) AS ingresos
            FROM pedido_detalle pd
            JOIN variantes_producto v ON pd.id_variante = v.id_variante
            JOIN productos p ON v.id_producto = p.id_producto
            GROUP BY p.id_producto, v.id_variante
            ORDER BY unidades_vendidas DESC
            LIMIT 5
        """)
        top_productos = cursor.fetchall()

        cursor.execute("SELECT COUNT(*) AS total FROM usuarios WHERE activo = TRUE")
        usuarios = cursor.fetchone()

        # NOTA: Igual que en `/api/v1/inventario`, evalúa `v.stock <= 5` fijo en vez de `v.stock <= v.stock_minimo`.
        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM variantes_producto v
            JOIN productos p ON v.id_producto = p.id_producto
            WHERE v.stock <= 5 AND p.activo = TRUE
        """)
        stock_critico = cursor.fetchone()

    finally:
        if cursor is not None:
            cursor.close()
        conn.close()

    return _ok({
        "pedidos": {
            "total":          ventas["total_pedidos"],
            "ventas_totales": float(ventas["ventas_totales"]),
            "por_estado":     estados
        },
        "top_productos": [
            {
                "nombre_producto":  p["nombre_producto"],
                "presentacion":     p["presentacion"],
                "unidades_vendidas": p["unidades_vendidas"],
                "ingresos":         float(p["ingresos"]) if p["ingresos"] else 0
            }
            for p in top_productos
        ],
        "usuarios_activos":    usuarios["total"],
        "variantes_stock_critico": stock_critico["total"]
    })


# ── 404 y 405 de la API ───────────────────────────────────────────────────────

@api_bp.app_errorhandler(404)
def not_found_api(e):
    """
    Intercepta errores 404 en `/api/*` para responder JSON en lugar de la página HTML 404 de la tienda.

    Parámetros: `e` (NotFound) excepción HTTP capturada.
    Retorna: JSON `404` si la ruta empieza por `/api/`, o la excepción original para el resto del sitio.
    """
    if request.path.startswith("/api/"):
        return _error("Endpoint no encontrado", 404)
    # NOTA: Retornar `e` directamente hace que Flask devuelva la respuesta por defecto de Werkzeug en vez del `errorhandler(404)` HTML de `app/__init__.py` si este handler gana prioridad.
    return e


@api_bp.app_errorhandler(405)
def method_not_allowed_api(e):
    """
    Intercepta errores 405 (método HTTP incorrecto) en `/api/*` para responder siempre en JSON.

    Parámetros: `e` (MethodNotAllowed) excepción HTTP capturada.
    Retorna: JSON `405` en rutas `/api/*`, o la excepción original fuera de la API.
    """
    if request.path.startswith("/api/"):
        return _error("Método HTTP no permitido", 405)
    return e
