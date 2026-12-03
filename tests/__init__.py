"""
Paquete `tests` — Suite de pruebas automatizadas del proyecto Beer House.

Incluye pruebas unitarias puras (edad, validaciones, utilidades de reportes y
cliente PayPal mockeado) y pruebas de integración contra MySQL que restauran
el estado original de los datos y el stock al finalizar (`tearDownClass`).

Ejecutar toda la suite desde la raíz del proyecto:
    python -m unittest discover -s tests
"""
