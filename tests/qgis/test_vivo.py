"""Pruebas del modo en vivo con QGIS."""
from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

import qgis.utils  # noqa: E402
from qgis.core import QgsApplication, QgsProject  # noqa: E402

from mapasbio.qgis import correr, vivo  # noqa: E402


@pytest.fixture
def con_ventana(monkeypatch):
    monkeypatch.setattr(qgis.utils, "iface", object(), raising=False)


def test_en_vivo_falso_sin_ventana():
    assert vivo.en_vivo() is False


def test_proyecto_destino_otro_abierto_rechaza(con_ventana, monkeypatch, tmp_path):
    abierto = QgsProject()
    abierto.setFileName(str(tmp_path / "otro.qgz"))
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    with pytest.raises(ValueError, match="otro.qgz"):
        vivo.proyecto_destino(tmp_path / "mio.qgz")


def test_proyecto_destino_sucio_rechaza(con_ventana, monkeypatch, tmp_path):
    abierto = QgsProject()
    abierto.setDirty(True)
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    with pytest.raises(ValueError):
        vivo.proyecto_destino(tmp_path / "mio.qgz")


def test_proyecto_destino_vacio_se_guarda_en_qgz(con_ventana, monkeypatch, tmp_path):
    abierto = QgsProject()
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    qgz = tmp_path / "mio.qgz"
    assert vivo.proyecto_destino(qgz) is abierto
    assert qgz.exists()


def test_proyecto_destino_sin_ventana_es_nuevo(tmp_path):
    p = vivo.proyecto_destino(tmp_path / "mio.qgz")
    assert p is not QgsProject.instance()


def test_proyecto_destino_corrupto_sin_ventana_falla(tmp_path):
    qgz = tmp_path / "mapa.qgz"
    qgz.write_bytes(b"\x00\x01basura\xff" * 50)
    antes = qgz.read_bytes()
    with pytest.raises(RuntimeError, match="mapa.qgz"):
        vivo.proyecto_destino(qgz)
    assert qgz.read_bytes() == antes


def test_proyecto_destino_corrupto_en_vivo_falla(con_ventana, monkeypatch, tmp_path):
    abierto = QgsProject()
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    qgz = tmp_path / "mapa.qgz"
    qgz.write_bytes(b"basura" * 50)
    with pytest.raises(RuntimeError, match="mapa.qgz"):
        vivo.proyecto_destino(qgz)


def test_proyecto_destino_mismo_archivo_devuelve_instancia(con_ventana, monkeypatch, tmp_path):
    abierto = QgsProject()
    abierto.setFileName(str(tmp_path / "mapa.qgz"))
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    assert vivo.proyecto_destino(tmp_path / "mapa.qgz") is abierto


def test_proyecto_destino_ruta_relativa_y_mayusculas(con_ventana, monkeypatch, tmp_path):
    abierto = QgsProject()
    abierto.setFileName(str(tmp_path / "Mapa.qgz"))
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    monkeypatch.chdir(tmp_path)
    assert vivo.proyecto_destino(Path("mapa.qgz").with_name("MAPA.QGZ")) is abierto


def test_iniciar_qgis_en_vivo_reusa_instancia(con_ventana):
    antes = QgsApplication.instance()
    app = correr.iniciar_qgis()
    assert app is antes
    correr.cerrar_qgis(app)  # en vivo no cierra: la sesión sigue funcionando
    assert QgsApplication.instance() is antes


def _geojson(ruta: Path) -> Path:
    ruta.write_text(
        '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},'
        '"geometry":{"type":"Point","coordinates":[-89,21]}}]}', encoding="utf-8")
    return ruta


def test_cargar_dos_veces_no_duplica(tmp_path):
    qp = QgsProject()
    ruta = _geojson(tmp_path / "a.geojson")
    vivo.cargar_en_grupo(qp, "capas", [(ruta, "Capa A")])
    nuevas = vivo.cargar_en_grupo(qp, "capas", [(ruta, "Capa A bis")])
    grupo = qp.layerTreeRoot().findGroup("03 Capas")
    assert [n.layer().name() for n in grupo.findLayers()] == ["Capa A bis"]
    assert len(qp.mapLayers()) == 1 and nuevas[0].name() == "Capa A bis"


