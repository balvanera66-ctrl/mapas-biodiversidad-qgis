"""Fondo y capas del mapa web a partir de 05_mapas/mapa.qgz, que no se modifica.

El resultado va también en la página pública: nunca debe contener los registros. Por eso se omite toda capa
puntual, de una carpeta de registros, dibujada con marcadores o con vértices o centros iguales a los registros.
Eso no reconoce un ráster de densidad, una rejilla de presencia ni otras capas derivadas: la página pública pide
además que el usuario apruebe por su nombre todas las capas de fondo.json.
"""
from __future__ import annotations

import json
import math
import shutil
import struct
from pathlib import Path

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsFeatureRequest,
    QgsLayoutItemMap,
    QgsMapRendererCustomPainterJob,
    QgsMapSettings,
    QgsProject,
    QgsRectangle,
    QgsRenderContext,
    QgsUnitTypes,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QImage, QPainter

from mapasbio.mapa_opciones import huella_fondo, leer_opciones
from mapasbio.mapa_textos import capas_por_omision, leer_capas
from mapasbio.qgis.capas import _abrir
from mapasbio.qgis.vivo import _leer

LADO = 4096  # píxeles del lado mayor de cada imagen
CALIDAD = 80
TOLERANCIA_M = 500
MAX_VECTOR = 1_500_000  # bytes de un GeoJSON; si pasa, la capa va como imagen
VERTICE_M = 1  # un vértice a esta distancia de un registro es el registro
CENTRO_M = 5  # y el centro de un anillo cualquiera
CENTRO_CIRCULO = 0.01  # parte del radio: hecho en un SRC y guardado en otro, el centro de un círculo se desplaza
_REHACER = "vuelve a correr componer_mapa y luego exportar_fondo"


def _archivo(ruta) -> Path:
    """Ruta real del archivo de una capa, sin "|layername=x"."""
    archivo = Path(str(ruta).split("|")[0])
    try:
        return archivo.resolve()
    except OSError:  # la URI de una capa en memoria puede ser tan larga que Windows la rechaza
        return archivo


def _tabla(ruta) -> str:
    return next((p for p in str(ruta).split("|")[1:] if p.startswith("layername=")), "")


def _capas_del_mapa(proyecto: Path, item: QgsLayoutItemMap, opciones: dict) -> list:
    """[(entrada de las opciones con "ruta" y "nombre", capa de mapa.qgz)], de abajo hacia arriba."""
    pedidas = opciones.get("capas")
    if pedidas is None:  # igual que componer_mapa
        pedidas = [c["ruta"] for c in capas_por_omision(leer_capas(proyecto))]
    faltan = []
    for c in pedidas:
        c = dict(c) if isinstance(c, dict) else {"ruta": str(c)}
        # sin "nombre", el que le da componer_mapa (capas._abrir)
        c["nombre"] = c.get("nombre") or _tabla(c["ruta"])[len("layername="):] or _archivo(c["ruta"]).stem
        faltan.append(c)
    pares = []
    for capa in reversed(item.layersToRender()):
        iguales = [c for c in faltan if _archivo(proyecto / c["ruta"]) == _archivo(capa.source())
                   and _tabla(c["ruta"]) in ("", _tabla(capa.source()))]
        if iguales:  # la misma capa puede estar dos veces, con otro nombre
            c = next((c for c in iguales if c["nombre"] == capa.name()), iguales[0])
            faltan.remove(c)
            pares.append((c, capa))
    if faltan:
        raise ValueError(f"Estas capas de opciones_mapa.json no están en el mapa de mapa.qgz: "
                         f"{', '.join(c['nombre'] for c in faltan)}; {_REHACER}.")
    return pares


