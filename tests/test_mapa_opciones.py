import pytest

from mapasbio import mapa_opciones


def test_leer_opciones_sin_archivo(tmp_path):
    assert mapa_opciones.leer_opciones(tmp_path) == {}


def test_guardar_y_leer_utf8(tmp_path):
    ruta = mapa_opciones.guardar_opciones(tmp_path, {"titulo": "Península"})
    assert ruta == tmp_path / mapa_opciones.ARCHIVO
    assert "Península" in ruta.read_text(encoding="utf-8")
    assert mapa_opciones.leer_opciones(tmp_path) == {"titulo": "Península"}
    assert not list((tmp_path / "05_mapas").glob("*.tmp"))


def test_leer_opciones_no_objeto(tmp_path):
    (tmp_path / "05_mapas").mkdir()
    (tmp_path / mapa_opciones.ARCHIVO).write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        mapa_opciones.leer_opciones(tmp_path)


def test_huella_fondo_cambia_con_cualquiera_de_los_dos(tmp_path):
    mapa_opciones.guardar_opciones(tmp_path, {"titulo": "A"})
    qgz = tmp_path / "05_mapas" / "mapa.qgz"
    qgz.write_bytes(b"uno")
    primera = mapa_opciones.huella_fondo(tmp_path)
    assert len(primera) == 64 and primera == mapa_opciones.huella_fondo(tmp_path)
    qgz.write_bytes(b"dos")
    segunda = mapa_opciones.huella_fondo(tmp_path)
    mapa_opciones.guardar_opciones(tmp_path, {"titulo": "B"})
    assert len({primera, segunda, mapa_opciones.huella_fondo(tmp_path)}) == 3
