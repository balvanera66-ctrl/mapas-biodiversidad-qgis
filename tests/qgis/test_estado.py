import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

from qgis.core import QgsLayoutPoint, QgsProject, QgsUnitTypes  # noqa: E402

from mapasbio import cambios  # noqa: E402
from mapasbio.qgis import estado, mapa  # noqa: E402
from test_mapa import _proyecto  # noqa: E402


def test_foto_detecta_leyenda_movida(tmp_path):
    raiz = _proyecto(tmp_path)
    res = mapa.componer_mapa(raiz, {"titulo": "Prueba", "puntos": raiz / "02_depuracion" / "limpio.csv"}, exportar=False)
    qp = QgsProject()
    assert qp.read(str(res["qgz"]))
    antes = estado.foto(qp, raiz)
    assert estado.guardar_foto(raiz, antes) == raiz / "05_mapas" / "estado" / "foto.json"
    assert estado.leer_foto(raiz) == antes
    assert cambios.diferencias(antes, estado.foto(qp, raiz)) == []

    leyenda = qp.layoutManager().layoutByName("Mapa").itemById("leyenda")
    leyenda.attemptMove(QgsLayoutPoint(12.0, 140.0, QgsUnitTypes.LayoutMillimeters))
    difs = cambios.diferencias(antes, estado.foto(qp, raiz))
    assert [(d["tipo"], d["clave"], d["id"]) for d in difs] == [
        ("posicion", leyenda.uuid(), "leyenda")]


def test_leer_foto_sin_archivo(tmp_path):
    assert estado.leer_foto(tmp_path) is None


def _leer(qgz):
    qp = QgsProject()
    assert qp.read(str(qgz))
    return qp


def test_foto_estable_al_guardar_y_reabrir(tmp_path):
    raiz = _proyecto(tmp_path)
    res = mapa.componer_mapa(raiz, {"titulo": "Prueba", "puntos": raiz / "02_depuracion" / "limpio.csv"})
    vivo = QgsProject()
    assert vivo.read(str(res["qgz"]))
    f1 = estado.foto(vivo, raiz)
    assert {"leyenda", "escala"} <= {e["id"] for e in f1["elementos"].values()}
    copia = tmp_path / "copia.qgz"
    assert vivo.write(str(copia))
    f2 = estado.foto(_leer(copia), raiz)
    assert cambios.diferencias(f1, f2) == []
    # a la inversa: foto de un proyecto reabierto -> guardar -> reabrir -> foto
    otra = tmp_path / "otra.qgz"
    p2 = _leer(copia)
    assert p2.write(str(otra))
    assert cambios.diferencias(estado.foto(p2, raiz), estado.foto(_leer(otra), raiz)) == []


def test_clave_capa_conserva_layername_y_omite_memoria(tmp_path):
    from qgis.core import QgsVectorFileWriter, QgsVectorLayer

    gpkg = tmp_path / "datos.gpkg"
    for nombre in ("rios", "lagos"):
        mem = QgsVectorLayer("Point?crs=EPSG:4326", nombre, "memory")
        op = QgsVectorFileWriter.SaveVectorOptions()
        op.layerName = nombre
        op.driverName = "GPKG"
        op.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteLayer if gpkg.exists()
                                   else QgsVectorFileWriter.CreateOrOverwriteFile)
        QgsVectorFileWriter.writeAsVectorFormatV3(mem, str(gpkg), QgsProject.instance().transformContext(), op)
    qp = QgsProject()
    qp.addMapLayer(QgsVectorLayer(f"{gpkg}|layername=rios", "rios", "ogr"))
    qp.addMapLayer(QgsVectorLayer(f"{gpkg}|layername=lagos", "lagos", "ogr"))
    qp.addMapLayer(QgsVectorLayer("Point?crs=EPSG:4326", "temporal", "memory"))
    assert sorted(estado.foto(qp, tmp_path)["capas"]) == ["datos.gpkg|layername=lagos",
                                                          "datos.gpkg|layername=rios"]


def _compuesto(tmp_path, **extra):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv", **extra}, exportar=False)
    return raiz, _leer(raiz / "05_mapas" / "mapa.qgz")


def test_sincronizar_sin_foto(tmp_path):
    raiz, qp = _compuesto(tmp_path)
    (raiz / estado.ARCHIVO).unlink()
    assert estado.sincronizar_cambios(raiz, qp) == []
    assert (raiz / estado.ARCHIVO).exists()


def test_sin_cambios_falsos_al_componer_y_actualizar(tmp_path):
    raiz, qp = _compuesto(tmp_path)
    assert estado.sincronizar_cambios(raiz, qp) == []
    mapa.componer_mapa(raiz, exportar=False)  # la composición ya existe: se actualiza
    assert estado.sincronizar_cambios(raiz, _leer(raiz / "05_mapas" / "mapa.qgz")) == []


def test_sincronizar_leyenda_movida(tmp_path):
    from mapasbio.mapa_opciones import leer_opciones

    raiz, qp = _compuesto(tmp_path)
    leyenda = qp.layoutManager().layoutByName("Mapa").itemById("leyenda")
    leyenda.attemptMove(QgsLayoutPoint(12.0, 140.0, QgsUnitTypes.LayoutMillimeters))
    assert estado.sincronizar_cambios(raiz, qp) == ["(MANUAL) leyenda movida a x=12.0, y=140.0"]
    assert leer_opciones(raiz)["posiciones"]["leyenda"][:2] == [12.0, 140.0]
    assert "(MANUAL) leyenda movida" in (raiz / "bitacora.md").read_text(encoding="utf-8")
    assert estado.sincronizar_cambios(raiz, qp) == []  # la foto nueva quedó guardada


def test_sincronizar_estilo_a_qml(tmp_path):
    from qgis.PyQt.QtGui import QColor

    from mapasbio.mapa_opciones import leer_opciones

    raiz, qp = _compuesto(tmp_path)
    tierra = qp.mapLayersByName("tierra")[0]
    tierra.renderer().symbol().setColor(QColor("#ff0000"))
    assert qp.write(str(raiz / "05_mapas" / "mapa.qgz"))  # el usuario guarda en QGIS
    lineas = estado.sincronizar_cambios(raiz, qp)
    assert lineas == ["(MANUAL) capa 03_capas/vector/tierra.geojson: estilo cambiado"]
    assert leer_opciones(raiz)["capas"] == [{"ruta": "03_capas/vector/tierra.geojson",
                                             "estilo": "05_mapas/estilos/tierra.qml"}]
    mapa.componer_mapa(raiz, exportar=False)
    otro = _leer(raiz / "05_mapas" / "mapa.qgz")
    assert otro.mapLayersByName("tierra")[0].renderer().symbol().color().name() == "#ff0000"


def test_cambio_no_describible_revisar_a_mano(tmp_path):
    raiz, qp = _compuesto(tmp_path)
    qp.layoutManager().layoutByName("Mapa").itemById("autor").setText("Otro autor")
    assert estado.sincronizar_cambios(raiz, qp) == [
        "(MANUAL) revisar a mano: texto de autor cambiado a «Otro autor»"]