def test_fase_invalida(tmp_path):
    with pytest.raises(ValueError, match="rara"):
        vivo.cargar_en_grupo(QgsProject(), "rara", [(_geojson(tmp_path / "a.geojson"), "A")])


def test_marcados_por_motivo(tmp_path):
    csv = tmp_path / "marcado.csv"
    csv.write_text("especie,lat,lon,motivos\nA,21.0,-89.0,en_mar\nA,20.9,-89.1,fuera_del_area\n"
                   "A,20.8,-89.2,\nA,20.7,-89.3,\n", encoding="utf-8")
    qp = QgsProject()
    capa = vivo.cargar_marcados(qp, csv)
    assert sorted(c.label() for c in capa.renderer().categories()) == ["conservado", "en_mar", "fuera_del_area"]
    assert capa.featureCount() == 4
    assert qp.layerTreeRoot().findGroup("02 Depuración").findLayer(capa.id()) is not None
    vivo.cargar_marcados(qp, csv)  # otra vez: se reemplaza
    assert len(qp.mapLayersByName("Registros marcados")) == 1


class _Lienzo:
    def __init__(self):
        self.extensiones = []

    def mapSettings(self):
        class _Ajustes:
            def layerExtentToOutputExtent(self, capa, extension):
                return extension
        return _Ajustes()

    def setExtent(self, extension):
        self.extensiones.append(extension)

    def refresh(self):
        pass


def test_proyecto_destino_al_leer_en_vivo_acerca_a_los_registros(monkeypatch, tmp_path):
    from qgis.core import QgsVectorLayer

    puntos = tmp_path / "puntos.geojson"
    puntos.write_text('{"type":"FeatureCollection","features":['
                      '{"type":"Feature","properties":{},"geometry":{"type":"Point","coordinates":[-89,21]}},'
                      '{"type":"Feature","properties":{},"geometry":{"type":"Point","coordinates":[-88,20]}}]}',
                      encoding="utf-8")
    guardado = QgsProject()
    guardado.addMapLayer(QgsVectorLayer(str(puntos), "Registros", "ogr"))
    assert guardado.write(str(tmp_path / "mapa.qgz"))

    lienzo, abierto = _Lienzo(), QgsProject()
    monkeypatch.setattr(qgis.utils, "iface", type("Iface", (), {"mapCanvas": lambda self: lienzo})(),
                        raising=False)
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    vivo.proyecto_destino(tmp_path / "mapa.qgz")
    assert len(lienzo.extensiones) == 1
    e = lienzo.extensiones[0]
    assert (e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()) == (-89, 20, -88, 21)
    vivo.proyecto_destino(tmp_path / "mapa.qgz")  # ya abierto: no se le mueve la vista al usuario
    assert len(lienzo.extensiones) == 1
    abierto.clear()  # sin esto, al recolectar los proyectos al final de la suite QGIS truena
    guardado.clear()


def _estudio(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "proyecto.yaml").write_text("especies: []\n", encoding="utf-8")
    script = tmp_path / "scripts" / "01_marca.py"
    script.write_text("from pathlib import Path\n(Path(__file__).parent / 'corrio.txt').write_text('si')\n",
                      encoding="utf-8")
    return script


@pytest.mark.parametrize("abierto, corre", [("otro.qgz", False), ("05_mapas/mapa.qgz", True), ("", True)])
def test_correr_script_en_vivo_no_corre_con_otro_proyecto_abierto(con_ventana, monkeypatch, tmp_path, abierto, corre):
    # prueba del paso 6: un script de capas con QgsProject.instance() habría cargado en el proyecto de otro estudio
    script = _estudio(tmp_path)
    qp = QgsProject()
    qp.setFileName(str(tmp_path / abierto) if abierto else "")
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: qp))
    if corre:
        vivo.correr_script(script)
    else:
        with pytest.raises(ValueError, match="otro.qgz"):
            vivo.correr_script(script)
    assert (script.parent / "corrio.txt").exists() is corre
