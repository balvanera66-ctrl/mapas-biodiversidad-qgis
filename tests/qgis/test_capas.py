import json
import math

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import pandas as pd  # noqa: E402
from qgis.core import QgsRasterLayer, QgsVectorLayer  # noqa: E402

from mapasbio.qgis import capas  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def app_qgis():
    from mapasbio.qgis.correr import cerrar_qgis, iniciar_qgis

    app = iniciar_qgis()
    yield app
    cerrar_qgis(app)


def _poligono(ruta, oeste, sur, este, norte):
    anillo = [[oeste, sur], [este, sur], [este, norte], [oeste, norte], [oeste, sur]]
    ruta.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"nombre": "tierra"},
        "geometry": {"type": "Polygon", "coordinates": [anillo]}}]}), encoding="utf-8")
    return ruta


def _puntos(ruta, coords):
    ruta.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"i": i}, "geometry": {"type": "Point", "coordinates": c}}
        for i, c in enumerate(coords)]}), encoding="utf-8")
    return ruta


def _raster(ruta, oeste=-89.5, norte=21.3, n=10, paso=0.1):
    from osgeo import gdal, osr

    ds = gdal.GetDriverByName("GTiff").Create(str(ruta), n, n, 1, gdal.GDT_Byte)
    ds.SetGeoTransform((oeste, paso, 0, norte, 0, -paso))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).Fill(1)
    ds = None
    return ruta


def test_reproyectar_cambia_crs(tmp_path):
    entrada = _poligono(tmp_path / "area.geojson", -89.5, 20.5, -88.5, 21.3)
    salida = capas.reproyectar(entrada, "EPSG:32616", tmp_path / "03_capas" / "vector" / "area.gpkg")
    assert QgsVectorLayer(str(salida), "a", "ogr").crs().authid() == "EPSG:32616"


def test_reproyectar_raster_cambia_crs(tmp_path):
    salida = capas.reproyectar(_raster(tmp_path / "r.tif"), "EPSG:32616", tmp_path / "r_utm.tif")
    assert QgsRasterLayer(str(salida), "r").crs().authid() == "EPSG:32616"


def test_reproyectar_no_escribe_en_originales(tmp_path):
    entrada = _poligono(tmp_path / "area.geojson", -89.5, 20.5, -88.5, 21.3)
    with pytest.raises(ValueError, match="00_originales"):
        capas.reproyectar(entrada, "EPSG:32616", tmp_path / "00_originales" / "x.gpkg")


def test_capa_invalida(tmp_path):
    (tmp_path / "mala.gpkg").write_text("no es una capa", encoding="utf-8")
    with pytest.raises(ValueError, match="no es válida"):
        capas.reproyectar(tmp_path / "mala.gpkg", "EPSG:32616", tmp_path / "s.gpkg")


def test_recortar_reduce_extension(tmp_path):
    pts = _puntos(tmp_path / "p.geojson", [[-89.4, 20.6], [-89.0, 21.0], [-88.6, 21.2]])
    masc = _poligono(tmp_path / "m.geojson", -89.5, 20.5, -89.2, 20.8)
    salida = capas.recortar(pts, masc, tmp_path / "recorte.gpkg")
    capa = QgsVectorLayer(str(salida), "r", "ogr")
    assert capa.featureCount() == 1
    assert capa.extent().width() < QgsVectorLayer(str(pts), "p", "ogr").extent().width()


def test_recortar_raster_reduce_extension(tmp_path):
    ras = _raster(tmp_path / "r.tif")
    masc = _poligono(tmp_path / "m.geojson", -89.5, 20.8, -89.0, 21.3)
    salida = capas.recortar(ras, masc, tmp_path / "r_recorte.tif")
    assert QgsRasterLayer(str(salida), "r").width() < 10


def test_marcar_en_mar(tmp_path):
    tierra = _poligono(tmp_path / "tierra.geojson", -90.0, 20.0, -88.0, 22.0)
    df = pd.DataFrame({"lat": [21.0, 25.0, math.nan, 25.0],
                       "lon": [-89.0, -85.0, math.nan, -85.0],
                       "motivos": ["", "", "coord_vacia", "duplicado"]})
    out = capas.marcar_en_mar(df, tierra)
    assert len(out) == 4
    assert out["marca_en_mar"].tolist() == [False, True, False, True]
    assert out["motivos"].tolist() == ["", "en_mar", "coord_vacia", "duplicado; en_mar"]


def test_cargar_puntos(tmp_path):
    csv = tmp_path / "limpio.csv"
    csv.write_text("especie,lat,lon\nBufo marinus,21.0,-89.0\n", encoding="utf-8")
    capa = capas.cargar_puntos(csv, "EPSG:32616")
    assert capa.isValid() and capa.featureCount() == 1
    assert capa.crs().authid() == "EPSG:32616"
