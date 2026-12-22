import json
import math

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import pandas as pd  # noqa: E402
from qgis.core import QgsRasterLayer, QgsVectorLayer  # noqa: E402

from mapasbio.qgis import capas  # noqa: E402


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


def test_marcar_en_mar_con_margen_costero(tmp_path):
    # primera corrida real: la costa 1:10m de Natural Earth dejó en el mar 66 registros reales de
    # islas y costa; ahora hay un margen en metros y se guarda la distancia a tierra
    tierra = _poligono(tmp_path / "tierra.geojson", -90.0, 20.0, -88.0, 22.0)
    df = pd.DataFrame({"lat": [21.0, 21.0, 25.0], "lon": [-89.0, -87.99, -85.0]})  # tierra, ~1 km, lejos
    out = capas.marcar_en_mar(df, tierra, margen_m=2000)
    assert out["marca_en_mar"].tolist() == [False, False, True]
    assert out["dist_tierra_m"].iloc[0] == 0 and 900 < out["dist_tierra_m"].iloc[1] < 1300
    assert capas.marcar_en_mar(df, tierra, margen_m=500)["marca_en_mar"].tolist() == [False, True, True]


def test_marcar_fuera_de_area(tmp_path):
    # segunda corrida real (Paraphidippus en todo México): el rectángulo de descarga trae registros
    # de Estados Unidos y Centroamérica; se marcan con el contorno del área
    area = _poligono(tmp_path / "area.geojson", -90.0, 20.0, -88.0, 22.0)
    df = pd.DataFrame({"lat": [21.0, 21.0, 25.0, math.nan], "lon": [-89.0, -87.99, -85.0, math.nan],
                       "motivos": ["", "", "duplicado", "coord_vacia"]})
    out = capas.marcar_fuera_de_area(df, area)  # sin margen por omisión: el borde es el del área
    assert out["marca_fuera_del_area"].tolist() == [False, True, True, False]
    assert out["motivos"].tolist() == ["", "fuera_del_area", "duplicado; fuera_del_area", "coord_vacia"]
    assert capas.marcar_fuera_de_area(df, area, margen_m=2000)["marca_fuera_del_area"].tolist() == [False, False, True, False]


def test_recortar_repara_geometrias_invalidas(tmp_path):
    # segunda corrida real: la capa de ANP de CONABIO traía un polígono inválido y el recorte se detenía
    mono = [[-89.0, 20.6], [-88.6, 21.2], [-88.6, 20.6], [-89.0, 21.2], [-89.0, 20.6]]  # "moño": se cruza
    entrada = tmp_path / "invalida.geojson"
    entrada.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"n": 1}, "geometry": {"type": "Polygon", "coordinates": [mono]}}]}),
        encoding="utf-8")
    mascara = _poligono(tmp_path / "area.geojson", -89.5, 20.5, -88.5, 21.3)
    salida = capas.recortar(entrada, mascara, tmp_path / "03_capas" / "vector" / "recorte.gpkg")
    capa = QgsVectorLayer(str(salida), "r", "ogr")
    assert capa.isValid() and capa.featureCount() == 1


def test_reproyectar_sobrescribe_salida_existente(tmp_path):
    entrada = _poligono(tmp_path / "area.geojson", -89.5, 20.5, -88.5, 21.3)
    for ext in (".gpkg", ".shp"):
        salida = tmp_path / f"area{ext}"
        capas.reproyectar(entrada, "EPSG:6372", salida)
        capas.reproyectar(entrada, "EPSG:32616", salida)
        assert QgsVectorLayer(str(salida), "a", "ogr").crs().authid() == "EPSG:32616"
    assert [p.name for p in tmp_path.iterdir() if "tmp" in p.name] == []


def test_recortar_sobrescribe_salida_existente(tmp_path):
    entrada = _poligono(tmp_path / "grande.geojson", -90, 20, -88, 22)
    salida = tmp_path / "recorte.gpkg"
    capas.recortar(entrada, _poligono(tmp_path / "m1.geojson", -89.5, 20.5, -88.5, 21.3), salida)
    capas.recortar(entrada, _poligono(tmp_path / "m2.geojson", -89.0, 20.5, -88.5, 21.0), salida)
    assert QgsVectorLayer(str(salida), "a", "ogr").extent().xMinimum() == pytest.approx(-89.0)


def test_reproyectar_sobre_capa_abierta_da_error_claro(tmp_path):
    entrada = _poligono(tmp_path / "area.geojson", -89.5, 20.5, -88.5, 21.3)
    salida = capas.reproyectar(entrada, "EPSG:6372", tmp_path / "area.gpkg")
    abierta = QgsVectorLayer(str(salida), "estados", "ogr")  # como la capa cargada en "03 Capas"
    assert abierta.featureCount() == 1
    antes = salida.read_bytes()
    with pytest.raises(ValueError, match=r"area\.gpkg.*[Cc]ierra.*otra ruta de salida"):
        capas.reproyectar(entrada, "EPSG:32616", salida)
    assert salida.read_bytes() == antes
    assert [p.name for p in tmp_path.iterdir() if "tmp" in p.name] == []


def test_temporal_que_no_se_borra_no_tapa_el_error(tmp_path, monkeypatch):
    from pathlib import Path

    def falla(ruta):
        Path(ruta).write_text("a medias", encoding="utf-8")
        raise RuntimeError("falló Processing")

    def no_borra(self, missing_ok=False):
        raise PermissionError("bloqueado")

    monkeypatch.setattr(Path, "unlink", no_borra)
    with pytest.raises(RuntimeError, match="falló Processing"):
        capas._a_temporal_y_reemplazar(tmp_path / "salida.gpkg", falla)
