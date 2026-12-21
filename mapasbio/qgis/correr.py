"""Arranque de QGIS sin interfaz para correr scripts de mapasbio.

Cómo usarlo en Windows (OSGeo4W o el instalador de QGIS):

1. Corre tu script con el Python de QGIS desde Git Bash, en una sola línea, a través del
   lanzador de la raíz del plugin (el ``.bat`` de QGIS borra ``PYTHONPATH``):

       "<QGIS>/bin/python-qgis-ltr.bat" "<RAIZ_PLUGIN>/correr_en_qgis.py" "<ruta>/mi_script.py"

   donde ``<QGIS>`` es la carpeta de QGIS en forma corta, sin espacios (``cygpath -m -s``, p. ej.
   ``C:/PROGRA~1/QGIS34~1.16``): con espacios en el ``.bat`` y en el script, ``cmd`` quita las
   comillas y falla. ``python-qgis.bat`` si instalaste la versión más reciente y no la LTR.
2. Dentro del script:

       from mapasbio.qgis.correr import iniciar_qgis, cerrar_qgis
       app = iniciar_qgis()
       try:
           ...  # funciones de mapasbio.qgis.capas
       finally:
           cerrar_qgis(app)

Nunca instales nada con pip en el Python de QGIS (``pip install -e .`` metería rasterio, con su
propio GDAL, y pide permisos de administrador bajo ``Program Files``): ``mapasbio`` se encuentra
solo por el lanzador de arriba.
Dentro de la consola de Python de QGIS no hace falta llamar a ``iniciar_qgis``.
"""
from __future__ import annotations

import os
import sys

from qgis.core import QgsApplication

from mapasbio.qgis.vivo import en_vivo


def iniciar_qgis() -> QgsApplication:
    if en_vivo():  # ya hay un QGIS con ventana: no se crea otra aplicación
        return QgsApplication.instance()
    # sin esto GDAL escribe .aux.xml junto a cada raster que lee, también en 00_originales/
    os.environ.setdefault("GDAL_PAM_ENABLED", "NO")
    app = QgsApplication([], False)
    app.initQgis()
    plugins = os.path.join(QgsApplication.prefixPath(), "python", "plugins")
    if os.path.isdir(plugins) and plugins not in sys.path:
        sys.path.append(plugins)
    from processing.core.Processing import Processing

    Processing.initialize()
    return app


def cerrar_qgis(app: QgsApplication) -> None:
    # Con el lanzador correr_en_qgis.py el proceso termina con os._exit: exitQgis no hace falta y, si el
    # script falló a medio proceso, tronaba dentro de exitQgis (segmentation fault) y se perdía su código.
    if en_vivo() or os.environ.get("MAPASBIO_LANZADOR") == "1":
        return
    app.exitQgis()
