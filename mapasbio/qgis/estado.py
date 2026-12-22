"""Foto del proyecto QGIS (capas, elementos del layout, extensión, puntos) para detectar cambios a mano."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from qgis.core import (
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemPage,
    QgsPrintLayout,
    QgsProject,
    QgsReadWriteContext,
    QgsVectorLayer,
)
from qgis.PyQt.QtXml import QDomDocument

from mapasbio import cambios
from mapasbio.mapa_opciones import guardar_opciones, leer_opciones
from mapasbio.mapa_textos import leer_capas
from mapasbio.proyecto import registrar

ARCHIVO = "05_mapas/estado/foto.json"
APLICADO = "05_mapas/estado/aplicado.json"  # opciones e ids de la última composición hecha
MANUALES = "05_mapas/elementos_manuales"
ESTILOS = "05_mapas/estilos"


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
    huellas = dict.fromkeys(cambios.HUELLAS)  # lo que las opciones no describen
    for item in (layout.items() if layout else []):
        if isinstance(item, QgsLayoutItemMap) and item.id() in ("mapa", "mapa_ubicacion"):
            huellas["capas_mapa" if item.id() == "mapa" else "capas_ubicacion"] = (
                [c.id() for c in item.layers()] if item.keepLayerSet() else "proyecto")
        if isinstance(item, QgsLayoutItemMap) and item.id() == "mapa":
            e = item.extent()
            extension = [e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()]
            huellas["cuadricula"] = next((g.intervalX() for g in item.grids().asList()
                                          if g.name() == "cuadricula"), None)
        elif isinstance(item, QgsLayoutItemMap) and item.id() == "mapa_ubicacion":
            e = item.extent()
            huellas["ubicacion"] = [e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()]
        elif isinstance(item, QgsLayoutItemLegend) and item.id() == "leyenda":
            huellas["leyenda"] = "auto" if item.autoUpdateModel() else _arbol_hash(item.model().rootGroup())
    return {"capas": capas, "elementos": elementos, "extension": extension, "puntos_hash": _puntos_hash(qp),
            **huellas}


def _arbol_hash(grupo) -> str:
    doc = QDomDocument()
    raiz = doc.createElement("leyenda")
    doc.appendChild(raiz)
    grupo.writeXml(raiz, QgsReadWriteContext())
    return _sha1(doc.toString())


def guardar_foto(proyecto: Path, foto: dict) -> Path:
    archivo = Path(proyecto) / ARCHIVO
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(json.dumps(foto, ensure_ascii=False, indent=2), encoding="utf-8")
    return archivo


def leer_foto(proyecto: Path) -> dict | None:
    archivo = Path(proyecto) / ARCHIVO
    return json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else None


def guardar_aplicado(proyecto: Path, datos: dict) -> Path:
    archivo = Path(proyecto) / APLICADO
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return archivo


def leer_aplicado(proyecto: Path) -> dict | None:
    archivo = Path(proyecto) / APLICADO
    return json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else None


def _guardar_xml(item, archivo: Path) -> None:
    doc = QDomDocument()
    raiz = doc.createElement("Elementos")
    doc.appendChild(raiz)
    item.writeXml(raiz, doc, QgsReadWriteContext())
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(doc.toString(), encoding="utf-8")


def _guardar_estilo(qp: QgsProject, proyecto: Path, opciones: dict, dif: dict) -> bool:
    """Guarda el estilo de la capa en un .qml y lo anota en opciones["capas"]; False si no se puede."""
    capa = next((c for c in qp.mapLayers().values() if _clave_capa(c, proyecto) == dif["clave"]), None)
    i = cambios._indice_capa(opciones.get("capas") or [], dif["clave"])
    if capa is None or i is None:
        return False
    archivo, _, nombre = dif["clave"].partition("|layername=")
    relativa = f"{ESTILOS}/{Path(archivo).stem}{'_' + nombre if nombre else ''}.qml"
    (proyecto / ESTILOS).mkdir(parents=True, exist_ok=True)
    if not capa.saveNamedStyle(str(proyecto / relativa))[1]:
        return False
    entrada = opciones["capas"][i]
    entrada = dict(entrada) if isinstance(entrada, dict) else {"ruta": entrada}
    entrada["estilo"] = relativa
    if dif["tipo"] == "capa_nueva":
        entrada["nombre"] = capa.name()
    opciones["capas"][i] = entrada
    return True


def sincronizar_cambios(proyecto: Path, qp: QgsProject) -> list[str]:
    """Copia lo hecho a mano en QGIS desde la última foto: opciones, elementos manuales y estilos.

    Devuelve las líneas (MANUAL) que también se anotan en la bitácora. Los cambios en los puntos
    solo se anotan.
    """
    proyecto = Path(proyecto)
    ahora, antes = foto(qp, proyecto), leer_foto(proyecto)
    if antes is None:
        guardar_foto(proyecto, ahora)
        return []
    difs = cambios.diferencias(antes, ahora)
    layout = qp.layoutManager().layoutByName("Mapa")
    lineas = []
    if layout is None and antes["elementos"]:
        # composición borrada (p. ej. para cambiar la hoja): no es quitar cada elemento; se vuelve a armar
        # con las opciones y los elementos manuales guardados
        difs = [d for d in difs if d["tipo"] not in ("elemento_quitado", "extension") + cambios.HUELLAS]
        lineas.append("(MANUAL) composición 'Mapa' borrada: se vuelve a armar")
        registrar(proyecto, lineas[0])
    opciones = leer_opciones(proyecto)
    base = dict(opciones)
    if "capas" not in base:  # sin "capas" el mapa usa todas las de capas.json
        base["capas"] = [c["ruta"] for c in leer_capas(proyecto)]
    nuevas, pendientes = cambios.aplicar_diferencias(base, difs)
    for d in difs:
        linea = cambios.linea_bitacora(d)
        manual = d["clave"] in ahora["elementos"] or d["clave"] in antes["elementos"]
        manual = manual and not cambios._conocido(d["id"])
        if d["tipo"] in ("estilo", "capa_nueva"):
            if not _guardar_estilo(qp, proyecto, nuevas, d) and d["tipo"] == "estilo":
                linea = linea.replace("(MANUAL) ", "(MANUAL) revisar a mano: ", 1)
        elif manual and d["tipo"] == "elemento_quitado":
            (proyecto / MANUALES / f"{d['clave'].strip('{}')}.xml").unlink(missing_ok=True)
        elif manual and layout is not None and layout.itemByUuid(d["clave"]) is not None:
            _guardar_xml(layout.itemByUuid(d["clave"]), proyecto / MANUALES / f"{d['clave'].strip('{}')}.xml")
        elif d in pendientes and d["tipo"] not in ("puntos",) + cambios.HUELLAS:
            # los puntos los revisa quien aprueba; leyenda, ubicación y cuadrícula se conservan al recomponer
            linea = linea.replace("(MANUAL) ", "(MANUAL) revisar a mano: ", 1)
        registrar(proyecto, linea)
        lineas.append(linea)
    if "capas" not in opciones and nuevas["capas"] == base["capas"]:
        del nuevas["capas"]
    if nuevas != opciones:
        guardar_opciones(proyecto, nuevas)
    guardar_foto(proyecto, ahora)
    return lineas


def poner_elementos_manuales(layout: QgsPrintLayout, proyecto: Path) -> list[str]:
    """Pone en la composición los elementos de 05_mapas/elementos_manuales/; los ilegibles se anotan."""
    proyecto = Path(proyecto)
    carpeta = proyecto / MANUALES
    lineas = []
    for archivo in sorted(carpeta.glob("*.xml")) if carpeta.is_dir() else []:
        doc = QDomDocument()
        try:
            leido = doc.setContent(archivo.read_text(encoding="utf-8"))[0]
        except (OSError, UnicodeDecodeError):
            leido = False
        if not (leido and layout.addItemsFromXml(doc.documentElement(), doc, QgsReadWriteContext())):
            linea = f"(MANUAL) revisar a mano: {MANUALES}/{archivo.name}"
            registrar(proyecto, linea)
            lineas.append(linea)
    return lineas
