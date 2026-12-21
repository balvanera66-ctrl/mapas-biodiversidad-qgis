"""Composición del mapa final y exportación (PNG 300 ppp, PDF y .qgz) con PyQGIS 3.28 o más reciente."""
from __future__ import annotations

import os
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
    return fmt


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


def _simbologia(capa: QgsVectorLayer, campo: str) -> None:
    indice = capa.fields().indexOf(campo)
    if indice < 0:
        raise ValueError(f"La capa de puntos no tiene la columna '{campo}' para la leyenda.")
    categorias = []
    # shortcut: con más de 8 categorías los colores se repiten; usar formas distintas si hace falta.
    for i, valor in enumerate(sorted(capa.uniqueValues(indice), key=str)):
        simbolo = QgsMarkerSymbol.createSimple({
            "name": "circle", "color": PALETA[i % len(PALETA)], "outline_color": "#333333",
            "outline_width": "0.2", "size": "2.4"})
        categorias.append(QgsRendererCategory(valor, simbolo, str(valor)))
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
    grid.setAnnotationFormat(QgsLayoutItemMapGrid.DegreeMinute)
    grid.setAnnotationTextFormat(_formato(7))
    grid.setFrameStyle(QgsLayoutItemMapGrid.LineBorder)
    mapa.grids().addGrid(grid)


def _estilo_leyenda(leyenda: QgsLayoutItemLegend) -> None:
    for parte, tam, negrita in ((QgsLegendStyle.Title, 10, True), (QgsLegendStyle.Group, 9, True),
                                (QgsLegendStyle.Subgroup, 9, True), (QgsLegendStyle.SymbolLabel, 8, False)):
        estilo = leyenda.rstyle(parte)
        if hasattr(estilo, "setTextFormat"):  # QGIS 3.30+
            estilo.setTextFormat(_formato(tam, negrita))
        else:  # QGIS 3.28
            estilo.setFont(_qfont(tam, negrita))


def componer_mapa(ruta_proyecto: Path, opciones: dict) -> dict:
    """Arma la composición en un proyecto QGIS propio y exporta 05_mapas/mapa.{qgz,png,pdf} y mapa.json.

    No toca el proyecto abierto en QGIS (QgsProject.instance()).
    """
    proyecto = Path(ruta_proyecto)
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
    md.setAuthor(f"{cfg.get('autor', '')} ({cfg.get('institucion', '')})")
    md.setTitle(titulo)
    qp.setMetadata(md)
    qp.setTitle(titulo)

    # Puntos: se guardan en un GeoPackage para que el .qgz se pueda volver a abrir.
    import processing

    gpkg = salida / "registros.gpkg"
    temporal = cargar_puntos(_ruta(proyecto, opciones["puntos"]), crs_id)
    processing.run("native:savefeatures", {"INPUT": temporal, "OUTPUT": str(gpkg)})
    puntos = QgsVectorLayer(str(gpkg), "Registros", "ogr")
    if not puntos.isValid() or puntos.featureCount() == 0:
        raise ValueError(f"No hay puntos que mapear en {opciones['puntos']}.")
    _simbologia(puntos, opciones.get("campo_categoria", "especie"))

    capas_json = leer_capas(proyecto)
    rutas = opciones.get("capas")
    if rutas is None:
        rutas = [c["ruta"] for c in capas_json]
    extras = [_abrir(_ruta(proyecto, r))[0] for r in rutas]  # de abajo hacia arriba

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
    mapa_w, mapa_h = columna - 16, alto - 22 - 34

    _etiqueta(layout, "titulo", titulo, 10, 6, ancho - 20, 12, 18, True)

    mapa = QgsLayoutItemMap(layout)
    mapa.setId("mapa")
    _colocar(layout, mapa, 10, 22, mapa_w, mapa_h)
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
        _colocar(layout, norte, 10 + mapa_w - 16, 25, 12, 16)
    else:
        _etiqueta(layout, "norte", "N ↑", 10 + mapa_w - 16, 25, 12, 10, 12, True)

    escala = QgsLayoutItemScaleBar(layout)
    escala.setId("escala")
    escala.setStyle("Single Box")
    escala.setLinkedMap(mapa)
    escala.applyDefaultSize(QgsUnitTypes.DistanceKilometers)
    escala.setTextFormat(_formato(7))
    _colocar(layout, escala, 10, 22 + mapa_h + 3)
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
    _colocar(layout, leyenda, columna, 74)
    leyenda.adjustBoxSize()

    pie_x, pie_w = 100, ancho - 110
    _etiqueta(layout, "src", texto_src(crs.authid(), crs.description()), pie_x, alto - 32, pie_w, 6, 7)
    siluetas = opciones.get("siluetas") or []
    _etiqueta(layout, "fuentes", texto_fuentes(capas_json, cfg.get("fuentes") or [],
                                               [s["credito"] for s in siluetas]),
              pie_x, alto - 26, pie_w, 10, 7)
    _etiqueta(layout, "autor", texto_autor(cfg.get("autor", ""), cfg.get("institucion", ""), date.today().year),
              pie_x, alto - 15, pie_w, 6, 7)

    qp.layoutManager().addLayout(layout)
    for s in siluetas:
        _poner_silueta(layout, _ruta(proyecto, s["imagen"]), s["credito"])

    faltantes = verificar_layout(layout)
    qgz, png, pdf = salida / "mapa.qgz", salida / "mapa.png", salida / "mapa.pdf"
    if not qp.write(str(qgz)):
        raise RuntimeError(f"No se pudo guardar el proyecto QGIS: {qgz}")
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
