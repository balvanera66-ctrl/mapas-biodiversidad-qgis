"""Modo en vivo: correr los scripts del proyecto dentro del QGIS abierto.

``qgis`` se importa solo dentro de las funciones que lo necesitan, para que ``linea_correr`` y
``correr_script`` funcionen (y se prueben) con Python normal.
"""
from __future__ import annotations

import os
import runpy
import sys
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


def _abierto() -> str:
    """Archivo del proyecto abierto en QGIS ("" si no se ha guardado)."""
    from qgis.core import QgsProject

    return QgsProject.instance().fileName()


def correr_script(script: Path) -> None:
    """Corre un script de ``<proyecto>/scripts/`` como ``__main__``."""
    script = Path(script).resolve()
    if script.parent.name != "scripts" or not (script.parent.parent / "proyecto.yaml").is_file():
        raise ValueError(
            f"{script} no está en la carpeta scripts/ de un proyecto (con proyecto.yaml)"
        )
    if en_vivo():  # lo que el script cambie en el proyecto abierto queda trazado a él
        from mapasbio.proyecto import registrar

        # aunque el script use QgsProject.instance() sin proyecto_destino, no toca el proyecto de otro estudio
        abierto = _abierto()
        if abierto and not _misma_ruta(abierto, script.parent.parent / "05_mapas" / "mapa.qgz"):
            raise ValueError(f"En QGIS está abierto otro proyecto: {abierto}. Ciérralo (o abre el "
                             f"05_mapas/mapa.qgz de este estudio) antes de correr {script.name}.")
        registrar(script.parent.parent, f"script corrido en vivo: {script.name}")
    argv = sys.argv
    sys.argv = [str(script)]  # dentro de QGIS sys.argv es el de QGIS; componer_mapa mira el script que corre
    try:
        runpy.run_path(str(script), run_name="__main__")
    finally:
        sys.argv = argv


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
        _ver_registros(proyecto)
    else:
        _guardar(proyecto, qgz)
    return proyecto


def _ver_registros(proyecto) -> None:
    """Acerca el lienzo a "Registros": un .qgz guardado sin ventana no trae vista y se vería en blanco."""
    from qgis.utils import iface

    lienzo = iface.mapCanvas()
    capas = proyecto.mapLayersByName("Registros")
    if capas:
        lienzo.setExtent(lienzo.mapSettings().layerExtentToOutputExtent(capas[0], capas[0].extent()))
    else:
        lienzo.zoomToFullExtent()
    lienzo.refresh()


GRUPOS = {"depuracion": "02 Depuración", "capas": "03 Capas", "satelite": "04 Satélite", "mapa": "05 Mapa"}


def grupo_de_fase(qp, fase: str):
    """Grupo del árbol de capas de la fase (lo crea abajo del árbol si no existe)."""
    if fase not in GRUPOS:
        raise ValueError(f"Fase desconocida: {fase} (usa {', '.join(GRUPOS)})")
    raiz = qp.layerTreeRoot()
    grupo = raiz.findGroup(GRUPOS[fase])
    if grupo is None:  # en el orden de las fases (02, 03, 04, 05), cree el que cree primero
        posicion = sum(1 for f in list(GRUPOS)[:list(GRUPOS).index(fase)] if raiz.findGroup(GRUPOS[f]))
        grupo = raiz.insertGroup(posicion, GRUPOS[fase])
    return grupo


def en_grupo_de_trabajo(qp, capa) -> bool:
    """True si la capa está en un grupo de trabajo (02, 03, 04): no entra en el mapa final por sí sola."""
    nodo = qp.layerTreeRoot().findLayer(capa.id())
    padre = nodo.parent() if nodo is not None else None
    while padre is not None and padre.parent() is not None:  # sube hasta justo debajo de la raíz
        if padre.name() in [GRUPOS[f] for f in GRUPOS if f != "mapa"]:
            return True
        padre = padre.parent()
    return False


