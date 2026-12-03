"""
Módulo de rutas públicas del catálogo y detalle de productos.

Gestiona la navegación del catálogo (`/productos/`), incluyendo búsqueda por
texto, filtrado por categoría, agrupación de variantes (presentaciones) y
cálculo de disponibilidad de stock, así como la vista individual de cada
producto (`/productos/<producto_id>`).
"""

# Módulo estándar para registrar trazas de diagnóstico en consola/archivo
import logging
# Componentes de Flask para blueprint, renderizado HTML, errores HTTP y lectura de query params
from flask import Blueprint, render_template, abort, request
# Modelos de Producto, VarianteProducto y Categoria para consultar catálogo y stock
from app.models.producto import Producto, VarianteProducto
from app.models.categoria import Categoria

# Logger específico del módulo para diagnósticos de stock y catálogo
logger = logging.getLogger(__name__)

# Blueprint de productos con prefijo `/productos`
productos_bp = Blueprint("productos", __name__, url_prefix="/productos")

# Longitud máxima permitida para el término de búsqueda ingresado por el usuario
MAX_BUSQUEDA = 50


@productos_bp.route("/")
def catalogo():
    """
    Muestra el catálogo público de productos agrupando sus presentaciones y calculando stock.

    Parámetros query string (opcionales):
      - `busqueda` o `q` (str): texto para filtrar por nombre, marca, descripción o categoría.
      - `categoria` (int): ID de la categoría seleccionada.
    Retorna: Plantilla `productos/catalogo.html` con productos agrupados, categorías y alertas.
    """
    # Se aceptan tanto `busqueda` (formularios internos) como `q` (estándar común en buscadores/API)
    busqueda_param = request.args.get('busqueda')
    if busqueda_param is None and 'q' in request.args:
        busqueda_param = request.args.get('q')

    # Si `categoria` no es numérica se ignora en vez de lanzar ValueError ante URLs manipuladas
    categoria = request.args.get('categoria', '').strip()
    categoria_id = int(categoria) if categoria and categoria.isdigit() else None

    mensaje_busqueda = None
    error_bd = None
    ejecutar_consulta = True
    busqueda_final = ""

    # Diferenciamos entre entrar a `/productos/` sin buscar (`None`) y enviar el buscador en blanco (`""`)
    if busqueda_param is not None:
        busqueda_limpia = busqueda_param.strip()

        # Se trunca a 50 caracteres para proteger la consulta `LIKE %...%` de entradas abusivas
        if len(busqueda_limpia) > MAX_BUSQUEDA:
            mensaje_busqueda = f"El término de búsqueda no puede superar los {MAX_BUSQUEDA} caracteres."
            busqueda_limpia = busqueda_limpia[:MAX_BUSQUEDA]

        if not busqueda_limpia:
            # Si enviaron el buscador vacío y sin categoría, ahorramos la consulta a MySQL y pedimos criterio
            if not categoria_id:
                mensaje_busqueda = "Escribe un término o elige una categoría para buscar."
                ejecutar_consulta = False
            busqueda_final = ""
        else:
            busqueda_final = busqueda_limpia
    else:
        busqueda_final = ""

    # Degradación controlada: si MySQL falla, se renderiza la plantilla vacía con aviso en vez de pantalla 500
    filas = []
    categorias = []
    try:
        categorias = Categoria.listar()
        if ejecutar_consulta:
            filas = Producto.listar_con_variantes(
                busqueda=busqueda_final if busqueda_final else None,
                categoria=categoria_id
            )
    except Exception:
        logger.exception(
            "Error al consultar el catálogo en MySQL (busqueda=%r, categoria=%r)",
            busqueda_final,
            categoria_id,
        )
        filas = []
        error_bd = "Ocurrió un error al consultar el catálogo en la base de datos. Por favor intenta nuevamente."

    # Como el JOIN SQL devuelve una fila por cada variante, agrupamos por `id_producto` para no repetir tarjetas
    productos = {}
    for fila in filas:
        id_producto = fila["id_producto"]
        if id_producto not in productos:
            productos[id_producto] = {
                "id_producto": id_producto,
                "nombre_producto": fila["nombre_producto"],
                "descripcion": fila["descripcion"],
                "marca": fila["marca"],
                "imagen_url": fila["imagen_url"],
                "categorias": fila["categorias"],
                "variantes": []
            }
        stock_var = int(fila.get("stock") or 0)
        precio_var = fila.get("precio")
        productos[id_producto]["variantes"].append({
            "id_variante": fila["id_variante"],
            "presentacion": fila["presentacion"],
            "precio": precio_var if precio_var is not None else 0,
            "stock": stock_var,
            "disponible": stock_var > 0
        })

    # Un producto figura disponible en catálogo si al menos una de sus presentaciones tiene stock > 0
    for idx, prod in enumerate(productos.values()):
        variantes = prod["variantes"]
        primera_con_stock = next((v for v in variantes if int(v.get("stock") or 0) > 0), None)
        disponible = primera_con_stock is not None
        prod["disponible"] = disponible
        prod["tiene_stock"] = disponible
        prod["total_stock"] = sum(int(v.get("stock") or 0) for v in variantes)

        if idx == 0:
            var_diag = primera_con_stock or (variantes[0] if variantes else {})
            id_var_diag = var_diag.get("id_variante")
            stock_diag = int(var_diag.get("stock") or 0)
            logger.debug("[DIAGNÓSTICO CATÁLOGO] id_producto: %s, id_variante: %s, stock: %s, disponible: %s",
                         prod.get('id_producto'), id_var_diag, stock_diag, disponible)

    return render_template(
        "productos/catalogo.html",
        productos=list(productos.values()),
        categorias=categorias,
        busqueda=busqueda_final,
        categoria_seleccionada=categoria,
        mensaje_busqueda=mensaje_busqueda,
        error_bd=error_bd,
        ejecutar_consulta=ejecutar_consulta
    )


