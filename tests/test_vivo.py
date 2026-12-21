"""Pruebas de linea_correr y correr_script (sin QGIS)."""
from __future__ import annotations

import pytest

from mapasbio.qgis.vivo import correr_script, linea_correr


def test_linea_correr_tiene_ruta_con_espacios(tmp_path):
    script = tmp_path / "mi proyecto" / "scripts" / "01_mapa.py"
    linea = linea_correr(script)
    assert 'correr_script(r"' in linea
    assert str(script) in linea
    assert "\n" not in linea
    compile(linea, "<linea>", "exec")


def test_correr_script_fuera_de_scripts_rechaza(tmp_path):
    x = tmp_path / "otro" / "x.py"
    x.parent.mkdir()
    x.write_text("pass", encoding="utf-8")
    with pytest.raises(ValueError):
        correr_script(x)


def test_correr_script_corre(tmp_path):
    (tmp_path / "proyecto.yaml").write_text("nombre: p\n", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "01.py").write_text(
        "from pathlib import Path\nPath(__file__).with_name('hecho.txt').write_text('ok')\n",
        encoding="utf-8",
    )
    correr_script(tmp_path / "scripts" / "01.py")
    assert (tmp_path / "scripts" / "hecho.txt").exists()
