import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from mapasbio import clima

BBOX = [-92.51, 17.83, -86.7, 21.7]
RES = 0.5


@pytest.fixture
def mundo(tmp_path):
    """abrir() falso: un GeoTIFF mundial chico como los de CHELSA; anota las direcciones pedidas."""
    archivo = tmp_path / "mundo.tif"
    datos = np.full((360, 720), 3000, dtype="uint16")
    datos[125, 175] = 65535  # lon -92.25, lat 21.25: dentro de BBOX
    with rasterio.open(archivo, "w", driver="GTiff", height=360, width=720, count=1, dtype="uint16",
                       crs="EPSG:4326", transform=from_origin(-180, 84, RES, RES), nodata=65535) as d:
        d.write(datos, 1)
        d.scales, d.offsets = (0.1,), (-273.15,)

    def abrir(url):
        abrir.pedidas.append(url)
        if abrir.falla and f"/{abrir.falla}/" in url:
            raise OSError("sin conexión")
        return rasterio.open(archivo)

    abrir.pedidas, abrir.falla = [], None
    return abrir


def test_recorte_alineado(tmp_path, mundo):
    ruta = clima.bajar_clima(tmp_path / "p", BBOX, abrir=mundo)["bio01"]
    with rasterio.open(ruta) as r:
        b = r.bounds
    assert (b.left, b.bottom, b.right, b.top) == (-93.0, 17.5, -86.5, 22.0)
    assert mundo.pedidas[0] == ("/vsicurl/https://zhc-c.s3.cloud.switch.ch/chelsa02/chelsa/global/bioclim/"
                                "bio01/1981-2010/CHELSA_bio01_1981-2010_V.2.1.tif")


def test_unidades_reales(tmp_path, mundo):
    archivos = clima.bajar_clima(tmp_path / "p", BBOX, abrir=mundo)
    pila, transform = clima.leer_pila(archivos)
    assert pila.dtype == np.float32 and pila.shape == (15, 9, 13)
    assert (transform.c, transform.f) == (-93.0, 22.0)
    assert np.isnan(pila[0, 1, 1])
    assert pila[0, 0, 0] == pytest.approx(26.85, abs=1e-4)


def test_no_baja_dos_veces(tmp_path, mundo):
    primera = clima.bajar_clima(tmp_path / "p", BBOX, abrir=mundo)
    mundo.pedidas.clear()
    assert clima.bajar_clima(tmp_path / "p", BBOX, abrir=mundo) == primera
    assert mundo.pedidas == []


def test_bbox_distinto_archivo_nuevo(tmp_path, mundo):
    a = clima.bajar_clima(tmp_path / "p", BBOX, abrir=mundo)["bio01"]
    antes = a.read_bytes()
    b = clima.bajar_clima(tmp_path / "p", [-90, 18, -89, 19], abrir=mundo)["bio01"]
    assert a != b and a.parent == b.parent == tmp_path / "p" / "00_originales" / "capas" / "chelsa"
    assert a.read_bytes() == antes


def test_corte_a_medias(tmp_path, mundo):
    mundo.falla = "bio07"  # la séptima
    with pytest.raises(RuntimeError, match="bio07"):
        clima.bajar_clima(tmp_path / "p", BBOX, abrir=mundo)
    carpeta = tmp_path / "p" / "00_originales" / "capas" / "chelsa"
    assert len(list(carpeta.glob("*.tif"))) == 6 and not list(carpeta.glob("*.tmp"))
    mundo.falla = None
    mundo.pedidas.clear()
    assert len(clima.bajar_clima(tmp_path / "p", BBOX, abrir=mundo)) == 15
    assert len(mundo.pedidas) == 9 and "/bio07/" in mundo.pedidas[0]


def test_capas_json(tmp_path, mundo):
    p = tmp_path / "p"
    archivos = clima.bajar_clima(p, BBOX, abrir=mundo)
    capas = p / "03_capas" / "capas.json"
    datos = json.loads(capas.read_text(encoding="utf-8"))
    assert [d["ruta"] for d in datos] == [a.relative_to(p).as_posix() for a in archivos.values()]
    for d in datos:
        assert d["licencia"] == "CC0 1.0" and d["crs"] == "EPSG:4326"
        assert "Brun" in d["fuente"] and "2022" in d["fuente"] and "10.16904/envidat.332" in d["fuente"]
    capas.write_text(json.dumps(datos[1:], ensure_ascii=False), encoding="utf-8")  # archivo sin registro
    mundo.pedidas.clear()
    clima.bajar_clima(p, BBOX, abrir=mundo)
    clima.bajar_clima(p, BBOX, abrir=mundo)
    rutas = [d["ruta"] for d in json.loads(capas.read_text(encoding="utf-8"))]
    assert len(rutas) == len(set(rutas)) == 15 and mundo.pedidas == []


def test_sin_trimestres_mixtos():
    assert len(clima.VARIABLES) == 15
    assert not {"bio08", "bio09", "bio18", "bio19"} & set(clima.VARIABLES)


def test_pila_tolera_redondeo_de_la_rejilla(tmp_path):
    # en vivo, bio03 y otras traen el tamaño de píxel distinto en el decimal 14
    archivos = {}
    for v, res in (("bio01", 0.0083333333), ("bio03", 0.0083333333 - 1e-11), ("bio99", 0.009)):
        archivos[v] = tmp_path / f"{v}.tif"
        with rasterio.open(archivos[v], "w", driver="GTiff", height=2, width=2, count=1, dtype="uint16",
                           crs="EPSG:4326", transform=from_origin(-92, 20, res, res)) as d:
            d.write(np.ones((2, 2), dtype="uint16"), 1)
    malo = archivos.pop("bio99")
    assert clima.leer_pila(archivos)[0].shape == (2, 2, 2)
    with pytest.raises(ValueError, match="bio99"):
        clima.leer_pila({**archivos, "bio99": malo})


def test_rejilla_de_la_primera_variable(tmp_path):
    """Las capas de CHELSA difieren en el decimal 14: la rejilla no depende de cuál se lea al final."""
    archivos = {}
    for i, v in enumerate(("bio01", "bio12")):
        archivos[v] = tmp_path / f"{v}.tif"
        with rasterio.open(archivos[v], "w", driver="GTiff", height=2, width=2, count=1, dtype="uint16", crs="EPSG:4326",
                           transform=from_origin(-92.5 + i * 3e-14, 21.7, RES, RES)) as d:
            d.write(np.ones((2, 2), "uint16"), 1)
    with rasterio.open(archivos["bio01"]) as a, rasterio.open(archivos["bio12"]) as b:
        assert a.transform != b.transform
        assert clima.leer_pila(archivos)[1] == a.transform


def test_bbox_en_el_borde_de_las_celdas(tmp_path):
    """Un bbox justo en el borde da el mismo recorte en todas, aunque sus rejillas difieran en el decimal 14."""
    def abrir(url):
        i = list(clima.VARIABLES).index(url.split("/")[-3])
        archivo = tmp_path / f"{i}.tif"
        with rasterio.open(archivo, "w", driver="GTiff", height=60, width=60, count=1, dtype="uint16", crs="EPSG:4326",
                           transform=from_origin(-100 + (i - 7) * 1.5e-14, 20 + (i - 7) * 4e-15, 0.1, 0.1)) as d:
            d.write(np.ones((60, 60), "uint16"), 1)
        return rasterio.open(archivo)

    pila, _ = clima.leer_pila(clima.bajar_clima(tmp_path / "p", [-99.0, 15.0, -96.0, 19.0], abrir=abrir))
    assert pila.shape == (15, 40, 30)
