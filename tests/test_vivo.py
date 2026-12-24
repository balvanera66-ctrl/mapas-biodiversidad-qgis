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


def test_correr_script_en_vivo_queda_en_la_bitacora(tmp_path, monkeypatch):
    from mapasbio.qgis import vivo

    (tmp_path / "proyecto.yaml").write_text("nombre: p\n", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "07_mapa.py").write_text("pass\n", encoding="utf-8")
    correr_script(tmp_path / "scripts" / "07_mapa.py")
    assert not (tmp_path / "bitacora.md").exists()  # sin QGIS abierto no se anota
    monkeypatch.setattr(vivo, "en_vivo", lambda: True)
    monkeypatch.setattr(vivo, "_abierto", lambda: "")  # sin proyecto guardado abierto
    correr_script(tmp_path / "scripts" / "07_mapa.py")
    assert "script corrido en vivo: 07_mapa.py" in (tmp_path / "bitacora.md").read_text(encoding="utf-8")


def test_correr_script_pone_el_script_en_sys_argv(tmp_path, monkeypatch):
    import sys

    monkeypatch.setattr(sys, "argv", [])  # como en un intérprete embebido (QGIS)
    (tmp_path / "proyecto.yaml").write_text("nombre: p\n", encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    script = tmp_path / "scripts" / "25_mapa.py"
    script.write_text("import sys\nfrom pathlib import Path\n"
                      "Path(__file__).with_name('argv.txt').write_text(sys.argv[0])\n", encoding="utf-8")
    correr_script(script)
    assert (tmp_path / "scripts" / "argv.txt").read_text() == str(script.resolve())
    assert sys.argv == []  # se restaura
