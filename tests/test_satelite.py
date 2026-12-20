from __future__ import annotations

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from mapasbio import satelite


def test_ndvi_valores():
    r = satelite.ndvi(np.array([0.1]), np.array([0.5]))
    assert r.dtype == np.float32
    assert r[0] == pytest.approx(0.6667, abs=1e-4)


def test_ndvi_division_cero():
    r = satelite.ndvi(np.array([0.0, np.nan]), np.array([0.0, 0.5]))
    assert np.isnan(r).all()


class _Item:
    def __init__(self, id_, nubes, fecha):
        self.id = id_
        self.properties = {"eo:cloud_cover": nubes, "datetime": fecha + "T16:00:00Z"}
        self.assets = {"B04": type("A", (), {"href": f"{id_}/B04.tif"})()}


class _Busqueda:
    def __init__(self, items):
        self._items = items

    def items(self):
        return iter(self._items)


class _Cliente:
    def __init__(self):
        self.kw = None

    def search(self, **kw):
        self.kw = kw
        return _Busqueda([_Item("b", 15.0, "2024-02-02"), _Item("a", 3.5, "2024-02-01")])


def test_buscar_escenas_filtra_nubes():
    c = _Cliente()
    r = satelite.buscar_escenas([-89, 20, -88, 21], ("2024-02-01", "2024-02-28"),
                                "sentinel-2-l2a", max_nubes=20, cliente=c)
    assert c.kw["query"] == {"eo:cloud_cover": {"lt": 20}}
    assert c.kw["datetime"] == "2024-02-01/2024-02-28"
    assert [e["id"] for e in r] == ["a", "b"]
    assert r[0]["fecha"] == "2024-02-01" and r[0]["assets"]["B04"] == "a/B04.tif"


def test_buscar_escenas_coleccion_invalida():
    with pytest.raises(ValueError):
        satelite.buscar_escenas([0, 0, 1, 1], ("2024-01-01", "2024-01-02"), "modis", cliente=_Cliente())


def test_buscar_escenas_sin_conexion():
    class Malo:
        def search(self, **kw):
            raise ConnectionError("x")

    with pytest.raises(RuntimeError, match="sin conexión"):
        satelite.buscar_escenas([0, 0, 1, 1], ("2024-01-01", "2024-01-02"), "landsat-c2-l2", cliente=Malo())


def _tif(ruta, datos, dtype):
    h, w = datos.shape
    with rasterio.open(ruta, "w", driver="GTiff", height=h, width=w, count=1, dtype=dtype,
                       crs="EPSG:4326", transform=from_origin(-89.0, 21.0, 0.25, 0.25)) as d:
        d.write(datos, 1)
    return str(ruta)


@pytest.fixture
def escena(tmp_path):
    rojo = np.full((4, 4), 100, np.uint16)
    nir = np.full((4, 4), 300, np.uint16)
    scl = np.full((4, 4), 4, np.uint8)
    scl[0, 0] = 9  # nube
    return {"id": "e", "fecha": "2024-02-01", "nubes": 1.0, "assets": {
        "B04": _tif(tmp_path / "b04.tif", rojo, "uint16"),
        "B03": _tif(tmp_path / "b03.tif", rojo, "uint16"),
        "B08": _tif(tmp_path / "b08.tif", nir, "uint16"),
        "SCL": _tif(tmp_path / "scl.tif", scl, "uint8")}}


BBOX = [-89.0, 20.0, -88.0, 21.0]


def test_componer_mascara_y_crs(escena, tmp_path):
    sal = satelite.componer(escena, ["B04", "B03"], BBOX, tmp_path / "out" / "c.tif")
    with rasterio.open(sal) as d:
        assert d.count == 2 and d.crs.to_epsg() == 4326
        a = d.read(1)
        assert a[0, 0] == 0 and a[1, 1] == 100


def test_componer_rechaza_originales(escena, tmp_path):
    with pytest.raises(ValueError):
        satelite.componer(escena, ["B04"], BBOX, tmp_path / "00_originales" / "c.tif")


def test_calcular_ndvi_raster(escena, tmp_path):
    sal = satelite.calcular_ndvi_raster(escena, BBOX, tmp_path / "ndvi.tif")
    with rasterio.open(sal) as d:
        assert d.count == 1 and d.dtypes[0] == "float32"
        a = d.read(1)
        assert np.isnan(a[0, 0]) and a[1, 1] == pytest.approx(0.5)
