"""Pruebas del modo en vivo con QGIS."""
from __future__ import annotations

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


def test_iniciar_qgis_en_vivo_reusa_instancia(con_ventana):
    app = correr.iniciar_qgis()
    assert app is QgsApplication.instance()
    correr.cerrar_qgis(app)  # en vivo no cierra: la sesión sigue funcionando
    assert QgsApplication.instance() is app
