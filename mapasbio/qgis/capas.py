"""Carga, reproyección, recorte y marcas espaciales con PyQGIS (QGIS 3.28 o más reciente)."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsDistanceArea,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsSpatialIndex,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QUrl, QUrlQuery

from mapasbio.capas_registro import registrar_capa  # noqa: F401  (se reexporta)

_VECTOR = {".shp", ".gpkg", ".geojson"}
_RASTER = {".tif", ".tiff", ".vrt"}


def _proteger_originales(salida: Path) -> None:
    if "00_originales" in Path(salida).resolve().parts:
        raise ValueError(f"No se escribe dentro de 00_originales/: {salida}")


def _abrir(ruta: Path):
    """Devuelve (capa, 'vector' | 'raster'); ValueError si no es una capa válida.

    Acepta "archivo.gpkg|layername=x" para una tabla de un GeoPackage (la capa se llama x).
    """
    archivo, sep, resto = str(ruta).partition("|")
    ruta = Path(archivo)
    ext = ruta.suffix.lower()
    if ext not in _RASTER:
        nombre = resto.partition("layername=")[2] or ruta.stem
        capa = QgsVectorLayer(str(ruta) + sep + resto, nombre, "ogr")
        if capa.isValid():
            return capa, "vector"
    if ext not in _VECTOR and not sep:
        capa = QgsRasterLayer(str(ruta), ruta.stem)
        if capa.isValid():
            return capa, "raster"
    raise ValueError(f"La capa no es válida o no se pudo abrir: {ruta}{sep}{resto}")


def _uri_csv(csv: Path) -> str:
    url = QUrl.fromLocalFile(str(Path(csv).resolve()))
    q = QUrlQuery()
    for k, v in (("type", "csv"), ("delimiter", ","), ("xField", "lon"), ("yField", "lat"),
                 ("crs", "EPSG:4326"), ("encoding", "UTF-8"), ("detectTypes", "yes"),
                 ("geomType", "point")):
        q.addQueryItem(k, v)
    url.setQuery(q)
    return bytes(url.toEncoded()).decode("ascii")


def cargar_puntos(csv: Path, crs_destino: str) -> QgsVectorLayer:
    """Carga un CSV con columnas lat/lon (EPSG:4326) y lo devuelve en crs_destino (capa en memoria)."""
    import processing

    capa = QgsVectorLayer(_uri_csv(csv), Path(csv).stem, "delimitedtext")
    if not capa.isValid():
        raise ValueError(f"No se pudo cargar el CSV de puntos (¿tiene columnas lat y lon?): {csv}")
    if capa.crs().authid() == crs_destino:
        return capa
    res = processing.run("native:reprojectlayer", {
        "INPUT": capa, "TARGET_CRS": QgsCoordinateReferenceSystem(crs_destino),
        "OUTPUT": "memory:"})
    salida = res["OUTPUT"]
    salida.setName(Path(csv).stem)
    return salida


def _con_base(carpeta: Path, base: str) -> list:
    return [f for f in carpeta.iterdir() if f.name.startswith(base + ".")]  # sin glob: el nombre puede traer [ ]


def _a_temporal_y_reemplazar(salida: Path, escribir) -> Path:
    """escribir(ruta) crea la salida en una ruta temporal de la misma carpeta y luego reemplaza `salida`:
    Processing no sobrescribe un GeoPackage que existe, y una capa abierta en QGIS no se puede reemplazar."""
    salida = Path(salida)
    base = f"{salida.stem}_tmp{uuid.uuid4().hex[:8]}"
    temporal = salida.with_name(base + salida.suffix)
    try:
        escribir(temporal)
        # el principal primero (.shp, .gpkg, .tif): si está abierto, falla antes de mover los acompañantes
        hechos = sorted(_con_base(salida.parent, base), key=lambda f: f != temporal)
        for f in hechos:
            try:
                os.replace(f, salida.with_name(salida.stem + f.name[len(base):]))
            except PermissionError:
                # shortcut: si fallara un acompañante de un .shp ya movido el principal, quedaría mezclado;
                # GDAL abre todos juntos, así que en la práctica falla el principal
                raise ValueError(f"No se pudo reemplazar {salida}: está abierta en QGIS u otro programa. Cierra o "
                                 f"quita la capa {salida.name} en QGIS (en vivo, del grupo \"03 Capas\") o usa "
                                 "otra ruta de salida.") from None
    finally:
        for f in _con_base(salida.parent, base):
            try:
                f.unlink(missing_ok=True)
            except OSError:  # un temporal que no se deja borrar no tapa el error de verdad
                pass
    return salida


def reproyectar(capa_ruta: Path, crs: str, salida: Path) -> Path:
    import processing

    _proteger_originales(salida)
    capa, tipo = _abrir(capa_ruta)
    destino = QgsCoordinateReferenceSystem(crs)
    if not destino.isValid():
        raise ValueError(f"SRC no válido: {crs}")
    Path(salida).parent.mkdir(parents=True, exist_ok=True)

    def escribir(ruta: Path) -> None:
        if tipo == "vector":
            processing.run("native:reprojectlayer", {"INPUT": capa, "TARGET_CRS": destino, "OUTPUT": str(ruta)})
        else:
            processing.run("gdal:warpreproject",
                           {"INPUT": capa, "TARGET_CRS": destino, "RESAMPLING": 0, "OUTPUT": str(ruta)})

    return _a_temporal_y_reemplazar(salida, escribir)


def recortar(capa_ruta: Path, mascara: Path, salida: Path) -> Path:
    import processing

    _proteger_originales(salida)
    capa, tipo = _abrir(capa_ruta)
    masc, tipo_m = _abrir(mascara)
    if tipo_m != "vector":
        raise ValueError(f"La máscara debe ser una capa vectorial de polígonos: {mascara}")
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    if tipo == "vector":
        # capas oficiales con polígonos inválidos (p. ej. ANP de CONABIO) detenían el recorte
        capa = processing.run("native:fixgeometries", {"INPUT": capa, "OUTPUT": "memory:"})["OUTPUT"]
        masc = processing.run("native:fixgeometries", {"INPUT": masc, "OUTPUT": "memory:"})["OUTPUT"]

    def escribir(ruta: Path) -> None:
        if tipo == "vector":
            processing.run("native:clip", {"INPUT": capa, "OVERLAY": masc, "OUTPUT": str(ruta)})
        else:
            processing.run("gdal:cliprasterbymasklayer", {
                "INPUT": capa, "MASK": masc, "CROP_TO_CUTLINE": True, "KEEP_RESOLUTION": True,
                "OUTPUT": str(ruta)})

    return _a_temporal_y_reemplazar(salida, escribir)


def _fuera_de_poligonos(df, poligonos: Path, margen_m: float):
    """(marca, distancia_m) por fila: True si el punto está a más de margen_m de los polígonos."""
    import pandas as pd  # solo aquí: el resto del módulo (y mapa.py) importa sin pandas
    capa, tipo = _abrir(poligonos)
    if tipo != "vector":
        raise ValueError(f"La capa de polígonos debe ser vectorial: {poligonos}")
    geoms = {f.id(): QgsGeometry(f.geometry()) for f in capa.getFeatures() if f.hasGeometry()}
    indice = QgsSpatialIndex()
    for f in capa.getFeatures():
        if f.hasGeometry():
            indice.addFeature(f)
    transf = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), capa.crs(),
                                    QgsProject.instance())
    medir = QgsDistanceArea()
    medir.setSourceCrs(capa.crs(), QgsProject.instance().transformContext())
    medir.setEllipsoid("WGS84")
    lat = pd.to_numeric(df["lat"], errors="coerce")
    lon = pd.to_numeric(df["lon"], errors="coerce")
    marca, distancia = [], []
    for la, lo in zip(lat, lon):
        if pd.isna(la) or pd.isna(lo) or abs(la) > 90 or abs(lo) > 180:
            marca.append(False)
            distancia.append(float("nan"))
            continue
        try:
            punto = transf.transform(QgsPointXY(float(lo), float(la)))
        except QgsCsException:
            marca.append(False)  # fuera del dominio del SRC de la capa: no se puede evaluar
            distancia.append(float("nan"))
            continue
        p = QgsGeometry.fromPointXY(punto)
        candidatos = indice.intersects(QgsRectangle(p.boundingBox()))
        if any(geoms[i].intersects(p) for i in candidatos if i in geoms):
            marca.append(False)
            distancia.append(0.0)
            continue
        d = min((medir.measureLine(punto, geoms[i].nearestPoint(p).asPoint())
                 for i in indice.nearestNeighbor(punto, 3) if i in geoms), default=float("inf"))
        marca.append(d > margen_m)
        distancia.append(d)
    return marca, distancia


def _agregar_motivo(out, motivo: str):
    import pandas as pd
    previos = out["motivos"].fillna("").astype(str) if "motivos" in out else pd.Series("", index=out.index)
    out["motivos"] = ["; ".join(x for x in (m, motivo) if x) if s else m
                      for m, s in zip(previos, out[f"marca_{motivo}"])]
    return out


def marcar_en_mar(df: pd.DataFrame, tierra: Path, margen_m: float = 2000) -> pd.DataFrame:
    """Marca (sin quitar) los puntos lat/lon a más de `margen_m` de la capa de polígonos de tierra.

    Agrega `dist_tierra_m` (0 en tierra). El margen evita marcar islas y costa que una capa gruesa
    (Natural Earth 1:10m) dibuja mal: en la primera corrida real dejó 66 registros reales en el mar.
    """
    import pandas as pd
    out = df.copy()
    marca, distancia = _fuera_de_poligonos(out, tierra, margen_m)
    out["marca_en_mar"] = pd.Series(marca, index=out.index, dtype=bool)
    out["dist_tierra_m"] = pd.Series(distancia, index=out.index, dtype=float).round(0)
    return _agregar_motivo(out, "en_mar")


def marcar_fuera_de_area(df: pd.DataFrame, area: Path, margen_m: float = 0) -> pd.DataFrame:
    """Marca (sin quitar) los puntos fuera del polígono del área de estudio (p. ej. el contorno de un país).

    La descarga usa el rectángulo del área y trae registros de países vecinos. Agrega
    `dist_area_m` (0 dentro). Con un país de costa, un margen de 2 km evita marcar registros de playa.
    """
    import pandas as pd
    out = df.copy()
    marca, distancia = _fuera_de_poligonos(out, area, margen_m)
    out["marca_fuera_del_area"] = pd.Series(marca, index=out.index, dtype=bool)
    out["dist_area_m"] = pd.Series(distancia, index=out.index, dtype=float).round(0)
    return _agregar_motivo(out, "fuera_del_area")
