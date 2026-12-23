"""Fondo y capas del mapa web: lo que sale, cómo se ve y, sobre todo, que nunca salgan los registros."""
import json
import math
import re

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import yaml  # noqa: E402
from qgis.core import (  # noqa: E402
    QgsCategorizedSymbolRenderer,
    QgsFillSymbol,
    QgsPointXY,
    QgsProject,
    QgsRendererCategory,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QImage  # noqa: E402

from mapasbio.mapa_opciones import huella_fondo  # noqa: E402
from mapasbio.qgis import mapa, web  # noqa: E402

PUNTOS = [(21.0123, -89.0456), (20.8111, -88.7222), (21.2333, -89.3444)]  # lat, lon
EXTENSION = [-90.5, 19.5, -87.5, 22.5]
FONDO, ANP = "#c8e1f0", "#1b9e77"
COINCIDE = "un vértice o centro coincide con un registro"


def _cuadro(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}


def _geojson(raiz, nombre, geometrias, carpeta="03_capas/vector"):
    ruta = raiz / carpeta / f"{nombre}.geojson"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"n": f"secreto{i}"}, "geometry": g} for i, g in enumerate(geometrias)]}),
        encoding="utf-8")
    return f"{carpeta}/{nombre}.geojson"


def _estilo(raiz, nombre, simbolo=None, preparar=None, geometria="Polygon"):
    """Guarda un .qml en 05_mapas/ con ese símbolo (dict de relleno simple o QgsFillSymbol)."""
    capa = QgsVectorLayer(f"{geometria}?crs=EPSG:4326&field=n:string", "x", "memory")
    if simbolo is not None:
        capa.renderer().setSymbol(QgsFillSymbol.createSimple(simbolo) if isinstance(simbolo, dict) else simbolo)
    if preparar:
        preparar(capa)
    ruta = f"05_mapas/{nombre}.qml"
    assert capa.saveNamedStyle(str(raiz / ruta))[1]
    return ruta


def _proyecto(raiz, extra=(), **opciones):
    """Proyecto en EPSG:4326 con mar (fondo) y ANP (leyenda), más las capas de `extra`, encima."""
    for c in ("02_depuracion", "03_capas/vector", "05_mapas"):
        (raiz / c).mkdir(parents=True, exist_ok=True)
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump({
        "especies": ["Bufo marinus"], "area": {"bbox": [-89.5, 20.5, -88.5, 21.3]}, "src": opciones.pop("src", "EPSG:4326"),
        "autor": "Ana", "fuentes": ["GBIF"]}), encoding="utf-8")
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        "especie,lat,lon\n" + "".join(f"Bufo marinus,{la},{lo}\n" for la, lo in opciones.pop("puntos", PUNTOS)),
        encoding="utf-8")
    capas = [
        {"ruta": _geojson(raiz, "mar", [_cuadro(-93, 17, -85, 25)]), "nombre": "Mar", "leyenda": False,
         "estilo": _estilo(raiz, "mar", {"color": FONDO, "outline_style": "no"})},
        {"ruta": _geojson(raiz, "anp", [_cuadro(-88.4, 20.1, -88.0, 20.5)]), "nombre": "ANP federales",
         "opacidad": 0.5, "estilo": _estilo(raiz, "anp", {"color": ANP, "outline_color": "#aa0000"})},
        *(extra(raiz) if callable(extra) else extra)]
    (raiz / "03_capas" / "capas.json").write_text(json.dumps([
        {"ruta": "03_capas/vector/mar.geojson", "fuente": "Natural Earth", "licencia": "dominio público"}]),
        encoding="utf-8")
    opciones = {"extension": EXTENSION, **opciones}
    mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv", "capas": capas,
                              **{k: v for k, v in opciones.items() if v is not None}}, exportar=False)
    return raiz


def _exportar(raiz, **kw):
    ruta = web.exportar_fondo(raiz, **kw)
    assert ruta == raiz / "06_web" / "fondo" / "fondo.json"
    return json.loads(ruta.read_text(encoding="utf-8"))


def _pixel(raiz, imagen, lat, lon):
    """Color en esa posición, contando desde los límites igual que imageOverlay de Leaflet (EPSG:3857)."""
    img = QImage(str(raiz / "06_web" / "fondo" / imagen["archivo"]))
    assert not img.isNull()
    y = lambda g: math.log(math.tan(math.pi / 4 + math.radians(g) / 2))  # noqa: E731
    (s, o), (n, e) = imagen["limites"]
    return img.pixelColor(int((lon - o) / (e - o) * img.width()), int((y(n) - y(lat)) / (y(n) - y(s)) * img.height()))


