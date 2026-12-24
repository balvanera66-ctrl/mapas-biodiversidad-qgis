"""Composición del mapa final y exportación (PNG 300 ppp, PDF y .qgz) con PyQGIS 3.28 o más reciente."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import sys
import zipfile
from datetime import date
from pathlib import Path

from qgis.core import (
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsColorRampLegendNode,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFillSymbol,
    QgsLayoutExporter,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemMapGrid,
    QgsLayoutItemMapOverview,
    QgsLayoutItemPage,
    QgsLayoutItemPicture,
    QgsLayoutItemScaleBar,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsLegendRenderer,
    QgsLegendStyle,
    QgsMapLayerLegendUtils,
    QgsMarkerSymbol,
    QgsPrintLayout,
    QgsProject,
    QgsRasterLayer,
    QgsRasterSymbolLegendNode,
    QgsRectangle,
    QgsRendererCategory,
    QgsScaleBarSettings,
    QgsSimpleLegendNode,
    QgsTextFormat,
    QgsUnitTypes,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSizeF, Qt
from qgis.PyQt.QtGui import QColor, QFont

from mapasbio.mapa_textos import (  # noqa: F401  (ELEMENTOS_OBLIGATORIOS se reexporta)
    ELEMENTOS_OBLIGATORIOS,
    PALETA,
    capas_por_omision,
    fuentes_de_registros,
    guardar_resultado,
    intervalo_grados,
    leer_capas,
    proteger_originales,
    registrar_credito,
    texto_autor,
    texto_fuentes,
    texto_src,
)
from mapasbio.mapa_opciones import ARCHIVO as ARCHIVO_OPCIONES, guardar_opciones, leer_opciones
from mapasbio import cambios
from mapasbio.cambios import HUELLAS, iguales
from mapasbio.proyecto import cargar_config, registrar
from mapasbio.qgis.capas import _abrir, cargar_puntos
from mapasbio.qgis.estado import ARCHIVO as ARCHIVO_FOTO
from mapasbio.qgis.estado import (
    _clave_capa,
    _estilo_hash,
    _puntos_hash,
    _registros_pendientes,
    foto,
    guardar_aplicado,
    guardar_foto,
    leer_aplicado,
    leer_foto,
    poner_elementos_manuales,
    sincronizar_cambios,
)
from mapasbio.qgis.vivo import (
    GRUPOS,
    en_grupo_de_trabajo,
    en_vivo,
    grupo_de_fase,
    poner_en_grupo,
    proyecto_destino,
)
from mapasbio.src import elegir_src

FUENTE = "Arial" if sys.platform == "win32" else "DejaVu Sans"
_PAGINAS = {"A4": "A4", "carta": "Letter"}
_MM = QgsUnitTypes.LayoutMillimeters
_PROPIEDAD = "mapasbio/proyecto"
# las copias de estado/ guardan rutas relativas a 05_mapas: solo abren bien en el lugar de mapa.qgz
_RECUPERAR = "copia 05_mapas/estado/{} encima de 05_mapas/mapa.qgz para recuperarlo"
_POR_REVISAR = "registros_por_revisar"  # un registros.gpkg apartado por si trae ediciones sin registrar
_ALINEACIONES = {"izquierda": Qt.AlignLeft, "centro": Qt.AlignHCenter, "derecha": Qt.AlignRight}
# opciones de estilo: elemento de la composición que tocan y qué se avisa si pisan algo hecho a mano
_ESTILO = {"titulo_formato": ("titulo", "formato del título"), "marco_mapa": ("mapa", "marco del mapa"),
           "barra_escala": ("escala", "barra de escala"), "escala_numerica": ("escala_numerica", "escala numérica"),
           "norte_imagen": ("norte", "imagen del norte"), "leyenda": ("leyenda", "título y fondo de la leyenda"),
           "autor_extra": ("autor", "texto del autor")}


def _qfont(tam: float, negrita: bool = False) -> QFont:
    f = QFont(FUENTE)
    f.setPointSizeF(tam)
    f.setBold(negrita)
    return f


def _formato(tam: float, negrita: bool = False) -> QgsTextFormat:
    fmt = QgsTextFormat()
    fmt.setFont(_qfont(tam, negrita))
    fmt.setSize(tam)
    fmt.setColor(QColor("#222222"))
    fmt.setAllowHtmlFormatting(True)  # <i>Nombre científico</i> en título y leyenda
    return fmt


def _sin_html(texto: str) -> str:
    return re.sub(r"<[^>]+>", "", texto)


def _colocar(layout, item, x, y, w=None, h=None) -> None:
    layout.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(x, y, _MM))
    if w is not None:
        item.attemptResize(QgsLayoutSize(w, h, _MM))


def _etiqueta(layout, ident, texto, x, y, w, h, tam, negrita=False) -> QgsLayoutItemLabel:
    e = QgsLayoutItemLabel(layout)
    e.setId(ident)
    e.setText(texto)
    e.setTextFormat(_formato(tam, negrita))
    _colocar(layout, e, x, y, w, h)
    return e


def _ruta(proyecto: Path, ruta) -> Path:
    ruta = Path(ruta)
    return ruta if ruta.is_absolute() else proyecto / ruta


def _extension_en(capa, crs, proyecto_qgis) -> QgsRectangle:
    transf = QgsCoordinateTransform(capa.crs(), crs, proyecto_qgis)
    return transf.transformBoundingBox(capa.extent())


def _simbologia(capa: QgsVectorLayer, campo: str, tamano: float = 2.4, cursiva: bool = False,
                mostrar_n: bool = True, paleta=PALETA) -> None:
    indice = capa.fields().indexOf(campo)
    if indice < 0:
        raise ValueError(f"La capa de puntos no tiene la columna '{campo}' para la leyenda.")
    categorias = []
    # shortcut: con más de 8 categorías los colores se repiten; usar formas distintas si hace falta.
    for i, valor in enumerate(sorted(capa.uniqueValues(indice), key=str)):
        simbolo = QgsMarkerSymbol.createSimple({
            "name": "circle", "color": paleta[i % len(paleta)], "outline_color": "#333333",
            "outline_width": "0.2", "size": str(tamano)})
        etiqueta = f"<i>{valor}</i>" if cursiva else str(valor)
        if mostrar_n:  # el N de cada categoría en la leyenda
            n = sum(1 for f in capa.getFeatures() if f[campo] == valor)
            etiqueta += f" (n = {n:,})".replace(",", " ")
        categorias.append(QgsRendererCategory(valor, simbolo, etiqueta))
    capa.setRenderer(QgsCategorizedSymbolRenderer(campo, categorias))


def _flecha_norte(relativa: str = "arrows/NorthArrow_02.svg") -> str | None:
    for base in QgsApplication.svgPaths():
        ruta = os.path.join(base, relativa)
        if os.path.isfile(ruta):
            return ruta
    return None


def _imagen_norte(proyecto: Path, imagen: str) -> str | None:
    """Ruta del proyecto o ruta dentro de las SVG de QGIS (p. ej. "arrows/NorthArrow_05.svg")."""
    propia = _ruta(proyecto, imagen)
    return str(propia) if propia.is_file() else _flecha_norte(imagen)


def _texto_escala(escala: float, barra: dict) -> str:
    """"Escala 1:14 000 000 · cada tramo = 1 cm = 140 km" (coma decimal: "0,5 cm")."""
    km = barra["km_por_tramo"]
    tramo = f"{km * 100000 / escala:g} cm = {km:g} km".replace(".", ",")
    return f"Escala 1:{escala:,.0f}".replace(",", " ") + f" · cada tramo = {tramo}"


def _con_texto_registros(fuentes: str, linea: str | None) -> str:
    """Quita la línea "Registros: …" de las fuentes y pone la dada al final."""
    if not linea:
        return fuentes
    return "\n".join([x for x in fuentes.splitlines() if not x.startswith("Registros:")] + [linea])


def _validar_estilo(opciones: dict, proyecto: Path) -> None:
    """Tipos y valores de las opciones de estilo, antes de tocar el proyecto."""
    def num(v, minimo=0.0, entero=False) -> bool:
        return isinstance(v, int if entero else (int, float)) and not isinstance(v, bool) and v >= minimo

    def mal(clave, esperado):
        raise ValueError(f"Opción '{clave}' no válida: {opciones.get(clave)!r} ({esperado}).")

    def dic(clave, claves) -> dict:
        v = opciones.get(clave)
        if not isinstance(v, dict) or set(v) - set(claves):
            mal(clave, "objeto con " + ", ".join(claves))
        return v

    if opciones.get("titulo_formato") is not None:
        v = dic("titulo_formato", ("fuente", "tamano", "negrita", "alineacion"))
        if not (isinstance(v.get("fuente", "x"), str) and v.get("fuente", "x").strip()
                and num(v.get("tamano", 1)) and v.get("tamano", 1) > 0 and isinstance(v.get("negrita", True), bool)
                and str(v.get("alineacion", "izquierda")) in _ALINEACIONES):
            mal("titulo_formato", "fuente: texto, tamano: número > 0, negrita: true/false, "
                                  "alineacion: izquierda, centro o derecha")
    for clave in ("marco_mapa", "escala_numerica", "mostrar_puntos"):
        if opciones.get(clave) is not None and not isinstance(opciones[clave], bool):
            mal(clave, "true o false")
    if opciones.get("escala_fija") is not None and not (num(opciones["escala_fija"]) and opciones["escala_fija"] > 0):
        mal("escala_fija", "número > 0, p. ej. 14000000 para 1:14 000 000")
    if opciones.get("barra_escala") is not None:
        v = dic("barra_escala", ("km_por_tramo", "tramos", "tramos_izquierda"))
        if not (num(v.get("km_por_tramo")) and v["km_por_tramo"] > 0 and num(v.get("tramos", 4), 1, True)
                and num(v.get("tramos_izquierda", 0), 0, True)):
            mal("barra_escala", "km_por_tramo: número > 0, tramos: entero ≥ 1, tramos_izquierda: entero ≥ 0")
    if opciones.get("escala_numerica") and not (opciones.get("escala_fija") and opciones.get("barra_escala")):
        mal("escala_numerica", "necesita 'escala_fija' y 'barra_escala'")
    if opciones.get("norte_imagen") is not None and not (
            isinstance(opciones["norte_imagen"], str) and _imagen_norte(proyecto, opciones["norte_imagen"])):
        mal("norte_imagen", "ruta de una imagen del proyecto o de las SVG de QGIS, p. ej. arrows/NorthArrow_05.svg")
    if opciones.get("leyenda") is not None:
        v = dic("leyenda", ("titulo", "fondo"))
        if not (isinstance(v.get("titulo", ""), str) and isinstance(v.get("fondo", True), bool)):
            mal("leyenda", "titulo: texto, fondo: true/false")
    if opciones.get("color_puntos") is not None and not (
            isinstance(opciones["color_puntos"], str) and QColor(opciones["color_puntos"]).isValid()):
        mal("color_puntos", "color como \"#c05cd6\"")
    paleta = opciones.get("paleta_puntos")
    if paleta is not None and not (isinstance(paleta, list) and paleta
                                   and all(isinstance(c, str) and QColor(c).isValid() for c in paleta)):
        mal("paleta_puntos", "lista de colores como [\"#0072B2\", \"#009E73\"]")
    for clave in ("texto_registros", "autor_extra"):
        if opciones.get(clave) is not None and not isinstance(opciones[clave], str):
            mal(clave, "texto")
    pos = opciones.get("posiciones")
    if pos is not None and not isinstance(pos, dict):
        mal("posiciones", "objeto {id: [x, y, ancho, alto]} en mm")
    for ident, v in (pos or {}).items():
        # x, y pueden ser negativos (un elemento movido a mano más allá del borde de la hoja)
        if not (isinstance(v, (list, tuple)) and len(v) == 4 and num(v[0], -math.inf) and num(v[1], -math.inf)
                and ((v[2] is None and v[3] is None) or (num(v[2]) and num(v[3])))):
            raise ValueError(f"Opción 'posiciones' no válida en '{ident}': {v!r} ([x, y, ancho, alto] en mm; "
                             "ancho y alto, números ≥ 0 o los dos null para conservar el tamaño).")
    ext = opciones.get("extension")
    if ext and not (isinstance(ext, (list, tuple)) and len(ext) == 4 and all(num(x, -math.inf) for x in ext)
                    and ext[0] < ext[2] and ext[1] < ext[3]):
        mal("extension", "[xmin, ymin, xmax, ymax] en el SRC del mapa, con xmin < xmax y ymin < ymax")
    for c in opciones.get("capas") or []:
        o = c.get("opacidad") if isinstance(c, dict) else None
        if o is not None and not (num(o) and 0 <= o <= 1):
            raise ValueError(f"Opacidad no válida en la capa {c.get('ruta')}: {o!r} (número de 0 a 1).")


def _expresion(paso: float, hemisferios: str) -> str:
    """Grados (enteros, o grados y minutos si el intervalo es menor que 1°) con sufijo de hemisferio. Los
    formatos de QGIS traducen el sufijo según su idioma ("O" en español, "W" sin ventana): por eso expresión."""
    oeste = "O" if hemisferios == "es" else "W"
    valor = ("to_string(round(abs(@grid_number))) || '°'" if paso >= 1
             else "to_dm(abs(@grid_number), @grid_axis, 0)")
    # sin sufijo en 0° ni en el meridiano 180 (ambiguos), como QGIS
    return (
        f"with_variable('g', {valor}, @g || CASE "
        "WHEN regexp_match(@g, '^0°(0+′)?$') OR (@grid_axis = 'x' AND regexp_match(@g, '^180°(0+′)?$')) THEN '' "
        f"WHEN @grid_axis = 'x' THEN if(@grid_number < 0, '{oeste}', 'E') "
        "ELSE if(@grid_number < 0, 'S', 'N') END)")


def _anotaciones(grid: QgsLayoutItemMapGrid, paso: float, hemisferios: str) -> None:
    grid.setAnnotationFormat(QgsLayoutItemMapGrid.CustomFormat)
    grid.setAnnotationExpression(_expresion(paso, hemisferios))


def _cuadricula(mapa: QgsLayoutItemMap, extension_grados: QgsRectangle, hemisferios: str = "en") -> None:
    grid = QgsLayoutItemMapGrid("cuadricula", mapa)
    grid.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    paso = intervalo_grados(max(extension_grados.width(), extension_grados.height()))
    grid.setIntervalX(paso)
    grid.setIntervalY(paso)
    grid.setStyle(QgsLayoutItemMapGrid.Solid)
    linea = grid.lineSymbol()
    if linea is not None:
        linea.setColor(QColor(150, 150, 150, 160))
        linea.setWidth(0.1)
    grid.setAnnotationEnabled(True)
    _anotaciones(grid, paso, hemisferios)
    # latitud a la izquierda, longitud arriba y abajo; la derecha choca con la columna lateral
    G = QgsLayoutItemMapGrid
    for lado, mostrar in ((G.Left, G.LatitudeOnly), (G.Top, G.LongitudeOnly),
                          (G.Bottom, G.LongitudeOnly), (G.Right, G.HideAll)):
        grid.setAnnotationDisplay(mostrar, lado)
    grid.setAnnotationTextFormat(_formato(7))
    grid.setFrameStyle(QgsLayoutItemMapGrid.LineBorder)
    mapa.grids().addGrid(grid)
    mapa.updateBoundingRect()  # sin esto la exportación recorta las coordenadas de la cuadrícula


def _estilo_leyenda(leyenda: QgsLayoutItemLegend) -> None:
    for parte, tam, negrita in ((QgsLegendStyle.Title, 10, True), (QgsLegendStyle.Group, 9, True),
                                (QgsLegendStyle.Subgroup, 9, True), (QgsLegendStyle.SymbolLabel, 8, False)):
        estilo = leyenda.rstyle(parte)
        if hasattr(estilo, "setTextFormat"):  # QGIS 3.30+
            estilo.setTextFormat(_formato(tam, negrita))
        else:  # QGIS 3.28
            estilo.setFont(_qfont(tam, negrita))


def _huellas_estilo(layout) -> dict:
    """Lo que escriben las opciones de _ESTILO, para saber después si se editó a mano ("opc_<opción>")."""
    h = {}
    for clave, (ident, _) in _ESTILO.items():
        i = layout.itemById(ident)
        if clave == "titulo_formato" and isinstance(i, QgsLayoutItemLabel):
            f = i.textFormat()
            h["opc_titulo_formato"] = [f.font().family(), f.size(), f.font().bold(), int(i.hAlign())]
        elif clave == "marco_mapa" and isinstance(i, QgsLayoutItemMap):
            h["opc_marco_mapa"] = i.frameEnabled()
            h["opc_escala_fija"] = i.scale()  # una escala cambiada a mano se avisa si escala_fija la pisa
        elif clave == "barra_escala" and isinstance(i, QgsLayoutItemScaleBar):
            h["opc_barra_escala"] = [i.unitsPerSegment(), i.numberOfSegments(), i.numberOfSegmentsLeft(),
                                     int(i.segmentSizeMode())]
        elif clave == "escala_numerica":
            h["opc_escala_numerica"] = i.text() if isinstance(i, QgsLayoutItemLabel) else None
        elif clave == "norte_imagen" and isinstance(i, QgsLayoutItemPicture):
            h["opc_norte_imagen"] = [os.path.normcase(os.path.normpath(i.picturePath())), i.svgFillColor().name(),
                                     i.svgStrokeColor().name()]
        elif clave == "leyenda" and isinstance(i, QgsLayoutItemLegend):
            h["opc_leyenda"] = [i.title(), i.hasBackground()]
        elif clave == "autor_extra" and isinstance(i, QgsLayoutItemLabel):
            h["opc_autor_extra"] = i.text()
    return h


def _poner_estilo(layout, proyecto: Path, opciones: dict, clave: str, autor: str) -> None:
    """Aplica una opción de _ESTILO; sin la opción, el elemento vuelve a como lo arma componer_mapa."""
    v = opciones.get(clave)
    item = layout.itemById(_ESTILO[clave][0])
    if clave == "titulo_formato" and isinstance(item, QgsLayoutItemLabel):
        v = v or {}
        fmt = _formato(v.get("tamano", 18), v.get("negrita", True))
        if v.get("fuente"):
            f = fmt.font()
            f.setFamily(v["fuente"])
            fmt.setFont(f)
        item.setTextFormat(fmt)
        item.setHAlign(_ALINEACIONES[v.get("alineacion", "izquierda")])
    elif clave == "marco_mapa" and isinstance(item, QgsLayoutItemMap):
        item.setFrameEnabled(True if v is None else v)
    elif clave == "barra_escala" and isinstance(item, QgsLayoutItemScaleBar):
        if v is None:
            item.applyDefaultSize(QgsUnitTypes.DistanceKilometers)
        else:
            item.setUnitsPerSegment(v["km_por_tramo"])
            item.setNumberOfSegments(v.get("tramos", 4))
            item.setNumberOfSegmentsLeft(v.get("tramos_izquierda", 0))
            item.setSegmentSizeMode(QgsScaleBarSettings.SegmentSizeFixed)
        item.update()
    elif clave == "escala_numerica":
        if not v:
            if item is not None:
                layout.removeLayoutItem(item)
            return
        if not isinstance(item, QgsLayoutItemLabel):  # bajo la barra de escala; su lugar va en "posiciones"
            alto = layout.pageCollection().page(0).pageSize().height()
            item = _etiqueta(layout, "escala_numerica", "", 20, alto - 20, 75, 5, 7)  # formato del pie (src)
        item.setText(_texto_escala(opciones["escala_fija"], opciones["barra_escala"]))
    elif clave == "norte_imagen" and isinstance(item, QgsLayoutItemPicture):
        ruta = _imagen_norte(proyecto, v) if v else _flecha_norte()
        if ruta:
            item.setPicturePath(ruta)
        negro, por_omision = QColor(0, 0, 0), QgsLayoutItemPicture(layout)
        item.setSvgFillColor(negro if v else por_omision.svgFillColor())
        item.setSvgStrokeColor(negro if v else por_omision.svgStrokeColor())
    elif clave == "leyenda" and isinstance(item, QgsLayoutItemLegend):
        v = v or {}
        item.setTitle(v.get("titulo", "Leyenda"))
        item.setBackgroundEnabled(v.get("fondo", True))
    elif clave == "autor_extra" and isinstance(item, QgsLayoutItemLabel):
        item.setText(f"{autor} · {v}" if v else autor)


def _aplicar_posiciones(layout, posiciones: dict) -> None:
    """posiciones[id] = [x, y, ancho, alto] en mm; ancho/alto None conservan el tamaño. Ids desconocidos se ignoran."""
    for ident, (x, y, w, h) in posiciones.items():
        item = layout.itemById(ident)
        if item is None:
            continue
        item.attemptMove(QgsLayoutPoint(x, y, _MM))
        if w is not None and h is not None:
            item.attemptResize(QgsLayoutSize(w, h, _MM))


def _tamano_de(layout: QgsPrintLayout) -> str:
    """Nombre de la hoja de la composición ('A4', 'carta') o sus medidas en mm."""
    tam = layout.pageCollection().page(0).pageSize()
    lados = sorted((tam.width(), tam.height()))
    for nombre, nombre_qgis in _PAGINAS.items():
        t = QgsApplication.pageSizeRegistry().find(nombre_qgis)[0].size
        if all(abs(a - b) < 0.5 for a, b in zip(lados, sorted((t.width(), t.height())))):
            return nombre
    return f"{lados[1]:.0f} × {lados[0]:.0f} mm"


def _grados(mapa: QgsLayoutItemMap, crs, qp) -> QgsRectangle:
    return QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), qp) \
        .transformBoundingBox(mapa.extent())


def _modelo_leyenda(leyenda: QgsLayoutItemLegend, ocultas: list, con_puntos: bool = True) -> None:
    """Leyenda con solo las capas del grupo "05 Mapa" (las de trabajo de otras fases no salen) y sin las
    capas de fondo (p. ej. relieve), que siguen en el mapa. El modelo queda fijo: lo rehace este código
    cuando cambia la lista de capas."""
    leyenda.setAutoUpdateModel(True)  # toma el árbol del proyecto...
    leyenda.setAutoUpdateModel(False)  # ...y lo congela
    raiz = leyenda.model().rootGroup()
    if not con_puntos:  # sin la línea "Banda 1" que QGIS pone antes de la rampa o de las clases de un ráster
        for nodo in raiz.findLayers():
            if isinstance(nodo.layer(), QgsRasterLayer):
                nodos = nodo.layer().legend().createLayerTreeModelLegendNodes(nodo)
                if len(nodos) > 1 and isinstance(nodos[0], QgsSimpleLegendNode) \
                        and isinstance(nodos[1], (QgsColorRampLegendNode, QgsRasterSymbolLegendNode)):
                    QgsMapLayerLegendUtils.setLegendNodeOrder(nodo, list(range(1, len(nodos))))
                for i, n in enumerate(nodos):
                    if isinstance(n, QgsColorRampLegendNode):  # la de QGIS es tan baja que el 0 y el 1 casi se tocan
                        QgsMapLayerLegendUtils.setLegendNodeSymbolSize(nodo, i, QSizeF(7, 24))
                leyenda.model().refreshLayerLegend(nodo)
    for nodo in list(raiz.children()):
        if nodo.name() != GRUPOS["mapa"]:
            raiz.removeChildNode(nodo)
    for capa in ocultas:
        nodo = raiz.findLayer(capa)  # dentro del grupo "05 Mapa"
        if nodo is not None:
            nodo.parent().removeChildNode(nodo)


def _capas_de_mapas(layout, crs, puntos, extras, contexto, nuevo: bool) -> None:
    """Capas del mapa principal y del de ubicación (los que existan en la composición). El SRC del de
    ubicación solo se pone al armarlo: después puede ser otro por decisión del usuario (QGIS reproyecta)."""
    puntos = [] if puntos is None else [puntos]
    for ident, capas in (("mapa", puntos + list(reversed(extras))),
                         ("mapa_ubicacion", list(reversed(contexto)) or puntos)):
        item = layout.itemById(ident)
        if isinstance(item, QgsLayoutItemMap):
            if nuevo or ident == "mapa":
                item.setCrs(crs)
            item.setLayers(capas)
            item.setKeepLayerSet(True)


def _zoom_ubicacion(layout, qp, crs, contexto, extension) -> None:
    ubicacion = layout.itemById("mapa_ubicacion")
    if not isinstance(ubicacion, QgsLayoutItemMap):
        return
    ext_ctx = QgsRectangle(extension)
    for capa in contexto:
        ext_ctx.combineExtentWith(_extension_en(capa, crs, qp))
    if ext_ctx == extension:
        ext_ctx.scale(5)
    if ubicacion.crs().isValid() and ubicacion.crs() != crs:  # en otro SRC puesto a mano
        ext_ctx = QgsCoordinateTransform(crs, ubicacion.crs(), qp).transformBoundingBox(ext_ctx)
    ubicacion.zoomToExtent(ext_ctx)


def _quitar_capas(qp: QgsProject, capas) -> None:
    ids = [c.id() for c in capas if qp.mapLayer(c.id()) is not None]
    if ids:
        qp.removeMapLayers(ids)


def _capas_previas(qp: QgsProject, layout, proyecto: Path) -> list:
    """Capas que puso la corrida anterior: Registros (también renombrada, por su archivo de este proyecto) y las
    de los mapas de la composición."""
    propio = os.path.normcase(str((proyecto / "05_mapas" / "registros.gpkg").resolve()))
    # solo se resuelve la ruta de un registros.gpkg: una URI de memoria muy larga hace fallar resolve() en Windows
    capas = [c for c in qp.mapLayers().values() if c.name() == "Registros"
             or (Path(c.source().split("|")[0]).name.lower() == "registros.gpkg"
                 and os.path.normcase(str(Path(c.source().split("|")[0]).resolve())) == propio)]
    for ident in ("mapa", "mapa_ubicacion"):
        item = layout.itemById(ident) if layout is not None else None
        if isinstance(item, QgsLayoutItemMap):
            capas += item.layers()
    return capas


def _sin_pendientes(proyecto: Path) -> None:
    from mapasbio import correcciones

    n = len(correcciones.leer(proyecto, correcciones.PENDIENTES))
    if n:
        raise ValueError(f"{n} {'cambio en registros espera' if n == 1 else 'cambios en registros esperan'} "
                         f"aprobación ({correcciones.PENDIENTES}): apruébalos con motivo o recházalos "
                         "(correcciones.aprobar / correcciones.rechazar) antes de rehacer el mapa.")


def _puntos_temporales(proyecto: Path, puntos, crs_id: str, con_pendientes: bool = False) -> tuple:
    """(capa en memoria, n fuera): los puntos (normalmente limpio.csv) con las correcciones aprobadas (y las
    pendientes, si se piden), en crs_id, sin las n filas sin coordenadas válidas (no cuentan en la leyenda)."""
    from mapasbio import correcciones

    csv, fuera = correcciones.puntos_corregidos(proyecto, _ruta(proyecto, puntos))
    return cargar_puntos(correcciones.con_pendientes(proyecto) if con_pendientes else csv, crs_id), fuera


def _escribir_registros(qp: QgsProject, proyecto: Path, temporal: QgsVectorLayer) -> Path:
    # tabla "registros" dentro del GeoPackage: al recomponer se sobrescribe la tabla sin borrar el archivo,
    # que puede seguir abierto por la corrida anterior (Windows no deja borrarlo)
    gpkg = proyecto / "05_mapas" / "registros.gpkg"
    opc = QgsVectorFileWriter.SaveVectorOptions()
    opc.driverName = "GPKG"
    opc.layerName = "registros"
    opc.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteLayer if gpkg.exists()
                                else QgsVectorFileWriter.CreateOrOverwriteFile)
    estado, mensaje = QgsVectorFileWriter.writeAsVectorFormatV3(
        temporal, str(gpkg), qp.transformContext(), opc)[:2]
    if estado != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"No se pudo escribir {gpkg}: {mensaje}")
    from mapasbio.correcciones import RECHAZADAS

    (proyecto / RECHAZADAS).unlink(missing_ok=True)  # lo rechazado ya no está en la capa
    return gpkg


def _soltar_archivos() -> None:
    """QGIS cierra los archivos de sus capas cuando Qt atiende los borrados pendientes; en un script no hay quien los
    atienda y Windows no deja borrarlos ni reemplazarlos. En vivo los atiende la ventana."""
    if not en_vivo():
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def _es_copia(proyecto: Path) -> bool:
    """registros.gpkg, leído del disco (el proyecto puede ya no tener la capa), solo tiene lo de estado/puntos.csv y
    cambios ya aprobados o rechazados. Ante cualquier duda, False: puede ser la única copia de una edición."""
    from osgeo import ogr

    from mapasbio import correcciones
    from mapasbio.qgis.estado import _texto, cambios_en_registros

    archivo, puntos = proyecto / "05_mapas" / "registros.gpkg", proyecto / correcciones.PUNTOS
    if not puntos.exists() or ogr.Open(str(archivo)).GetLayerCount() != 1:  # otra tabla no la puso este código
        return False
    capa = _abrir(archivo)[0]
    base = cargar_puntos(puntos, capa.crs().authid())  # como se escribió: mismos tipos y mismo SRC
    campos, de_base = ([c.name() for c in x.fields() if c.name() != "fid"] for x in (capa, base))

    def filas(x) -> list:
        return sorted(([_texto(f[c]) for c in campos], f.geometry().asWkt(9)) for f in x.getFeatures())

    if campos == de_base and filas(capa) == filas(base):
        return True
    if "id_registro" not in campos or "id_registro" not in de_base:
        return False
    # una edición aprobada está en el CSV, pero las columnas lat y lon de la capa conservan lo anterior
    rechazadas = correcciones.leer(proyecto, correcciones.RECHAZADAS).to_dict("records")
    hechos = cambios_en_registros(capa, correcciones.leer(proyecto, correcciones.PUNTOS)).to_dict("records")
    if not all(any(correcciones._misma(c, r) for r in rechazadas) for c in hechos):
        return False
    referencia = list(base.getFeatures())
    por_id, cerca = {_texto(f["id_registro"]): f for f in referencia}, 2e-7 if capa.crs().isGeographic() else 0.02
    for f in capa.getFeatures():
        con_id = por_id.get(_texto(f["id_registro"]))
        igual = con_id if con_id is not None else next(
            (r for r in referencia if r.geometry().distance(f.geometry()) <= cerca), None)
        if igual is None:
            continue  # agregado y rechazado
        for c in set(campos) - {"lat", "lon"}:
            valor = _texto(f[c])
            if valor != (_texto(igual[c]) if c in de_base else "") and (valor or con_id is not None):
                return False
    return True


def _demostrado(proyecto: Path) -> bool:
    """_es_copia, con los archivos ya sueltos; lo que no se puede leer (dañado, con otra estructura...) no se demuestra."""
    _soltar_archivos()
    try:
        return _es_copia(proyecto)
    except Exception:
        return False
    finally:
        _soltar_archivos()


def _apartar_registros(proyecto: Path) -> list[str]:
    """Al volver a poner los puntos, un registros.gpkg que se quedó con posibles ediciones sin registrar cambia de nombre
    en vez de reescribirse. Da los avisos, también de los apartados antes (la corrida que los apartó pudo fallar)."""
    gpkg = proyecto / "05_mapas" / "registros.gpkg"

    def aviso(archivo: Path) -> str:
        return (f"(MANUAL) revisar a mano: 05_mapas/{archivo.name} es una capa de registros anterior y puede traer ediciones "
                "hechas a mano sin registrar: compáralo con la capa Registros antes de borrarlo")

    previos = [aviso(f) for f in sorted(gpkg.parent.glob(f"{_POR_REVISAR}*.gpkg"))]
    if not gpkg.exists() or _demostrado(proyecto):
        return previos
    n, nuevo = 1, gpkg.with_name(f"{_POR_REVISAR}.gpkg")
    while nuevo.exists():
        n += 1
        nuevo = gpkg.with_name(f"{_POR_REVISAR}_{n}.gpkg")
    try:
        gpkg.rename(nuevo)
    except OSError:
        raise ValueError(f"{gpkg.name} puede tener ediciones hechas a mano sin registrar y no se pudo apartar para no "
                         "perderlas: quita del proyecto las capas que lo usan, cierra QGIS y los programas que lo tengan "
                         "abierto y vuelve a correr componer_mapa desde la consola.") from None
    for fin in ("-wal", "-shm"):  # lo que SQLite no alcanzó a pasar al archivo se va con él
        if (resto := gpkg.with_name(gpkg.name + fin)).exists():
            resto.rename(nuevo.with_name(nuevo.name + fin))
    registrar(proyecto, aviso(nuevo))
    return [*previos, aviso(nuevo)]


def _borrar_registros(qp: QgsProject, proyecto: Path, avisar) -> None:
    """Un mapa sin puntos no guarda sus coordenadas: si se vuelven a poner, los archivos se rehacen con el CSV de
    "puntos" y las correcciones aprobadas. Solo se borra lo que se demuestra que es copia."""
    from mapasbio.correcciones import CAPA, PUNTOS, RECHAZADAS

    gpkg = "05_mapas/registros.gpkg"
    if (proyecto / gpkg).exists() and not _demostrado(proyecto):
        avisar(True, f"{gpkg} se queda: tiene las coordenadas de los registros y puede tener ediciones hechas a mano sin "
                     "registrar. Revísalo y no compartas la carpeta hasta entonces")
        return
    # una copia de la capa que el usuario dejó en el mapa sigue leyendo el archivo
    en_uso = (proyecto / gpkg).exists() and bool(_capas_previas(qp, None, proyecto))
    try:
        # el .gpkg primero: si no se puede borrar, los CSV hacen falta para compararlo la próxima vez
        for archivo in () if en_uso else (gpkg, f"{gpkg}-wal", f"{gpkg}-shm", PUNTOS, CAPA, RECHAZADAS):
            (proyecto / archivo).unlink(missing_ok=True)
    except OSError:  # abierto en otro programa
        en_uso = True
    avisar(en_uso, f"{gpkg} todavía tiene las coordenadas de los registros: quita del proyecto las capas que lo usan, "
                   "cierra QGIS y los programas que lo tengan abierto y vuelve a correr componer_mapa desde la consola")


def _trae_registros(qgz: Path) -> bool:
    """El .qgz tiene la capa Registros (también renombrada); uno que no se puede leer cuenta como que sí."""
    try:
        with zipfile.ZipFile(qgz) as z:
            xml = b"".join(z.read(n) for n in z.namelist() if n.endswith(".qgs"))
    except (OSError, zipfile.BadZipFile):
        return True
    return b"registros.gpkg" in xml or b"<layername>Registros</layername>" in xml


def _recargar(capa: QgsVectorLayer) -> None:
    if capa.isEditable():  # ediciones sin guardar ya decididas (aprobadas o rechazadas)
        capa.rollBack()
    capa.reload()  # en vivo, QGIS muestra los datos nuevos en la misma capa
    capa.updateExtents()


def _sin_cambios_sin_guardar(qp: QgsProject, que: str) -> None:
    """En vivo, con cambios sin guardar: un error a medias releería mapa.qgz y la sincronización ya habría
    fotografiado lo no guardado (lo perdido saldría luego como un cambio "(MANUAL)" que deshace la edición)."""
    if en_vivo() and qp.isDirty():
        raise ValueError(f"El proyecto abierto en QGIS tiene cambios sin guardar: guárdalo (save_project) antes de "
                         f"{que}.")


def restaurar_registros(proyecto: Path, qp: QgsProject) -> None:
    """Rehace la capa "Registros" (registros.gpkg) sin rehacer el mapa: lo rechazado vuelve a como estaba.

    Antes guarda como pendiente cualquier otro cambio en la capa (también sin sincronizar o sin guardar),
    y la capa queda con los puntos, las correcciones aprobadas y las pendientes. La foto queda con los
    puntos nuevos. En vivo, el proyecto abierto debe estar guardado."""
    proyecto = Path(proyecto)
    _sin_cambios_sin_guardar(qp, "rehacer la capa Registros")
    actual = leer_foto(proyecto)  # dañada: ValueError antes de reescribir registros.gpkg
    opciones = leer_opciones(proyecto)
    capas, puntos = qp.mapLayersByName("Registros"), opciones.get("puntos")
    if not capas or not puntos:
        raise ValueError("No hay capa 'Registros' u opción 'puntos': compón el mapa primero (componer_mapa).")
    n = _registros_pendientes(proyecto, qp, opciones)
    if n is None:
        raise ValueError(f"Los puntos de {puntos} no tienen 'id_registro': no se puede rehacer la capa sin "
                         "perder lo editado a mano.")
    _escribir_registros(qp, proyecto, _puntos_temporales(proyecto, puntos, capas[0].crs().authid(), True)[0])
    _recargar(capas[0])  # lo que tenía el buffer de edición ya quedó pendiente y escrito
    if actual is not None:
        actual["puntos_hash"] = _puntos_hash(qp)
        guardar_foto(proyecto, actual)
    registrar(proyecto, f"capa Registros rehecha desde los puntos y las correcciones aprobadas; pendientes: {n}")


def componer_mapa(ruta_proyecto: Path, opciones: dict | None = None, exportar: bool = True) -> dict:
    """Arma o actualiza la composición "Mapa" de 05_mapas/mapa.qgz y exporta mapa.{png,pdf} y mapa.json.

    En vivo trabaja sobre el proyecto abierto en QGIS (debe ser mapa.qgz y estar guardado); sin ventana,
    sobre mapa.qgz. Antes de reescribir mapa.qgz deja una copia en 05_mapas/estado/mapa_anterior.qgz.
    Si mapa.qgz existe, primero copia lo hecho a mano (sincronizar_cambios). Si la composición ya
    existe, la actualiza sin tocar los elementos que agregó el usuario; si no, la arma y pone los
    elementos manuales guardados. Las opciones viven en 05_mapas/opciones_mapa.json: con None se leen
    de ahí; con un dict se guardan (si no hay archivo) o deben coincidir con el archivo. Con
    exportar=False no se exportan PNG ni PDF. Con "mostrar_puntos": false no se lee ni se dibuja ningún
    registro: "puntos" no hace falta y "extension" sí.
    """
    proyecto = Path(ruta_proyecto)
    salida = proyecto / "05_mapas"
    proteger_originales(salida)
    salida.mkdir(parents=True, exist_ok=True)
    qgz, png, pdf = salida / "mapa.qgz", salida / "mapa.png", salida / "mapa.pdf"
    retocan = _scripts_que_retocan(proyecto)
    if opciones is not None and retocan and leer_aplicado(proyecto) is not None:
        raise ValueError(f"{', '.join(retocan)} retoca la composición después de componer_mapa (como en la v1): "
                         "cada corrida apilaría sus retoques. Reescríbelo con opciones en "
                         f"{ARCHIVO_OPCIONES} o con elementos puestos a mano en QGIS antes de volver a correrlo.")
    habia_foto = (proyecto / ARCHIVO_FOTO).exists()  # antes de sincronizar, que la crea
    leer_foto(proyecto), leer_aplicado(proyecto)  # dañados: ValueError antes de abrir, sincronizar o escribir nada
    if exportar:
        _sin_bloqueo(png, pdf)  # antes de escribir estado: no quedaría un qgz nuevo con PNG/PDF viejos
    habia_qgz = qgz.exists()
    qp = proyecto_destino(qgz)
    if habia_qgz:  # sin mapa.qgz no hay a qué volver si falla: nada se pierde
        _sin_cambios_sin_guardar(qp, "rehacer el mapa")
    editadas = leer_opciones(proyecto)  # antes de sincronizar: lo que anote la sincronización no se repite
    apartados = []
    if (leer_aplicado(proyecto) or {"opciones": {}})["opciones"].get("mostrar_puntos") is False \
            and {**editadas, **(opciones or {})}.get("mostrar_puntos", True) is not False:
        apartados = _apartar_registros(proyecto)  # antes de escribir nada: puede detenerse
    manuales = apartados + (sincronizar_cambios(proyecto, qp) if habia_qgz else [])  # antes de reescribir nada
    _sin_pendientes(proyecto)

    existente = leer_opciones(proyecto)
    guardar_nuevas = False
    if opciones is None:
        if not existente:
            raise ValueError(f"No hay opciones: crea {ARCHIVO_OPCIONES} o pasa un diccionario.")
        opciones = existente
    elif not existente:
        guardar_nuevas = True  # se guarda hasta que el mapa se arma sin errores
    elif not existente.get("titulo"):
        # archivo hecho solo por la sincronización (capas agregadas a mano antes del primer mapa): manda
        # el diccionario y se le suma lo adoptado (capas que no lista y claves que no trae)
        dadas = json.loads(json.dumps(opciones, default=str))
        if "capas" in dadas:  # la misma capa en los dos: lo hecho a mano (nombre, estilo...) gana
            adoptadas = [c if isinstance(c, dict) else {"ruta": c} for c in existente.get("capas", [])]
            juntas = []
            for c in dadas["capas"]:
                i = cambios._indice_capa(adoptadas, str(c if isinstance(c, str) else c["ruta"]))
                juntas.append(c if i is None else {**(c if isinstance(c, dict) else {"ruta": c}),
                                                   **adoptadas.pop(i)})
            dadas["capas"] = juntas + adoptadas
        opciones = {**existente, **dadas}
        guardar_nuevas = True
    elif existente != json.loads(json.dumps(opciones, default=str)):
        raise ValueError(f"Ya existe {ARCHIVO_OPCIONES} y es distinto de las opciones dadas: "
                         f"edita {ARCHIVO_OPCIONES} (o bórralo) en vez de pasar otro diccionario.")
    con_puntos = opciones.get("mostrar_puntos", True) is not False
    for k in ("titulo", "puntos" if con_puntos else "extension"):
        if not opciones.get(k):
            raise ValueError(f"Falta la opción obligatoria '{k}'.")
    for s in opciones.get("siluetas") or []:  # antes de tocar el proyecto: a medias quedaría sin terminar
        if not s.get("credito"):
            raise ValueError(f"Falta el crédito de la silueta: {s.get('imagen')}")
        if not _ruta(proyecto, s.get("imagen") or "").is_file():
            raise ValueError(f"No existe la imagen de la silueta: {s.get('imagen')}")
    tamano = opciones.get("tamano", "A4")
    if tamano not in _PAGINAS:
        raise ValueError(f"Tamaño de hoja no válido: {tamano} (usa 'A4' o 'carta').")
    layout = qp.layoutManager().layoutByName("Mapa")
    v1 = layout is not None and leer_aplicado(proyecto) is None  # armada por la v1: se rehace entera
    if layout is not None and not v1 and _tamano_de(layout) != tamano:
        raise ValueError(f"La composición 'Mapa' ya existe en hoja {_tamano_de(layout)} y las opciones piden "
                         f"{tamano}: cambiar la hoja obliga a rehacerla. Borra la composición en QGIS "
                         f"(o deja 'tamano' en {_tamano_de(layout)}).")
    hemisferios = opciones.get("hemisferios", "en")
    if hemisferios not in ("en", "es"):
        raise ValueError(f"Opción 'hemisferios' no válida: {hemisferios} (usa 'en' para N/S/E/W o 'es' para N/S/E/O).")
    _validar_estilo(opciones, proyecto)
    dpi = int(opciones.get("dpi", 300))
    titulo = opciones["titulo"]

    cfg = cargar_config(proyecto)
    bbox = (cfg.get("area") or {}).get("bbox") or []
    if cfg.get("src"):
        crs_id = cfg["src"]
    elif len(bbox) == 4:
        crs_id = elegir_src(bbox)[0]
    else:
        raise ValueError("proyecto.yaml no tiene 'src' ni 'area.bbox': no se puede elegir el SRC del mapa.")
    crs = QgsCoordinateReferenceSystem(crs_id)
    if not crs.isValid():
        raise ValueError(f"SRC no válido en proyecto.yaml: {crs_id}")
    if layout is not None and not v1:
        _mismo_src(layout, qp, crs, opciones, leer_aplicado(proyecto))

    qp.setCrs(crs, True)  # True: fija el elipsoide del SRC; sin él la barra de escala falla en SRC geográficos
    md = qp.metadata()
    inst = cfg.get("institucion", "")
    md.setAuthor(f"{cfg.get('autor', '')} ({inst})" if inst else cfg.get("autor", ""))
    md.setTitle(_sin_html(titulo))
    qp.setMetadata(md)
    qp.setTitle(_sin_html(titulo))

    capas_json = leer_capas(proyecto)
    pedidas = opciones.get("capas")
    if pedidas is None:
        pedidas = [c["ruta"] for c in capas_por_omision(capas_json)]
    # cada capa: ruta (con "|layername=x" para una tabla de GeoPackage), o {"ruta", "nombre" (para la
    # leyenda), "leyenda": False (solo fondo), "estilo" (.qml), "filtro"}
    pedidas = [c if isinstance(c, dict) else {"ruta": c} for c in pedidas]
    # en "Fuentes" solo las capas que salen en el mapa (no máscaras ni capas sin usar)
    usadas = {_ruta(proyecto, str(c["ruta"]).split("|")[0]).resolve() for c in pedidas}
    if opciones.get("contexto"):
        usadas.add(_ruta(proyecto, opciones["contexto"]).resolve())
    capas_mapa = [c for c in capas_json if _ruta(proyecto, c["ruta"]).resolve() in usadas]
    siluetas = opciones.get("siluetas") or []
    de_registros = cfg.get("fuentes") or []
    if con_puntos:  # las de los puntos que se dibujan, no las consultadas en el plan
        de_registros = fuentes_de_registros(proyecto, opciones["puntos"], de_registros)
    fuentes = texto_fuentes(capas_mapa, de_registros, [s["credito"] for s in siluetas])
    fuentes = _con_texto_registros(fuentes, opciones.get("texto_registros"))
    autor = texto_autor(cfg.get("autor", ""), cfg.get("institucion", ""), date.today().year)

    # Al actualizar solo se vuelve a poner lo que cambió desde la última composición: lo demás queda
    # como el usuario lo dejó (leyenda, cuadrícula, mapa de ubicación, capas de cada mapa...).
    aplicado = leer_aplicado(proyecto) if layout is not None else None
    opc_json = json.loads(json.dumps(opciones, default=str))

    def cambio(*claves) -> bool:
        return aplicado is None or any(opc_json.get(k) != aplicado["opciones"].get(k) for k in claves)

    def avisar(hecho_a_mano: bool, que: str) -> None:  # se pisa algo hecho a mano que las opciones no describen
        if hecho_a_mano:
            linea = f"(MANUAL) revisar a mano: {que}"
            registrar(proyecto, linea)
            manuales.append(linea)

    # "hecho a mano" = distinto de lo que el código escribió por última vez en ese elemento (no de la
    # última foto: lo que el usuario conservó en una actualización intermedia no pasa a ser "nuestro")
    escrito = (aplicado or {}).get("escrito") or {}
    actual = foto(qp, proyecto)
    hechas_a_mano = {k for k in escrito if k in HUELLAS and not iguales(actual.get(k), escrito[k])}
    estilo_actual = _huellas_estilo(layout) if layout is not None else {}
    reescritos = set()

    def anotar(grid, paso: float) -> None:
        """Reescribe las coordenadas; si la expresión no es una de las que escribe el código, avisa."""
        antes = aplicado["opciones"].get("hemisferios", "en")
        nuestras = {_expresion(p, h) for p in (grid.intervalX(), escrito.get("cuadricula"))
                    if p is not None for h in (antes, hemisferios)}
        avisar(grid.annotationFormat() != QgsLayoutItemMapGrid.CustomFormat
               or grid.annotationExpression() not in nuestras, "expresión de coordenadas de la cuadrícula")
        _anotaciones(grid, paso, hemisferios)

    def_capas = json.loads(json.dumps([pedidas, opciones.get("contexto")], default=str))
    previas = {k: [qp.mapLayer(i) for i in v] for k, v in aplicado["ids"].items()} if aplicado else {}
    capas_cambian = (aplicado is None or aplicado["capas"] != def_capas or cambio("mostrar_puntos")
                     or any(c is None for c in previas["extras"] + previas["contexto"]))

    if capas_cambian:
        extras, ocultas = [], []
        for c in pedidas:  # de abajo hacia arriba
            capa = _abrir(_ruta(proyecto, c["ruta"]))[0]
            if c.get("nombre"):
                capa.setName(c["nombre"])
            if c.get("estilo"):
                qml = _ruta(proyecto, c["estilo"])
                if not qml.exists() or not capa.loadNamedStyle(str(qml))[1]:
                    raise ValueError(f"No se pudo cargar el estilo .qml de la capa {c['ruta']}: {qml}")
            if c.get("filtro"):
                capa.setSubsetString(c["filtro"])
            if c.get("opacidad") is not None:
                capa.setOpacity(float(c["opacidad"]))
            extras.append(capa)
            if c.get("leyenda", True) is False:
                ocultas.append(capa)
        contexto = ([_abrir(_ruta(proyecto, opciones["contexto"]))[0]] if opciones.get("contexto")
                    else list(extras))
    else:
        extras, contexto, ocultas = previas["extras"], previas["contexto"], []

    sin_coordenadas = 0
    if con_puntos:
        temporal, sin_coordenadas = _puntos_temporales(proyecto, opciones["puntos"], crs_id)
        if temporal.featureCount() == 0:
            if sin_coordenadas:
                raise ValueError(f"No hay puntos que mapear: las {sin_coordenadas} filas de {opciones['puntos']} no tienen "
                                 "coordenadas válidas (lat/lon vacías, no numéricas o fuera de rango).")
            raise ValueError(f"No hay puntos que mapear en {opciones['puntos']}.")
        campo = opciones.get("campo_categoria", "especie")
        _simbologia(temporal, campo, float(opciones.get("tamano_punto", 2.4)),
                    bool(opciones.get("cursiva", campo == "especie")), bool(opciones.get("mostrar_n", True)),
                    opciones.get("paleta_puntos") or PALETA)
        if opciones.get("color_puntos"):  # un solo color para todas las categorías
            rend = temporal.renderer()
            for i, cat in enumerate(rend.categories()):
                simbolo = cat.symbol().clone()
                simbolo.setColor(QColor(opciones["color_puntos"]))
                rend.updateCategorySymbol(i, simbolo)

    # Opciones, capas y estilos ya se abrieron sin error. La capa Registros de la corrida anterior se
    # conserva (la leyenda y los mapas la siguen) y se recarga tras reescribir registros.gpkg; sin
    # registro de la corrida anterior se sueltan las capas viejas. Si cambian las capas, se sueltan las
    # anteriores y las que el usuario agregó a mano y ya están en las opciones (no se duplican).
    try:
        puntos = (previas.get("registros") or [None])[0]
        if con_puntos or aplicado is None:
            quitar = [] if puntos is not None else _capas_previas(qp, layout, proyecto)
        else:
            quitar, puntos = [puntos] if puntos is not None else [], None
        if capas_cambian:
            nuevas = {_clave_capa(c, proyecto) for c in extras + contexto}
            quitar += [c for c in previas.get("extras", []) + previas.get("contexto", []) if c is not None]
            # las copias de trabajo (02-04) de esas mismas capas se quedan: el mapa usa sus propios objetos
            quitar += [c for c in qp.mapLayers().values()
                       if _clave_capa(c, proyecto) in nuevas and not en_grupo_de_trabajo(qp, c)]
        _quitar_capas(qp, [c for c in quitar if c is not puntos])
        if v1:  # un script de la v1 retocaba la composición tras armarla: actualizarla apilaría los retoques
            (salida / "estado").mkdir(parents=True, exist_ok=True)
            shutil.copy2(qgz, salida / "estado" / "mapa_v1.qgz")
            qp.layoutManager().removeLayout(layout)
            layout = None
        raiz = qp.layerTreeRoot()
        if con_puntos:
            # Puntos: se guardan en un GeoPackage para que el .qgz se pueda volver a abrir.
            gpkg = _escribir_registros(qp, proyecto, temporal)
            if puntos is None:
                puntos = QgsVectorLayer(str(gpkg), "Registros", "ogr")
                nueva_capa = True
            else:
                _recargar(puntos)
                nueva_capa = False
            if not puntos.isValid() or puntos.featureCount() == 0:
                raise RuntimeError(f"No se pudieron leer los puntos guardados en {gpkg}.")
            etiquetas = [c.label() for c in temporal.renderer().categories()]
            actuales = [c.label() for c in puntos.renderer().categories()] if hasattr(puntos.renderer(), "categories") \
                else etiquetas
            if nueva_capa or cambio("puntos", "campo_categoria", "tamano_punto", "cursiva", "mostrar_n", "color_puntos",
                                     "paleta_puntos") \
                    or actuales != etiquetas:
                avisar(not nueva_capa and "registros" in escrito and _estilo_hash(puntos) != escrito["registros"],
                       "simbología de Registros rehecha desde las opciones")
                puntos.setRenderer(temporal.renderer().clone())
                reescritos.add("registros")
            if nueva_capa:
                qp.addMapLayer(puntos, False)
        # Las capas del mapa van en el grupo "05 Mapa" (sin encabezado en la leyenda). Un proyecto anterior
        # con las capas sueltas en la raíz las pasa al grupo conservando ids y estilos.
        QgsLegendRenderer.setNodeLegendStyle(grupo_de_fase(qp, "mapa"), QgsLegendStyle.Hidden)
        if con_puntos:
            poner_en_grupo(qp, "mapa", puntos, 0)  # arriba de todo en el árbol (y en la leyenda)
        if capas_cambian:
            for capa in reversed(extras):
                qp.addMapLayer(capa, False)
                poner_en_grupo(qp, "mapa", capa)  # el árbol (y la leyenda) va de arriba hacia abajo
            if opciones.get("contexto"):
                for capa in contexto:
                    qp.addMapLayer(capa, False)  # registrada (se guarda) pero fuera de la leyenda
        else:
            for capa in extras:
                if raiz.findLayer(capa.id()) is not None:  # solo las que siguen en el árbol
                    poner_en_grupo(qp, "mapa", capa)

        if opciones.get("extension"):
            extension = QgsRectangle(*opciones["extension"])
        else:
            extension = QgsRectangle(puntos.extent())
            margen = 0.1 * max(extension.width(), extension.height())
            if margen == 0:
                margen = 0.05 if crs.isGeographic() else 5000.0  # un solo punto
            extension.grow(margen)
        ext_lista = [extension.xMinimum(), extension.yMinimum(), extension.xMaximum(), extension.yMaximum()]
        ext_cambia = aplicado is None or any(abs(a - b) > 1e-9 for a, b in zip(aplicado["extension"], ext_lista))

        nuevo = layout is None
        if nuevo:
            layout = _armar_layout(qp, proyecto, tamano, titulo, crs, cfg, fuentes)
            _capas_de_mapas(layout, crs, puntos, extras, contexto, nuevo=True)
            mapa = layout.itemById("mapa")
            mapa.zoomToExtent(extension)
            _zoom_ubicacion(layout, qp, crs, contexto, extension)
            _cuadricula(mapa, _grados(mapa, crs, qp), hemisferios)
            escala = layout.itemById("escala")
            escala.applyDefaultSize(QgsUnitTypes.DistanceKilometers)  # según la extensión ya puesta
            escala.update()
            _modelo_leyenda(layout.itemById("leyenda"), ocultas, con_puntos)
            layout.itemById("leyenda").adjustBoxSize()
            qp.layoutManager().addLayout(layout)
            _poner_siluetas(layout, proyecto, siluetas)
            manuales += poner_elementos_manuales(layout, proyecto)
        else:
            titulo_item, fuentes_item = layout.itemById("titulo"), layout.itemById("fuentes")
            if cambio("titulo") and isinstance(titulo_item, QgsLayoutItemLabel):
                titulo_item.setText(titulo)
            if (aplicado is None or aplicado["fuentes"] != fuentes) and isinstance(fuentes_item, QgsLayoutItemLabel):
                fuentes_item.setText(fuentes)
            _poner_siluetas(layout, proyecto, siluetas)  # las nuevas: su crédito ya va en "fuentes"
            mapa = layout.itemById("mapa")
            if capas_cambian:
                for huella, ident in (("capas_mapa", "mapa"), ("capas_ubicacion", "mapa_ubicacion")):
                    if layout.itemById(ident) is not None:
                        avisar(huella in hechas_a_mano, f"capas del mapa {ident}")
                _capas_de_mapas(layout, crs, puntos, extras, contexto, nuevo=False)
                reescritos |= {"capas_mapa", "capas_ubicacion", "leyenda"}
                leyenda = layout.itemById("leyenda")
                if isinstance(leyenda, QgsLayoutItemLegend):
                    avisar("leyenda" in hechas_a_mano, "leyenda rehecha por cambio de capas")
                    _modelo_leyenda(leyenda, ocultas, con_puntos)
                    leyenda.adjustBoxSize()
            if ext_cambia and isinstance(mapa, QgsLayoutItemMap):
                mapa.zoomToExtent(extension)
                paso = intervalo_grados(max(_grados(mapa, crs, qp).width(), _grados(mapa, crs, qp).height()))
                for grid in mapa.grids().asList():
                    if grid.name() == "cuadricula" and grid.intervalX() != paso:
                        avisar("cuadricula" in hechas_a_mano, "intervalo de la cuadrícula recalculado por cambio de extensión")
                        if grid.annotationFormat() == QgsLayoutItemMapGrid.CustomFormat:
                            anotar(grid, paso)  # el paso puede cruzar 1°; antes de cambiar el intervalo
                        grid.setIntervalX(paso)
                        grid.setIntervalY(paso)
                        reescritos.add("cuadricula")
                mapa.updateBoundingRect()
            if cambio("hemisferios") and isinstance(mapa, QgsLayoutItemMap):
                for grid in mapa.grids().asList():
                    if grid.name() == "cuadricula":
                        anotar(grid, grid.intervalX())
                mapa.updateBoundingRect()
            if (ext_cambia or capas_cambian) and layout.itemById("mapa_ubicacion") is not None:
                avisar("ubicacion" in hechas_a_mano, "mapa de ubicación rehecho por cambio de extensión o de capas")
                _zoom_ubicacion(layout, qp, crs, contexto, extension)
                reescritos.add("ubicacion")

        for clave, (_, que) in _ESTILO.items():
            if nuevo and opciones.get(clave) is None:
                continue  # sin la opción queda como lo arma _armar_layout
            if nuevo or cambio(*((clave, "escala_fija", "barra_escala") if clave == "escala_numerica" else (clave,))):
                h = f"opc_{clave}"
                avisar(h in escrito and h in estilo_actual and not iguales(estilo_actual[h], escrito[h]), que)
                _poner_estilo(layout, proyecto, opciones, clave, autor)
                reescritos.add(h)

        posiciones = opciones.get("posiciones") or {}
        _aplicar_posiciones(layout, posiciones)
        mapa = layout.itemById("mapa")
        escala_puesta = nuevo or ext_cambia  # zoomToExtent (al armar o arriba) ya fijó la escala del mapa
        if "mapa" in posiciones and mapa is not None and (nuevo or ext_cambia or cambio("posiciones")):
            mapa.zoomToExtent(extension)  # al cambiar el tamaño del mapa, vuelve a la extensión
            escala_puesta = True
        if isinstance(mapa, QgsLayoutItemMap) and (nuevo or ext_cambia or cambio("escala_fija", "posiciones")):
            antes, nuestra = estilo_actual.get("opc_escala_fija"), escrito.get("opc_escala_fija")
            avisar(bool(opciones.get("escala_fija")) and antes is not None and nuestra is not None
                   and abs(antes - nuestra) > 1e-6 * nuestra, "escala fija reaplicada sobre el encuadre hecho a mano")
            if opciones.get("escala_fija"):
                mapa.setScale(float(opciones["escala_fija"]))  # después de la extensión: escala redonda
                escala_puesta = True
            elif cambio("escala_fija") and not nuevo:
                mapa.zoomToExtent(extension)
                escala_puesta = True
            mapa.updateBoundingRect()
        if escala_puesta:  # si no, una escala puesta a mano no pasa a ser "la que escribió el código"
            reescritos.add("opc_escala_fija")
        for ident in opciones.get("quitados") or []:
            item = layout.itemById(ident)
            if item is not None:
                layout.removeLayoutItem(item)

        faltantes = verificar_layout(layout)
        _guardar_qgz(qp, qgz)
    except Exception:
        if en_vivo() and qgz.exists():
            # el proyecto abierto vuelve a lo guardado: a medias le faltarían capas del mapa y la
            # siguiente sincronización las daría por quitadas a mano
            qp.read(str(qgz))
        raise
    if guardar_nuevas:
        guardar_opciones(proyecto, opciones)
    if not con_puntos:
        _borrar_registros(qp, proyecto, avisar)
        manuales += [f"{f.relative_to(proyecto).as_posix()} es un respaldo que guarda el mapa con puntos: no lo compartas"
                     for f in sorted(salida.rglob("*.qgz")) if f != qgz and _trae_registros(f)]
        manuales += [f"05_mapas/{f.name} tiene coordenadas de los registros y puede traer ediciones hechas a mano sin "
                     "registrar: no compartas la carpeta hasta revisarlo"
                     for f in sorted(salida.glob(f"{_POR_REVISAR}*.gpkg"))]
    if v1:
        que = ("composición rehecha sin estado anterior (faltaba 05_mapas/estado/aplicado.json)" if habia_foto
               else "composición de la v1 rehecha")
        linea = (f"(MANUAL) revisar a mano: {que}; {_RECUPERAR.format('mapa_v1.qgz')}"
                 + "".join(f"; reescribe {s} antes de volver a correrlo" for s in retocan))
        registrar(proyecto, linea)
        manuales.append(linea)
    if sin_coordenadas and sin_coordenadas != (aplicado or {}).get("sin_coordenadas"):  # solo si cambia
        registrar(proyecto, f"{sin_coordenadas} {'registro' if sin_coordenadas == 1 else 'registros'} de "
                            f"{opciones['puntos']} sin coordenadas válidas (lat/lon vacías, no numéricas o fuera de "
                            f"rango) {'queda' if sin_coordenadas == 1 else 'quedan'} fuera del mapa y de los n de "
                            "la leyenda; siguen en el CSV")
    if aplicado is not None and _opciones_cambiadas(aplicado["opciones"], editadas):
        registrar(proyecto, f"opciones del mapa cambiadas: {_opciones_cambiadas(aplicado['opciones'], editadas)}")
    final = foto(qp, proyecto)
    guardar_foto(proyecto, final)  # lo que sigue se compara contra este estado
    hechas = {**{k: final.get(k) for k in HUELLAS}, **_huellas_estilo(layout)}
    if con_puntos:
        hechas["registros"] = _estilo_hash(puntos)
    if not (nuevo or aplicado is None):  # lo que esta corrida no reescribió conserva su referencia anterior
        hechas.update({k: escrito[k] for k in escrito if k not in reescritos})
    guardar_aplicado(proyecto, {
        "opciones": opc_json, "capas": def_capas, "extension": ext_lista, "fuentes": fuentes, "escrito": hechas,
        "sin_coordenadas": sin_coordenadas,
        "ids": {"registros": [puntos.id()] if con_puntos else [], "extras": [c.id() for c in extras],
                "contexto": [c.id() for c in contexto]}})
    if not exportar:
        return {"qgz": qgz, "faltantes": faltantes, "manuales": manuales}
    # a temporales y luego se reemplazan juntos: un fallo no deja un PNG nuevo con el PDF viejo
    png_tmp, pdf_tmp = salida / "mapa_tmp.png", salida / "mapa_tmp.pdf"
    try:
        exportador = QgsLayoutExporter(layout)
        ajustes_png = QgsLayoutExporter.ImageExportSettings()
        ajustes_png.dpi = dpi
        if exportador.exportToImage(str(png_tmp), ajustes_png) != QgsLayoutExporter.Success:
            raise RuntimeError(f"No se pudo exportar el PNG: {exportador.errorFile() or png}")
        ajustes_pdf = QgsLayoutExporter.PdfExportSettings()
        ajustes_pdf.dpi = dpi
        if exportador.exportToPdf(str(pdf_tmp), ajustes_pdf) != QgsLayoutExporter.Success:
            raise RuntimeError(f"No se pudo exportar el PDF: {pdf}")
        _sin_bloqueo(png, pdf)  # se pudo abrir entre la revisión del principio y ahora
        os.replace(pdf_tmp, pdf)
        os.replace(png_tmp, png)
    finally:
        _borrar_temporales([png_tmp, pdf_tmp])

    resultado = {"qgz": qgz, "png": png, "pdf": pdf, "faltantes": faltantes}
    guardar_resultado(proyecto, resultado)
    return {**resultado, "manuales": manuales}


def _borrar_temporales(archivos) -> None:
    for f in archivos:
        try:
            f.unlink(missing_ok=True)
        except OSError:  # un temporal que no se deja borrar no tapa el error de verdad
            pass


def _sin_bloqueo(*archivos: Path) -> None:
    """ValueError si alguno existe y otro programa no deja escribirlo (p. ej. el PDF abierto en un lector)."""
    for archivo in archivos:
        if archivo.exists():
            try:
                with open(archivo, "r+b"):  # abrir para escribir sin cambiar nada
                    pass
            except PermissionError:
                if not os.access(archivo, os.W_OK):
                    raise ValueError(f"{archivo} es de solo lectura y no se puede reemplazar: quítale el atributo "
                                     "de solo lectura y vuelve a correr componer_mapa.") from None
                raise ValueError(f"{archivo.name} está abierto en otro programa (¿un lector de PDF o de imágenes?) "
                                 "y no se puede reemplazar: ciérralo y vuelve a correr componer_mapa.") from None


def _mismo_src(layout, qp: QgsProject, crs, opciones: dict, aplicado: dict | None) -> None:
    """El mapa principal de la composición y la capa Registros que se reutilizaría (por id, aunque se haya renombrado)
    están en el SRC pedido; si no, ValueError antes de tocar nada: actualizarla dejaría puntos y etiqueta del
    SRC en el anterior (puntos en otro lugar, sin error)."""
    objetos = []
    item = layout.itemById("mapa")  # el de ubicación puede estar en otro SRC a propósito: QGIS lo reproyecta
    if isinstance(item, QgsLayoutItemMap):
        objetos.append(("el mapa principal", item.crs()))
    ids = ((aplicado or {}).get("ids") or {}).get("registros") or []
    capa = qp.mapLayer(ids[0]) if ids else None
    if capa is not None:
        objetos.append(("la capa Registros", capa.crs()))
    distintos = [(que, c) for que, c in objetos if c != crs]
    if not distintos:
        return
    unico = {c.authid() for _, c in objetos}
    raise ValueError(
        f"Cambió el SRC del mapa: proyecto.yaml pide {crs.authid()} pero "
        + ", ".join(f"{que} está en {c.authid()}" for que, c in distintos)
        + ". Actualizar la composición dejaría los puntos o la etiqueta del SRC en otro SRC. Para rehacerla en el "
        "SRC nuevo, borra la composición 'Mapa' en QGIS (Proyecto > Administrador de composiciones), guarda el "
        "proyecto y vuelve a correr componer_mapa: lo que está en las opciones y los elementos manuales se vuelven "
        "a poner; otros retoques hechos a mano en la composición se pierden."
        + (f" O deja 'src' en {next(iter(unico))} en proyecto.yaml." if len(unico) == 1 else "")
        + (" 'extension' está en unidades del SRC anterior: cámbiala a las del nuevo." if opciones.get("extension")
           else ""))


def _guardar_qgz(qp: QgsProject, qgz: Path) -> None:
    """Escribe mapa.qgz; antes copia el anterior a estado/mapa_anterior.qgz y, si la escritura falla, lo repone:
    un guardado a medias nunca deja al usuario sin un proyecto que abra."""
    anterior = qgz.parent / "estado" / "mapa_anterior.qgz"
    habia = qgz.exists()
    if habia:
        anterior.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(qgz, anterior)
    def reponer() -> None:
        if habia:
            shutil.copy2(anterior, qgz)
        else:
            qgz.unlink(missing_ok=True)  # recién creado a medias: no había nada del usuario

    try:
        if qp.write(str(qgz)):
            return
    except BaseException:  # una excepción a media escritura también deja el archivo cortado
        reponer()
        raise
    reponer()
    raise RuntimeError(f"No se pudo guardar el proyecto QGIS: {qgz}"
                       + (f" (quedó el anterior; si no abre, {_RECUPERAR.format('mapa_anterior.qgz')})"
                          if habia else ""))


def _armar_layout(qp, proyecto: Path, tamano: str, titulo: str, crs, cfg: dict, fuentes: str) -> QgsPrintLayout:
    """Composición nueva con los elementos de ELEMENTOS_OBLIGATORIOS (mapas sin capas, escala sin medir)."""
    layout = QgsPrintLayout(qp)
    layout.initializeDefaults()
    layout.setName("Mapa")
    layout.setCustomProperty(_PROPIEDAD, str(proyecto.resolve()))
    pagina = layout.pageCollection().page(0)
    pagina.setPageSize(_PAGINAS[tamano], QgsLayoutItemPage.Landscape)
    ancho, alto = pagina.pageSize().width(), pagina.pageSize().height()
    columna = ancho - 72  # columna derecha: ubicación, leyenda, siluetas
    mapa_x = 20  # margen para las coordenadas de la cuadrícula a la izquierda
    mapa_w, mapa_h = columna - 6 - mapa_x, alto - 22 - 40  # 40 mm abajo: coordenadas de la cuadrícula + pie

    _etiqueta(layout, "titulo", titulo, 10, 6, ancho - 20, 12, 18, True)

    mapa = QgsLayoutItemMap(layout)
    mapa.setId("mapa")
    _colocar(layout, mapa, mapa_x, 22, mapa_w, mapa_h)
    mapa.setFrameEnabled(True)

    svg = _flecha_norte()
    if svg:
        norte = QgsLayoutItemPicture(layout)
        norte.setId("norte")
        norte.setPicturePath(svg)
        norte.setLinkedMap(mapa)
        _colocar(layout, norte, mapa_x + mapa_w - 16, 25, 12, 16)
    else:
        _etiqueta(layout, "norte", "N ↑", mapa_x + mapa_w - 16, 25, 12, 10, 12, True)

    escala = QgsLayoutItemScaleBar(layout)
    escala.setId("escala")
    escala.setStyle("Single Box")
    escala.setLinkedMap(mapa)
    escala.setTextFormat(_formato(7))
    _colocar(layout, escala, mapa_x, 22 + mapa_h + 7)  # bajo las coordenadas de la cuadrícula

    ubicacion = QgsLayoutItemMap(layout)
    ubicacion.setId("mapa_ubicacion")
    _colocar(layout, ubicacion, columna, 22, 62, 48)
    ubicacion.setFrameEnabled(True)
    recuadro = QgsLayoutItemMapOverview("extension", ubicacion)
    ubicacion.overviews().addOverview(recuadro)
    recuadro.setLinkedMap(mapa)
    # el relleno claro de QGIS no se ve si el área es chica frente al país: borde rojo grueso
    recuadro.setFrameSymbol(QgsFillSymbol.createSimple(
        {"color": "213,0,0,60", "outline_color": "213,0,0,255", "outline_width": "0.8", "outline_width_unit": "MM"}))

    leyenda = QgsLayoutItemLegend(layout)
    leyenda.setId("leyenda")
    leyenda.setTitle("Leyenda")
    leyenda.setLinkedMap(mapa)
    _estilo_leyenda(leyenda)
    _colocar(layout, leyenda, columna, 74)

    pie_x, pie_w = 100, ancho - 110
    _etiqueta(layout, "src", texto_src(crs.authid(), crs.description()), pie_x, alto - 33, pie_w, 6, 7)
    _etiqueta(layout, "fuentes", fuentes, pie_x, alto - 27, pie_w, 12, 7)
    _etiqueta(layout, "autor", texto_autor(cfg.get("autor", ""), cfg.get("institucion", ""), date.today().year),
              pie_x, alto - 13, pie_w, 6, 7)
    return layout


def verificar_layout(layout: QgsPrintLayout) -> list:
    """Elementos de ELEMENTOS_OBLIGATORIOS que no están en la composición (por id del ítem)."""
    faltantes = []
    for ident in ELEMENTOS_OBLIGATORIOS:
        if ident == "cuadricula":
            mapa = layout.itemById("mapa")
            ok = isinstance(mapa, QgsLayoutItemMap) and any(
                g.name() == "cuadricula" for g in mapa.grids().asList())
        else:
            ok = layout.itemById(ident) is not None
        if not ok:
            faltantes.append(ident)
    return faltantes


def agregar_silueta(layout, imagen: Path, credito: str) -> None:
    """Pone una silueta pequeña bajo la leyenda, imprime su crédito en "fuentes" y lo registra en creditos.csv."""
    _poner_silueta(layout, imagen, credito)
    fuentes = layout.itemById("fuentes")
    if isinstance(fuentes, QgsLayoutItemLabel):
        texto = fuentes.text()
        sep = "; " if "\nSiluetas: " in texto else "\nSiluetas: "
        fuentes.setText(texto + sep + credito)


def _scripts_que_retocan(proyecto: Path) -> list[str]:
    """El script que se está corriendo (sys.argv[0], de <proyecto>/scripts/), si toca la composición
    después de llamar a componer_mapa (patrón de la v1). Los demás scripts son historia: no se miran."""
    script = Path(sys.argv[0]) if sys.argv and sys.argv[0] else None
    if script is None or script.suffix != ".py" or not script.is_file():
        return []
    if os.path.normcase(str(script.resolve().parent)) != os.path.normcase(str((proyecto / "scripts").resolve())):
        return []
    try:
        texto = script.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    i = texto.find("componer_mapa(")
    return [script.name] if i >= 0 and re.search(r"layoutByName\(|itemById\(", texto[i:]) else []


def _opciones_cambiadas(antes: dict, ahora: dict) -> str:
    """'capas, tamano_punto 2.4→1.6': las claves que cambiaron; los valores solo si son cortos."""
    partes = []
    for k in sorted(antes.keys() | ahora.keys()):
        a, b = antes.get(k), ahora.get(k)
        if a == b:
            continue
        cortos = all(not isinstance(v, (dict, list)) and len(str(v)) <= 40 for v in (a, b))
        partes.append(f"{k} {'—' if a is None else a}→{'—' if b is None else b}" if cortos else k)
    return ", ".join(partes)


def _poner_siluetas(layout, proyecto: Path, siluetas: list) -> None:
    """Pone las siluetas de las opciones que aún no están en la composición (por la ruta de la imagen)."""
    def norm(r) -> str:
        return os.path.normcase(os.path.abspath(str(r)))

    puestas = {norm(i.picturePath()) for i in layout.items()
               if isinstance(i, QgsLayoutItemPicture) and i.id().startswith("silueta_")}
    for s in siluetas:
        imagen = _ruta(proyecto, s["imagen"])
        if norm(imagen) not in puestas:
            _poner_silueta(layout, imagen, s["credito"])


def _poner_silueta(layout, imagen: Path, credito: str) -> None:
    imagen = Path(imagen)
    if not imagen.exists():
        raise ValueError(f"No existe la imagen de la silueta: {imagen}")
    if not credito:
        raise ValueError(f"Falta el crédito de la silueta: {imagen}")
    proyecto = layout.customProperty(_PROPIEDAD)
    if not proyecto:
        raise ValueError("La composición no viene de componer_mapa: no se sabe la carpeta del proyecto.")
    n = sum(1 for i in layout.items() if isinstance(i, QgsLayoutItemPicture) and i.id().startswith("silueta"))
    ancho = layout.pageCollection().page(0).pageSize().width()
    alto = layout.pageCollection().page(0).pageSize().height()
    pic = QgsLayoutItemPicture(layout)
    pic.setId(f"silueta_{n + 1}")
    pic.setPicturePath(str(imagen))
    _colocar(layout, pic, ancho - 72 + (n % 4) * 15, alto - 62 + (n // 4) * 15, 13, 13)
    registrar_credito(Path(proyecto), imagen, credito)
