import csv
import json
import shutil
import struct
import sys
import zipfile

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import yaml  # noqa: E402
from osgeo import gdal  # noqa: E402
from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer, edit  # noqa: E402
from qgis.PyQt.QtGui import QImage  # noqa: E402

from mapasbio.mapa_opciones import guardar_opciones  # noqa: E402
from mapasbio.qgis import estado, mapa  # noqa: E402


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
    assert g.annotationFormat() == g.CustomFormat and _anotacion(g, -92, "x") == "92°W"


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


def test_sin_capas_pedidas_no_dibuja_los_originales(tmp_path):
    # el clima de CHELSA queda registrado en capas.json: se cita en el modelo, no entra en el mapa de registros
    raiz = _proyecto(tmp_path / "proy")
    original = raiz / "00_originales" / "capas" / "clima.geojson"
    original.parent.mkdir(parents=True)
    original.write_bytes((raiz / "03_capas" / "vector" / "tierra.geojson").read_bytes())
    registro = raiz / "03_capas" / "capas.json"
    capas = json.loads(registro.read_text(encoding="utf-8"))
    capas.append({"ruta": "00_originales/capas/clima.geojson", "crs": "EPSG:4326", "fuente": "CHELSA",
                  "licencia": "CC0 1.0", "fecha": "2026-12-23"})
    registro.write_text(json.dumps(capas), encoding="utf-8")
    res = mapa.componer_mapa(raiz, {"titulo": "Registros", "puntos": "02_depuracion/limpio.csv"})
    p, layout = _layout(res["qgz"])
    assert not [c for c in p.mapLayers().values() if "00_originales" in c.source()]
    assert "CHELSA" not in layout.itemById("fuentes").text()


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


def _recuadro(layout, x=150.0, y=120.0):
    from qgis.core import QgsLayoutItemShape, QgsLayoutPoint, QgsLayoutSize, QgsUnitTypes

    forma = QgsLayoutItemShape(layout)
    forma.setShapeType(QgsLayoutItemShape.Rectangle)
    layout.addLayoutItem(forma)
    forma.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutMillimeters))
    forma.attemptResize(QgsLayoutSize(20, 10, QgsUnitTypes.LayoutMillimeters))
    return forma


def _formas(layout):
    from qgis.core import QgsLayoutItemShape

    return [i for i in layout.items() if isinstance(i, QgsLayoutItemShape)]


def test_recuadro_manual_sobrevive_regeneracion(tmp_path):
    import shutil

    raiz = _proyecto(tmp_path / "proy")
    p, layout = _componer(raiz)
    _recuadro(layout)
    assert p.write(str(raiz / "05_mapas" / "mapa.qgz"))
    res = mapa.componer_mapa(raiz, exportar=False)  # copia el recuadro a elementos_manuales/
    p, layout = _layout(res["qgz"])
    assert len(_formas(layout)) == 1
    otra = _proyecto(tmp_path / "otra")
    shutil.copy(raiz / "05_mapas" / "opciones_mapa.json", otra / "05_mapas")
    shutil.copytree(raiz / "05_mapas" / "elementos_manuales", otra / "05_mapas" / "elementos_manuales")
    res = mapa.componer_mapa(otra, exportar=False)
    p, layout = _layout(res["qgz"])
    formas = _formas(layout)
    assert len(formas) == 1
    pos = formas[0].positionWithUnits()
    assert (round(pos.x(), 3), round(pos.y(), 3)) == (150.0, 120.0)


def test_xml_corrupto_no_detiene(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    carpeta = raiz / "05_mapas" / "elementos_manuales"
    carpeta.mkdir()
    (carpeta / "roto.xml").write_text("<Elementos><LayoutItem type=", encoding="utf-8")
    (carpeta / "otra_version.xml").write_text('<Elementos><LayoutItem type="99999"/></Elementos>',
                                              encoding="utf-8")
    res = mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}, exportar=False)
    assert res["qgz"].exists() and res["faltantes"] == []
    esperadas = ["(MANUAL) revisar a mano: 05_mapas/elementos_manuales/otra_version.xml",
                 "(MANUAL) revisar a mano: 05_mapas/elementos_manuales/roto.xml"]
    assert res["manuales"] == esperadas
    bitacora = (raiz / "bitacora.md").read_text(encoding="utf-8")
    assert all(e in bitacora for e in esperadas)


def _editar_opciones(raiz, **cambios):
    archivo = raiz / "05_mapas" / "opciones_mapa.json"
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    datos.update(cambios)
    archivo.write_text(json.dumps(datos), encoding="utf-8")


def test_actualizar_no_borra_elemento_manual(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    p, layout = _componer(raiz)
    _recuadro(layout)
    assert p.write(str(raiz / "05_mapas" / "mapa.qgz"))
    _editar_opciones(raiz, tamano_punto=4.0)
    res = mapa.componer_mapa(raiz, exportar=False)
    p, layout = _layout(res["qgz"])
    assert len(_formas(layout)) == 1
    puntos = p.mapLayersByName("Registros")
    assert len(puntos) == 1 and puntos[0].renderer().categories()[0].symbol().size() == 4.0
    assert mapa.verificar_layout(layout) == []


def test_cambiar_hoja_con_mapa_rechaza(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    _componer(raiz)
    _editar_opciones(raiz, tamano="carta")
    with pytest.raises(ValueError, match="A4.*carta"):
        mapa.componer_mapa(raiz, exportar=False)


def test_quitado_sigue_faltante(tmp_path):
    from mapasbio.mapa_opciones import leer_opciones

    raiz = _proyecto(tmp_path / "proy")
    p, layout = _componer(raiz)
    layout.removeLayoutItem(layout.itemById("escala"))
    assert p.write(str(raiz / "05_mapas" / "mapa.qgz"))
    res = mapa.componer_mapa(raiz, exportar=False)
    assert leer_opciones(raiz)["quitados"] == ["escala"]
    assert res["faltantes"] == ["escala"]
    p, layout = _layout(res["qgz"])
    assert layout.itemById("escala") is None


def test_capa_de_geopackage_con_layername(tmp_path):
    from qgis.core import QgsVectorFileWriter, QgsVectorLayer

    raiz = _proyecto(tmp_path / "proy")
    gpkg = raiz / "03_capas" / "vector" / "datos.gpkg"
    for nombre in ("rios", "lagos"):
        op = QgsVectorFileWriter.SaveVectorOptions()
        op.driverName, op.layerName = "GPKG", nombre
        op.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteLayer if gpkg.exists()
                                   else QgsVectorFileWriter.CreateOrOverwriteFile)
        QgsVectorFileWriter.writeAsVectorFormatV3(QgsVectorLayer("Point?crs=EPSG:4326", nombre, "memory"),
                                                  str(gpkg), QgsProject.instance().transformContext(), op)
    p, _ = _componer(raiz, capas=[{"ruta": "03_capas/vector/datos.gpkg|layername=lagos"}])
    capa = [c for c in p.mapLayers().values() if c.name() != "Registros"][0]
    assert capa.name() == "lagos" and capa.source().endswith("|layername=lagos")


def test_en_vivo_edita_el_proyecto_abierto(tmp_path, monkeypatch):
    import qgis.utils

    raiz = _proyecto(tmp_path / "proy")
    abierto = QgsProject()
    monkeypatch.setattr(qgis.utils, "iface", object(), raising=False)
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}, exportar=False)
    layout = abierto.layoutManager().layoutByName("Mapa")
    _recuadro(layout)
    with open(raiz / "02_depuracion" / "limpio.csv", "a", encoding="utf-8") as f:
        f.write("Bufo marinus,20.9,-89.1\n")
    assert abierto.write(str(raiz / "05_mapas" / "mapa.qgz"))  # save_project del protocolo (sin guardar se niega)
    mapa.componer_mapa(raiz, exportar=False)
    assert abierto.layoutManager().layoutByName("Mapa") is layout  # la misma composición, editada
    assert len(_formas(layout)) == 1
    registros = abierto.mapLayersByName("Registros")
    assert len(registros) == 1 and registros[0].featureCount() == 4
    assert layout.itemById("mapa").layers()[0] is registros[0]
    # una opción mala falla antes de soltar las capas del proyecto abierto
    _editar_opciones(raiz, capas=[{"ruta": "03_capas/vector/tierra.geojson", "estilo": "falta.qml"}])
    with pytest.raises(ValueError, match="falta.qml"):
        mapa.componer_mapa(raiz, exportar=False)
    assert abierto.mapLayersByName("Registros") == registros


