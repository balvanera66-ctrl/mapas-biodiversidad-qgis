import json
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent


def _json(ruta):
    return json.loads((RAIZ / ruta).read_text(encoding="utf-8"))


def test_plugin_json_valido():
    plugin = _json(".claude-plugin/plugin.json")
    assert plugin["name"] == "mapas-biodiversidad-qgis"
    assert plugin["license"] == "MIT"
    mercado = _json(".claude-plugin/marketplace.json")
    assert len(mercado["plugins"]) == 1
    assert mercado["plugins"][0]["name"] == plugin["name"]
    assert mercado["plugins"][0]["source"] == "./"


@pytest.mark.qgis
def test_marcador_qgis_se_omite_sin_qgis(qgis_disponible):
    assert qgis_disponible
