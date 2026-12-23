import csv
import json
import shutil
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import numpy as np  # noqa: E402
import yaml  # noqa: E402
from qgis.core import QgsLayoutPoint, QgsProject, QgsUnitTypes  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402

from mapasbio.mapa_opciones import guardar_opciones, leer_opciones  # noqa: E402
from mapasbio.proyecto import registrar  # noqa: E402
from mapasbio.qgis import coropleta  # noqa: E402
from test_modelo import _estado, _leer, _nodos, _tif  # noqa: E402

MARCO = "00_originales/capas/marco.gpkg"
ESPECIES = ["Triatoma dimidiata", "Triatoma barberi", "Dipetalogaster maxima"]
COLORES = ["#fee5d9", "#fcae91", "#fb6a4a", "#de2d26", "#a50f15"]
# (clave, casos, clase): una unidad por clase, el cero y «sin dato»
TASA, CASOS = "Tasa por 100 000 hab., por municipio", "Casos, por municipio"
UNIDADES = [("06001", 0, "0"), ("06002", 1, "1"), ("06007", 4, "sin dato"), ("14039", 8, "3"), ("14098", 15, "4"),
            ("14120", 30, "5")]


def _proyecto(raiz, especies=(), encima="registros", medida="tasa", aprobado=True, cortes=(2, 5, 9, 20, 40)):
    for c in ("00_originales/capas", "02_depuracion", "03_capas", "05_mapas"):
        (raiz / c).mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(__file__).parents[1] / "datos" / "zoonosis" / "marco.gpkg", raiz / MARCO)
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump({
        "especies": list(especies), "area": {"bbox": [-115, 18.3, -103.0, 21.0]}, "src": "EPSG:6372",
        "autor": "Ana Pérez", "institucion": "UNAM", "fuentes": ["GBIF"]}, allow_unicode=True), encoding="utf-8")
    (raiz / "03_capas" / "capas.json").write_text(json.dumps([{
        "ruta": MARCO, "crs": "EPSG:6372", "fuente": "INEGI, Marco Geoestadístico 2023", "licencia": "Libre uso INEGI",
        "fecha": "2026-12-23"}]), encoding="utf-8")
    if especies:  # la tercera fila es de una especie que no se pidió
        filas = [f"r{i},{e},19.{i + 1},-103.7,2023-05-01" for i, e in enumerate([*especies, "Otra especie"])]
        (raiz / "02_depuracion" / "limpio.csv").write_text(
            "id_registro,especie,lat,lon,fecha\n" + "\n".join(filas) + "\n", encoding="utf-8")
    carpeta = raiz / "08_zoonosis" / "Chagas_2023-2023"
    carpeta.mkdir(parents=True, exist_ok=True)
    linea = f"zoonosis: Chagas 2023-2023; medida {medida}; especies {list(especies)} ({encima}); datos 0a1b2c3d"
    (carpeta / "propuesta.json").write_text(json.dumps({
        "linea": linea, "cortes": list(cortes), "area": {"bbox": [-115, 18.3, -103.0, 21.0]},
        "decisiones": {"enfermedad": "Chagas", "fuente": "tabla", "nivel": "municipio", "anios": [2023],
                       "medida": medida, "especies": list(especies), "encima": encima, "solo_periodo": False,
                       "limites": MARCO}}, ensure_ascii=False), encoding="utf-8")
    with open(carpeta / "casos.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["clave", "nombre", "casos", "poblacion", "tasa", "clase", "aviso"])
        w.writerows([k, k, n, "" if c == "sin dato" else 1000, "" if c == "sin dato" else n * 100.0, c, ""]
                    for k, n, c in UNIDADES)
    (carpeta / "metodos.md").write_text(f"# Métodos\n\n## Línea aprobada\n\n{linea}\n", encoding="utf-8")
    (raiz / "bitacora.md").write_text("# Bitácora\n\n", encoding="utf-8")
    if aprobado:
        registrar(raiz, linea, aprobado=True)
    return raiz, carpeta


def _textos(layout):
    return [str(t) for n in _nodos(layout.itemById("leyenda")) for t in n]


def _capas(layout):
    """Nombres de las capas en la leyenda."""
    return [n.name() for n in layout.itemById("leyenda").model().rootGroup().findLayers()]


def _simbolos(res):
    p, _ = _leer(res)
    capa = p.mapLayersByName(TASA)[0]
    return p, {c.value(): c.symbol().clone() for c in capa.renderer().categories()}  # las categorías son copias


@pytest.fixture(scope="module")
def hecho(tmp_path_factory):
    raiz, carpeta = _proyecto(tmp_path_factory.mktemp("z"), ESPECIES)
    for c in ("05_mapas/opciones_mapa.json", "07_modelos/x.txt"):
        (raiz / c).parent.mkdir(exist_ok=True)
        (raiz / c).write_text("{}", encoding="utf-8")
    antes = _estado(raiz / "05_mapas"), _estado(raiz / "07_modelos"), (raiz / "02_depuracion" / "limpio.csv").read_bytes()
    return raiz, carpeta, antes, coropleta.mapa_zoonosis(raiz, carpeta)


def test_coropleta(hecho):
    _, carpeta, _, res = hecho
    assert res["faltantes"] == [] and res["png"] == carpeta / "mapa" / "05_mapas" / "mapa.png"
    assert res["png"].stat().st_size and res["pdf"].stat().st_size
    p, layout = _leer(res)
    textos = _textos(layout)
    for t in ("0", "> 0 a 2", "> 2 a 5", "> 5 a 9", "> 9 a 20", "> 20 a 40", "Sin dato"):
        assert t in textos, textos
    assert layout.itemById("leyenda").title() == "Leyenda" and _capas(layout) == ["Registros", TASA]
    assert "Chagas" in layout.itemById("titulo").text()
    fuentes = layout.itemById("fuentes").text()
    assert "Marco Geoestadístico" in fuentes and "no mide relación" in fuentes and "tabla propia" in fuentes
    capa = p.mapLayersByName(TASA)[0]
    assert capa.featureCount() == 6 and capa.crs().authid() == "EPSG:6372"
    assert {f["clave"]: f["clase"] for f in capa.getFeatures()} == {k: c for k, _, c in UNIDADES}


def test_casos_en_vez_de_tasa(tmp_path):
    raiz, carpeta = _proyecto(tmp_path, medida="casos", cortes=(1, 4, 9))
    _, layout = _leer(coropleta.mapa_zoonosis(raiz, carpeta))
    textos = _textos(layout)
    assert _capas(layout) == [CASOS]
    assert [t for t in textos if t in ("0", "1", "2–4", "5–9", "Sin dato")] == ["0", "1", "2–4", "5–9", "Sin dato"], textos


def test_colores(hecho):
    p, simbolos = _simbolos(hecho[3])
    assert [simbolos[str(i)].color().name() for i in range(1, 6)] == COLORES
    assert simbolos["0"].color().name() == "#ffffff"
    sin = simbolos["sin dato"]
    assert sin.color().name() == "#bdbdbd" and sin.symbolLayer(1).layerType() == "LinePatternFill"


def test_varias_especies(hecho):
    _, carpeta, _, res = hecho
    p, layout = _leer(res)
    render = p.mapLayersByName("Registros")[0].renderer()
    cats = render.categories()
    assert [c.value() for c in cats] == sorted(ESPECIES)
    assert len({c.symbol().color().name() for c in cats}) == 3
    assert not {c.symbol().color().name() for c in cats} & {"#d55e00", "#e69f00", "#cc79a7", *COLORES}
    assert all(c.symbol().symbolLayer(0).strokeColor().name() == "#333333" for c in cats)
    for e in ESPECIES:
        assert f"<i>{e}</i> (n = 1)" in _textos(layout)
        assert f"<i>{e}</i>" in layout.itemById("titulo").text()
    puntos = (carpeta / "mapa" / "02_depuracion" / "puntos.csv").read_text(encoding="utf-8")
    assert puntos.splitlines()[0] == "id_registro,especie,lat,lon" and "Otra especie" not in puntos


@pytest.mark.parametrize("del_mapa, sale", [({}, 1.2), ({"tamano_punto": 0.8, "leyenda": {"titulo": "Simbología"}}, 0.8), ({"tamano_punto": 3}, 1.2)])
def test_puntos_chicos(tmp_path, del_mapa, sale):
    raiz, carpeta = _proyecto(tmp_path, ESPECIES[:1])
    (raiz / "05_mapas" / "opciones_mapa.json").write_text(json.dumps(del_mapa), encoding="utf-8")
    p, layout = _leer(coropleta.mapa_zoonosis(raiz, carpeta))
    assert layout.itemById("leyenda").title() == del_mapa.get("leyenda", {}).get("titulo", "Leyenda")
    assert leer_opciones(carpeta / "mapa")["tamano_punto"] == sale
    assert p.mapLayersByName("Registros")[0].renderer().categories()[0].symbol().size() == sale


def test_no_toca_lo_demas(hecho):
    raiz, _, antes, _ = hecho
    assert (_estado(raiz / "05_mapas"), _estado(raiz / "07_modelos"),
            (raiz / "02_depuracion" / "limpio.csv").read_bytes()) == antes


def test_sin_especie(tmp_path):
    raiz, carpeta = _proyecto(tmp_path)
    res = coropleta.mapa_zoonosis(raiz, carpeta)
    p, _ = _leer(res)
    assert [c.name() for c in p.mapLayers().values()] == [TASA]
    assert not (carpeta / "mapa" / "02_depuracion").exists()
    assert not (carpeta / "mapa" / "05_mapas" / "registros.gpkg").exists()


@pytest.mark.parametrize("fuera", [1, 2])
def test_especie_sin_registros_en_el_periodo(tmp_path, fuera):
    raiz, carpeta = _proyecto(tmp_path, ESPECIES[:2])
    limpio = raiz / "02_depuracion" / "limpio.csv"
    filas = limpio.read_text(encoding="utf-8").splitlines()
    for i in range(3 - fuera, 3):  # las últimas `fuera` especies pedidas quedan fuera de 2023
        filas[i] = filas[i].replace("2023-05-01", "2010-05-01")
    limpio.write_text("\n".join(filas) + "\n", encoding="utf-8")
    propuesta = json.loads((carpeta / "propuesta.json").read_text(encoding="utf-8"))
    propuesta["decisiones"]["solo_periodo"] = True
    (carpeta / "propuesta.json").write_text(json.dumps(propuesta), encoding="utf-8")
    res = coropleta.mapa_zoonosis(raiz, carpeta)
    p, layout = _leer(res)
    titulo, fuentes = layout.itemById("titulo").text(), layout.itemById("fuentes").text()
    dentro, ausentes = ESPECIES[:2 - fuera], ESPECIES[2 - fuera:2]
    assert all(e in titulo for e in dentro) and not any(e in titulo for e in ausentes)
    aviso = [m for m in res["manuales"] if "sin registros en el periodo" in m]
    assert len(aviso) == 1 and all(e in aviso[0] for e in ausentes)
    assert bool(p.mapLayersByName("Registros")) == bool(dentro)
    assert ("Registros: consultados" in fuentes) == bool(dentro) == ("superposición" in fuentes)


def test_con_modelo(tmp_path):
    especie = ESPECIES[0]
    raiz, carpeta = _proyecto(tmp_path, [especie], encima="modelo")
    origen = raiz / "07_modelos" / "Triatoma_dimidiata"
    origen.mkdir(parents=True)
    _tif(origen / "idoneidad.tif", np.tile(np.linspace(0, 1, 40, dtype="float32"), (40, 1)), float("nan"), oeste=-104)
    (origen / "modelo.json").write_text(json.dumps({
        "especie": especie, "linea": "modelo de T", "veredicto": "débil", "nom059": None, "fecha_grupo": "2026-12-23",
        "grupo": {"nombre": "Reduviidae"}}), encoding="utf-8")
    registrar(raiz, "modelo de T", aprobado=True)
    res = coropleta.mapa_zoonosis(raiz, carpeta)
    p, layout = _leer(res)
    nombre = "Idoneidad climática relativa"
    assert [c.name() for c in layout.itemById("mapa").layers()] == [TASA, nombre]
    assert p.mapLayersByName(nombre)[0].opacity() == 1 and not p.mapLayersByName("Registros")
    render = p.mapLayersByName(TASA)[0].renderer()
    simbolos = {c.value(): c.symbol().clone() for c in render.categories()}
    lineas = {k: s.symbolLayer(0) for k, s in simbolos.items()}
    assert all(s.symbolLayerCount() == 1 and lineas[k].layerType() == "SimpleLine" and lineas[k].drawInsidePolygon()
               and lineas[k].width() > 0.15 for k, s in simbolos.items())  # sin relleno
    assert [lineas[str(i)].color().name() for i in range(1, 6)] == COLORES
    assert lineas["0"].color().name() == "#cccccc"
    assert lineas["sin dato"].color().name() == "#777777" and lineas["sin dato"].penStyle() == Qt.DashLine
    assert "(modelo débil)" in layout.itemById("titulo").text()
    layout.itemById("titulo").setText("Mi título")
    p.write()
    del p, layout
    _, layout = _leer(coropleta.mapa_zoonosis(raiz, carpeta))
    assert layout.itemById("titulo").text().startswith("Mi título") and "(modelo débil)" in layout.itemById("titulo").text()
    fuentes = layout.itemById("fuentes").text()
    assert "CHELSA" in fuentes and "no es probabilidad de presencia" in fuentes
    with zipfile.ZipFile(res["qgz"]) as z:
        assert b"limpio.csv" not in b"".join(z.read(n) for n in z.namelist())


@pytest.mark.parametrize("caso, texto", [
    ("sin_aprobar", "zoonosis: Chagas"), ("sin_generar", "casos.generar"), ("sin_registrar", "capas.json")])
def test_sin_aprobar(tmp_path, caso, texto):
    raiz, carpeta = _proyecto(tmp_path, aprobado=caso != "sin_aprobar")
    if caso == "sin_generar":
        (carpeta / "metodos.md").write_text("otra línea", encoding="utf-8")
    if caso == "sin_registrar":
        (raiz / "03_capas" / "capas.json").write_text("[]", encoding="utf-8")
    antes = _estado(raiz)
    with pytest.raises(ValueError, match=texto):
        coropleta.mapa_zoonosis(raiz, carpeta)
    assert _estado(raiz) == antes


def test_repetir_conserva_lo_manual(tmp_path):
    raiz, carpeta = _proyecto(tmp_path, ESPECIES[:1])
    res = coropleta.mapa_zoonosis(raiz, carpeta)
    p, layout = _leer(res)
    layout.itemById("norte").attemptMove(QgsLayoutPoint(31, 41, QgsUnitTypes.LayoutMillimeters))
    layout.itemById("titulo").setText("Mi título")
    p.write()
    del p, layout
    opciones = leer_opciones(carpeta / "mapa")  # una capa agregada por el usuario
    opciones["capas"].append({"ruta": str(raiz / MARCO) + "|layername=00ent", "nombre": "Mis estados"})
    guardar_opciones(carpeta / "mapa", opciones)
    _proyecto(tmp_path, ESPECIES[:1], medida="casos", cortes=(1, 4, 9, 20, 40))  # otra propuesta, ya aprobada
    res = coropleta.mapa_zoonosis(raiz, carpeta)
    p, layout = _leer(res)
    pos = layout.itemById("norte").positionWithUnits()
    assert (round(pos.x()), round(pos.y())) == (31, 41)
    assert layout.itemById("titulo").text() == "Mi título"
    assert p.mapLayersByName("Mis estados")
    # lo que sale de la propuesta sí cambia
    assert CASOS in _capas(layout) and "21–40" in _textos(layout)
    assert "> 0 a 2" not in _textos(layout)
    del p, layout

    _proyecto(tmp_path, medida="casos", cortes=(1, 4, 9, 20, 40))  # ahora sin especie
    p, layout = _leer(coropleta.mapa_zoonosis(raiz, carpeta))
    assert not p.mapLayersByName("Registros")
    pos = layout.itemById("norte").positionWithUnits()
    assert (round(pos.x()), round(pos.y())) == (31, 41)