def _parecido(color, esperado, margen=6):
    r, g, b = (int(esperado[i:i + 2], 16) for i in (1, 3, 5))
    return max(abs(color.red() - r), abs(color.green() - g), abs(color.blue() - b)) <= margen


def _omitidas(datos):
    return [(o["nombre"], o["motivo"]) for o in datos["omitidas"]]


def _todo_el_texto(raiz):
    return "".join(a.read_text(encoding="utf-8") for a in (raiz / "06_web" / "fondo").iterdir()
                   if a.suffix in (".json", ".geojson"))


@pytest.fixture(scope="module")
def basico(tmp_path_factory):
    raiz = _proyecto(tmp_path_factory.mktemp("web"), lambda r: [
        {"ruta": _geojson(r, "colectas", [{"type": "Point", "coordinates": [lo, la]} for la, lo in PUNTOS]),
         "nombre": "Sitios visitados"}])
    antes = {a: a.read_bytes() for a in (raiz / "05_mapas").rglob("*") if a.is_file()}
    datos = _exportar(raiz)
    return raiz, datos, antes


def test_capas_limites_y_huella(basico):
    raiz, datos, _ = basico
    assert datos["capas"] == [
        {"ruta": "03_capas/vector/mar.geojson", "nombre": "Mar", "fuente": "Natural Earth",
         "licencia": "dominio público"},
        {"ruta": "03_capas/vector/anp.geojson", "nombre": "ANP federales", "fuente": "", "licencia": ""}]
    [fondo] = datos["imagenes"]
    assert (fondo["archivo"], fondo["nombre"], fondo["apagable"]) == ("fondo.jpg", "Fondo", False)
    assert [round(v, 2) for esquina in fondo["limites"] for v in esquina] == [19, -91, 23, -87]  # al grado entero
    img = QImage(str(raiz / "06_web" / "fondo" / "fondo.jpg"))
    assert max(img.width(), img.height()) == 4096
    metros = 4 * 111319.49 / img.width()
    assert 156543.034 / 2 ** datos["zoom_max"] >= metros / 4 > 156543.034 / 2 ** (datos["zoom_max"] + 1)
    assert datos["huella"] == huella_fondo(raiz)


def test_vector_simplificado_sin_atributos_y_con_su_color(basico):
    raiz, datos, _ = basico
    [v] = datos["vectores"]
    assert {**v, "opacidad": round(v["opacidad"], 2)} == {
        "archivo": "anp.geojson", "nombre": "ANP federales", "color": "#aa0000", "relleno": ANP, "opacidad": 0.5}
    capa = json.loads((raiz / "06_web" / "fondo" / v["archivo"]).read_text(encoding="utf-8"))
    [f] = capa["features"]
    assert f["properties"] == {}
    lon, lat = zip(*f["geometry"]["coordinates"][0])
    assert (min(lon), min(lat), max(lon), max(lat)) == (-88.4, 20.1, -88.0, 20.5)


def test_los_registros_no_salen_por_ningun_lado(basico):
    raiz, datos, _ = basico
    assert _omitidas(datos) == [("Sitios visitados", "es una capa de puntos")]
    assert sorted(a.name for a in (raiz / "06_web" / "fondo").iterdir()) == ["anp.geojson", "fondo.jpg", "fondo.json"]
    for la, lo in PUNTOS:
        assert _parecido(_pixel(raiz, datos["imagenes"][0], la, lo), FONDO)
    texto = _todo_el_texto(raiz)
    for secreto in ("89.04", "88.72", "89.34", "21.01", "20.81", "21.23", "secreto", "colectas", "registros"):
        assert secreto not in texto


def test_no_toca_mapa_ni_proyecto_abierto(basico):
    raiz, _, antes = basico
    assert {a: a.read_bytes() for a in (raiz / "05_mapas").rglob("*") if a in antes} == antes
    assert QgsProject.instance().mapLayers() == {}


