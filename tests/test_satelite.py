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
        self.properties = {"eo:cloud_cover": nubes, "datetime": fecha + "T16:00:00Z",
                           "s2:processing_baseline": "05.10"}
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
    assert r[0]["coleccion"] == "sentinel-2-l2a" and r[0]["baseline"] == "05.10"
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
    return {"id": "e", "fecha": "2021-06-01", "nubes": 1.0, "coleccion": "sentinel-2-l2a", "assets": {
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


def _s2(tmp_path, rojo, nir, fecha, baseline=None):
    sc = np.full((4, 4), 4, np.uint8)
    e = {"id": "s", "fecha": fecha, "nubes": 1.0, "coleccion": "sentinel-2-l2a", "assets": {
        "B04": _tif(tmp_path / "r.tif", np.full((4, 4), rojo, np.uint16), "uint16"),
        "B08": _tif(tmp_path / "n.tif", np.full((4, 4), nir, np.uint16), "uint16"),
        "SCL": _tif(tmp_path / "s.tif", sc, "uint8")}}
    if baseline:
        e["baseline"] = baseline
    return e


def _ndvi(e, tmp_path):
    with rasterio.open(satelite.calcular_ndvi_raster(e, BBOX, tmp_path / "o.tif")) as d:
        return d.read(1)


def test_ndvi_s2_offset_posterior_2022(tmp_path):
    assert _ndvi(_s2(tmp_path, 1100, 1500, "2024-02-01"), tmp_path)[1, 1] == pytest.approx(0.6667, abs=1e-3)
    assert _ndvi(_s2(tmp_path, 1100, 1500, "2021-02-01", "05.10"), tmp_path)[1, 1] == pytest.approx(0.6667, abs=1e-3)


def test_ndvi_s2_sin_offset_anterior_2022(tmp_path):
    assert _ndvi(_s2(tmp_path, 1100, 1500, "2021-02-01"), tmp_path)[1, 1] == pytest.approx(0.1538, abs=1e-3)
    assert _ndvi(_s2(tmp_path, 1100, 1500, "2024-02-01", "03.00"), tmp_path)[1, 1] == pytest.approx(0.1538, abs=1e-3)


def test_ndvi_s2_nodata_cero(tmp_path):
    e = _s2(tmp_path, 0, 0, "2024-02-01")
    assert np.isnan(_ndvi(e, tmp_path)).all()


@pytest.fixture
def landsat(tmp_path):
    rojo = np.full((4, 4), 10000, np.uint16)
    nir = np.full((4, 4), 30000, np.uint16)
    rojo[3, 3] = nir[3, 3] = 0  # relleno
    qa = np.zeros((4, 4), np.uint16)
    qa[0, 0] = 1 << 3  # nube
    qa[0, 1] = 1 << 1  # nube dilatada
    qa[0, 2] = 1 << 4  # sombra
    qa[0, 3] = 1 << 2  # no es máscara
    qa[2, 2] = 1  # relleno QA
    return {"id": "l", "fecha": "2024-02-01", "nubes": 1.0, "coleccion": "landsat-c2-l2", "assets": {
        "red": _tif(tmp_path / "lr.tif", rojo, "uint16"),
        "nir08": _tif(tmp_path / "ln.tif", nir, "uint16"),
        "qa_pixel": _tif(tmp_path / "lq.tif", qa, "uint16")}}


def test_ndvi_landsat(landsat, tmp_path):
    a = _ndvi(landsat, tmp_path)
    esperado = (0.625 - 0.075) / (0.625 + 0.075)
    assert a[1, 1] == pytest.approx(esperado, abs=1e-4)
    assert a[0, 3] == pytest.approx(esperado, abs=1e-4)
    for ij in [(0, 0), (0, 1), (0, 2), (2, 2), (3, 3)]:
        assert np.isnan(a[ij])


def test_componer_landsat(landsat, tmp_path):
    with rasterio.open(satelite.componer(landsat, ["red", "nir08"], BBOX, tmp_path / "c.tif")) as d:
        a = d.read(1)
        assert a[0, 0] == a[0, 1] == a[0, 2] == 0 and a[0, 3] == 10000


def test_buscar_escenas_error_del_catalogo_se_traduce():
    # auditoría M7: un APIError de pystac_client (401, 5xx) salía como traceback crudo
    APIError = type("APIError", (Exception,), {"__module__": "pystac_client.exceptions"})

    class Malo:
        def search(self, **kw):
            raise APIError("503 Service Unavailable")

    with pytest.raises(RuntimeError, match="catálogo STAC.*503"):
        satelite.buscar_escenas([0, 0, 1, 1], ("2024-01-01", "2024-01-02"), "landsat-c2-l2", cliente=Malo())

    class Bug:
        def search(self, **kw):
            raise KeyError("x")  # un error propio no se disfraza de error del catálogo

    with pytest.raises(KeyError):
        satelite.buscar_escenas([0, 0, 1, 1], ("2024-01-01", "2024-01-02"), "landsat-c2-l2", cliente=Bug())
