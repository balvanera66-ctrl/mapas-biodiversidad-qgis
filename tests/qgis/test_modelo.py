import hashlib
import json
import shutil

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import numpy as np  # noqa: E402
import yaml  # noqa: E402
from osgeo import gdal, osr  # noqa: E402
from qgis.core import QgsLayoutPoint, QgsProject, QgsRasterLayer, QgsRectangle, QgsUnitTypes  # noqa: E402

from mapasbio.proyecto import registrar  # noqa: E402
from mapasbio.mapa_opciones import guardar_opciones, leer_opciones  # noqa: E402
from mapasbio.qgis import mapa, modelo  # noqa: E402
from mapasbio.src import elegir_src  # noqa: E402

ESPECIE = "Rhinella horribilis"
LINEA = f"modelo de {ESPECIE}: área 03_capas/vector/tierra.geojson; variables bio01; comparado con Anura (datos 0a1b2c3d)"
CLAVE = "registro-secreto-77"


def _tif(archivo, a, nodata, oeste=-90):
    d = gdal.GetDriverByName("GTiff").Create(str(archivo), a.shape[1], a.shape[0], 1,
                                             gdal.GDT_Float32 if a.dtype == np.float32 else gdal.GDT_Byte)
    d.SetGeoTransform((oeste, 0.05, 0, 22, 0, -0.05))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    d.SetProjection(srs.ExportToWkt())
    d.GetRasterBand(1).SetNoDataValue(nodata)
    d.GetRasterBand(1).WriteRaster(0, 0, a.shape[1], a.shape[0], a.tobytes())
    d.FlushCache()


def _proyecto(raiz, aprobado=True, **cambios):
    for c in ("02_depuracion", "03_capas/vector", "05_mapas", "07_modelos/Rhinella_horribilis"):
        (raiz / c).mkdir(parents=True, exist_ok=True)
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump({
        "especies": [ESPECIE], "area": {"bbox": [-90, 20, -88, 22]}, "src": "EPSG:32616", "autor": "Ana Pérez",
        "institucion": "UNAM", "fuentes": ["GBIF"]}, allow_unicode=True), encoding="utf-8")
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        f"id_registro,especie,lat,lon\n{CLAVE},{ESPECIE},21.123456,-89.123456\n", encoding="utf-8")
    anillo = [[-89.9, 20.1], [-88.1, 20.1], [-88.1, 21.9], [-89.9, 21.9], [-89.9, 20.1]]
    (raiz / "03_capas" / "vector" / "tierra.geojson").write_text(json.dumps({
        "type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
                                                   "geometry": {"type": "Polygon", "coordinates": [anillo]}}]}),
        encoding="utf-8")
    (raiz / "03_capas" / "capas.json").write_text(json.dumps([{
        "ruta": "03_capas/vector/tierra.geojson", "crs": "EPSG:4326", "fuente": "INEGI (2016)",
        "licencia": "Libre uso MX", "fecha": "2026-12-20"}]), encoding="utf-8")
    destino = raiz / "07_modelos" / "Rhinella_horribilis"
    y, x = np.mgrid[0:40, 0:40]
    ido = (x / 39).astype("float32")
    ido[:, :2] = np.nan
    zonas = np.where((x > 25) & (y > 20), 1, 0).astype("uint8")
    zonas[:, :2] = 255
    _tif(destino / "idoneidad.tif", ido, float("nan"))
    _tif(destino / "zonas_muestreo.tif", zonas, 255)
    (destino / "modelo.json").write_text(json.dumps({
        "especie": ESPECIE, "linea": LINEA, "veredicto": "útil", "nom059": None,
        "tierra": "03_capas/vector/tierra.geojson", "fecha_grupo": "2026-12-23", "grupo": {"nombre": "Anura"},
        "area": {"bbox": [-90, 20, -88, 22]}, **cambios}, ensure_ascii=False), encoding="utf-8")
    (raiz / "bitacora.md").write_text("# Bitácora del proyecto\n\n", encoding="utf-8")
    if aprobado:
        registrar(raiz, LINEA, aprobado=True)
    return raiz, destino


def _leer(res):
    p = QgsProject()
    assert p.read(str(res["qgz"]))
    return p, p.layoutManager().layoutByName("Mapa")


def _estado(raiz):
    return {f.relative_to(raiz).as_posix(): (f.read_bytes() if f.is_file() else None, f.stat().st_mtime_ns)
            for f in sorted(raiz.rglob("*"))}


def _nodos(leyenda):
    modelo_ = leyenda.model()
    return [[(n.data(0) or "") for n in modelo_.layerLegendNodes(c)] for c in modelo_.rootGroup().findLayers()]


