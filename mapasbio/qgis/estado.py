"""Foto del proyecto QGIS (capas, elementos del layout, extensión, puntos) para detectar cambios a mano."""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from qgis.core import (
    NULL,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemPage,
    QgsLayoutItemShape,
    QgsMapLayer,
    QgsPrintLayout,
    QgsProject,
    QgsReadWriteContext,
    QgsVectorLayer,
)
from qgis.PyQt.QtXml import QDomDocument

from mapasbio import cambios
from mapasbio.mapa_opciones import guardar_opciones, leer_opciones
from mapasbio.mapa_textos import capas_por_omision, leer_capas
from mapasbio.proyecto import escribir_atomico, registrar
from mapasbio.qgis.vivo import en_grupo_de_trabajo

ARCHIVO = "05_mapas/estado/foto.json"
APLICADO = "05_mapas/estado/aplicado.json"  # opciones e ids de la última composición hecha
MANUALES = "05_mapas/elementos_manuales"
ESTILOS = "05_mapas/estilos"
_FORMAS = {QgsLayoutItemShape.Ellipse: "elipse", QgsLayoutItemShape.Rectangle: "rectángulo",
           QgsLayoutItemShape.Triangle: "triángulo"}


def _sha1(texto: str) -> str:
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()


def _sha1_xml(texto: str) -> str:
    # Qt escribe los atributos en otro orden en cada proceso (semilla de QHash): se ordenan antes del hash
    return _sha1(ET.canonicalize(texto))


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
    # solo lo visual: con todo el .qml, una columna nueva (p. ej. "fuente" de un punto aprobado) parecía estilo
    capa.exportNamedStyle(doc, QgsReadWriteContext(),
                          QgsMapLayer.Symbology | QgsMapLayer.Labeling | QgsMapLayer.Rendering)
    return _sha1_xml(doc.toString())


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
        if en_grupo_de_trabajo(qp, capa):
            continue  # capas de trabajo de las fases 02-04: el mapa final no las adopta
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
        if isinstance(item, QgsLayoutItemShape):
            elementos[item.uuid()]["forma"] = _FORMAS.get(item.shapeType(), "forma")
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
    # la ruta (barras) y el orden personalizado cambian al guardar y releer el proyecto sin que nadie edite
    texto = re.sub(r"<custom-order.*?(?:/>|</custom-order>)", "",
                   re.sub(r' source="[^"]*"', "", doc.toString()), flags=re.S)
    # QGIS con ventana guarda en cada capa su nombre en caché ("cached_name"); sin ventana queda <Option/>
    arbol = ET.fromstring(texto)
    for mapa in arbol.iter("Option"):
        for opcion in [o for o in mapa if o.get("name") == "cached_name"]:
            mapa.remove(opcion)
        if mapa.get("type") == "Map" and len(mapa) == 0:
            mapa.attrib.clear()
            mapa.text = None  # el salto de línea que quedaba dentro lo hacía distinto de <Option/>
    return _sha1_xml(ET.tostring(arbol, encoding="unicode"))


def guardar_foto(proyecto: Path, foto: dict) -> Path:
    archivo = Path(proyecto) / ARCHIVO
    escribir_atomico(archivo, lambda t: t.write_text(json.dumps(foto, ensure_ascii=False, indent=2), encoding="utf-8"))
    return archivo


# qué pasa si el usuario borra el archivo dañado (se dice en el error: no se toma por ausente)
_SI_SE_BORRA = {
    ARCHIVO: "la próxima composición empieza una foto nueva y se pierde la detección de los cambios hechos a "
             "mano en QGIS desde la última composición (revísalos antes)",
    APLICADO: "la próxima composición rehace 'Mapa' entera (deja la anterior en 05_mapas/estado/mapa_v1.qgz; "
              "para volver a ella, cópiala encima de 05_mapas/mapa.qgz) y se pierden los ajustes hechos a mano "
              "que las opciones no describen",
}


def _leer_estado(proyecto: Path, relativa: str, falta) -> dict | None:
    """JSON de 05_mapas/estado/; ValueError claro si está dañado o le falta algo (falta(datos) -> qué)."""
    archivo = Path(proyecto) / relativa
    if not archivo.exists():
        return None
    try:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
        problema = "no es un objeto JSON" if not isinstance(datos, dict) else falta(datos)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        problema = f"no se puede leer: {type(e).__name__}"
    if problema:
        raise ValueError(f"{relativa} está dañado o se editó a mano ({problema}). Bórralo para seguir: "
                         f"{_SI_SE_BORRA[relativa]}.")
    return datos


