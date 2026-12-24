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


def test_estilo_del_mapa_no_toma_la_copia_de_trabajo(tmp_path):
    from qgis.PyQt.QtGui import QColor

    from mapasbio.qgis import vivo

    raiz, qp = _compuesto(tmp_path)
    tierra = qp.mapLayersByName("tierra")[0]
    copia = vivo.cargar_en_grupo(qp, "capas", [(raiz / "03_capas" / "vector" / "tierra.geojson", "copia")])[0]
    copia.renderer().symbol().setColor(QColor("#ff0000"))
    tierra.renderer().symbol().setColor(QColor("#0000ff"))
    todas = {copia.id(): copia, **qp.mapLayers()}  # la copia primero: el orden de mapLayers() no es fijo
    qp.mapLayers = lambda: todas
    lineas = estado.sincronizar_cambios(raiz, qp)
    assert lineas == ["(MANUAL) capa 03_capas/vector/tierra.geojson: estilo cambiado"]
    qml = (raiz / "05_mapas" / "estilos" / "tierra.qml").read_text(encoding="utf-8")
    assert "0,0,255" in qml and "255,0,0" not in qml
    assert copia.renderer().symbol().color().name() == "#ff0000"


def test_cambio_no_describible_revisar_a_mano(tmp_path):
    raiz, qp = _compuesto(tmp_path)
    qp.layoutManager().layoutByName("Mapa").itemById("autor").setText("Otro autor")
    assert estado.sincronizar_cambios(raiz, qp) == [
        "(MANUAL) revisar a mano: texto de autor cambiado a «Otro autor»"]


def _con_ids(tmp_path):
    """Mapa compuesto con limpio.csv con id_registro; devuelve (raiz, proyecto abierto)."""
    raiz = _proyecto(tmp_path / "proy")
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,especie,lat,lon\n1,Bufo marinus,21.0,-89.0\n2,Ateles geoffroyi,20.8,-88.7\n"
        "3,Bufo marinus,21.2,-89.3\n", encoding="utf-8")
    mapa.componer_mapa(raiz, {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}, exportar=False)
    return raiz, _leer(raiz / "05_mapas" / "mapa.qgz")


