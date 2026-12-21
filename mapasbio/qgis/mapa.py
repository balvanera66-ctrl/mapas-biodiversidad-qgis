"""Composición del mapa final y exportación (PNG 300 ppp, PDF y .qgz) con PyQGIS 3.28 o más reciente."""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import date
from pathlib import Path

from qgis.core import (
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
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
    QgsLegendStyle,
    QgsMarkerSymbol,
    QgsPrintLayout,
    QgsProject,
    QgsRectangle,
    QgsRendererCategory,
    QgsTextFormat,
    QgsUnitTypes,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor, QFont

from mapasbio.mapa_textos import (  # noqa: F401  (ELEMENTOS_OBLIGATORIOS se reexporta)
    ELEMENTOS_OBLIGATORIOS,
    PALETA,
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
from mapasbio.proyecto import cargar_config
from mapasbio.qgis.capas import _abrir, cargar_puntos
from mapasbio.src import elegir_src

FUENTE = "Arial" if sys.platform == "win32" else "DejaVu Sans"
_PAGINAS = {"A4": "A4", "carta": "Letter"}
_MM = QgsUnitTypes.LayoutMillimeters
_PROPIEDAD = "mapasbio/proyecto"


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
                mostrar_n: bool = True) -> None:
    indice = capa.fields().indexOf(campo)
    if indice < 0:
        raise ValueError(f"La capa de puntos no tiene la columna '{campo}' para la leyenda.")
    categorias = []
    # shortcut: con más de 8 categorías los colores se repiten; usar formas distintas si hace falta.
    for i, valor in enumerate(sorted(capa.uniqueValues(indice), key=str)):
        simbolo = QgsMarkerSymbol.createSimple({
            "name": "circle", "color": PALETA[i % len(PALETA)], "outline_color": "#333333",
            "outline_width": "0.2", "size": str(tamano)})
        etiqueta = f"<i>{valor}</i>" if cursiva else str(valor)
        if mostrar_n:  # el N de cada categoría en la leyenda
            n = sum(1 for f in capa.getFeatures() if f[campo] == valor)
            etiqueta += f" (n = {n:,})".replace(",", " ")
        categorias.append(QgsRendererCategory(valor, simbolo, etiqueta))
    capa.setRenderer(QgsCategorizedSymbolRenderer(campo, categorias))


def _flecha_norte() -> str | None:
    for base in QgsApplication.svgPaths():
        ruta = os.path.join(base, "arrows", "NorthArrow_02.svg")
        if os.path.exists(ruta):
            return ruta
    return None


def _cuadricula(mapa: QgsLayoutItemMap, extension_grados: QgsRectangle) -> None:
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
    # grados enteros: "92°W"; intervalos menores: grados y minutos
    grid.setAnnotationFormat(QgsLayoutItemMapGrid.DecimalWithSuffix if paso >= 1
                             else QgsLayoutItemMapGrid.DegreeMinute)
    grid.setAnnotationPrecision(0)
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


def _aplicar_posiciones(layout, posiciones: dict) -> None:
    """posiciones[id] = [x, y, ancho, alto] en mm; ancho/alto None conservan el tamaño. Ids desconocidos se ignoran."""
    for ident, (x, y, w, h) in posiciones.items():
        item = layout.itemById(ident)
        if item is None:
            continue
        item.attemptMove(QgsLayoutPoint(x, y, _MM))
        if w is not None and h is not None:
            item.attemptResize(QgsLayoutSize(w, h, _MM))


def componer_mapa(ruta_proyecto: Path, opciones: dict | None = None, exportar: bool = True) -> dict:
    """Arma la composición en un proyecto QGIS propio y exporta 05_mapas/mapa.{qgz,png,pdf} y mapa.json.

    Las opciones viven en 05_mapas/opciones_mapa.json: con None se leen de ahí; con un dict se guardan
    (si no hay archivo) o deben coincidir con el archivo. Con exportar=False solo se escribe el .qgz.
    No toca el proyecto abierto en QGIS (QgsProject.instance()).
    """
    proyecto = Path(ruta_proyecto)
    existente = leer_opciones(proyecto)
    guardar_nuevas = False
    if opciones is None:
        if not existente:
            raise ValueError(f"No hay opciones: crea {ARCHIVO_OPCIONES} o pasa un diccionario.")
        opciones = existente
    elif not existente:
        guardar_nuevas = True  # se guarda hasta que el mapa se arma sin errores
    elif existente != json.loads(json.dumps(opciones, default=str)):
        raise ValueError(f"Ya existe {ARCHIVO_OPCIONES} y es distinto de las opciones dadas: "
                         f"edita {ARCHIVO_OPCIONES} (o bórralo) en vez de pasar otro diccionario.")
    for k in ("titulo", "puntos"):
        if not opciones.get(k):
            raise ValueError(f"Falta la opción obligatoria '{k}'.")
    tamano = opciones.get("tamano", "A4")
    if tamano not in _PAGINAS:
        raise ValueError(f"Tamaño de hoja no válido: {tamano} (usa 'A4' o 'carta').")
    dpi = int(opciones.get("dpi", 300))
    titulo = opciones["titulo"]
    salida = proyecto / "05_mapas"
    proteger_originales(salida)
    salida.mkdir(parents=True, exist_ok=True)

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

    qp = QgsProject()  # proyecto local: nunca se toca el que el usuario tiene abierto
    qp.setCrs(crs, True)  # True: fija el elipsoide del SRC; sin él la barra de escala falla en SRC geográficos
    md = qp.metadata()
    inst = cfg.get("institucion", "")
    md.setAuthor(f"{cfg.get('autor', '')} ({inst})" if inst else cfg.get("autor", ""))
    md.setTitle(_sin_html(titulo))
    qp.setMetadata(md)
    qp.setTitle(_sin_html(titulo))

    # Puntos: se guardan en un GeoPackage para que el .qgz se pueda volver a abrir.
    gpkg = salida / "registros.gpkg"
    temporal = cargar_puntos(_ruta(proyecto, opciones["puntos"]), crs_id)
    # tabla "registros" dentro del GeoPackage: al recomponer se sobrescribe la tabla sin borrar el archivo,
    # que puede seguir abierto por la corrida anterior (Windows no deja borrarlo)
    opc = QgsVectorFileWriter.SaveVectorOptions()
    opc.driverName = "GPKG"
    opc.layerName = "registros"
    opc.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteLayer if gpkg.exists()
                                else QgsVectorFileWriter.CreateOrOverwriteFile)
    estado, mensaje = QgsVectorFileWriter.writeAsVectorFormatV3(
        temporal, str(gpkg), qp.transformContext(), opc)[:2]
    if estado != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"No se pudo escribir {gpkg}: {mensaje}")
    puntos = QgsVectorLayer(str(gpkg), "Registros", "ogr")
    if not puntos.isValid() or puntos.featureCount() == 0:
        raise ValueError(f"No hay puntos que mapear en {opciones['puntos']}.")
    campo = opciones.get("campo_categoria", "especie")
    _simbologia(puntos, campo, float(opciones.get("tamano_punto", 2.4)),
                bool(opciones.get("cursiva", campo == "especie")), bool(opciones.get("mostrar_n", True)))

    capas_json = leer_capas(proyecto)
    pedidas = opciones.get("capas")
    if pedidas is None:
        pedidas = [c["ruta"] for c in capas_json]
    # cada capa: ruta, o {"ruta", "nombre" (para la leyenda), "leyenda": False (solo fondo)}
    pedidas = [c if isinstance(c, dict) else {"ruta": c} for c in pedidas]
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
        extras.append(capa)
        if c.get("leyenda", True) is False:
            ocultas.append(capa)
    # en "Fuentes" solo las capas que salen en el mapa (no máscaras ni capas sin usar)
    usadas = {_ruta(proyecto, c["ruta"]).resolve() for c in pedidas}
    if opciones.get("contexto"):
        usadas.add(_ruta(proyecto, opciones["contexto"]).resolve())
    capas_mapa = [c for c in capas_json if _ruta(proyecto, c["ruta"]).resolve() in usadas]

    raiz = qp.layerTreeRoot()
    for capa in [puntos] + list(reversed(extras)):
        qp.addMapLayer(capa, False)
        raiz.addLayer(capa)  # el árbol (y la leyenda) va de arriba hacia abajo
    if opciones.get("contexto"):
        contexto = [_abrir(_ruta(proyecto, opciones["contexto"]))[0]]
        for capa in contexto:
            qp.addMapLayer(capa, False)  # registrada (se guarda) pero fuera de la leyenda
    else:
        contexto = list(extras)

    if opciones.get("extension"):
        extension = QgsRectangle(*opciones["extension"])
    else:
        extension = QgsRectangle(puntos.extent())
        margen = 0.1 * max(extension.width(), extension.height())
        if margen == 0:
            margen = 0.05 if crs.isGeographic() else 5000.0  # un solo punto
        extension.grow(margen)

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
    mapa.setCrs(crs)
    mapa.setLayers([puntos] + list(reversed(extras)))
    mapa.setKeepLayerSet(True)
    mapa.zoomToExtent(extension)
    mapa.setFrameEnabled(True)
    grados = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), qp) \
        .transformBoundingBox(mapa.extent())
    _cuadricula(mapa, grados)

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
    escala.applyDefaultSize(QgsUnitTypes.DistanceKilometers)
    escala.setTextFormat(_formato(7))
    _colocar(layout, escala, mapa_x, 22 + mapa_h + 7)  # bajo las coordenadas de la cuadrícula
    escala.update()

    ubicacion = QgsLayoutItemMap(layout)
    ubicacion.setId("mapa_ubicacion")
    _colocar(layout, ubicacion, columna, 22, 62, 48)
    ubicacion.setCrs(crs)
    ubicacion.setLayers(list(reversed(contexto)) or [puntos])
    ubicacion.setKeepLayerSet(True)
    ext_ctx = QgsRectangle(extension)
    for capa in contexto:
        ext_ctx.combineExtentWith(_extension_en(capa, crs, qp))
    if ext_ctx == extension:
        ext_ctx.scale(5)
    ubicacion.zoomToExtent(ext_ctx)
    ubicacion.setFrameEnabled(True)
    recuadro = QgsLayoutItemMapOverview("extension", ubicacion)
    ubicacion.overviews().addOverview(recuadro)
    recuadro.setLinkedMap(mapa)

    leyenda = QgsLayoutItemLegend(layout)
    leyenda.setId("leyenda")
    leyenda.setTitle("Leyenda")
    leyenda.setLinkedMap(mapa)
    leyenda.setAutoUpdateModel(True)
    _estilo_leyenda(leyenda)
    if ocultas:  # capas de fondo (p. ej. relieve) fuera de la leyenda; siguen en el mapa
        leyenda.setAutoUpdateModel(False)
        for capa in ocultas:
            leyenda.model().rootGroup().removeLayer(capa)
    _colocar(layout, leyenda, columna, 74)
    leyenda.adjustBoxSize()

    pie_x, pie_w = 100, ancho - 110
    _etiqueta(layout, "src", texto_src(crs.authid(), crs.description()), pie_x, alto - 33, pie_w, 6, 7)
    siluetas = opciones.get("siluetas") or []
    _etiqueta(layout, "fuentes", texto_fuentes(capas_mapa, cfg.get("fuentes") or [],
                                               [s["credito"] for s in siluetas]),
              pie_x, alto - 27, pie_w, 12, 7)
    _etiqueta(layout, "autor", texto_autor(cfg.get("autor", ""), cfg.get("institucion", ""), date.today().year),
              pie_x, alto - 13, pie_w, 6, 7)

    qp.layoutManager().addLayout(layout)
    for s in siluetas:
        _poner_silueta(layout, _ruta(proyecto, s["imagen"]), s["credito"])

    _aplicar_posiciones(layout, opciones.get("posiciones") or {})
    if "mapa" in (opciones.get("posiciones") or {}):
        mapa.zoomToExtent(extension)  # al cambiar el tamaño del mapa, vuelve a la extensión pedida
    for ident in opciones.get("quitados") or []:
        item = layout.itemById(ident)
        if item is not None:
            layout.removeLayoutItem(item)

    faltantes = verificar_layout(layout)
    qgz, png, pdf = salida / "mapa.qgz", salida / "mapa.png", salida / "mapa.pdf"
    if not qp.write(str(qgz)):
        raise RuntimeError(f"No se pudo guardar el proyecto QGIS: {qgz}")
    if guardar_nuevas:
        guardar_opciones(proyecto, opciones)
    if not exportar:
        return {"qgz": qgz, "faltantes": faltantes}
    exportador = QgsLayoutExporter(layout)
    ajustes_png = QgsLayoutExporter.ImageExportSettings()
    ajustes_png.dpi = dpi
    if exportador.exportToImage(str(png), ajustes_png) != QgsLayoutExporter.Success:
        raise RuntimeError(f"No se pudo exportar el PNG: {exportador.errorFile() or png}")
    ajustes_pdf = QgsLayoutExporter.PdfExportSettings()
    ajustes_pdf.dpi = dpi
    if exportador.exportToPdf(str(pdf), ajustes_pdf) != QgsLayoutExporter.Success:
        raise RuntimeError(f"No se pudo exportar el PDF: {pdf}")

    resultado = {"qgz": qgz, "png": png, "pdf": pdf, "faltantes": faltantes}
    guardar_resultado(proyecto, resultado)
    return resultado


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