def _clave_fuente(capa) -> str:
    ruta, _, resto = capa.source().partition("|")
    return os.path.normcase(os.path.abspath(ruta)) + "|" + resto


def poner_en_grupo(qp, fase: str, capa, posicion: int = -1) -> None:
    """Pone la capa (ya registrada en el proyecto) en el grupo de la fase, moviéndola si estaba en otro lado.

    Conserva el id de la capa, su estilo y si está encendida."""
    grupo = grupo_de_fase(qp, fase)
    nodo = qp.layerTreeRoot().findLayer(capa.id())
    if nodo is not None and nodo.parent() is grupo:
        return
    if nodo is None:
        grupo.insertLayer(posicion, capa) if posicion >= 0 else grupo.addLayer(capa)
        return
    copia = nodo.clone()
    nodo.parent().removeChildNode(nodo)
    grupo.insertChildNode(posicion if posicion >= 0 else len(grupo.children()), copia)


def cargar_en_grupo(qp, fase: str, capas: list) -> list:
    """Carga cada (ruta, nombre) en el grupo de la fase y devuelve las capas; si la fuente ya estaba
    cargada en el grupo, se reemplaza (no se duplica)."""
    from mapasbio.qgis.capas import _abrir

    grupo = grupo_de_fase(qp, fase)
    cargadas = []
    for ruta, nombre in capas:
        capa = _abrir(Path(ruta))[0]
        capa.setName(nombre)
        posicion = len(grupo.children())
        for hijo in list(grupo.findLayers()):
            if hijo.layer() is not None and _clave_fuente(hijo.layer()) == _clave_fuente(capa):
                posicion = grupo.children().index(hijo)
                qp.removeMapLayer(hijo.layerId())  # quita también el nodo del árbol
        qp.addMapLayer(capa, False)
        grupo.insertLayer(min(posicion, len(grupo.children())), capa)
        cargadas.append(capa)
    return cargadas


def cargar_marcados(qp, marcado_csv: Path):
    """Capa de trabajo "Registros marcados" (en memoria: no entra en la foto de cambios) en el grupo de
    depuración, categorizada por ``motivos`` (vacío = "conservado"). Se reemplaza si ya existía."""
    from qgis.core import (
        QgsCategorizedSymbolRenderer, QgsFeature, QgsMarkerSymbol, QgsRendererCategory, QgsVectorLayer,
    )

    from mapasbio.mapa_textos import PALETA
    from mapasbio.qgis.capas import cargar_puntos

    origen = cargar_puntos(Path(marcado_csv), "EPSG:4326")
    capa = QgsVectorLayer("Point?crs=EPSG:4326", "Registros marcados", "memory")
    capa.dataProvider().addAttributes(origen.fields().toList())
    capa.updateFields()
    capa.dataProvider().addFeatures([QgsFeature(f) for f in origen.getFeatures()])
    capa.updateExtents()
    for vieja in qp.mapLayersByName("Registros marcados"):
        qp.removeMapLayer(vieja.id())
    campo = "coalesce(nullif(\"motivos\", ''), 'conservado')"
    valores = sorted({(f["motivos"] if isinstance(f["motivos"], str) and f["motivos"] else "conservado")
                      for f in capa.getFeatures()})
    categorias = []
    for i, valor in enumerate(valores):
        color = "#9e9e9e" if valor == "conservado" else PALETA[i % len(PALETA)]
        simbolo = QgsMarkerSymbol.createSimple({"name": "circle", "color": color,
                                                "outline_color": "#333333", "size": "2.2"})
        categorias.append(QgsRendererCategory(valor, simbolo, valor))
    capa.setRenderer(QgsCategorizedSymbolRenderer(campo, categorias))
    qp.addMapLayer(capa, False)
    grupo_de_fase(qp, "depuracion").insertLayer(0, capa)
    return capa
