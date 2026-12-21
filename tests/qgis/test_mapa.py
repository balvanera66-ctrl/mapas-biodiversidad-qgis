import csv
import json
import struct

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import yaml  # noqa: E402
from qgis.core import QgsProject, QgsRectangle  # noqa: E402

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


def test_cuadricula_cabe_en_la_exportacion():
    # primera corrida real: sin updateBoundingRect la exportación recortaba las coordenadas
    from qgis.core import QgsLayoutItemMap, QgsPrintLayout, QgsRectangle

    p = QgsProject()
    layout = QgsPrintLayout(p)
    layout.initializeDefaults()
    m = QgsLayoutItemMap(layout)
    mapa._colocar(layout, m, 20, 20, 150, 100)
    m.zoomToExtent(QgsRectangle(-92, 18, -87, 22))
    mapa._cuadricula(m, QgsRectangle(-92, 18, -87, 22))
    assert m.boundingRect().width() > m.rect().width()
    g = m.grids().asList()[0]
    assert g.annotationFormat() == g.DecimalWithSuffix and g.annotationPrecision() == 0  # "92°W"


def test_capas_con_nombre_fuera_de_leyenda_y_fuentes_usadas(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    capas = json.loads((raiz / "03_capas" / "capas.json").read_text(encoding="utf-8"))
    capas.append({"ruta": "03_capas/vector/no_usada.geojson", "crs": "EPSG:4326", "fuente": "Fuente sin usar",
                  "licencia": "x", "fecha": "2026-12-20"})
    (raiz / "03_capas" / "capas.json").write_text(json.dumps(capas), encoding="utf-8")
    cfg = yaml.safe_load((raiz / "proyecto.yaml").read_text(encoding="utf-8"))
    cfg["institucion"] = ""
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    res = mapa.componer_mapa(raiz, {
        "titulo": "Registros de <i>Bufo marinus</i>", "puntos": "02_depuracion/limpio.csv",
        "tamano_punto": 1.5,
        "capas": [{"ruta": "03_capas/vector/tierra.geojson", "nombre": "Tierra firme"},
                  {"ruta": "03_capas/vector/tierra.geojson", "nombre": "Fondo", "leyenda": False}]})
    p, layout = _layout(res["qgz"])
    nombres = [n.name() for n in layout.itemById("leyenda").model().rootGroup().findLayers()]
    assert "Tierra firme" in nombres and "Fondo" not in nombres
    fuentes = layout.itemById("fuentes").text()
    assert "INEGI" in fuentes and "Fuente sin usar" not in fuentes
    assert layout.itemById("autor").text().startswith("Ana Pérez, ")
    assert p.metadata().title() == "Registros de Bufo marinus"
    puntos = [c for c in p.mapLayers().values() if c.name() == "Registros"][0]
    etiquetas = [c.label() for c in puntos.renderer().categories()]
    assert etiquetas == ["<i>Ateles geoffroyi</i> (n = 1)", "<i>Bufo marinus</i> (n = 2)"]
    assert puntos.renderer().categories()[0].symbol().size() == 1.5


def test_pie_no_choca_con_coordenadas(resultado):
    # primera corrida real: "90°0′W" bajo el mapa se encimaba con la línea del SRC
    _, layout = _layout(resultado[1]["qgz"])
    m = layout.itemById("mapa")
    abajo = m.pos().y() + m.rect().height()
    assert layout.itemById("src").pos().y() >= abajo + 5
    assert layout.itemById("escala").pos().y() >= abajo + 5


def test_componer_con_dict_crea_archivo(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}, exportar=False)
    guardado = json.loads((raiz / "05_mapas" / "opciones_mapa.json").read_text(encoding="utf-8"))
    assert guardado["titulo"] == "T"


def test_componer_con_dict_y_archivo_distinto_rechaza(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}, exportar=False)
    with pytest.raises(ValueError, match="opciones_mapa.json"):
        mapa.componer_mapa(raiz, {"titulo": "Otro", "puntos": "02_depuracion/limpio.csv"}, exportar=False)


def test_componer_sin_opciones_sin_archivo_rechaza(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    with pytest.raises(ValueError, match="opciones_mapa.json"):
        mapa.componer_mapa(raiz, exportar=False)


def test_componer_lee_el_archivo(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    (raiz / "05_mapas" / "opciones_mapa.json").write_text(
        json.dumps({"titulo": "Desde archivo", "puntos": "02_depuracion/limpio.csv"}), encoding="utf-8")
    res = mapa.componer_mapa(raiz)
    _, layout = _layout(res["qgz"])
    assert layout.itemById("titulo").text() == "Desde archivo"


def _componer(raiz, **extra):
    res = mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv", **extra}, exportar=False)
    return _layout(res["qgz"])


def test_posicion_de_leyenda(tmp_path):
    p, layout = _componer(_proyecto(tmp_path / "proy"), posiciones={"leyenda": [30, 40, None, None]})
    pos = layout.itemById("leyenda").positionWithUnits()
    assert (pos.x(), pos.y()) == (30, 40)


def test_quitados(tmp_path):
    _, layout = _componer(_proyecto(tmp_path / "proy"), quitados=["norte"])
    assert layout.itemById("norte") is None


def test_extension_fija(tmp_path):
    _, layout = _componer(_proyecto(tmp_path / "proy"), extension=[-90.0, 20.0, -88.0, 22.0])
    e = layout.itemById("mapa").extent()
    assert e.contains(QgsRectangle(-90.0, 20.0, -88.0, 22.0).center())
    assert e.width() >= 2.0 - 1e-6 and e.height() >= 2.0 - 1e-6


def test_filtro_de_capa(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    p, _ = _componer(raiz, capas=[{"ruta": "03_capas/vector/tierra.geojson", "filtro": "n = 'tierra'"}])
    capa = [c for c in p.mapLayers().values() if c.name() != "Registros"][0]
    assert capa.subsetString() == "n = 'tierra'"


def test_componer_con_dict_igual_al_archivo_sigue(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    opc = {"titulo": "T", "puntos": "02_depuracion/limpio.csv", "extension": (-90.0, 20.0, -88.0, 22.0)}
    (raiz / "05_mapas" / "opciones_mapa.json").write_text(json.dumps(opc), encoding="utf-8")  # tupla -> lista
    assert mapa.componer_mapa(raiz, opc, exportar=False)["qgz"].exists()


def test_dict_invalido_no_deja_archivo(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    with pytest.raises(ValueError):
        mapa.componer_mapa(raiz, {"titulo": "T"}, exportar=False)
    with pytest.raises(ValueError):
        mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv", "tamano": "A5"},
                           exportar=False)
    assert not (raiz / "05_mapas" / "opciones_mapa.json").exists()
    mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}, exportar=False)
    assert (raiz / "05_mapas" / "opciones_mapa.json").exists()


def test_recomponer_con_opciones_editadas(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}, exportar=False)
    archivo = raiz / "05_mapas" / "opciones_mapa.json"
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    datos["tamano_punto"] = 4.0
    archivo.write_text(json.dumps(datos), encoding="utf-8")
    res = mapa.componer_mapa(raiz, exportar=False)
    p, _ = _layout(res["qgz"])
    puntos = [c for c in p.mapLayers().values() if c.name() == "Registros"][0]
    assert puntos.renderer().categories()[0].symbol().size() == 4.0


def test_estilo_inexistente_rechaza(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    with pytest.raises(ValueError, match="falta.qml"):
        mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv",
                                  "capas": [{"ruta": "03_capas/vector/tierra.geojson", "estilo": "falta.qml"}]},
                           exportar=False)
