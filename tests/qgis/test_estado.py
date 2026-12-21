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
