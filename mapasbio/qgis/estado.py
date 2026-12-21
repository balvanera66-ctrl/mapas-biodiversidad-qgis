"""Foto del proyecto QGIS (capas, elementos del layout, extensión, puntos) para detectar cambios a mano."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from qgis.core import QgsLayoutItemLabel, QgsLayoutItemMap, QgsLayoutItemPage, QgsProject, QgsVectorLayer
from qgis.PyQt.QtXml import QDomDocument

ARCHIVO = "05_mapas/estado/foto.json"


def _sha1(texto: str) -> str:
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()


def _clave_capa(capa, proyecto: Path) -> str:
    ruta, *partes = capa.source().split("|")
    fuente = Path(ruta)
    try:
        clave = fuente.resolve().relative_to(Path(proyecto).resolve()).as_posix()
    except (ValueError, OSError):
        clave = fuente.as_posix()  # fuera del proyecto: ruta absoluta
    nombre = next((p for p in partes if p.startswith("layername=")), "")
    return f"{clave}|{nombre}" if nombre else clave


def _estilo_hash(capa) -> str:
    doc = QDomDocument()
    capa.exportNamedStyle(doc)
    return _sha1(doc.toString())


def _puntos_hash(qp: QgsProject) -> str:
    capas = qp.mapLayersByName("Registros")
    if not capas:
        return ""
    capa = capas[0]
    ident = capa.fields().indexOf("id_registro")
    filas = sorted((f.geometry().asWkt(6), str(f.attribute(ident)) if ident >= 0 else "")
                   for f in capa.getFeatures())
    return _sha1(json.dumps(filas))


def foto(qp: QgsProject, proyecto: Path) -> dict:
    capas = {}
    for capa in qp.mapLayers().values():
        if capa.providerType() in ("memory", "virtual") or not Path(capa.source().split("|")[0]).is_file():
            continue  # sin archivo (memoria, WMS...): no se puede nombrar ni reaplicar desde las opciones
        capas[_clave_capa(capa, proyecto)] = {
            "nombre": capa.name(),
            "visible": bool(qp.layerTreeRoot().findLayer(capa.id()) and
                            qp.layerTreeRoot().findLayer(capa.id()).isVisible()),
            "filtro": capa.subsetString() if isinstance(capa, QgsVectorLayer) else "",
            "estilo_hash": _estilo_hash(capa),
        }
    elementos, extension = {}, None
    layout = qp.layoutManager().layoutByName("Mapa")
    for item in (layout.items() if layout else []):
        if not hasattr(item, "uuid") or isinstance(item, QgsLayoutItemPage):
            continue
        pos, tam = item.positionWithUnits(), item.sizeWithUnits()
        elementos[item.uuid()] = {"id": item.id(), "tipo": type(item).__name__,
                                  "pos": [pos.x(), pos.y(), tam.width(), tam.height()]}
        if isinstance(item, QgsLayoutItemLabel):
            elementos[item.uuid()]["texto"] = item.text()
        if isinstance(item, QgsLayoutItemMap) and item.id() == "mapa":
            e = item.extent()
            extension = [e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()]
    return {"capas": capas, "elementos": elementos, "extension": extension, "puntos_hash": _puntos_hash(qp)}


def guardar_foto(proyecto: Path, foto: dict) -> Path:
    archivo = Path(proyecto) / ARCHIVO
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(json.dumps(foto, ensure_ascii=False, indent=2), encoding="utf-8")
    return archivo


def leer_foto(proyecto: Path) -> dict | None:
    archivo = Path(proyecto) / ARCHIVO
    return json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else None
