"""Arranque de QGIS sin interfaz para correr scripts de mapasbio.

Cómo usarlo en Windows (OSGeo4W o el instalador de QGIS):

1. Corre tu script con el Python de QGIS desde Git Bash, en una sola línea (solo el método
   PYTHONPATH; en Windows separa con ``;``):

       PYTHONPATH="<RAIZ_PLUGIN>;<RAIZ_PLUGIN>/.venv-qgis/Lib/site-packages" "<QGIS>/bin/python-qgis-ltr.bat" "<ruta>/mi_script.py"

   donde ``<QGIS>`` es p. ej. ``/c/Program Files/QGIS 3.34.0`` (``python-qgis.bat`` si instalaste
   la versión más reciente y no la LTR). La segunda ruta aporta pandas y PyYAML desde
   ``.venv-qgis`` (ver README; sin verificar con un QGIS real). ``<RAIZ_PLUGIN>`` va en forma
   Windows (``C:/Users/...``, de ``cygpath -m``): Git Bash no traduce ``/c/...`` dentro de un
   PYTHONPATH separado con ``;``.
2. Dentro del script:

       from mapasbio.qgis.correr import iniciar_qgis, cerrar_qgis
       app = iniciar_qgis()
       try:
           ...  # funciones de mapasbio.qgis.capas
       finally:
           cerrar_qgis(app)

Nunca instales nada con pip en el Python de QGIS (``pip install -e .`` metería rasterio, con su
propio GDAL, y pide permisos de administrador bajo ``Program Files``): ``mapasbio`` se encuentra
solo por el PYTHONPATH de arriba.
Dentro de la consola de Python de QGIS no hace falta llamar a ``iniciar_qgis``.
"""
from __future__ import annotations

import os
import sys

from qgis.core import QgsApplication


def iniciar_qgis() -> QgsApplication:
    app = QgsApplication([], False)
    app.initQgis()
    plugins = os.path.join(QgsApplication.prefixPath(), "python", "plugins")
    if os.path.isdir(plugins) and plugins not in sys.path:
        sys.path.append(plugins)
    from processing.core.Processing import Processing

    Processing.initialize()
    return app


def cerrar_qgis(app: QgsApplication) -> None:
    app.exitQgis()