def _falta_en_foto(f: dict) -> str | None:
    if not isinstance(f.get("capas"), dict) or not all(isinstance(c, dict) for c in f["capas"].values()):
        return "'capas' no es un objeto de capas"
    if not isinstance(f.get("elementos"), dict) or not all(
            isinstance(e, dict) and isinstance(e.get("pos"), list) and len(e["pos"]) == 4
            for e in f["elementos"].values()):
        return "'elementos' no es un objeto de elementos con 'pos' de 4 valores"
    return None


def _falta_en_aplicado(a: dict) -> str | None:
    for clave, tipo in (("opciones", dict), ("capas", list), ("extension", list), ("fuentes", str), ("ids", dict)):
        if not isinstance(a.get(clave), tipo):
            return f"falta '{clave}' o no es del tipo esperado"
    if len(a["extension"]) != 4 or not all(cambios._numero(x) for x in a["extension"]):
        return "'extension' no son 4 números"
    if not all(isinstance(a["ids"].get(k), list) for k in ("extras", "contexto")):
        return "'ids' sin 'extras' o 'contexto'"
    if not isinstance(a.get("escrito", {}), dict):
        return "'escrito' no es un objeto"
    return None


def leer_foto(proyecto: Path) -> dict | None:
    return _leer_estado(proyecto, ARCHIVO, _falta_en_foto)


