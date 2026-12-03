"""
Módulo de rutas para la visualización pública de categorías de productos.

Expone la vista `/categorias`, permitiendo al visitante explorar las familias de
licores registradas en la base de datos antes de filtrar el catálogo.
"""

from flask import Blueprint, render_template
from app.models.categoria import Categoria

# Se omite url_prefix para que la ruta quede limpia en `/categorias` y no en `/categorias/categorias`
categorias_bp = Blueprint("categorias", __name__)  # Sin url_prefix para no crear /categorias/categorias


@categorias_bp.route("/categorias")
def index():
    """
    Muestra la cuadrícula pública de categorías disponibles en la tienda.

    Parámetros: Ninguno.
    Retorna: HTML renderizado de `categorias.html` con la lista `categorias`.
    """
    # NOTA: A diferencia de `/` (`inicio`) y `/productos/` (`catalogo`), aquí no se envuelve
    # `Categoria.listar()` en `try/except`, por lo que una caída temporal de MySQL causará error 500.
    categorias = Categoria.listar()
    return render_template("categorias.html", categorias=categorias)