def _anillos_wkb(wkb: bytes, nombre: str):
    """Coordenadas (n × 2) de cada línea o anillo de una geometría 2D en WKB (con millones de vértices, pedirlos a
    QGIS uno por uno tarda minutos)."""
    import numpy as np
    pos = 0
    while pos < len(wkb):
        tipo, n = struct.unpack_from("<II", wkb, pos + 1)
        pos += 9
        if tipo == 1:  # un punto suelto en un archivo de geometrías mezcladas: no lleva conteo
            yield np.frombuffer(wkb, "<f8", 2, pos - 4).reshape(1, 2)
            pos += 12
        elif tipo == 2:
            yield np.frombuffer(wkb, "<f8", 2 * n, pos).reshape(-1, 2)
            pos += 16 * n
        elif tipo in (3, 17):  # polígono o triángulo
            for _ in range(n):
                m, = struct.unpack_from("<I", wkb, pos)
                yield np.frombuffer(wkb, "<f8", 2 * m, pos + 4).reshape(-1, 2)
                pos += 4 + 16 * m
        elif tipo not in (4, 5, 6, 7, 16):  # multi, colección y TIN: sus partes siguen, cada una con encabezado
            raise ValueError(f"La capa {nombre} tiene un tipo de geometría que no se puede revisar (WKB {tipo}): "
                             "conviértela a polígonos o líneas simples en QGIS, o quítala con sin_capas.")


def _anillos(capa: QgsVectorLayer):
    for f in capa.getFeatures(QgsFeatureRequest().setNoAttributes()):
        if f.hasGeometry():
            abstracta = f.geometry().constGet().segmentize()  # también arcos
            abstracta.dropZValue()
            abstracta.dropMValue()
            yield from _anillos_wkb(bytes(abstracta.asWkb()), capa.name())


def _metros_por_unidad(capa: QgsVectorLayer, xy):
    """(n × 2) metros que mide una unidad del SRC de la capa, en x y en y, en cada coordenada."""
    import numpy as np
    if not capa.crs().isGeographic():
        return np.full(xy.shape, QgsUnitTypes.fromUnitToUnitFactor(capa.crs().mapUnits(), QgsUnitTypes.DistanceMeters))
    lat = np.radians(np.clip(xy[:, 1], -89, 89))
    return np.column_stack([111412.84 * np.cos(lat) - 93.5 * np.cos(3 * lat), 111132.95 - 559.82 * np.cos(2 * lat)])


def _alguno_cerca(xy, puntos, escala, tolerancia_m: float) -> bool:
    """True si alguna coordenada de xy está a tolerancia_m o menos de un punto."""
    import numpy as np
    celda = tolerancia_m / escala.min(axis=0)  # mide al menos la tolerancia: basta mirar las celdas vecinas

    def claves(celdas):
        return celdas[:, 0] * 2 ** 32 + celdas[:, 1]

    propias = np.floor(puntos / celda).astype(np.int64)
    vecinas = np.unique(np.concatenate([claves(propias + [i, j]) for i in (-1, 0, 1) for j in (-1, 0, 1)]))
    candidatas = xy[np.isin(claves(np.floor(xy / celda).astype(np.int64)), vecinas)]
    return any((np.hypot(*((c - puntos) * escala).T) <= tolerancia_m).any() for c in candidatas)