def test_composicion_borrada_se_vuelve_a_armar(tmp_path):
    from mapasbio.mapa_opciones import leer_opciones

    raiz = _proyecto(tmp_path / "proy")
    p, layout = _componer(raiz)
    _recuadro(layout)
    qgz = raiz / "05_mapas" / "mapa.qgz"
    assert p.write(str(qgz))
    mapa.componer_mapa(raiz, exportar=False)  # el recuadro pasa a elementos_manuales/
    p, layout = _layout(qgz)
    p.layoutManager().removeLayout(layout)
    assert p.write(str(qgz))
    res = mapa.componer_mapa(raiz, exportar=False)
    assert res["faltantes"] == [] and not leer_opciones(raiz).get("quitados")
    assert "(MANUAL) composición 'Mapa' borrada: se vuelve a armar" in res["manuales"]
    p, layout = _layout(qgz)
    assert len(_formas(layout)) == 1
    assert len(p.mapLayersByName("Registros")) == 1


def _leyenda_renombrada(layout):
    ley = layout.itemById("leyenda")
    ley.setAutoUpdateModel(False)
    ley.model().rootGroup().children()[-1].setCustomProperty("legend/title-label", "RENOMBRADA")


def _nombres_leyenda(layout):
    return [c.customProperty("legend/title-label") for c in layout.itemById("leyenda").model().rootGroup().children()]


