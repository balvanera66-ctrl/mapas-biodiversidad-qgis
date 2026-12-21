"""Carga, reproyección, recorte y marcas espaciales con PyQGIS (QGIS 3.28 o más reciente)."""
from __future__ import annotations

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
    """Devuelve (capa, 'vector' | 'raster'); ValueError si no es una capa válida."""
    ruta = Path(ruta)
    ext = ruta.suffix.lower()
    if ext not in _RASTER:
        capa = QgsVectorLayer(str(ruta), ruta.stem, "ogr")
        if capa.isValid():
            return capa, "vector"
    if ext not in _VECTOR:
        capa = QgsRasterLayer(str(ruta), ruta.stem)
        if capa.isValid():
            return capa, "raster"
    raise ValueError(f"La capa no es válida o no se pudo abrir: {ruta}")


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


def reproyectar(capa_ruta: Path, crs: str, salida: Path) -> Path:
    import processing

    _proteger_originales(salida)
    capa, tipo = _abrir(capa_ruta)
    destino = QgsCoordinateReferenceSystem(crs)
    if not destino.isValid():
        raise ValueError(f"SRC no válido: {crs}")
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    if tipo == "vector":
        processing.run("native:reprojectlayer",
                       {"INPUT": capa, "TARGET_CRS": destino, "OUTPUT": str(salida)})
    else:
        processing.run("gdal:warpreproject",
                       {"INPUT": capa, "TARGET_CRS": destino, "RESAMPLING": 0, "OUTPUT": str(salida)})
    return Path(salida)


def recortar(capa_ruta: Path, mascara: Path, salida: Path) -> Path:
    import processing

    _proteger_originales(salida)
    capa, tipo = _abrir(capa_ruta)
    masc, tipo_m = _abrir(mascara)
    if tipo_m != "vector":
        raise ValueError(f"La máscara debe ser una capa vectorial de polígonos: {mascara}")
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    if tipo == "vector":
        processing.run("native:clip", {"INPUT": capa, "OVERLAY": masc, "OUTPUT": str(salida)})
    else:
        processing.run("gdal:cliprasterbymasklayer", {
            "INPUT": capa, "MASK": masc, "CROP_TO_CUTLINE": True, "KEEP_RESOLUTION": True,
            "OUTPUT": str(salida)})
    return Path(salida)


def marcar_en_mar(df: pd.DataFrame, tierra: Path, margen_m: float = 2000) -> pd.DataFrame:
    """Marca (sin quitar) los puntos lat/lon a más de `margen_m` de la capa de polígonos de tierra.

    Agrega `dist_tierra_m` (0 en tierra). El margen evita marcar islas y costa que una capa gruesa
    (Natural Earth 1:10m) dibuja mal: en la primera corrida real dejó 66 registros reales en el mar.
    """
    import pandas as pd  # solo aquí: el resto del módulo (y mapa.py) importa sin pandas
    capa, tipo = _abrir(tierra)
    if tipo != "vector":
        raise ValueError(f"La capa de tierra debe ser vectorial: {tierra}")
    geoms = {f.id(): QgsGeometry(f.geometry()) for f in capa.getFeatures() if f.hasGeometry()}
    indice = QgsSpatialIndex()
    for f in capa.getFeatures():
        if f.hasGeometry():
            indice.addFeature(f)
    transf = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), capa.crs(),
                                    QgsProject.instance())
    out = df.copy()
    lat = pd.to_numeric(out["lat"], errors="coerce")
    lon = pd.to_numeric(out["lon"], errors="coerce")
    medir = QgsDistanceArea()
    medir.setSourceCrs(capa.crs(), QgsProject.instance().transformContext())
    medir.setEllipsoid("WGS84")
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
    out["marca_en_mar"] = pd.Series(marca, index=out.index, dtype=bool)
    out["dist_tierra_m"] = pd.Series(distancia, index=out.index, dtype=float).round(0)
    previos = out["motivos"].fillna("").astype(str) if "motivos" in out else pd.Series("", index=out.index)
    out["motivos"] = [
        "; ".join(x for x in (m, "en_mar") if x) if en_mar else m
        for m, en_mar in zip(previos, out["marca_en_mar"])]
    return out
