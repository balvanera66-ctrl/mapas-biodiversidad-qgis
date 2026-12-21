"""Modo en vivo: correr los scripts del proyecto dentro del QGIS abierto.

``qgis`` se importa solo dentro de las funciones que lo necesitan, para que ``linea_correr`` y
``correr_script`` funcionen (y se prueben) con Python normal.
"""
from __future__ import annotations

import os
import runpy
from pathlib import Path

_RAIZ_PLUGIN = Path(__file__).resolve().parents[2]  # carpeta que contiene correr_en_qgis.py


def en_vivo() -> bool:
    """True si corre dentro de un QGIS con ventana (``qgis.utils.iface`` existe)."""
    try:
        import qgis.utils
    except ImportError:
        return False
    return getattr(qgis.utils, "iface", None) is not None


def linea_correr(script: Path) -> str:
    """Línea única para la herramienta de correr código del QGIS MCP."""
    raiz = _RAIZ_PLUGIN
    rutas = [str(raiz), str(raiz / ".venv-qgis" / "Lib" / "site-packages")]
    return (
        "import sys; "
        f"sys.path[:0] = [p for p in [r\"{rutas[0]}\", r\"{rutas[1]}\"] if p not in sys.path]; "
        "from mapasbio.qgis.vivo import correr_script; "
        f"correr_script(r\"{script}\")"
    )


def correr_script(script: Path) -> None:
    """Corre un script de ``<proyecto>/scripts/`` como ``__main__``."""
    script = Path(script).resolve()
    if script.parent.name != "scripts" or not (script.parent.parent / "proyecto.yaml").is_file():
        raise ValueError(
            f"{script} no está en la carpeta scripts/ de un proyecto (con proyecto.yaml)"
        )
    runpy.run_path(str(script), run_name="__main__")


def _misma_ruta(a, b) -> bool:
    norm = lambda r: os.path.normcase(str(Path(r).resolve()))  # noqa: E731
    return norm(a) == norm(b)


def _leer(proyecto, qgz: Path) -> None:
    if not proyecto.read(str(qgz)):
        raise RuntimeError(f"No se pudo leer el proyecto {qgz.name} (¿dañado o bloqueado?)")


def _guardar(proyecto, qgz: Path) -> None:
    if not proyecto.write(str(qgz)):
        raise RuntimeError(f"No se pudo guardar el proyecto {qgz.name}")


def proyecto_destino(qgz: Path):
    """Proyecto de QGIS donde un script debe trabajar: el abierto (en vivo) o uno nuevo."""
    from qgis.core import QgsProject

    qgz = Path(qgz)
    if not en_vivo():
        proyecto = QgsProject()
        if qgz.exists():
            _leer(proyecto, qgz)
        return proyecto
    proyecto = QgsProject.instance()
    abierto = proyecto.fileName()
    if abierto:
        if not _misma_ruta(abierto, qgz):
            raise ValueError(f"En QGIS está abierto otro proyecto: {Path(abierto).name}")
        return proyecto
    if proyecto.isDirty():
        raise ValueError("El proyecto abierto en QGIS tiene cambios sin guardar; guárdalo o ciérralo")
    if qgz.exists():
        _leer(proyecto, qgz)
    else:
        _guardar(proyecto, qgz)
    return proyecto