def test_capas_puntuales_y_de_carpetas_de_registros_se_omiten(tmp_path):
    def extra(r):
        return [{"ruta": _geojson(r, "multi", [{"type": "MultiPoint", "coordinates": [[-89.0456, 21.0123]]}])},
                {"ruta": _geojson(r, "zona", [_cuadro(-89.2, 20.9, -88.9, 21.1)], "02_depuracion"), "leyenda": False},
                {"ruta": _geojson(r, "crudo", [_cuadro(-89.2, 20.9, -88.9, 21.1)], "00_originales")},
                {"ruta": _geojson(r, "copia", [_cuadro(-89.2, 20.9, -88.9, 21.1)], "05_mapas/estado")},
                {"ruta": _geojson(r, "mezcla", [_cuadro(-88.4, 20.1, -88, 20.5),  # se abre como polígonos
                                                {"type": "Point", "coordinates": [-89.0456, 21.0123]}])}]
    raiz = _proyecto(tmp_path / "p", extra)
    datos = _exportar(raiz)
    assert _omitidas(datos) == [  # sin "nombre": el que les da componer_mapa
        ("multi", "es una capa de puntos"), ("zona", "está en una carpeta de registros"),
        ("crudo", "está en una carpeta de registros"), ("copia", "está en una carpeta de registros"),
        ("mezcla", COINCIDE)]
    assert _parecido(_pixel(raiz, datos["imagenes"][0], 21.0123, -89.0456), FONDO)
    assert "89.04" not in _todo_el_texto(raiz)


def test_poligonos_hechos_con_los_registros_se_omiten(tmp_path):
    from qgis.core import QgsGeometry

    def extra(r):
        puntos = [QgsGeometry.fromPointXY(QgsPointXY(lo, la)) for la, lo in PUNTOS]
        circulos = [json.loads(p.buffer(0.05, 8).asJson(15)) for p in puntos]
        contorno = json.loads(QgsGeometry.unaryUnion(puntos).convexHull().asJson(15))
        linea = {"type": "LineString", "coordinates": [[lo, la] for la, lo in PUNTOS]}
        return [{"ruta": _geojson(r, "circulos", circulos), "nombre": "Zonas"},
                {"ruta": _geojson(r, "eoo", [contorno]), "nombre": "Extensión", "leyenda": False},
                {"ruta": _geojson(r, "ruta", [linea]), "nombre": "Recorrido"}]
    datos = _exportar(_proyecto(tmp_path / "p", extra))
    assert _omitidas(datos) == [("Zonas", COINCIDE), ("Extensión", COINCIDE), ("Recorrido", COINCIDE)]
    assert [c["nombre"] for c in datos["capas"]] == ["Mar", "ANP federales"]


def _en_otro_src(geometria, origen, destino):
    from qgis.core import QgsCoordinateReferenceSystem as Src, QgsCoordinateTransform

    geometria.transform(QgsCoordinateTransform(Src(origen), Src(destino), QgsProject()))
    return geometria


def test_circulos_hechos_en_otro_src_se_omiten(tmp_path):
    # al guardarlos en grados el centro se desplaza: 0.3 m con 10 km de radio y 8 m con 50 km
    from qgis.core import QgsGeometry

    def circulos(radio, hechos="EPSG:6372"):
        puntos = [_en_otro_src(QgsGeometry.fromPointXY(QgsPointXY(lo, la)), "EPSG:4326", hechos) for la, lo in PUNTOS]
        return [json.loads(_en_otro_src(p.buffer(radio, 8), hechos, "EPSG:4326").asJson(15)) for p in puntos]
    datos = _exportar(_proyecto(tmp_path / "p", lambda r: [
        {"ruta": _geojson(r, f"c{i}", [c])} for i, c in enumerate(
            circulos(2000) + circulos(10000) + circulos(20000) + circulos(50000) + circulos(10000, "EPSG:32616"))]))
    assert _omitidas(datos) == [(f"c{i}", COINCIDE) for i in range(15)]


def test_poligono_ajeno_con_un_registro_cerca_del_centro_si_sale(tmp_path):
    # como un estado: grande, irregular y con un registro a 1 km del centro; y un marco cuadrado, a 200 m
    lat, lon = PUNTOS[0]
    c = (lon + 1000 / 103_900, lat)
    radios = [0.5, 0.31, 0.44, 0.25, 0.5, 0.38, 0.47, 0.29, 0.5, 0.33, 0.41, 0.5, 0.27, 0.45, 0.36, 0.3]
    anillo = [[c[0] + r * math.cos(i * math.pi / 8), c[1] + r * math.sin(i * math.pi / 8)]
              for i, r in enumerate(radios)]
    x, y = lon + 200 / 103_900, lat
    datos = _exportar(_proyecto(tmp_path / "p", lambda r: [
        {"ruta": _geojson(r, "estado", [{"type": "Polygon", "coordinates": [anillo + anillo[:1]]}])},
        {"ruta": _geojson(r, "marco", [_cuadro(x - 0.6, y - 0.6, x + 0.6, y + 0.6)])}]))
    assert datos["omitidas"] == []