def _hecha_con_registros(capa: QgsVectorLayer, registros: QgsVectorLayer, qp: QgsProject) -> bool:
    """True si un vértice o el centro de un anillo coincide con un registro: polígono convexo, recorrido o círculos
    alrededor de los puntos, que dejarían leer la localidad exacta.

    shortcut: no reconoce círculos ya unidos entre sí, recortados (p. ej. por la costa) o con el anillo partido,
    contornos suavizados, rejillas de presencia, Voronoi ni ráster; los cubre la aprobación por nombre
    de todas las capas de fondo.json que exige la página pública."""
    import numpy as np
    a_capa = QgsCoordinateTransform(registros.crs(), capa.crs(), qp)
    puntos = [a_capa.transform(f.geometry().asPoint()) for f in registros.getFeatures() if f.hasGeometry()]
    if not puntos:
        return False
    puntos = np.array([[p.x(), p.y()] for p in puntos])
    escala = _metros_por_unidad(capa, puntos)

    def alguno(lote) -> bool:
        xy = np.concatenate(lote)
        largos = np.array([len(a) for a in lote])
        inicios = np.cumsum(largos) - largos
        centros = (np.minimum.reduceat(xy, inicios) + np.maximum.reduceat(xy, inicios)) / 2
        if _alguno_cerca(xy, puntos, escala, VERTICE_M) or _alguno_cerca(centros, puntos, escala, CENTRO_M):
            return True
        # Círculos: todos los vértices casi a la misma distancia del centro. Con menos de 8 lados no se sabe (los
        # de cualquier rectángulo también lo están). El 0.85 admite círculos hechos en grados, que son elipses.
        radios = np.hypot(*((xy - np.repeat(centros, largos, axis=0))
                            * np.repeat(_metros_por_unidad(capa, centros), largos, axis=0)).T)
        menor, mayor = np.minimum.reduceat(radios, inicios), np.maximum.reduceat(radios, inicios)
        return any((np.hypot(*((centros[i] - puntos) * escala).T) <= CENTRO_CIRCULO * mayor[i]).any()
                   for i in np.flatnonzero((largos > 8) & (menor >= 0.85 * mayor)))

    lote, n = [], 0
    for anillo in _anillos(capa):
        if len(anillo):
            lote.append(anillo)
            n += len(anillo)
        if n > 500_000:
            if alguno(lote):
                return True
            lote, n = [], 0
    return bool(lote) and alguno(lote)


def _capas_de_simbolo(simbolo):
    for sl in simbolo.symbolLayers():
        yield sl
        if sl.subSymbol() is not None:
            yield from _capas_de_simbolo(sl.subSymbol())


def _motivo_para_omitir(capa, proyecto: Path, qp: QgsProject) -> str | None:
    """Por qué la capa es, o puede dejar ver, los registros; None si puede salir."""
    archivo = _archivo(capa.source())
    partes = [p.lower() for p in archivo.parts]
    if archivo.name.lower() == "registros.gpkg":
        return "es la capa de registros"
    if "02_depuracion" in partes or "00_originales" in partes or ("05_mapas", "estado") in zip(partes, partes[1:]):
        return "está en una carpeta de registros"
    if not isinstance(capa, QgsVectorLayer):
        return None
    if capa.geometryType() == QgsWkbTypes.PointGeometry:
        return "es una capa de puntos"
    if capa.geometryType() not in (QgsWkbTypes.PolygonGeometry, QgsWkbTypes.LineGeometry):
        return "su tipo de geometría no se reconoce"
    # un generador de geometría puede dibujar cualquier cosa (también otra capa); el centroide, un marcador
    if any(sl.layerType() in ("GeometryGenerator", "CentroidFill")
           for s in capa.renderer().symbols(QgsRenderContext()) for sl in _capas_de_simbolo(s)):
        return "su estilo puede dibujar puntos u otra capa"
    if _hecha_con_registros(capa, _abrir(proyecto / "05_mapas" / "registros.gpkg")[0], qp):
        return "un vértice o centro coincide con un registro"
    return None


def _color(capa):
    """{"color", "relleno", "opacidad"} de un símbolo único que Leaflet puede dibujar; si no, None (va como imagen).

    color: el del borde (o la línea; sin borde, el del relleno). relleno: el del relleno. opacidad: la del relleno
    (en líneas, la de la línea) por la del símbolo y la de la capa."""
    if capa.renderer().type() != "singleSymbol":
        return None
    simbolo = capa.renderer().symbol()
    if simbolo.symbolLayerCount() != 1 or simbolo.hasDataDefinedProperties():
        return None
    sl = simbolo.symbolLayer(0)
    comun = capa.opacity() * simbolo.opacity()
    if sl.layerType() == "SimpleLine":
        borde = relleno = sl.color()
        opacidad = borde.alphaF()
    elif sl.layerType() == "SimpleFill" and sl.brushStyle() in (Qt.SolidPattern, Qt.NoBrush):
        relleno = sl.fillColor()
        borde = relleno if sl.strokeStyle() == Qt.NoPen else sl.strokeColor()
        opacidad = 0 if sl.brushStyle() == Qt.NoBrush else relleno.alphaF()
    else:
        return None
    return {"color": borde.name(), "relleno": relleno.name(), "opacidad": round(opacidad * comun, 3)}