@pytest.fixture(scope="module")
def hecho(tmp_path_factory):
    raiz, destino = _proyecto(tmp_path_factory.mktemp("proy"))
    mapa.componer_mapa(raiz, {
        "titulo": "Registros", "puntos": "02_depuracion/limpio.csv", "color_puntos": "#c05cd6", "hemisferios": "es",
        "titulo_formato": {"tamano": 30, "alineacion": "centro"}, "leyenda": {"titulo": "Simbología", "fondo": False},
        "extension": [200000, 2200000, 420000, 2440000], "texto_registros": "Registros: GBIF (1).",
        "autor_extra": "Fondo decorativo", "quitados": ["leyenda", "norte"]})
    antes = _estado(raiz / "05_mapas")
    return raiz, destino, antes, modelo.mapas_modelo(raiz, ESPECIE)


def test_mapas_modelo(hecho):
    raiz, destino, _, res = hecho
    assert set(res) == {"idoneidad", "muestreo"}
    for cual, texto in (("idoneidad", "Idoneidad climática relativa"), ("muestreo", "Zonas para muestrear")):
        carpeta = destino / f"mapa_{cual}"
        assert res[cual]["faltantes"] == ["norte"]  # lo quitó el usuario; la leyenda no se puede quitar
        assert res[cual]["png"] == carpeta / "05_mapas" / "mapa.png"
        assert res[cual]["png"].stat().st_size and res[cual]["pdf"].stat().st_size
        assert (carpeta / "modelo.sha256").read_text(encoding="utf-8") == hashlib.sha256(
            (destino / "modelo.json").read_bytes()).hexdigest()
        p, layout = _leer(res[cual])
        assert {c.name() for c in p.mapLayers().values()} == {texto, "Límites"}
        assert [c.name() for c in layout.itemById("mapa").layers()] == ["Límites", texto]
        titulo = layout.itemById("titulo").text()
        assert f"<i>{ESPECIE}</i>" in titulo and texto in titulo and "débil" not in titulo
        fuentes = layout.itemById("fuentes").text()
        assert "CHELSA" in fuentes and "CC0" in fuentes and "Anura" in fuentes and "INEGI (2016) (Libre uso MX)" in fuentes
        assert "No es probabilidad de presencia" in fuentes and "GBIF (1)" not in fuentes
        assert "decorativo" not in layout.itemById("autor").text()
        assert layout.itemById("leyenda").title() == "Simbología" and not layout.itemById("leyenda").hasBackground()
        assert not any("anda" in str(t) or "Band" in str(t) for n in _nodos(layout.itemById("leyenda")) for t in n)
        assert all(c.crs().authid() == "EPSG:32616" for c in p.mapLayers().values())


def test_rampa_y_zonas(hecho):
    _, _, _, res = hecho
    p, _ = _leer(res["idoneidad"])
    r = p.mapLayersByName("Idoneidad climática relativa")[0].renderer()
    funcion = r.shader().rasterShaderFunction()
    assert (funcion.minimumValue(), funcion.maximumValue()) == (0, 1)
    assert funcion.sourceColorRamp().color1().name() == "#440154" and funcion.sourceColorRamp().color2().name() == "#fde725"
    p, _ = _leer(res["muestreo"])
    capa = p.mapLayersByName("Zonas para muestrear")[0]
    assert [(c.value, c.label) for c in capa.renderer().classes()] == [(1, "Idóneo y sin registros del grupo en GBIF")]
    bloque = capa.renderer().block(1, capa.extent(), 60, 60)
    alfas = {bloque.color(f, c) >> 24 for f in range(60) for c in range(60)}
    assert alfas == {0, 255}


def test_proyecto_yaml_solo_lo_que_usa_el_mapa(hecho):
    _, destino, _, _ = hecho
    for cual in ("idoneidad", "muestreo"):
        assert yaml.safe_load((destino / f"mapa_{cual}" / "proyecto.yaml").read_text(encoding="utf-8")) == {
            "src": "EPSG:32616", "autor": "Ana Pérez", "institucion": "UNAM", "fuentes": ["GBIF"]}


def test_no_toca_05_mapas(hecho):
    raiz, _, antes, _ = hecho
    assert _estado(raiz / "05_mapas") == antes


def test_sin_rastro_de_los_registros(hecho):
    _, destino, _, _ = hecho
    import zipfile
    for f in destino.rglob("*"):
        assert f.name != "registros.gpkg"
        if f.is_file():
            datos = f.read_bytes()
            if f.suffix == ".qgz":
                with zipfile.ZipFile(f) as z:
                    datos = b"".join(z.read(n) for n in z.namelist())
            assert CLAVE.encode() not in datos and b"21.123456" not in datos and b"limpio.csv" not in datos, f