def test_distancia_a_un_registro_sin_huecos_entre_celdas():
    import numpy as np
    puntos = np.array([[10.0, 20.0], [-3.7, 5.2]])
    escala = np.ones((2, 2))
    for angulo in np.linspace(0, 2 * math.pi, 60):
        d = np.array([[math.cos(angulo), math.sin(angulo)]])
        for p in puntos:
            assert web._alguno_cerca(p + 0.99 * d, puntos, escala, 1)
            assert not web._alguno_cerca(p + 1.01 * d, puntos, escala, 1)


def test_anillos_de_triangulos_y_tipos_desconocidos():
    import struct

    lados = [(0, 0), (1, 0), (0, 1), (0, 0)]
    triangulo = struct.pack("<BIII8d", 1, 17, 1, 4, *[v for p in lados for v in p])
    tin = struct.pack("<BII", 1, 16, 2) + triangulo * 2
    assert [a.tolist() for a in web._anillos_wkb(tin, "x")] == [[list(p) for p in lados]] * 2
    with pytest.raises(ValueError, match="La capa Raros tiene un tipo de geometría.*99"):
        list(web._anillos_wkb(struct.pack("<BII", 1, 99, 1), "Raros"))


def test_archivo_abierto_conserva_la_exportacion_anterior(tmp_path):
    raiz = _proyecto(tmp_path / "p")
    _exportar(raiz)
    carpeta = raiz / "06_web" / "fondo"
    antes = {a.name: a.read_bytes() for a in carpeta.iterdir()}
    with open(carpeta / "fondo.jpg", "rb"):
        with pytest.raises(ValueError, match="cierra los archivos.*fondo.jpg"):
            web.exportar_fondo(raiz, sin_capas=["Mar"])
    assert {a.name: a.read_bytes() for a in carpeta.iterdir()} == antes
    assert [a.name for a in (raiz / "06_web").iterdir()] == ["fondo"]
    assert [c["nombre"] for c in _exportar(raiz, sin_capas=["Mar"])["capas"]] == ["ANP federales"]


def test_si_falla_poner_la_nueva_vuelve_la_anterior(tmp_path, monkeypatch):
    from pathlib import Path

    nuevo, destino = tmp_path / "fondo_nuevo", tmp_path / "fondo"
    for c in (nuevo, destino):
        c.mkdir()
        (c / "x").write_text(c.name, encoding="utf-8")
    original = Path.replace

    def falla(self, a):
        if self.name == "fondo_nuevo":
            raise PermissionError("abierto")
        return original(self, a)
    monkeypatch.setattr(Path, "replace", falla)
    with pytest.raises(ValueError, match="quedó como estaba"):
        web._cambiar_carpeta(nuevo, destino)
    assert (destino / "x").read_text(encoding="utf-8") == "fondo"


def test_estilo_que_dibuja_puntos_se_omite(tmp_path):
    from qgis.core import QgsGeometryGeneratorSymbolLayer, QgsSymbol

    def extra(r):
        generador = QgsGeometryGeneratorSymbolLayer.create({
            "geometryModifier": "aggregate('Registros', 'collect', $geometry)"})
        generador.setSymbolType(QgsSymbol.Marker)
        simbolo = QgsFillSymbol()
        simbolo.changeSymbolLayer(0, generador)
        return [{"ruta": _geojson(r, "marco", [_cuadro(-90, 20, -88.5, 22)]), "nombre": "Marco", "leyenda": False,
                 "estilo": _estilo(r, "marco", simbolo)}]
    raiz = _proyecto(tmp_path / "p", extra)
    datos = _exportar(raiz)
    assert _omitidas(datos) == [("Marco", "su estilo puede dibujar puntos u otra capa")]
    assert _parecido(_pixel(raiz, datos["imagenes"][0], *PUNTOS[0]), FONDO)


