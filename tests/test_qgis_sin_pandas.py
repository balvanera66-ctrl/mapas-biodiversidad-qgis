"""Los módulos de mapasbio.qgis deben importar en el Python de QGIS aunque no tenga pandas."""
import subprocess
import sys

_CODIGO = r"""
import sys, types
from unittest.mock import MagicMock
for nombre in ("qgis", "qgis.core", "qgis.PyQt", "qgis.PyQt.QtCore", "qgis.PyQt.QtGui", "qgis.PyQt.QtXml",
               "processing"):
    m = types.ModuleType(nombre)
    m.__getattr__ = lambda attr: MagicMock()  # QGIS falso: cualquier nombre existe
    sys.modules[nombre] = m
sys.modules["pandas"] = None  # import pandas -> ImportError
import mapasbio.qgis.capas, mapasbio.qgis.mapa, mapasbio.qgis.modelo, mapasbio.qgis.web, mapasbio.qgis.coropleta
"""


def test_modulos_qgis_importan_sin_pandas():
    r = subprocess.run([sys.executable, "-c", _CODIGO], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