@productos_bp.route("/<int:producto_id>")
def detalle(producto_id):
    """
    Muestra la ficha detallada de un producto con selector de presentación y recomendados.

    Parámetros:
      - URL `producto_id` (int): ID del producto a consultar.
      - Query `variante` (int, opcional): ID de presentación preseleccionada (ej. al venir desde Ofertas).
    Retorna: Plantilla `productos/detalle.html` o error HTTP 404 si el ID no existe.
    """
    # NOTA: `Producto.obtener_por_id` no filtra `activo = TRUE` y aquí tampoco se valida `producto.get("activo")`;
    # un producto desactivado por el admin no sale en `/productos/`, pero sigue visible entrando por URL directa.
    producto = Producto.obtener_por_id(producto_id)
    if not producto:
        abort(404)

    variantes = VarianteProducto.listar_por_producto(producto_id) or []

    # Normalizamos stock a `int` para evitar fallos si alguna fila trae `None` desde la BD
    for v in variantes:
        stock_v = int(v.get("stock") or 0)
        v["stock"] = stock_v
        v["disponible"] = stock_v > 0

    # Permite preseleccionar una presentación específica al llegar desde un enlace de oferta
    variante_param = request.args.get("variante", type=int)
    variante_seleccionada = None
    if variante_param:
        variante_seleccionada = next((v for v in variantes if v["id_variante"] == variante_param), None)

    # Priorizamos mostrar de entrada una presentación que sí tenga unidades para facilitar la compra inmediata
    if not variante_seleccionada and variantes:
        variante_seleccionada = next((v for v in variantes if int(v.get("stock") or 0) > 0), variantes[0])

    if variante_seleccionada is not None:
        stock_seleccionado = int(variante_seleccionada.get("stock") or 0)
        disponible = stock_seleccionado > 0
    else:
        stock_seleccionado = 0
        disponible = False

    id_var_sel = variante_seleccionada.get("id_variante") if variante_seleccionada else None
    logger.debug("[DIAGNÓSTICO DETALLE] id_producto: %s, id_variante: %s, stock: %s, disponible: %s",
                 producto_id, id_var_sel, stock_seleccionado, disponible)

    producto["disponible"] = disponible
    producto["tiene_stock"] = disponible

    # TODO: `producto` no tiene clave `'id_categoria'` porque las categorías viven en `productos_categorias`
    # (`obtener_por_id` devuelve `'categoria_ids'`), por lo que `producto.get('id_categoria')` siempre pasa `None`
    # y `obtener_relacionados` retorna una lista vacía `[]`.
    relacionados = Producto.obtener_relacionados(
        producto_id, 
        producto.get('id_categoria'), 
        limite=4
    )
    
    return render_template(
        "productos/detalle.html", 
        producto=producto, 
        variantes=variantes,
        variante_seleccionada=variante_seleccionada,
        disponible=disponible,
        relacionados=relacionados
    )