def test_sin_etiquetas(tmp_path):
    from qgis.core import QgsPalLayerSettings, QgsTextFormat, QgsVectorLayerSimpleLabeling

    def etiquetar(capa):
        ajustes = QgsPalLayerSettings()
        ajustes.fieldName, ajustes.isExpression = "'MMMM21.0123'", True
        formato = QgsTextFormat()
        formato.setSize(40)
        ajustes.setFormat(formato)
        capa.setLabeling(QgsVectorLayerSimpleLabeling(ajustes))
        capa.setLabelsEnabled(True)
    raiz = _proyecto(tmp_path / "p", lambda r: [
        {"ruta": _geojson(r, "zona", [_cuadro(-90, 20, -88.6, 22)]), "nombre": "Zona", "leyenda": False,
         "estilo": _estilo(r, "zona", {"color": "#ddeeaa", "outline_style": "no"}, etiquetar)}])
    fondo = _exportar(raiz)["imagenes"][0]
    for i in range(1, 130):  # a lo largo del renglón donde iría la etiqueta, en el centro de la zona
        assert _parecido(_pixel(raiz, fondo, 21, -90 + i / 100), "#ddeeaa")


def test_sin_extension_los_limites_no_delatan_los_registros(tmp_path):
    # componer_mapa centra el mapa en los puntos: con un solo registro, el centro sería la localidad exacta
    datos = _exportar(_proyecto(tmp_path / "p", puntos=[(21.0123, -89.0456)], extension=None))
    (s, o), (n, e) = datos["imagenes"][0]["limites"]
    assert all(abs(v - round(v)) < 0.01 for v in (s, o, n, e))
    assert s < 21.0123 < n and o < -89.0456 < e


@pytest.mark.parametrize("src", ["EPSG:4326", "EPSG:6372"])
def test_escala_cambiada_a_mano_no_delata_el_registro(tmp_path, src):
    """La sincronización anota sola `extension`, centrada en el único registro: exacta, daría la localidad."""
    raiz = _proyecto(tmp_path / "p", puntos=[(21.2123, -89.3456)], extension=None, src=src)
    qgz = raiz / "05_mapas" / "mapa.qgz"
    qp = QgsProject()
    assert qp.read(str(qgz))
    item = qp.layoutManager().layoutByName("Mapa").itemById("mapa")
    item.setScale(item.scale() * 3)
    assert qp.write()
    mapa.componer_mapa(raiz, exportar=False)
    assert "extension" in json.loads((raiz / "05_mapas" / "opciones_mapa.json").read_text(encoding="utf-8"))
    (s, o), (n, e) = _exportar(raiz)["imagenes"][0]["limites"]
    # menos de un píxel de más, por redondear el tamaño de la imagen; el centro queda a medios grados
    assert all(abs(v - round(v)) < (n - s) / 4096 for v in (s, o, n, e)), (s, o, n, e)
    assert s < 21.2123 < n and o < -89.3456 < e


@pytest.mark.parametrize("extension", [[-89.4, 20.8, -89.1, 21.1], None])
def test_grosores_a_la_escala_del_impreso(tmp_path, extension):
    """La imagen abarca más que el mapa: los milímetros de una línea deben medir los mismos grados que en el PDF."""
    raiz = _proyecto(tmp_path / "p", extension=extension)
    qp = QgsProject()
    assert qp.read(str(raiz / "05_mapas" / "mapa.qgz"))
    item = qp.layoutManager().layoutByName("Mapa").itemById("mapa")
    ajustes = web._ajustes(item, {"extension": extension} if extension else {}, qp)
    (_, o), (_, e) = web._limites(ajustes, qp)
    pixeles_por_mm = ajustes.outputSize().width() / (e - o) * item.extent().width() / item.rect().width()
    assert ajustes.outputDpi() == pytest.approx(pixeles_por_mm * 25.4, rel=0.01)


def test_categorizada_y_tramada_salen_como_imagen_apagable(tmp_path):
    def categorias(capa):
        capa.setRenderer(QgsCategorizedSymbolRenderer("n", [
            QgsRendererCategory("secreto0", QgsFillSymbol.createSimple({"color": "#d55e00"}), "a"),
            QgsRendererCategory("secreto1", QgsFillSymbol.createSimple({"color": "#0072b2"}), "b")]))
    raiz = _proyecto(tmp_path / "p", lambda r: [
        {"ruta": _geojson(r, "suelo", [_cuadro(-90, 20, -89, 21), _cuadro(-90, 21, -89, 22)]), "nombre": "Suelo",
         "estilo": _estilo(r, "suelo", preparar=categorias)},
        {"ruta": _geojson(r, "trama", [_cuadro(-88.4, 21, -88, 22)]), "nombre": "Trama",
         "estilo": _estilo(r, "trama", {"color": "#000000", "style": "b_diagonal"})}])
    datos = _exportar(raiz)
    assert [(i["archivo"], i["nombre"], i["apagable"]) for i in datos["imagenes"]] == [
        ("fondo.jpg", "Fondo", False), ("suelo.png", "Suelo", True), ("trama.png", "Trama", True)]
    assert [v["nombre"] for v in datos["vectores"]] == ["ANP federales"]
    suelo = datos["imagenes"][1]
    assert suelo["limites"] == datos["imagenes"][0]["limites"]
    assert _parecido(_pixel(raiz, suelo, 20.5, -89.5), "#d55e00", 0)
    assert _parecido(_pixel(raiz, suelo, 21.5, -89.5), "#0072b2", 0)
    assert _pixel(raiz, suelo, 21.5, -88.7).alpha() == 0