def test_debil_en_el_titulo_y_sin_mapa_del_proyecto(tmp_path):
    raiz, destino = _proyecto(tmp_path, veredicto="débil")
    for r in modelo.mapas_modelo(raiz, f" {ESPECIE} ").values():
        assert r["faltantes"] == []
        _, layout = _leer(r)
        assert "(modelo débil)" in layout.itemById("titulo").text()
        e = layout.itemById("mapa").extent()
        capa = QgsRasterLayer(str(next((r["qgz"].parents[1] / "03_capas" / "raster").glob("*.tif"))))
        assert e.contains(capa.extent())
    assert not list((raiz / "05_mapas").iterdir())


@pytest.mark.parametrize("cambios, aprobado, texto", [
    ({"veredicto": "no usar"}, True, "no usar"),
    ({"veredicto": "no se modela"}, True, "no se modela"),
    ({}, False, LINEA),
    ({"nom059": "Pr"}, True, f"modelo: el mapa de {ESPECIE} se publica (NOM-059)"),
    ({"tierra": "03_capas/vector/otra.gpkg"}, True, "capas.json"),
])
def test_no_se_crea_nada(tmp_path, cambios, aprobado, texto):
    raiz, _ = _proyecto(tmp_path, aprobado, **cambios)
    antes = _estado(raiz)
    with pytest.raises(ValueError) as e:
        modelo.mapas_modelo(raiz, ESPECIE)
    assert texto in str(e.value)
    assert _estado(raiz) == antes


def test_sin_modelo_o_en_vivo(tmp_path, monkeypatch):
    raiz, destino = _proyecto(tmp_path)
    monkeypatch.setattr(modelo, "en_vivo", lambda: True)
    with pytest.raises(ValueError, match="fuera de QGIS"):
        modelo.mapas_modelo(raiz, ESPECIE)
    monkeypatch.undo()
    shutil.rmtree(destino)
    with pytest.raises(ValueError, match="modelo.ajustar"):
        modelo.mapas_modelo(raiz, ESPECIE)


def test_nom059_aprobado(tmp_path):
    raiz, _ = _proyecto(tmp_path, nom059="Pr")
    registrar(raiz, f"modelo: el mapa de {ESPECIE} se publica (NOM-059)", aprobado=True)
    assert modelo.mapas_modelo(raiz, ESPECIE)["idoneidad"]["png"].exists()


def test_repetir_conserva_lo_manual(tmp_path):
    raiz, destino = _proyecto(tmp_path)
    r = modelo.mapas_modelo(raiz, ESPECIE)["idoneidad"]
    p, layout = _leer(r)
    layout.itemById("norte").attemptMove(QgsLayoutPoint(31, 41, QgsUnitTypes.LayoutMillimeters))
    titulo = layout.itemById("titulo").text().replace("Idoneidad climática relativa", "Idoneidad relativa del clima")
    layout.itemById("titulo").setText(titulo)
    limites = p.mapLayersByName("Límites")[0]
    limites.renderer().symbol().symbolLayer(0).setStrokeWidth(0.9)
    p.write()
    del p, layout, limites

    m = json.loads((destino / "modelo.json").read_text(encoding="utf-8"))
    (destino / "modelo.json").write_text(json.dumps({**m, "veredicto": "débil"}), encoding="utf-8")
    _tif(destino / "idoneidad.tif", np.full((40, 40), 0.5, "float32"), float("nan"))
    r = modelo.mapas_modelo(raiz, ESPECIE)["idoneidad"]
    assert any("norte" in x for x in r["manuales"])
    p, layout = _leer(r)
    pos = layout.itemById("norte").positionWithUnits()
    assert (round(pos.x()), round(pos.y())) == (31, 41)
    texto = layout.itemById("titulo").text()
    assert "Idoneidad relativa del clima" in texto and texto.count("(modelo débil)") == 1
    assert p.mapLayersByName("Límites")[0].renderer().symbol().symbolLayer(0).strokeWidth() == 0.9
    capa = p.mapLayersByName("Idoneidad climática relativa")[0]
    assert capa.dataProvider().sample(capa.extent().center(), 1) == (0.5, True)  # el ráster nuevo
    assert (destino / "mapa_idoneidad" / "modelo.sha256").read_text(encoding="utf-8") == hashlib.sha256(
        (destino / "modelo.json").read_bytes()).hexdigest()

    del p, layout, capa  # en Windows un ráster abierto no se puede reemplazar

    (destino / "modelo.json").write_text(json.dumps(m), encoding="utf-8")  # vuelve a útil
    r = modelo.mapas_modelo(raiz, ESPECIE)["idoneidad"]
    p, layout = _leer(r)
    assert "débil" not in layout.itemById("titulo").text()
    assert r["manuales"] == []


