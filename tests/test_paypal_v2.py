"""
Archivo histórico conservado tras retirar la antigua integración PayPal v2.

Las pruebas de `TestPayPalService` y `TestPayPalRoutes` fueron unificadas en
`tests/test_pagos.py` bajo `pagos_bp` y `app/services/pagos_paypal.py`.
NOTA: Este módulo no contiene clases `TestCase`, por lo que al ejecutar
`unittest` reporta 0 pruebas sin generar error.
"""

import unittest

if __name__ == "__main__":
    unittest.main()