def test_vector_pesado_sale_como_imagen(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "MAX_VECTOR", 50)
    datos = _exportar(_proyecto(tmp_path / "p"))
    assert datos["vectores"] == [] and [i["archivo"] for i in datos["imagenes"]] == ["fondo.jpg", "anp.png"]


def test_capa_de_leyenda_bajo_el_fondo_va_en_el_fondo(tmp_path):
    raiz = _proyecto(tmp_path / "p", lambda r: [
        {"ruta": _geojson(r, "tapa", [_cuadro(-88.4, 20.1, -88.2, 20.5)]), "nombre": "Tapa", "leyenda": False,
         "estilo": _estilo(r, "tapa", {"color": "#112233", "outline_style": "no"})}])
    datos = _exportar(raiz)
    assert datos["vectores"] == [] and len(datos["imagenes"]) == 1
    assert [c["nombre"] for c in datos["capas"]] == ["Mar", "ANP federales", "Tapa"]
    assert _parecido(_pixel(raiz, datos["imagenes"][0], 20.3, -88.3), "#112233")  # tapa a la ANP, como en el mapa
    assert _parecido(_pixel(raiz, datos["imagenes"][0], 20.3, -88.1), "#72c0b4")  # la ANP al 50 % sobre el mar


def test_sin_capas_la_quita_de_la_imagen_y_de_la_lista(tmp_path):
    raiz = _proyecto(tmp_path / "p")
    _exportar(raiz)
    datos = _exportar(raiz, sin_capas=["Mar", "ANP federales"])
    assert datos["capas"] == [] and datos["vectores"] == [] and datos["omitidas"] == []
    assert _parecido(_pixel(raiz, datos["imagenes"][0], 21, -89), "#ffffff")
    assert not (raiz / "06_web" / "fondo" / "anp.geojson").exists()  # nada de la exportación anterior
    with pytest.raises(ValueError, match="Mra"):
        web.exportar_fondo(raiz, sin_capas=["Mra"])


def test_misma_capa_dos_veces_y_nombres_de_archivo(tmp_path):
    raiz = _proyecto(tmp_path / "p", [{"ruta": "03_capas/vector/anp.geojson", "nombre": "Otra ANP"}])
    datos = _exportar(raiz)
    assert [(v["archivo"], v["nombre"]) for v in datos["vectores"]] == [
        ("anp.geojson", "ANP federales"), ("anp_2.geojson", "Otra ANP")]


def test_errores_en_espanol(tmp_path):
    raiz = _proyecto(tmp_path / "p")
    opciones = raiz / "05_mapas" / "opciones_mapa.json"
    datos = json.loads(opciones.read_text(encoding="utf-8"))
    _geojson(raiz, "nueva", [_cuadro(-89, 20, -88, 21)])
    datos["capas"].append({"ruta": "03_capas/vector/nueva.geojson", "nombre": "Nueva"})
    opciones.write_text(json.dumps(datos), encoding="utf-8")
    with pytest.raises(ValueError, match="Nueva.*componer_mapa"):
        web.exportar_fondo(raiz)
    (raiz / "05_mapas" / "mapa.qgz").unlink()
    with pytest.raises(ValueError, match=re.escape("mapa.qgz") + ".*componer_mapa"):
        web.exportar_fondo(raiz)
    assert not (raiz / "06_web" / "fondo").exists()


def test_con_los_puntos_apagados_pide_encenderlos(tmp_path):
    raiz = tmp_path / "p"
    _proyecto(raiz)
    archivo = raiz / "05_mapas" / "opciones_mapa.json"
    archivo.write_text(json.dumps({**json.loads(archivo.read_text(encoding="utf-8")), "mostrar_puntos": False}),
                       encoding="utf-8")
    mapa.componer_mapa(raiz, exportar=False)
    with pytest.raises(ValueError, match="mostrar_puntos.*componer_mapa.*exportar_fondo"):
        web.exportar_fondo(raiz)
    assert not (raiz / "06_web").exists()