def guardar_aplicado(proyecto: Path, datos: dict) -> Path:
    archivo = Path(proyecto) / APLICADO
    escribir_atomico(archivo, lambda t: t.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8"))
    return archivo


def leer_aplicado(proyecto: Path) -> dict | None:
    return _leer_estado(proyecto, APLICADO, _falta_en_aplicado)


def _guardar_xml(item, archivo: Path) -> None:
    doc = QDomDocument()
    raiz = doc.createElement("Elementos")
    doc.appendChild(raiz)
    item.writeXml(raiz, doc, QgsReadWriteContext())
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(doc.toString(), encoding="utf-8")


def _guardar_estilo(qp: QgsProject, proyecto: Path, opciones: dict, dif: dict) -> bool:
    """Guarda el estilo de la capa en un .qml y lo anota en opciones["capas"]; False si no se puede."""
    capa = next((c for c in qp.mapLayers().values() if _clave_capa(c, proyecto) == dif["clave"]
                 and not en_grupo_de_trabajo(qp, c)), None)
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


def _texto(valor) -> str:
    return "" if valor is None or valor == NULL else str(valor)


def cambios_en_registros(capa: QgsVectorLayer, esperado):
    """Diferencias de la capa con los puntos esperados (DataFrame con id_registro, lat, lon, especie) por
    id_registro, en grados (EPSG:4326) con tolerancia de TOLERANCIA. Filas con COLUMNAS sin motivo ni fecha.
    Un punto sin id que está donde un esperado que falta es ese registro (agregado ya aprobado); los demás
    puntos nuevos van como "agregar" (conservan su manual-<n>; un id ajeno o repetido se quita)."""
    import pandas as pd

    from mapasbio.correcciones import COLUMNAS, TOLERANCIA, coordenada_valida

    a_grados = QgsCoordinateTransform(capa.crs(), QgsCoordinateReferenceSystem("EPSG:4326"),
                                      capa.transformContext())  # el del proyecto de la capa, no el global
    # sin coordenadas válidas no se dibujan: ni se comparan ni cuentan como borradas
    antes = {str(e["id_registro"]): e for e in esperado.to_dict("records")
             if coordenada_valida(e.get("lat"), e.get("lon"))}
    i_id, i_esp = capa.fields().indexOf("id_registro"), capa.fields().indexOf("especie")
    filas, nuevos, vistos = [], [], set()
    for f in capa.getFeatures():
        if not f.hasGeometry():  # mapa de antes de excluirlos: geometría nula
            continue
        p = a_grados.transform(f.geometry().asPoint())
        clave = _texto(f.attribute(i_id)) if i_id >= 0 else ""
        if clave not in antes or clave in vistos:
            propio = re.fullmatch(r"manual-\d+", clave) and clave not in vistos
            vistos.add(clave)
            nuevos.append({"id_registro": clave if propio else "", "accion": "agregar", "lat": p.y(), "lon": p.x(),
                           "especie": _texto(f.attribute(i_esp)) if i_esp >= 0 else ""})
            continue
        vistos.add(clave)
        e = antes[clave]
        if abs(float(e["lat"]) - p.y()) > TOLERANCIA or abs(float(e["lon"]) - p.x()) > TOLERANCIA:
            filas.append({"id_registro": clave, "accion": "mover", "lat_antes": e["lat"], "lon_antes": e["lon"],
                          "lat": p.y(), "lon": p.x(), "especie": e.get("especie", "")})
    for n in [n for n in nuevos if not n["id_registro"]]:
        igual = next((k for k, e in antes.items() if k not in vistos
                      and abs(float(e["lat"]) - n["lat"]) <= TOLERANCIA and abs(float(e["lon"]) - n["lon"]) <= TOLERANCIA),
                     None)
        if igual is not None:
            vistos.add(igual)
            nuevos.remove(n)
    filas += nuevos
    filas += [{"id_registro": k, "accion": "borrar", "lat_antes": e["lat"], "lon_antes": e["lon"],
               "especie": e.get("especie", "")} for k, e in antes.items() if k not in vistos]
    return pd.DataFrame(filas, columns=[c for c in COLUMNAS if c not in ("motivo", "fecha")])


def _registros_pendientes(proyecto: Path, qp: QgsProject, opciones: dict) -> int | None:
    """Guarda como pendientes los cambios en la capa Registros; None si no se pueden saber."""
    import pandas as pd

    from mapasbio import correcciones

    capas = qp.mapLayersByName("Registros")
    archivo = proyecto / correcciones.PUNTOS
    if not capas or not (archivo.exists() or opciones.get("puntos")):
        return None
    if not archivo.exists():  # mapa hecho antes de las correcciones: lo esperado es limpio + aprobadas
        archivo = correcciones.puntos_corregidos(proyecto, opciones["puntos"])[0]
    esperado = pd.read_csv(archivo, dtype=str, keep_default_na=False, encoding="utf-8")
    if "id_registro" not in esperado:  # sin identificadores no se sabe qué registro cambió
        return None
    return correcciones.guardar_pendientes(proyecto, cambios_en_registros(capas[0], esperado))


def sincronizar_cambios(proyecto: Path, qp: QgsProject) -> list[str]:
    """Copia lo hecho a mano en QGIS desde la última foto: opciones, elementos manuales y estilos.

    Devuelve las líneas (MANUAL) que también se anotan en la bitácora. Los cambios en los puntos de
    "Registros" quedan en 02_depuracion/correcciones_pendientes.csv hasta que se aprueban o rechazan.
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
    opciones = leer_opciones(proyecto)
    base = dict(opciones)
    if "capas" not in base:  # sin "capas" el mapa usa las de capas_por_omision
        base["capas"] = [c["ruta"] for c in capas_por_omision(leer_capas(proyecto))]
    nuevas, pendientes = cambios.aplicar_diferencias(base, difs)
    for d in difs:
        linea = cambios.linea_bitacora(d)
        manual = d["clave"] in ahora["elementos"] or d["clave"] in antes["elementos"]
        manual = manual and not cambios._conocido(d["id"])
        if d["tipo"] == "puntos":
            n = _registros_pendientes(proyecto, qp, opciones)
            if n is not None:
                linea = f"(MANUAL) cambios en registros pendientes de aprobación: {n}"
        elif d["tipo"] in ("estilo", "capa_nueva"):
            if not _guardar_estilo(qp, proyecto, nuevas, d):  # capa nueva adoptada sin su estilo: también
                linea = linea.replace("(MANUAL) ", "(MANUAL) revisar a mano: ", 1)
        elif manual and d["tipo"] == "elemento_quitado":
            (proyecto / MANUALES / f"{d['clave'].strip('{}')}.xml").unlink(missing_ok=True)
        elif manual and layout is not None and layout.itemByUuid(d["clave"]) is not None:
            _guardar_xml(layout.itemByUuid(d["clave"]), proyecto / MANUALES / f"{d['clave'].strip('{}')}.xml")
        elif d in pendientes and d["tipo"] not in cambios.HUELLAS:
            # leyenda, ubicación y cuadrícula se conservan al recomponer
            linea = linea.replace("(MANUAL) ", "(MANUAL) revisar a mano: ", 1)
        lineas.append(linea)
    if "capas" not in opciones and nuevas["capas"] == base["capas"]:
        del nuevas["capas"]
    if nuevas != opciones:
        guardar_opciones(proyecto, nuevas)
    guardar_foto(proyecto, ahora)
    # a la bitácora después de la foto: si algo falla a medias, la próxima corrida no repite líneas sueltas
    for linea in lineas:
        registrar(proyecto, linea)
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