def _grados(capa):
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform

    t = QgsCoordinateTransform(capa.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
    return {str(f["id_registro"]): t.transform(f.geometry().asPoint()) for f in capa.getFeatures()}


def _mover(capa, ident, lat, lon):
    """Lo que hace el usuario en QGIS: editar, mover el punto y guardar."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY

    t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), capa.crs(), QgsProject.instance())
    f = next(f for f in capa.getFeatures() if str(f["id_registro"]) == ident)
    assert capa.startEditing()
    assert capa.changeGeometry(f.id(), QgsGeometry.fromPointXY(t.transform(QgsPointXY(lon, lat))))
    assert capa.commitChanges()


def test_detecta_punto_movido(tmp_path):
    from mapasbio import correcciones

    raiz, qp = _con_ids(tmp_path)
    _mover(qp.mapLayersByName("Registros")[0], "2", 20.9, -88.6)
    assert estado.sincronizar_cambios(raiz, qp) == ["(MANUAL) cambios en registros pendientes de aprobación: 1"]
    pend = correcciones.leer(raiz, correcciones.PENDIENTES)
    assert pend[["id_registro", "accion", "lat_antes", "lon_antes", "especie"]].values.tolist() == [
        ["2", "mover", "20.8", "-88.7", "Ateles geoffroyi"]]
    assert abs(float(pend["lat"][0]) - 20.9) < 1e-7 and abs(float(pend["lon"][0]) + 88.6) < 1e-7
    with pytest.raises(ValueError, match="1 cambio en registros espera aprobación"):
        mapa.componer_mapa(raiz, exportar=False)
    # el cambio sigue en la capa mientras no se decide
    en_disco = _leer(raiz / "05_mapas" / "mapa.qgz")
    assert abs(_grados(en_disco.mapLayersByName("Registros")[0])["2"].y() - 20.9) < 1e-7


def test_aprobar_y_componer_conserva_el_punto(tmp_path):
    from mapasbio import correcciones

    raiz, qp = _con_ids(tmp_path)
    _mover(qp.mapLayersByName("Registros")[0], "2", 20.9, -88.6)
    estado.sincronizar_cambios(raiz, qp)
    assert correcciones.aprobar(raiz, ["2"], "coordenadas revisadas en el ejemplar") == 1
    mapa.componer_mapa(raiz, exportar=False)
    otro = _leer(raiz / "05_mapas" / "mapa.qgz")
    assert abs(_grados(otro.mapLayersByName("Registros")[0])["2"].y() - 20.9) < 1e-7
    assert estado.sincronizar_cambios(raiz, otro) == []
    assert correcciones.leer(raiz, correcciones.PENDIENTES).empty


def test_rechazo_restaura_punto(tmp_path):
    from mapasbio import correcciones

    raiz, qp = _con_ids(tmp_path)
    capa = qp.mapLayersByName("Registros")[0]
    _mover(capa, "2", 20.9, -88.6)
    estado.sincronizar_cambios(raiz, qp)
    assert correcciones.rechazar(raiz, ["2"]) == 1
    mapa.restaurar_registros(raiz, qp)
    assert qp.mapLayersByName("Registros")[0] is capa  # recargada en su lugar
    punto = _grados(capa)["2"]
    assert abs(punto.y() - 20.8) < 1e-7 and abs(punto.x() + 88.7) < 1e-7
    assert correcciones.leer(raiz, correcciones.MANUALES).empty
    assert estado.sincronizar_cambios(raiz, qp) == []  # la foto ya tiene los puntos restaurados


def test_punto_agregado_y_borrado(tmp_path):
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY

    from mapasbio import correcciones

    raiz, qp = _con_ids(tmp_path)
    capa = qp.mapLayersByName("Registros")[0]
    _mover(capa, "1", 21.0, -89.0)  # sin cambio real
    assert capa.startEditing()
    capa.deleteFeature(next(f.id() for f in capa.getFeatures() if str(f["id_registro"]) == "3"))
    nueva = QgsFeature(capa.fields())
    nueva.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(capa.extent().center())))
    capa.addFeature(nueva)  # sin guardar: el buffer de edición también cuenta
    estado.sincronizar_cambios(raiz, qp)
    pend = correcciones.leer(raiz, correcciones.PENDIENTES)
    assert sorted(pend[["accion", "id_registro"]].values.tolist()) == [["agregar", "manual-1"], ["borrar", "3"]]
    correcciones.rechazar(raiz, ["manual-1", "3"])
    mapa.restaurar_registros(raiz, qp)
    assert not capa.isEditable() and sorted(_grados(capa)) == ["1", "2", "3"]


def test_aprobar_y_editar_otro_punto(tmp_path):
    from mapasbio import correcciones

    raiz, qp = _con_ids(tmp_path)
    capa = qp.mapLayersByName("Registros")[0]
    assert capa.startEditing()
    capa.deleteFeature(next(f.id() for f in capa.getFeatures() if str(f["id_registro"]) == "3"))
    assert capa.commitChanges()
    estado.sincronizar_cambios(raiz, qp)
    correcciones.aprobar(raiz, ["3"], "duplicado")
    _mover(capa, "2", 20.9, -88.6)
    with pytest.raises(ValueError, match="1 cambio"):
        mapa.componer_mapa(raiz, exportar=False)
    assert correcciones.leer(raiz, correcciones.PENDIENTES)[["id_registro", "accion"]].values.tolist() == [
        ["2", "mover"]]
    correcciones.aprobar(raiz, ["2"], "ejemplar revisado")
    mapa.componer_mapa(raiz, exportar=False)
    otro = _leer(raiz / "05_mapas" / "mapa.qgz")
    puntos = _grados(otro.mapLayersByName("Registros")[0])
    assert sorted(puntos) == ["1", "2"] and abs(puntos["2"].y() - 20.9) < 1e-7
    assert estado.sincronizar_cambios(raiz, otro) == []


def test_restaurar_conserva_edicion_sin_sincronizar(tmp_path):
    from mapasbio import correcciones

    raiz, qp = _con_ids(tmp_path)
    capa = qp.mapLayersByName("Registros")[0]
    _mover(capa, "2", 20.9, -88.6)
    estado.sincronizar_cambios(raiz, qp)
    _mover(capa, "1", 21.5, -89.5)  # otra edición, aún sin sincronizar
    correcciones.rechazar(raiz, ["2"])
    mapa.restaurar_registros(raiz, qp)
    puntos = _grados(capa)
    assert abs(puntos["2"].y() - 20.8) < 1e-7 and abs(puntos["1"].y() - 21.5) < 1e-7
    assert correcciones.leer(raiz, correcciones.PENDIENTES)[["id_registro", "accion"]].values.tolist() == [
        ["1", "mover"]]
    assert estado.sincronizar_cambios(raiz, qp) == []


def test_huella_de_estilo_no_depende_del_orden_de_atributos():
    # Qt escribe los atributos en otro orden en cada proceso: la segunda corrida veía estilos "cambiados"
    assert estado._sha1_xml('<!DOCTYPE qgis><qgis a="1" b="2"><x c="3" d="4"/></qgis>') \
        == estado._sha1_xml('<!DOCTYPE qgis><qgis b="2" a="1"><x d="4" c="3"/></qgis>')


def test_cambios_en_registros_usa_el_contexto_del_proyecto_de_la_capa(tmp_path, monkeypatch):
    import pandas as pd

    from mapasbio import correcciones

    raiz, qp = _con_ids(tmp_path)
    esperado = pd.read_csv(raiz / correcciones.PUNTOS, dtype=str, keep_default_na=False)

    def global_(*a):
        raise AssertionError("usó QgsProject.instance(), no el proyecto de la capa")

    monkeypatch.setattr(QgsProject, "instance", staticmethod(global_))
    assert estado.cambios_en_registros(qp.mapLayersByName("Registros")[0], esperado).empty


def test_capa_nueva_sin_estilo_guardado_revisar_a_mano(tmp_path, monkeypatch):
    from qgis.core import QgsVectorLayer

    raiz, qp = _compuesto(tmp_path)
    otra = raiz / "03_capas" / "vector" / "extra.geojson"
    otra.write_text((raiz / "03_capas" / "vector" / "tierra.geojson").read_text(encoding="utf-8"), encoding="utf-8")
    qp.addMapLayer(QgsVectorLayer(str(otra), "extra", "ogr"))  # a mano, en la raíz
    monkeypatch.setattr(QgsVectorLayer, "saveNamedStyle", lambda self, *a, **k: ("sin permiso", False))
    assert estado.sincronizar_cambios(raiz, qp) == [
        "(MANUAL) revisar a mano: capa 03_capas/vector/extra.geojson agregada"]


def test_sincronizar_anota_la_bitacora_despues_de_la_foto(tmp_path, monkeypatch):
    # auditoría M6: si algo fallaba a mitad, quedaban líneas (MANUAL) sueltas que se repetían en la siguiente corrida
    raiz, qp = _compuesto(tmp_path)
    leyenda = qp.layoutManager().layoutByName("Mapa").itemById("leyenda")
    leyenda.attemptMove(QgsLayoutPoint(12.0, 140.0, QgsUnitTypes.LayoutMillimeters))

    def falla(*a, **k):
        raise OSError("disco lleno")

    monkeypatch.setattr(estado, "guardar_foto", falla)
    with pytest.raises(OSError):
        estado.sincronizar_cambios(raiz, qp)
    bitacora = raiz / "bitacora.md"
    assert not bitacora.exists() or "leyenda movida" not in bitacora.read_text(encoding="utf-8")
    monkeypatch.undo()
    assert estado.sincronizar_cambios(raiz, qp) == ["(MANUAL) leyenda movida a x=12.0, y=140.0"]
    assert (raiz / "bitacora.md").read_text(encoding="utf-8").count("leyenda movida") == 1
    assert not list((raiz / "05_mapas" / "estado").glob("*.tmp"))


def test_capas_previas_no_resuelve_fuentes_que_no_son_registros(tmp_path, monkeypatch):
    # revisión: Path(...).resolve() de una URI de memoria muy larga falla en Windows
    from pathlib import Path

    from qgis.core import QgsVectorLayer

    raiz, qp = _compuesto(tmp_path)
    larga = QgsVectorLayer("Point?crs=EPSG:4326" + "".join(
        f"&field=campo{i}:string" for i in range(400)), "larga", "memory")
    qp.addMapLayer(larga)
    resolver = Path.resolve

    def resolve(self, *a, **k):
        if self.name != "registros.gpkg":
            raise OSError("nombre de archivo demasiado largo")
        return resolver(self, *a, **k)

    monkeypatch.setattr(Path, "resolve", resolve)
    capas = mapa._capas_previas(qp, qp.layoutManager().layoutByName("Mapa"), raiz)
    assert larga not in capas and qp.mapLayersByName("Registros")[0] in capas


def test_huella_de_leyenda_ignora_el_nombre_en_cache_de_qgis_con_ventana(tmp_path):
    # QGIS con ventana agrega "cached_name" a cada capa del árbol de la leyenda sin que nadie edite nada
    raiz = _proyecto(tmp_path)
    res = mapa.componer_mapa(raiz, {"titulo": "Prueba", "puntos": raiz / "02_depuracion" / "limpio.csv"}, exportar=False)
    qp = _leer(res["qgz"])
    leyenda = qp.layoutManager().layoutByName("Mapa").itemById("leyenda")
    leyenda.setAutoUpdateModel(False)
    raiz_arbol = leyenda.model().rootGroup()
    antes = estado.foto(qp, raiz)["leyenda"]
    for nodo in raiz_arbol.findLayers():
        nodo.setCustomProperty("cached_name", nodo.name())
    assert estado.foto(qp, raiz)["leyenda"] == antes
    raiz_arbol.findLayers()[0].setCustomProperty("legend/title-label", "Otro texto")  # esto sí lo edita el usuario
    assert estado.foto(qp, raiz)["leyenda"] != antes
