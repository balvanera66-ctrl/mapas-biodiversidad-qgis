import csv
import json
import struct

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import yaml  # noqa: E402
from qgis.core import QgsProject  # noqa: E402

from mapasbio.qgis import mapa  # noqa: E402


def _proyecto(raiz):
    for c in ("00_originales", "02_depuracion", "03_capas/vector", "05_mapas"):
        (raiz / c).mkdir(parents=True, exist_ok=True)
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump({
        "especies": ["Bufo marinus", "Ateles geoffroyi"], "area": {"bbox": [-89.5, 20.5, -88.5, 21.3]},
        "src": "", "autor": "Ana Pérez", "institucion": "UNAM", "fuentes": ["GBIF"]},
        allow_unicode=True), encoding="utf-8")
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        "especie,lat,lon\nBufo marinus,21.0,-89.0\nAteles geoffroyi,20.8,-88.7\nBufo marinus,21.2,-89.3\n",
        encoding="utf-8")
    anillo = [[-90.0, 20.0], [-88.0, 20.0], [-88.0, 22.0], [-90.0, 22.0], [-90.0, 20.0]]
    (raiz / "03_capas" / "vector" / "tierra.geojson").write_text(json.dumps({
        "type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"n": "tierra"},
                                                   "geometry": {"type": "Polygon", "coordinates": [anillo]}}]}),
        encoding="utf-8")
    (raiz / "03_capas" / "capas.json").write_text(json.dumps([{
        "ruta": "03_capas/vector/tierra.geojson", "crs": "EPSG:4326", "fuente": "INEGI",
        "licencia": "Libre uso MX", "fecha": "2026-12-20"}]), encoding="utf-8")
    return raiz


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    raiz = _proyecto(tmp_path_factory.mktemp("proy"))
    res = mapa.componer_mapa(raiz, {"titulo": "Registros de anfibios y primates",
                                    "puntos": raiz / "02_depuracion" / "limpio.csv"})
    return raiz, res


def _dpi_png(ruta):
    datos = ruta.read_bytes()
    i = datos.index(b"pHYs")
    x, _, unidad = struct.unpack(">IIB", datos[i + 4:i + 13])
    assert unidad == 1  # metros
    return round(x * 0.0254)


def test_componer_mapa_exporta(resultado):
    raiz, res = resultado
    for k in ("qgz", "png", "pdf"):
        assert res[k].exists() and res[k].parent == raiz / "05_mapas"
    assert _dpi_png(res["png"]) == 300
    guardado = json.loads((raiz / "05_mapas" / "mapa.json").read_text(encoding="utf-8"))
    assert guardado["png"] == "05_mapas/mapa.png"


def test_sin_faltantes(resultado):
    assert resultado[1]["faltantes"] == []


def _layout(qgz):
    p = QgsProject()
    assert p.read(str(qgz))
    return p, p.layoutManager().layouts()[0]


def test_verificar_layout_detecta_faltante(resultado):
    p, layout = _layout(resultado[1]["qgz"])
    assert mapa.verificar_layout(layout) == []
    layout.removeLayoutItem(layout.itemById("escala"))
    assert mapa.verificar_layout(layout) == ["escala"]


def test_metadatos_autor(resultado):
    p, _ = _layout(resultado[1]["qgz"])
    assert p.metadata().author() == "Ana Pérez (UNAM)"
    assert p.metadata().title() == "Registros de anfibios y primates"


def test_proyecto_con_elipsoide(resultado):
    p, _ = _layout(resultado[1]["qgz"])
    assert p.ellipsoid() not in ("", "NONE")  # la barra de escala mide sobre el elipsoide


def test_agregar_silueta_registra_credito(resultado, tmp_path):
    raiz, res = resultado
    svg = tmp_path / "jaguar.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>', encoding="utf-8")
    p, layout = _layout(res["qgz"])
    mapa.agregar_silueta(layout, svg, "PhyloPic, CC0")
    with open(raiz / "05_mapas" / "creditos.csv", encoding="utf-8", newline="") as f:
        assert list(csv.reader(f))[-1][-1] == "PhyloPic, CC0"  # el crédito lleva coma: va entre comillas
    assert layout.itemById("fuentes").text().splitlines()[-1] == "Siluetas: PhyloPic, CC0"


def test_no_toca_proyecto_abierto(resultado):
    assert QgsProject.instance().mapLayers() == {}
    assert QgsProject.instance().layoutManager().layouts() == []


def test_siluetas_en_componer(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    svg = raiz / "jaguar.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>', encoding="utf-8")
    res = mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv",
                                    "siluetas": [{"imagen": "jaguar.svg", "credito": "Ana, CC-BY 4.0"}]})
    _, layout = _layout(res["qgz"])
    assert "Siluetas: Ana, CC-BY 4.0" in layout.itemById("fuentes").text()
    assert layout.itemById("silueta_1") is not None
