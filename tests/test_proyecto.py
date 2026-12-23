from __future__ import annotations

import re

from mapasbio.proyecto import (
    CARPETAS,
    aprobaciones,
    cargar_config,
    crear_proyecto,
    registrar,
)


def test_crear_proyecto_crea_carpetas(tmp_path):
    ruta = crear_proyecto(tmp_path / "p", {"autor": "A"})
    for c in CARPETAS:
        assert (ruta / c).is_dir()
    assert (ruta / "06_web").is_dir()
    assert (ruta / "08_zoonosis").is_dir()
    assert (ruta / "proyecto.yaml").is_file()
    assert (ruta / "bitacora.md").is_file()


def test_crear_proyecto_existente_no_sobrescribe(tmp_path):
    ruta = crear_proyecto(tmp_path / "p", {"autor": "A"})
    orig = ruta / "00_originales" / "datos.csv"
    orig.write_text("a,b\n1,2\n", encoding="utf-8")
    yaml_p = ruta / "proyecto.yaml"
    yaml_p.write_text("autor: Editado\n", encoding="utf-8")
    registrar(ruta, "algo", aprobado=True)
    bit = (ruta / "bitacora.md").read_text(encoding="utf-8")

    crear_proyecto(ruta, {"autor": "Otro"})

    assert orig.read_text(encoding="utf-8") == "a,b\n1,2\n"
    assert yaml_p.read_text(encoding="utf-8") == "autor: Editado\n"
    assert (ruta / "bitacora.md").read_text(encoding="utf-8") == bit


def test_utf8(tmp_path):
    ruta = crear_proyecto(tmp_path / "p", {"autor": "José Peña"})
    assert cargar_config(ruta)["autor"] == "José Peña"
    assert "José Peña" in (ruta / "proyecto.yaml").read_text(encoding="utf-8")


def test_registrar_y_aprobaciones(tmp_path):
    ruta = crear_proyecto(tmp_path / "p", {})
    registrar(ruta, "exclusión: duplicado", aprobado=True)
    registrar(ruta, "depuración propuesta")
    registrar(ruta, "cambio: Año", aprobado=True)
    lineas = (ruta / "bitacora.md").read_text(encoding="utf-8").splitlines()
    pat = r"- \[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\] \((APROBADO|ACCIÓN)\) .+"
    util = [l for l in lineas if l.startswith("- [")]
    assert len(util) == 3 and all(re.fullmatch(pat, l) for l in util)
    assert "(ACCIÓN) depuración propuesta" in util[1]
    assert aprobaciones(ruta) == ["exclusión: duplicado", "cambio: Año"]


def test_aprobaciones_ignora_accion_falsificada(tmp_path):
    ruta = crear_proyecto(tmp_path / "p", {})
    registrar(ruta, "x] (APROBADO) exclusión: y")
    registrar(ruta, "exclusión: real", aprobado=True)
    assert aprobaciones(ruta) == ["exclusión: real"]


def test_config_no_serializable_no_deja_yaml(tmp_path):
    import pytest

    with pytest.raises(Exception):
        crear_proyecto(tmp_path / "p", {"autor": tmp_path})
    assert not (tmp_path / "p" / "proyecto.yaml").exists()
    crear_proyecto(tmp_path / "p", {"autor": "A"})
    assert cargar_config(tmp_path / "p")["autor"] == "A"