def _geojson(capa: QgsVectorLayer, qp: QgsProject) -> str | None:
    """GeoJSON de toda la capa (sin recortar) simplificado y sin atributos; None si pasa de MAX_VECTOR."""
    tolerancia = TOLERANCIA_M * QgsUnitTypes.fromUnitToUnitFactor(QgsUnitTypes.DistanceMeters, capa.crs().mapUnits())
    a_grados = QgsCoordinateTransform(capa.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), qp)
    objetos, peso = [], 0
    for f in capa.getFeatures(QgsFeatureRequest().setNoAttributes()):
        # un archivo con geometrías mezcladas se abre como polígonos, pero puede traer también puntos
        if not f.hasGeometry() or f.geometry().type() != capa.geometryType():
            continue
        geometria = f.geometry().simplify(tolerancia)
        if geometria.isEmpty():
            geometria = f.geometry()
        geometria.transform(a_grados)
        objetos.append(f'{{"type":"Feature","properties":{{}},"geometry":{geometria.asJson(4)}}}')
        peso += len(objetos[-1]) + 1
        if peso > MAX_VECTOR:
            return None
    return f'{{"type":"FeatureCollection","features":[{",".join(objetos)}]}}'


def _ajustes(item: QgsLayoutItemMap, opciones: dict, qp: QgsProject) -> QgsMapSettings:
    """Imagen EPSG:3857 de la extensión del mapa, abierta al grado entero, sin etiquetas y con los grosores a la
    escala del impreso."""
    web, grados = QgsCoordinateReferenceSystem("EPSG:3857"), QgsCoordinateReferenceSystem("EPSG:4326")
    propia = opciones.get("extension")
    extension = QgsRectangle(*propia) if propia else item.extent()
    # Casi siempre está centrada en los puntos, también la de las opciones (la sincronización la anota sola al cambiar
    # la escala a mano): sus límites exactos dejarían calcular los registros extremos y, con uno solo, su localidad.
    # Se abre al grado entero, el nivel más grueso de la versión pública.
    g = QgsCoordinateTransform(item.crs(), grados, qp).transformBoundingBox(extension)
    caja = QgsCoordinateTransform(grados, web, qp).transformBoundingBox(QgsRectangle(
        math.floor(g.xMinimum()), math.floor(g.yMinimum()), math.ceil(g.xMaximum()), math.ceil(g.yMaximum())))
    if not caja.isFinite() or caja.isEmpty():
        raise ValueError("La extensión del mapa no se puede pasar a la proyección de los mapas web (EPSG:3857, "
                         "entre 85° S y 85° N).")
    escala = LADO / max(caja.width(), caja.height())
    tamano = QSize(max(1, round(caja.width() * escala)), max(1, round(caja.height() * escala)))
    ajustes = QgsMapSettings()
    ajustes.setDestinationCrs(web)
    ajustes.setTransformContext(qp.transformContext())
    ajustes.setExtent(caja)
    ajustes.setOutputSize(tamano)
    del_mapa = QgsCoordinateTransform(item.crs(), web, qp).transformBoundingBox(extension)
    milimetros = caja.width() / del_mapa.width() * extension.width() / item.extent().width() * item.rect().width()
    ajustes.setOutputDpi(tamano.width() / milimetros * 25.4)
    ajustes.setFlag(QgsMapSettings.DrawLabeling, False)  # también los diagramas
    ajustes.setExpressionContext(QgsExpressionContext([QgsExpressionContextUtils.globalScope(),
                                                       QgsExpressionContextUtils.projectScope(qp)]))
    return ajustes


def _limites(ajustes: QgsMapSettings, qp: QgsProject) -> list:
    """[[sur, oeste], [norte, este]] de las esquinas de la imagen."""
    a_grados = QgsCoordinateTransform(ajustes.destinationCrs(), QgsCoordinateReferenceSystem("EPSG:4326"), qp)
    v = ajustes.visibleExtent()
    so, ne = a_grados.transform(v.xMinimum(), v.yMinimum()), a_grados.transform(v.xMaximum(), v.yMaximum())
    return [[so.y(), so.x()], [ne.y(), ne.x()]]