def test_ediciones_no_descritas_sobreviven_a_otro_cambio(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    p, layout = _componer(raiz)
    _leyenda_renombrada(layout)
    m = layout.itemById("mapa")
    grid = [g for g in m.grids().asList() if g.name() == "cuadricula"][0]
    grid.setIntervalX(0.123)
    grid.setIntervalY(0.123)
    u = layout.itemById("mapa_ubicacion")
    e = u.extent()
    e.scale(0.5)
    u.zoomToExtent(e)
    ubicacion = u.extent().toString(3)
    assert p.write(str(raiz / "05_mapas" / "mapa.qgz"))
    _editar_opciones(raiz, tamano_punto=4.0)
    res = mapa.componer_mapa(raiz, exportar=False)
    p, layout = _layout(res["qgz"])
    assert "RENOMBRADA" in _nombres_leyenda(layout)
    grid = [g for g in layout.itemById("mapa").grids().asList() if g.name() == "cuadricula"][0]
    assert grid.intervalX() == 0.123
    assert layout.itemById("mapa_ubicacion").extent().toString(3) == ubicacion
    puntos = p.mapLayersByName("Registros")[0]
    assert puntos.renderer().categories()[0].symbol().size() == 4.0
    assert not any("revisar a mano" in m for m in res["manuales"])


def test_cambiar_capas_con_leyenda_editada_avisa(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    p, layout = _componer(raiz)
    _leyenda_renombrada(layout)
    assert p.write(str(raiz / "05_mapas" / "mapa.qgz"))
    _editar_opciones(raiz, capas=[{"ruta": "03_capas/vector/tierra.geojson", "nombre": "Tierra firme"}])
    res = mapa.componer_mapa(raiz, exportar=False)
    assert "(MANUAL) revisar a mano: leyenda rehecha por cambio de capas" in res["manuales"]
    assert "(MANUAL) revisar a mano: leyenda rehecha por cambio de capas" in \
        (raiz / "bitacora.md").read_text(encoding="utf-8")
    p, layout = _layout(res["qgz"])
    assert "Tierra firme" in [c.name() for c in layout.itemById("leyenda").model().rootGroup().findLayers()]


def test_aviso_tras_varias_actualizaciones(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p, layout = _componer(raiz)
    _leyenda_renombrada(layout)
    m = layout.itemById("mapa")
    grid = [g for g in m.grids().asList() if g.name() == "cuadricula"][0]
    grid.setIntervalX(0.123)
    grid.setIntervalY(0.123)
    m.setLayers(p.mapLayersByName("Registros"))  # el mapa principal solo con los puntos
    u = layout.itemById("mapa_ubicacion")
    e = u.extent()
    e.scale(0.5)
    u.zoomToExtent(e)
    u.setLayers(p.mapLayersByName("Registros"))
    assert p.write(str(qgz))
    _editar_opciones(raiz, tamano_punto=4.0)  # cambio que no toca nada de eso
    res = mapa.componer_mapa(raiz, exportar=False)
    assert not any("revisar a mano" in m for m in res["manuales"])
    p, layout = _layout(qgz)
    assert "RENOMBRADA" in _nombres_leyenda(layout)
    assert [c.name() for c in layout.itemById("mapa").layers()] == ["Registros"]
    _editar_opciones(raiz, tamano_punto=3.0)  # otra actualización sin relación
    assert not any("revisar a mano" in m for m in mapa.componer_mapa(raiz, exportar=False)["manuales"])
    # cambio que obliga a rehacer todo: cada edición a mano pisada queda en la bitácora
    _editar_opciones(raiz, capas=[{"ruta": "03_capas/vector/tierra.geojson", "nombre": "Tierra firme"}],
                     extension=[-95.0, 15.0, -85.0, 25.0])
    res = mapa.componer_mapa(raiz, exportar=False)
    for que in ("leyenda rehecha por cambio de capas", "capas del mapa mapa", "capas del mapa mapa_ubicacion",
                "intervalo de la cuadrícula recalculado por cambio de extensión",
                "mapa de ubicación rehecho por cambio de extensión o de capas"):
        assert f"(MANUAL) revisar a mano: {que}" in res["manuales"]


def _arbol(p):
    return {n.name(): [c.name() for c in n.children()] for n in p.layerTreeRoot().children()
            if hasattr(n, "children") and n.nodeType() == 0}


def test_capas_del_mapa_en_grupo_sin_encabezado_en_leyenda(tmp_path):
    from qgis.core import QgsLegendRenderer, QgsLegendStyle, QgsLayerTree

    raiz = _proyecto(tmp_path / "proy")
    p, layout = _componer(raiz)
    assert _arbol(p) == {"05 Mapa": ["Registros", "tierra"]}
    modelo = layout.itemById("leyenda").model()
    grupos = [n for n in modelo.rootGroup().children() if QgsLayerTree.isGroup(n)]
    assert all(QgsLegendRenderer.nodeLegendStyle(g, modelo) == QgsLegendStyle.Hidden for g in grupos)
    assert [c.name() for c in modelo.rootGroup().findLayers()] == ["Registros", "tierra"]


def test_recomponer_sin_cambios_no_da_avisos_por_el_grupo(tmp_path):
    from mapasbio.qgis.estado import sincronizar_cambios

    raiz = _proyecto(tmp_path / "proy")
    _componer(raiz)
    res = mapa.componer_mapa(raiz, exportar=False)
    assert res["manuales"] == []
    p, _ = _layout(res["qgz"])
    assert sincronizar_cambios(raiz, p) == []
    assert "(MANUAL)" not in (raiz / "bitacora.md").read_text(encoding="utf-8") if (raiz / "bitacora.md").exists() else True


def test_capas_sueltas_en_la_raiz_pasan_al_grupo_sin_perder_id(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    p, _ = _componer(raiz)
    ids = {c.name(): c.id() for c in p.mapLayers().values()}
    raiz_arbol = p.layerTreeRoot()
    grupo = raiz_arbol.findGroup("05 Mapa")
    for nodo in list(grupo.children()):  # proyecto de antes: capas sueltas en la raíz
        copia = nodo.clone()
        grupo.removeChildNode(nodo)
        raiz_arbol.addChildNode(copia)
    raiz_arbol.removeChildNode(grupo)
    assert p.write(str(raiz / "05_mapas" / "mapa.qgz"))
    res = mapa.componer_mapa(raiz, exportar=False)
    p, _ = _layout(res["qgz"])
    assert _arbol(p) == {"05 Mapa": ["Registros", "tierra"]}
    assert {c.name(): c.id() for c in p.mapLayers().values()} == ids


def _raster_tif(ruta):
    from osgeo import gdal, osr

    ds = gdal.GetDriverByName("GTiff").Create(str(ruta), 10, 10, 1, gdal.GDT_Byte)
    ds.SetGeoTransform((-89.5, 0.1, 0, 21.3, 0, -0.1))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    ds.GetRasterBand(1).Fill(1)
    return ruta


def test_capas_de_trabajo_no_pasan_al_mapa_final(tmp_path, monkeypatch):
    import qgis.utils
    from qgis.core import QgsLayerTreeModel
    from mapasbio.qgis import vivo

    raiz = _proyecto(tmp_path / "proy")
    (raiz / "02_depuracion" / "marcado.csv").write_text(
        "especie,lat,lon,motivos\nA,21.0,-89.0,en_mar\nA,20.9,-89.1,fuera_del_area\nA,20.8,-89.2,\n",
        encoding="utf-8")
    abierto = QgsProject()
    abierto.setFileName(str(raiz / "05_mapas" / "mapa.qgz"))
    monkeypatch.setattr(qgis.utils, "iface", object(), raising=False)
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    marcados = vivo.cargar_marcados(abierto, raiz / "02_depuracion" / "marcado.csv")
    opciones = {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}
    mapa.componer_mapa(raiz, opciones, exportar=False)
    layout = abierto.layoutManager().layoutByName("Mapa")

    def conjuntos():
        return ([c.name() for c in layout.itemById("mapa").layers()],
                [c.name() for c in layout.itemById("mapa_ubicacion").layers()],
                [n.name() for n in layout.itemById("leyenda").model().rootGroup().findLayers()])

    antes = conjuntos()
    otra = raiz / "03_capas" / "vector" / "extra.geojson"
    otra.write_text((raiz / "03_capas" / "vector" / "tierra.geojson").read_text(encoding="utf-8"), encoding="utf-8")
    vivo.cargar_en_grupo(abierto, "capas", [(otra, "CAPA_TRABAJO")])
    vivo.cargar_en_grupo(abierto, "satelite", [(_raster_tif(raiz / "03_capas" / "sat.tif"), "SATELITE")])
    res = mapa.componer_mapa(raiz, exportar=False)
    assert res["manuales"] == []
    assert conjuntos() == antes and "CAPA_TRABAJO" not in antes[0] + antes[2]
    assert [c.name() for c in abierto.layerTreeRoot().children()] == \
        ["02 Depuración", "03 Capas", "04 Satélite", "05 Mapa"]  # en el orden de las fases
    assert "CAPA_TRABAJO" not in json.dumps(leer_opciones_de(raiz)) and "extra.geojson" not in \
        json.dumps(leer_opciones_de(raiz))
    # en el panel, la capa marcada sigue mostrando sus categorías por motivo
    modelo = QgsLayerTreeModel(abierto.layerTreeRoot())
    assert len(modelo.layerLegendNodes(abierto.layerTreeRoot().findLayer(marcados.id()))) == 3


def leer_opciones_de(raiz):
    from mapasbio.mapa_opciones import leer_opciones
    return leer_opciones(raiz)


def test_capa_agregada_en_la_raiz_se_adopta(tmp_path):
    from qgis.core import QgsVectorLayer

    raiz = _proyecto(tmp_path / "proy")
    p, _ = _componer(raiz)
    otra = raiz / "03_capas" / "vector" / "extra.geojson"
    otra.write_text((raiz / "03_capas" / "vector" / "tierra.geojson").read_text(encoding="utf-8"), encoding="utf-8")
    p.addMapLayer(QgsVectorLayer(str(otra), "extra", "ogr"))  # a mano, en la raíz
    assert p.write(str(raiz / "05_mapas" / "mapa.qgz"))
    res = mapa.componer_mapa(raiz, exportar=False)
    assert any("extra.geojson" in m for m in res["manuales"])


def test_copia_de_trabajo_de_una_capa_del_mapa_sobrevive_al_cambio_de_capas(tmp_path):
    from qgis.core import QgsSingleSymbolRenderer, QgsFillSymbol
    from mapasbio.qgis import vivo

    raiz = _proyecto(tmp_path / "proy")
    p, _ = _componer(raiz)
    tierra = raiz / "03_capas" / "vector" / "tierra.geojson"
    copia = vivo.cargar_en_grupo(p, "capas", [(tierra, "tierra (trabajo)")])[0]
    copia.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({"color": "#ff0000"})))
    assert p.write(str(raiz / "05_mapas" / "mapa.qgz"))
    _editar_opciones(raiz, capas=[{"ruta": "03_capas/vector/tierra.geojson", "nombre": "Tierra firme"}])
    res = mapa.componer_mapa(raiz, exportar=False)
    p, _ = _layout(res["qgz"])
    raiz_arbol = p.layerTreeRoot()
    trabajo = [n.layer() for n in raiz_arbol.findGroup("03 Capas").findLayers()]
    assert [c.name() for c in trabajo] == ["tierra (trabajo)"]
    assert trabajo[0].renderer().symbol().color().name() == "#ff0000"
    en_mapa = [n.layer() for n in raiz_arbol.findGroup("05 Mapa").findLayers()]
    assert [c.name() for c in en_mapa] == ["Registros", "Tierra firme"] and en_mapa[1].id() != trabajo[0].id()


ANCHA = [0.0, 1800000.0, 900000.0, 2800000.0]  # metros UTM, varios grados: intervalo entero


def _rejilla(layout):
    return [g for g in layout.itemById("mapa").grids().asList() if g.name() == "cuadricula"][0]


def _anotacion(grid, valor, eje):
    from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextScope

    ambito = QgsExpressionContextScope()
    ambito.setVariable("grid_number", valor)
    ambito.setVariable("grid_axis", eje)
    contexto = QgsExpressionContext()
    contexto.appendScope(ambito)
    expresion = QgsExpression(grid.annotationExpression())
    texto = expresion.evaluate(contexto)
    assert not expresion.hasEvalError(), expresion.evalErrorString()
    return texto


def test_sufijos_de_la_cuadricula_no_dependen_del_idioma(tmp_path):
    from qgis.core import QgsLayoutItemMapGrid

    raiz = _proyecto(tmp_path / "proy")
    _, layout = _componer(raiz, extension=ANCHA)
    grid = _rejilla(layout)
    assert grid.annotationFormat() == QgsLayoutItemMapGrid.CustomFormat
    assert [_anotacion(grid, v, e) for v, e in ((-92, "x"), (92, "x"), (21, "y"), (-21, "y"), (0, "y"), (-180, "x"))] \
        == ["92°W", "92°E", "21°N", "21°S", "0°", "180°"]


def test_cuadricula_con_minutos(tmp_path):
    _, layout = _componer(_proyecto(tmp_path / "proy"), hemisferios="es")
    grid = _rejilla(layout)
    assert grid.intervalX() < 1
    assert [_anotacion(grid, v, e) for v, e in ((-89.5, "x"), (20.25, "y"), (0, "y"))] \
        == ["89°30′O", "20°15′N", "0°0′"]


def test_cambiar_hemisferios_se_aplica_y_sin_cambio_no_se_toca(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p, layout = _componer(raiz, extension=ANCHA)
    _rejilla(layout).setAnnotationExpression("'a mano'")
    assert p.write(str(qgz))
    _editar_opciones(raiz, tamano_punto=4.0)
    p, layout = _layout(mapa.componer_mapa(raiz, exportar=False)["qgz"])
    assert _rejilla(layout).annotationExpression() == "'a mano'"
    _editar_opciones(raiz, hemisferios="es")
    res = mapa.componer_mapa(raiz, exportar=False)
    assert "(MANUAL) revisar a mano: expresión de coordenadas de la cuadrícula" in res["manuales"]
    p, layout = _layout(res["qgz"])
    assert _anotacion(_rejilla(layout), -92, "x") == "92°O"
    _editar_opciones(raiz, hemisferios="en", extension=[-92.6, 17.4, -92.4, 17.6])  # ambos a la vez, sin mano
    res = mapa.componer_mapa(raiz, exportar=False)
    assert not any("expresión de coordenadas" in m for m in res["manuales"])


def test_hemisferios_no_valido_rechaza(tmp_path):
    with pytest.raises(ValueError, match="hemisferios"):
        _componer(_proyecto(tmp_path / "proy"), hemisferios="fr")


def test_lo_que_anota_la_sincronizacion_no_se_repite(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p, layout = _componer(raiz)
    from qgis.core import QgsLayoutPoint, QgsUnitTypes

    layout.itemById("leyenda").attemptMove(QgsLayoutPoint(30, 40, QgsUnitTypes.LayoutMillimeters))
    assert p.write(str(qgz))
    _editar_opciones(raiz, tamano_punto=4.0)
    mapa.componer_mapa(raiz, exportar=False)
    bitacora = (raiz / "bitacora.md").read_text(encoding="utf-8")
    linea = [x for x in bitacora.splitlines() if "opciones del mapa cambiadas" in x][0]
    assert "tamano_punto" in linea and "posiciones" not in linea


# --- opciones de estilo (v2) ---

def test_titulo_formato(tmp_path):
    from qgis.PyQt.QtCore import Qt

    _, layout = _componer(_proyecto(tmp_path / "proy"), titulo_formato={
        "fuente": "Century Gothic", "tamano": 30, "negrita": True, "alineacion": "centro"})
    t = layout.itemById("titulo")
    f = t.textFormat()
    assert (f.font().family(), f.size(), f.font().bold()) == ("Century Gothic", 30, True)
    assert t.hAlign() == Qt.AlignHCenter


def test_marco_mapa_y_escala_fija(tmp_path):
    _, layout = _componer(_proyecto(tmp_path / "proy"), marco_mapa=False, escala_fija=2000000,
                          posiciones={"mapa": [14, 22, 200, 150]})
    m = layout.itemById("mapa")
    assert not m.frameEnabled()
    assert abs(m.scale() - 2000000) < 1


def test_barra_y_escala_numerica(tmp_path):
    from qgis.core import QgsScaleBarSettings

    _, layout = _componer(_proyecto(tmp_path / "proy"), escala_fija=2000000, escala_numerica=True,
                          barra_escala={"km_por_tramo": 20, "tramos": 3, "tramos_izquierda": 0},
                          posiciones={"escala_numerica": [14, 200, 80, 5]})
    b = layout.itemById("escala")
    assert (b.unitsPerSegment(), b.numberOfSegments(), b.numberOfSegmentsLeft()) == (20, 3, 0)
    assert b.segmentSizeMode() == QgsScaleBarSettings.SegmentSizeFixed
    e = layout.itemById("escala_numerica")
    assert e.text() == "Escala 1:2 000 000 · cada tramo = 1 cm = 20 km"
    assert e.textFormat().size() == layout.itemById("src").textFormat().size()
    pos = e.positionWithUnits()
    assert (pos.x(), pos.y()) == (14, 200)


def test_norte_imagen_en_negro(tmp_path):
    _, layout = _componer(_proyecto(tmp_path / "proy"), norte_imagen="arrows/NorthArrow_05.svg")
    n = layout.itemById("norte")
    assert n.picturePath().endswith("NorthArrow_05.svg")
    assert n.svgFillColor().name() == n.svgStrokeColor().name() == "#000000"


def test_leyenda_color_textos_y_opacidad(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    p, layout = _componer(raiz, leyenda={"titulo": "", "fondo": False}, color_puntos="#c05cd6",
                          texto_registros="Registros: GBIF (3).", autor_extra="Escala válida en A4",
                          capas=[{"ruta": "03_capas/vector/tierra.geojson", "opacidad": 0.99}])
    ley = layout.itemById("leyenda")
    assert ley.title() == "" and not ley.hasBackground()
    puntos = p.mapLayersByName("Registros")[0]
    assert {c.symbol().color().name() for c in puntos.renderer().categories()} == {"#c05cd6"}
    lineas = layout.itemById("fuentes").text().splitlines()
    assert lineas[-1] == "Registros: GBIF (3)." and sum(x.startswith("Registros:") for x in lineas) == 1
    assert layout.itemById("autor").text() == "Ana Pérez – UNAM, " + str(__import__("datetime").date.today().year) \
        + " · Escala válida en A4"
    assert [c.opacity() for c in p.mapLayers().values() if c.name() != "Registros"] == [0.99]


def test_opciones_de_estilo_al_actualizar(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p, layout = _componer(raiz, leyenda={"titulo": "", "fondo": False}, autor_extra="Extra",
                          titulo_formato={"tamano": 24})
    layout.itemById("leyenda").setTitle("A MANO")
    fmt = layout.itemById("titulo").textFormat()
    fmt.setSize(40)
    layout.itemById("titulo").setTextFormat(fmt)
    assert p.write(str(qgz))
    _editar_opciones(raiz, tamano_punto=4.0)  # sin relación: lo hecho a mano no se toca
    res = mapa.componer_mapa(raiz, exportar=False)
    assert not any("revisar a mano" in m for m in res["manuales"])
    p, layout = _layout(qgz)
    assert layout.itemById("leyenda").title() == "A MANO"
    assert layout.itemById("titulo").textFormat().size() == 40
    assert layout.itemById("autor").text().endswith(", " + str(__import__("datetime").date.today().year) + " · Extra")
    # cambiar las opciones las aplica y avisa de lo hecho a mano que pisan
    _editar_opciones(raiz, leyenda={"titulo": "Simbología", "fondo": False}, titulo_formato={"tamano": 26},
                     marco_mapa=False, escala_fija=2000000, barra_escala={"km_por_tramo": 20}, escala_numerica=True)
    res = mapa.componer_mapa(raiz, exportar=False)
    for que in ("título y fondo de la leyenda", "formato del título"):
        assert f"(MANUAL) revisar a mano: {que}" in res["manuales"]
    assert not any(q in m for m in res["manuales"] for q in ("marco del mapa", "barra de escala", "escala numérica"))
    p, layout = _layout(qgz)
    assert layout.itemById("leyenda").title() == "Simbología"
    assert layout.itemById("titulo").textFormat().size() == 26
    assert not layout.itemById("mapa").frameEnabled()
    assert abs(layout.itemById("mapa").scale() - 2000000) < 1
    assert layout.itemById("escala_numerica").text() == "Escala 1:2 000 000 · cada tramo = 1 cm = 20 km"
    # sin cambios: nada que avisar; quitar escala_numerica quita la etiqueta
    assert not any("revisar a mano" in m for m in mapa.componer_mapa(raiz, exportar=False)["manuales"])
    _editar_opciones(raiz, escala_numerica=False, marco_mapa=None)
    mapa.componer_mapa(raiz, exportar=False)
    p, layout = _layout(qgz)
    assert layout.itemById("escala_numerica") is None and layout.itemById("mapa").frameEnabled()


@pytest.mark.parametrize("extra", [
    {"titulo_formato": {"tamano": "30"}}, {"titulo_formato": {"alineacion": "arriba"}},
    {"titulo_formato": {"color": "red"}}, {"marco_mapa": "no"}, {"escala_fija": -1},
    {"barra_escala": {"km_por_tramo": 0}}, {"barra_escala": {"km_por_tramo": 10, "tramos": 2.5}},
    {"escala_numerica": True}, {"norte_imagen": "no/existe.svg"}, {"leyenda": {"titulo": 3}},
    {"leyenda": {"fondo": "no"}}, {"color_puntos": "morado claro"}, {"texto_registros": 5},
    {"autor_extra": ["x"]}, {"norte_imagen": ""}, {"norte_imagen": "arrows"}, {"capas": [{"ruta": "03_capas/vector/tierra.geojson", "opacidad": 2}]},
])
def test_opcion_de_estilo_no_valida_rechaza_sin_tocar_nada(tmp_path, extra):
    raiz = _proyecto(tmp_path / "proy")
    with pytest.raises(ValueError):
        mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv", **extra}, exportar=False)
    assert not (raiz / "05_mapas" / "opciones_mapa.json").exists()
    assert not (raiz / "05_mapas" / "mapa.qgz").exists()


def test_escala_numerica_con_coma_decimal():
    assert mapa._texto_escala(2000000, {"km_por_tramo": 10}) == "Escala 1:2 000 000 · cada tramo = 0,5 cm = 10 km"
    assert mapa._texto_escala(14000000, {"km_por_tramo": 140}) == "Escala 1:14 000 000 · cada tramo = 1 cm = 140 km"


def test_escala_fija_sobre_zoom_a_mano_avisa(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p, layout = _componer(raiz, escala_fija=2000000)
    layout.itemById("mapa").setScale(500000)
    assert p.write(str(qgz))
    res = mapa.componer_mapa(raiz, exportar=False)
    assert "(MANUAL) revisar a mano: escala fija reaplicada sobre el encuadre hecho a mano" in res["manuales"]
    _, layout = _layout(qgz)
    assert abs(layout.itemById("mapa").scale() - 2000000) < 1
    assert not any("revisar a mano" in m for m in mapa.componer_mapa(raiz, exportar=False)["manuales"])


_SIN_PUNTOS = {"titulo": "T", "mostrar_puntos": False, "extension": [200000, 2200000, 420000, 2440000]}


def test_sin_puntos(tmp_path):
    raiz = _proyecto(tmp_path)
    (raiz / "02_depuracion" / "limpio.csv").unlink()  # no se lee
    with pytest.raises(ValueError, match="'extension'"):
        mapa.componer_mapa(raiz, {"titulo": "T", "mostrar_puntos": False}, exportar=False)
    with pytest.raises(ValueError, match="mostrar_puntos"):
        mapa.componer_mapa(raiz, {**_SIN_PUNTOS, "mostrar_puntos": "no", "puntos": "x.csv"}, exportar=False)
    r = mapa.componer_mapa(raiz, _SIN_PUNTOS)
    assert r["faltantes"] == [] and r["png"].exists()
    assert not list(raiz.rglob("registros.gpkg")) and not list(raiz.rglob("puntos.csv"))
    ids = []
    for _ in range(2):  # la segunda corrida actualiza sin duplicar ni soltar capas
        p, layout = _layout(r["qgz"])
        assert [c.name() for c in p.mapLayers().values()] == ["tierra"]
        assert [c.name() for c in layout.itemById("mapa").layers()] == ["tierra"]
        ids.append(list(p.mapLayers()))
        del p, layout
        r = mapa.componer_mapa(raiz)
        assert r["manuales"] == []
    assert ids[0] == ids[1]


def _con_rastro(carpeta, textos):
    """Archivos de la carpeta (y lo que llevan dentro los .qgz) donde sale alguno de los textos."""
    hallados = set()
    for f in (f for f in carpeta.rglob("*") if f.is_file()):
        datos = [f.read_bytes()]
        if f.suffix == ".qgz":
            with zipfile.ZipFile(f) as z:
                datos = [z.read(n) for n in z.namelist()]
        if any(t.encode() in d for t in textos for d in datos):
            hallados.add(f.name)
    return hallados


def test_quitar_y_volver_a_poner_los_puntos(tmp_path):
    from mapasbio import correcciones  # aquí: con pandas cargado antes que QGIS, Python se cae al terminar pytest

    raiz = _proyecto(tmp_path)
    ids, orillas, adentro = ("reg-uno", "reg-dos", "reg-tres"), ("-89.323456", "-88.723456"), "-89.012345"
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        f"id_registro,especie,lat,lon\n{ids[0]},A b,20.812345,{orillas[0]}\n{ids[1]},A b,21.234567,{orillas[1]}\n"
        f"{ids[2]},A b,21.112233,{adentro}\n", encoding="utf-8")
    opciones = {**_SIN_PUNTOS, "puntos": "02_depuracion/limpio.csv"}
    del opciones["mostrar_puntos"]
    r = mapa.componer_mapa(raiz, opciones, exportar=False)
    p = _layout(r["qgz"])[0]  # el usuario mueve un registro
    capa = p.mapLayersByName("Registros")[0]
    fila = next(f for f in capa.getFeatures() if f["id_registro"] == ids[2])
    with edit(capa):
        capa.changeGeometry(fila.id(), QgsGeometry.fromPointXY(QgsPointXY(300000, 2300000)))
    del fila, capa, p

    guardar_opciones(raiz, {**opciones, "mostrar_puntos": False})
    with pytest.raises(ValueError, match="aprobación"):
        mapa.componer_mapa(raiz, exportar=False)
    assert (raiz / "05_mapas" / "registros.gpkg").exists()  # sin decidir no se borra nada
    correcciones.aprobar(raiz, [ids[2]], "coordenada corregida")
    r = mapa.componer_mapa(raiz, exportar=False)
    p, layout = _layout(r["qgz"])
    assert [c.name() for c in p.mapLayers().values()] == ["tierra"]
    assert [c.name() for c in layout.itemById("mapa").layers()] == ["tierra"]
    assert [c.name() for c in layout.itemById("leyenda").model().rootGroup().findLayers()] == ["tierra"]
    del p, layout
    for nombre in ("registros.gpkg", "estado/puntos.csv", "estado/capa.csv", "estado/rechazadas.csv"):
        assert not (raiz / "05_mapas" / nombre).exists()
    assert _con_rastro(raiz / "05_mapas", (*ids, adentro)) == set()
    # el respaldo del usuario se queda (guarda la extensión de la capa) y se avisa hasta que deja de traerla
    assert _con_rastro(raiz / "05_mapas", orillas) <= {"mapa_anterior.qgz"}
    estado = raiz / "05_mapas" / "estado"
    shutil.copy2(estado / "mapa_anterior.qgz", estado / "mapa_v1.qgz")
    aviso = "05_mapas/estado/{} es un respaldo que guarda el mapa con puntos: no lo compartas".format
    assert aviso("mapa_anterior.qgz") in r["manuales"]
    r = mapa.componer_mapa(raiz, exportar=False)
    assert [x for x in r["manuales"] if "respaldo" in x] == [aviso("mapa_v1.qgz")]
    (estado / "mapa_v1.qgz").unlink()
    assert mapa.componer_mapa(raiz, exportar=False)["manuales"] == []
    assert _con_rastro(raiz / "05_mapas", (*ids, adentro, *orillas)) == set()

    guardar_opciones(raiz, {**opciones, "mostrar_puntos": True})
    r = mapa.componer_mapa(raiz, exportar=False)
    assert not any("puntos" in x or "registros" in x for x in r["manuales"])
    p, layout = _layout(r["qgz"])
    for quien in (layout.itemById("mapa").layers(), layout.itemById("leyenda").model().rootGroup().findLayers()):
        assert [c.name() for c in quien] == ["Registros", "tierra"]
    lugar = {f["id_registro"]: f.geometry().asPoint() for f in p.mapLayersByName("Registros")[0].getFeatures()}
    assert set(lugar) == set(ids)
    assert abs(lugar[ids[2]].x() - 300000) < 0.1 and abs(lugar[ids[2]].y() - 2300000) < 0.1  # la corrección aprobada


def _apagar_puntos(tmp_path, con_ids=True, editar=None, despues=None):
    """Mapa con puntos, edición a mano guardada en la capa y, al final, puntos apagados: (raiz, manuales)."""
    raiz = _proyecto(tmp_path)
    if con_ids:
        (raiz / "02_depuracion" / "limpio.csv").write_text(
            "id_registro,especie,lat,lon,fecha,nota\n1,A b,20.812345,-89.323456,2020-05-01,\n"
            "2,A b,21.234567,-88.723456,,x\n", encoding="utf-8")
    opciones = {**_SIN_PUNTOS, "puntos": "02_depuracion/limpio.csv", "mostrar_puntos": True}
    r = mapa.componer_mapa(raiz, opciones, exportar=False)
    p = _layout(r["qgz"])[0]
    capa = p.mapLayersByName("Registros")[0]
    if editar:
        with edit(capa):
            editar(capa, next(capa.getFeatures()).id())
    if despues:
        despues(raiz, p, capa)
        p.write()
    del capa, p
    guardar_opciones(raiz, {**opciones, "mostrar_puntos": False})
    return raiz, mapa.componer_mapa(raiz, exportar=False)["manuales"]


def _mover(capa, fid):
    capa.changeGeometry(fid, QgsGeometry.fromPointXY(QgsPointXY(300000, 2300000)))


_EDICIONES = {
    "capa_quitada": {"editar": _mover, "despues": lambda raiz, p, capa: p.removeMapLayer(capa.id())},
    "capa_renombrada": {"editar": _mover, "despues": lambda raiz, p, capa: capa.setName("Mis puntos")},
    "sin_id": {"editar": _mover, "con_ids": False},
    "sin_foto": {"editar": _mover, "despues": lambda raiz, p, capa: (raiz / estado.ARCHIVO).unlink()},
    "atributo": {"editar": lambda capa, fid: capa.changeAttributeValue(fid, capa.fields().indexOf("especie"), "C d")},
    "sin_csv": {"despues": lambda raiz, p, capa: (p.removeMapLayer(capa.id()),
                                                  (raiz / "05_mapas/estado/puntos.csv").unlink())},
}


@pytest.mark.parametrize("caso", _EDICIONES)
def test_ediciones_sin_registrar_no_se_borran_con_los_puntos(tmp_path, caso):
    raiz, manuales = _apagar_puntos(tmp_path, **_EDICIONES[caso])
    assert (raiz / "05_mapas" / "registros.gpkg").exists()
    assert (raiz / "05_mapas" / "estado" / "puntos.csv").exists() == (caso != "sin_csv")
    assert any("05_mapas/registros.gpkg" in x and "sin registrar" in x and "no compartas" in x for x in manuales)
    antes = (raiz / "05_mapas" / "registros.gpkg").stat().st_size
    r = mapa.componer_mapa(raiz, exportar=False)  # repetir tampoco lo borra
    assert (raiz / "05_mapas" / "registros.gpkg").stat().st_size == antes
    assert any("sin registrar" in x for x in r["manuales"])


def _encender(raiz):
    guardar_opciones(raiz, {**json.loads((raiz / "05_mapas/opciones_mapa.json").read_text(encoding="utf-8")),
                            "mostrar_puntos": True})
    return mapa.componer_mapa(raiz, exportar=False)


def _lugares(gpkg):
    capa = QgsVectorLayer(str(gpkg), "x", "ogr")
    return {(round(f.geometry().asPoint().x()), round(f.geometry().asPoint().y())) for f in capa.getFeatures()}


def test_encender_los_puntos_aparta_las_ediciones_sin_registrar(tmp_path):
    raiz, _ = _apagar_puntos(tmp_path, **_EDICIONES["capa_quitada"])
    carpeta = raiz / "05_mapas"
    apartado = carpeta / "registros_por_revisar_2.gpkg"
    (carpeta / "registros_por_revisar.gpkg").write_text("de otra vez", encoding="utf-8")
    r = _encender(raiz)
    assert (300000, 2300000) in _lugares(apartado)  # la edición sigue ahí
    assert (300000, 2300000) not in _lugares(carpeta / "registros.gpkg") and len(_lugares(carpeta / "registros.gpkg")) == 2
    assert (carpeta / "registros_por_revisar.gpkg").read_text(encoding="utf-8") == "de otra vez"  # nunca se pisa
    aviso = next(x for x in r["manuales"] if "registros_por_revisar_2.gpkg" in x)
    assert "sin registrar" in aviso and "antes de borrarlo" in aviso
    assert aviso in (raiz / "bitacora.md").read_text(encoding="utf-8")
    assert not any("por_revisar" in x for x in mapa.componer_mapa(raiz, exportar=False)["manuales"])

    guardar_opciones(raiz, {**json.loads((carpeta / "opciones_mapa.json").read_text(encoding="utf-8")),
                            "mostrar_puntos": False})
    r = mapa.componer_mapa(raiz, exportar=False)
    assert not (carpeta / "registros.gpkg").exists() and apartado.exists()
    for nombre in ("registros_por_revisar.gpkg", "registros_por_revisar_2.gpkg"):
        assert any(f"05_mapas/{nombre}" in x and "no compartas" in x for x in r["manuales"])


@pytest.mark.skipif(sys.platform != "win32", reason="bloqueo de archivo de Windows")
def test_encender_los_puntos_con_la_edicion_abierta_se_detiene(tmp_path):
    raiz, _ = _apagar_puntos(tmp_path, **_EDICIONES["capa_quitada"])
    guardar_opciones(raiz, {**json.loads((raiz / "05_mapas/opciones_mapa.json").read_text(encoding="utf-8")),
                            "mostrar_puntos": True})

    def archivos():
        return {f: f.read_bytes() for f in raiz.rglob("*") if f.is_file()}

    antes = archivos()
    with open(raiz / "05_mapas" / "registros.gpkg", "rb"):
        with pytest.raises(ValueError, match="registros.gpkg.*cierra QGIS"):
            mapa.componer_mapa(raiz, exportar=False)
    assert archivos() == antes


@pytest.mark.parametrize("con_ids", [True, False])
def test_encender_los_puntos_sin_ediciones_no_aparta_nada(tmp_path, con_ids):
    raiz, _ = _apagar_puntos(tmp_path, con_ids)
    r = _encender(raiz)
    assert not list((raiz / "05_mapas").glob("*por_revisar*")) and not any("revisar" in x for x in r["manuales"])


@pytest.mark.parametrize("con_ids", [True, False])
def test_registros_sin_ediciones_se_borran_con_los_puntos(tmp_path, con_ids):
    raiz, manuales = _apagar_puntos(tmp_path, con_ids)
    assert not list((raiz / "05_mapas").glob("registros.gpkg*"))
    assert not (raiz / "05_mapas" / "estado" / "puntos.csv").exists()
    assert not any("registros.gpkg" in x for x in manuales)


def test_edicion_rechazada_no_detiene_el_borrado(tmp_path):
    from mapasbio import correcciones

    def rechazar(raiz, p, capa):
        estado.sincronizar_cambios(raiz, p)
        correcciones.rechazar(raiz, list(correcciones.leer(raiz, correcciones.PENDIENTES)["id_registro"]))

    raiz, _ = _apagar_puntos(tmp_path, editar=_mover, despues=rechazar)
    assert not (raiz / "05_mapas" / "registros.gpkg").exists()


def test_punto_agregado_y_aprobado_se_borra(tmp_path):
    from mapasbio import correcciones

    def agregar(capa, fid):
        f = QgsFeature(capa.fields())
        f["especie"] = "A b"
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(300000, 2300000)))
        assert capa.addFeature(f)

    def aprobar(raiz, p, capa):
        estado.sincronizar_cambios(raiz, p)
        correcciones.aprobar(raiz, ["manual-1"], "visto en campo")

    raiz, _ = _apagar_puntos(tmp_path, editar=agregar, despues=aprobar)
    assert not (raiz / "05_mapas" / "registros.gpkg").exists()


def test_registros_en_uso_no_se_borran_y_se_avisa(tmp_path):
    raiz = _proyecto(tmp_path)
    opciones = {**_SIN_PUNTOS, "puntos": "02_depuracion/limpio.csv", "mostrar_puntos": True}
    r = mapa.componer_mapa(raiz, opciones, exportar=False)
    p = _layout(r["qgz"])[0]
    copia = p.mapLayersByName("Registros")[0].clone()
    copia.setName("copia")
    p.addMapLayer(copia)
    p.write()
    del copia, p
    guardar_opciones(raiz, {**opciones, "mostrar_puntos": False})
    r = mapa.componer_mapa(raiz, exportar=False)
    assert (raiz / "05_mapas" / "registros.gpkg").exists()
    assert (raiz / "05_mapas" / "estado" / "puntos.csv").exists()  # hace falta para comparar cuando ya no se use
    assert any("registros.gpkg todavía tiene" in x for x in r["manuales"])
    p = _layout(r["qgz"])[0]
    p.removeMapLayer(p.mapLayersByName("copia")[0].id())
    p.write()
    del p
    mapa.componer_mapa(raiz, exportar=False)
    assert not (raiz / "05_mapas" / "registros.gpkg").exists()


def test_leyenda_de_un_raster_sin_puntos(tmp_path):
    """Se quita el nombre de la banda que va antes de la rampa; en un RGB no se quita nada."""
    raiz = _proyecto(tmp_path)
    for nombre, bandas in (("rgb.tif", 3), ("gris.tif", 1)):
        d = gdal.GetDriverByName("GTiff").Create(str(raiz / "03_capas" / nombre), 4, 4, bandas, gdal.GDT_Byte)
        d.SetGeoTransform((200000, 1000, 0, 2300000, 0, -1000))
        for b in range(bandas):
            d.GetRasterBand(b + 1).WriteRaster(0, 0, 4, 4, bytes(range(16)))
        d.FlushCache()
        del d
    r = mapa.componer_mapa(raiz, {**_SIN_PUNTOS, "capas": ["03_capas/rgb.tif", "03_capas/gris.tif"]}, exportar=False)
    _p, layout = _layout(r["qgz"])
    modelo = layout.itemById("leyenda").model()
    tipos = {n.name(): [type(x).__name__ for x in modelo.layerLegendNodes(n)] for n in modelo.rootGroup().findLayers()}
    assert len(tipos["rgb"]) == 3 and tipos["gris"] == ["QgsColorRampLegendNode"]


_CON_IDS = ("leyenda", "capas_mapa", "capas_ubicacion", "registros")  # llevan ids al azar: cambian en cada corrida


def test_por_omision_igual(tmp_path):
    escritos = []
    for nombre, extra in (("a", {}), ("b", {"mostrar_puntos": True})):  # sin capas: QGIS les da un color al azar
        raiz = _proyecto(tmp_path / nombre)
        r = mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv", "capas": [], **extra})
        aplicado = json.loads((raiz / "05_mapas" / "estado" / "aplicado.json").read_text(encoding="utf-8"))
        assert aplicado["ids"]["registros"]
        escritos.append(({k: v for k, v in aplicado["escrito"].items() if k not in _CON_IDS},
                         aplicado["extension"], aplicado["fuentes"], QImage(str(r["png"]))))  # el PNG lleva la hora: se compara la imagen
    assert escritos[0] == escritos[1]


def test_pie_cita_solo_las_fuentes_de_los_puntos_dibujados(tmp_path):
    # prueba del paso 6: con iNaturalist en el plan pero sin ningún punto suyo, el pie lo citaba
    raiz = _proyecto(tmp_path)
    cfg = yaml.safe_load((raiz / "proyecto.yaml").read_text(encoding="utf-8"))
    cfg["fuentes"] = ["GBIF", "iNaturalist"]
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        "especie,lat,lon,fuente\nBufo marinus,21.0,-89.0,GBIF\nBufo marinus,21.2,-89.3,GBIF\n", encoding="utf-8")
    res = mapa.componer_mapa(raiz, {"titulo": "Prueba", "puntos": "02_depuracion/limpio.csv"}, exportar=False)
    qp = QgsProject()
    assert qp.read(str(res["qgz"]))
    fuentes = qp.layoutManager().layoutByName("Mapa").itemById("fuentes").text()
    assert fuentes.splitlines()[-1] == "Registros: GBIF"


def test_recuadro_del_area_se_ve_en_el_mapa_de_ubicacion(resultado):
    # prueba del paso 6: en un área chica frente a todo el país el relleno rojo claro de QGIS no se veía
    qp = QgsProject()
    assert qp.read(str(resultado[1]["qgz"]))
    ubicacion = qp.layoutManager().layoutByName("Mapa").itemById("mapa_ubicacion")
    capa = ubicacion.overviews().overview(0).frameSymbol().symbolLayer(0)
    assert capa.strokeWidth() >= 0.8 and capa.strokeColor().alpha() == 255
