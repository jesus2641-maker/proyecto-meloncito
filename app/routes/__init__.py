"""
Paquete de rutas (Blueprints) de la aplicación Beer House.

Agrupa los módulos de controladores divididos por dominio funcional (autenticación,
catálogo, carrito, paneles por rol, pagos y API) para mantener el código desacoplado.
"""

# Se reexportan los blueprints iniciales para permitir importaciones cortas desde `app.routes`
# NOTA: Aquí solo se reexportan 5 de los 10 blueprints existentes; `api_bp`, `categorias_bp`,
# `edad_bp`, `pagos_bp` y `trabajador_bp` no están incluidos en `__all__`, por lo que `create_app()`
# importa los 10 directamente desde cada submódulo (`app.routes.<modulo>`).
from app.routes.auth import auth_bp
from app.routes.productos import productos_bp
from app.routes.carrito import carrito_bp
from app.routes.admin import admin_bp
from app.routes.cuenta import cuenta_bp

# Lista explícita de objetos expuestos cuando se hace `from app.routes import *`
__all__ = [
    "auth_bp",
    "productos_bp",
    "carrito_bp",
    "admin_bp",
    "cuenta_bp",
]