def _dibujar(ajustes: QgsMapSettings, capas: list, fondo: QColor, archivo: Path) -> None:
    """capas: de abajo hacia arriba."""
    ajustes.setLayers(list(reversed(capas)))
    ajustes.setBackgroundColor(fondo)
    imagen = QImage(ajustes.outputSize(), QImage.Format_ARGB32_Premultiplied)
    imagen.fill(fondo)
    pintor = QPainter(imagen)
    # en este mismo hilo, como la composición: en paralelo, un estilo que consulta otra capa se queda esperando
    trabajo = QgsMapRendererCustomPainterJob(ajustes, pintor)
    trabajo.renderSynchronously()
    pintor.end()
    if trabajo.errors():
        raise RuntimeError("No se pudo dibujar " + "; ".join(e.message for e in trabajo.errors()))
    if not imagen.save(str(archivo), None, CALIDAD if archivo.suffix == ".jpg" else -1):
        raise RuntimeError(f"No se pudo guardar la imagen {archivo.name}")


def _cambiar_carpeta(nuevo: Path, destino: Path) -> None:
    """Pone nuevo en el lugar de destino; si no se puede, destino queda completo como estaba."""
    anterior = destino.with_name("fondo_anterior")
    try:
        if anterior.exists() and not destino.exists():  # la corrida pasada se cortó a la mitad del cambio
            anterior.replace(destino)
        if anterior.exists():
            shutil.rmtree(anterior)
        if destino.exists():
            destino.replace(anterior)
        try:
            nuevo.replace(destino)
        except OSError:
            if anterior.exists():
                anterior.replace(destino)
            raise
    except OSError as e:
        raise ValueError(f"No se pudo reemplazar {destino}: cierra los archivos de esa carpeta (fondo.jpg, los "
                         "GeoJSON o la propia carpeta) en el visor, el navegador, QGIS o el Explorador y vuelve a "
                         f"correr exportar_fondo. La exportación anterior quedó como estaba. ({e})") from None
    shutil.rmtree(anterior, ignore_errors=True)


