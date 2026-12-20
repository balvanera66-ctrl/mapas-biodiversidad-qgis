"""Arranque de QGIS sin interfaz para correr scripts de mapasbio.

Cómo usarlo en Windows (OSGeo4W o el instalador de QGIS):

1. Abre la "OSGeo4W Shell" o una terminal en la carpeta de instalación de QGIS
   (por ejemplo ``C:\\Program Files\\QGIS 3.34.0\\bin``).
2. Corre tu script con el Python de QGIS:

       python-qgis-ltr.bat ruta\\a\\mi_script.py

   (si instalaste la versión más reciente y no la LTR, usa ``python-qgis.bat``).
3. Dentro del script:

       from mapasbio.qgis.correr import iniciar_qgis, cerrar_qgis
       app = iniciar_qgis()
       try:
           ...  # funciones de mapasbio.qgis.capas
       finally:
           cerrar_qgis(app)

Para que ``mapasbio`` se pueda importar, instálalo con ese mismo Python
(``python-qgis-ltr.bat -m pip install -e .`` desde la carpeta del repositorio).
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