def _marco(res):
    p, layout = _leer(res)
    return QgsRectangle(layout.itemById("mapa").extent())


def _datos(res):
    return QgsRasterLayer(str(next((res["qgz"].parents[1] / "03_capas" / "raster").glob("*.tif")))).extent()


def test_varias_veces_en_el_mismo_proceso(tmp_path):
    raiz, _ = _proyecto(tmp_path)
    for _ in range(3):
        assert modelo.mapas_modelo(raiz, ESPECIE)["muestreo"]["manuales"] == []


def test_opcion_mala_del_proyecto_no_se_queda(tmp_path):
    raiz, destino = _proyecto(tmp_path)
    guardar_opciones(raiz, {"titulo": "R", "hemisferios": "fr"})
    with pytest.raises(ValueError, match="hemisferios"):
        modelo.mapas_modelo(raiz, ESPECIE)
    assert not (destino / "mapa_idoneidad" / "05_mapas" / "opciones_mapa.json").exists()
    guardar_opciones(raiz, {"titulo": "R", "hemisferios": "es"})
    assert modelo.mapas_modelo(raiz, ESPECIE)["idoneidad"]["png"].exists()
    assert leer_opciones(destino / "mapa_idoneidad")["hemisferios"] == "es"


def test_lo_calculado_se_recalcula(tmp_path):
    raiz, destino = _proyecto(tmp_path)
    r = modelo.mapas_modelo(raiz, ESPECIE)["idoneidad"]
    antes = _marco(r)
    ancho = np.tile(np.linspace(0, 1, 100, dtype="float32"), (40, 1))
    _tif(destino / "idoneidad.tif", ancho, float("nan"), oeste=-93)  # el modelo se rehace con un área mayor
    cfg = yaml.safe_load((raiz / "proyecto.yaml").read_text(encoding="utf-8"))
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump({**cfg, "fuentes": ["GBIF", "UNAM"]}), encoding="utf-8")
    guardar_opciones(raiz, {"titulo": "R", "contexto": "03_capas/vector/tierra.geojson"})
    r = modelo.mapas_modelo(raiz, ESPECIE)["idoneidad"]
    assert not antes.contains(_datos(r)) and _marco(r).contains(_datos(r))
    assert r["manuales"] == []
    p, layout = _leer(r)
    assert "GBIF, UNAM." in layout.itemById("fuentes").text()
    assert [c.name() for c in layout.itemById("mapa_ubicacion").layers()] == ["contexto_tierra"]


def test_extension_movida_a_mano_se_conserva_y_avisa(tmp_path):
    raiz, destino = _proyecto(tmp_path)
    r = modelo.mapas_modelo(raiz, ESPECIE)["idoneidad"]
    p, layout = _leer(r)
    layout.itemById("mapa").zoomToExtent(QgsRectangle(250000, 2250000, 350000, 2320000))
    p.write()
    suyo = QgsRectangle(layout.itemById("mapa").extent())
    del p, layout
    r = modelo.mapas_modelo(raiz, ESPECIE)
    e = _marco(r["idoneidad"])
    assert all(abs(a - b) < 1 for a, b in ((e.xMinimum(), suyo.xMinimum()), (e.yMaximum(), suyo.yMaximum())))
    assert any("deja fuera" in x for x in r["idoneidad"]["manuales"]) and r["muestreo"]["manuales"] == []


def test_cambio_de_src_no_deja_nada_a_medias(tmp_path):
    raiz, _ = _proyecto(tmp_path)
    modelo.mapas_modelo(raiz, ESPECIE)
    cfg = yaml.safe_load((raiz / "proyecto.yaml").read_text(encoding="utf-8"))
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump({**cfg, "src": "EPSG:6372"}), encoding="utf-8")
    antes = _estado(raiz)
    with pytest.raises(ValueError, match="Cambió el SRC"):
        modelo.mapas_modelo(raiz, ESPECIE)
    assert _estado(raiz) == antes


def test_sin_src_usa_el_area_del_proyecto(tmp_path):
    raiz, destino = _proyecto(tmp_path, area={"bbox": [-118, 14, -86, 33]})
    cfg = yaml.safe_load((raiz / "proyecto.yaml").read_text(encoding="utf-8"))
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump({**cfg, "src": ""}), encoding="utf-8")
    modelo.mapas_modelo(raiz, ESPECIE)
    suyo = yaml.safe_load((destino / "mapa_idoneidad" / "proyecto.yaml").read_text(encoding="utf-8"))
    assert suyo["src"] == elegir_src(cfg["area"]["bbox"])[0] != elegir_src([-118, 14, -86, 33])[0]