def exportar_fondo(ruta_proyecto: Path, sin_capas: list[str] = ()) -> Path:
    """Escribe 06_web/fondo/ (imágenes, GeoJSON y fondo.json) y devuelve la ruta de fondo.json.

    `sin_capas`: nombres de capas de las opciones que no deben salir (p. ej. por su licencia). "imagenes" y
    "vectores" van de abajo hacia arriba. Una capa de la leyenda que en el mapa queda debajo de una de fondo se
    dibuja dentro de fondo.jpg (no se puede apagar): encima taparía lo que en el mapa la cubre."""
    proyecto = Path(ruta_proyecto).resolve()
    qgz = proyecto / "05_mapas" / "mapa.qgz"
    opciones = leer_opciones(proyecto)
    if not qgz.exists() or not opciones:
        raise ValueError(f"Falta 05_mapas/mapa.qgz o 05_mapas/opciones_mapa.json en {proyecto}: primero haz el mapa "
                         "con componer_mapa.")
    if opciones.get("mostrar_puntos", True) is False:  # sin registros.gpkg no se sabe qué capas se hicieron con ellos
        raise ValueError("El mapa tiene los puntos apagados y sin ellos no se puede comprobar que ninguna capa deje ver "
                         'los registros: pon "mostrar_puntos": true en 05_mapas/opciones_mapa.json, vuelve a correr '
                         "componer_mapa y luego exportar_fondo.")
    huella = huella_fondo(proyecto)
    qp = QgsProject()  # propio: ni el abierto en QGIS ni el archivo cambian
    _leer(qp, qgz)
    composicion = qp.layoutManager().layoutByName("Mapa")
    item = composicion.itemById("mapa") if composicion is not None else None
    if not isinstance(item, QgsLayoutItemMap):
        raise ValueError(f"mapa.qgz no tiene la composición 'Mapa' con su mapa principal; {_REHACER}.")

    pares = _capas_del_mapa(proyecto, item, opciones)
    sobran = set(sin_capas) - {c["nombre"] for c, _ in pares}
    if sobran:  # un nombre mal escrito dejaría dentro la capa que se quería quitar
        raise ValueError(f"sin_capas nombra capas que no están en opciones_mapa.json: {', '.join(sorted(sobran))}")
    pares = [(c, capa) for c, capa in pares if c["nombre"] not in sin_capas]
    rotas = [c["nombre"] for c, capa in pares if not capa.isValid()]
    if rotas:
        raise ValueError(f"No se pudieron abrir estas capas del mapa: {', '.join(rotas)}")
    motivos = [_motivo_para_omitir(capa, proyecto, qp) for _, capa in pares]
    omitidas = [{"nombre": c["nombre"], "motivo": m} for (c, _), m in zip(pares, motivos) if m]
    pares = [par for par, m in zip(pares, motivos) if not m]

    de_fondo = [i for i, (c, capa) in enumerate(pares)
                if c.get("leyenda", True) is False or not isinstance(capa, QgsVectorLayer)]
    corte = de_fondo[-1] + 1 if de_fondo else 0

    destino = proyecto / "06_web" / "fondo"
    nuevo = destino.with_name("fondo_nuevo")
    shutil.rmtree(nuevo, ignore_errors=True)
    nuevo.mkdir(parents=True)
    try:
        ajustes = _ajustes(item, opciones, qp)
        limites = _limites(ajustes, qp)
        papel = item.backgroundColor() if item.hasBackground() else QColor("#ffffff")
        _dibujar(ajustes, [capa for _, capa in pares[:corte]], papel, nuevo / "fondo.jpg")
        imagenes = [{"archivo": "fondo.jpg", "nombre": "Fondo", "limites": limites, "apagable": False}]
        vectores, usados = [], set()
        for c, capa in pares[corte:]:
            base = nombre = _archivo(capa.source()).stem
            n = 1
            while nombre.lower() in usados | {"fondo"}:
                n += 1
                nombre = f"{base}_{n}"
            usados.add(nombre.lower())
            color = _color(capa)
            texto = _geojson(capa, qp) if color else None
            if texto is not None:
                (nuevo / f"{nombre}.geojson").write_text(texto, encoding="utf-8")
                vectores.append({"archivo": f"{nombre}.geojson", "nombre": c["nombre"], **color})
            else:
                _dibujar(ajustes, [capa], QColor(0, 0, 0, 0), nuevo / f"{nombre}.png")
                imagenes.append({"archivo": f"{nombre}.png", "nombre": c["nombre"], "limites": limites,
                                 "apagable": True})
        registradas = {}
        for r in leer_capas(proyecto):
            registradas[str(r["ruta"])] = registradas[str(_archivo(proyecto / r["ruta"]))] = r
        capas = []
        for c, _ in pares:
            r = registradas.get(str(c["ruta"])) or registradas.get(str(_archivo(proyecto / c["ruta"]))) or {}
            capas.append({"ruta": c["ruta"], "nombre": c["nombre"], "fuente": r.get("fuente", ""),
                          "licencia": r.get("licencia", "")})
        # Leaflet, nivel z: 156543.03 / 2^z metros por píxel en el ecuador, la misma unidad de EPSG:3857
        zoom_max = math.floor(math.log2(4 * 2 * math.pi * 6378137 / 256 / ajustes.mapUnitsPerPixel()))
        (nuevo / "fondo.json").write_text(json.dumps({
            "imagenes": imagenes, "vectores": vectores, "capas": capas, "omitidas": omitidas,
            "zoom_max": zoom_max, "huella": huella}, ensure_ascii=False, indent=2), encoding="utf-8")
        _cambiar_carpeta(nuevo, destino)
    finally:
        shutil.rmtree(nuevo, ignore_errors=True)
    return destino / "fondo.json"
