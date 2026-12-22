import json

from mapasbio.capas_registro import registrar_capa
from mapasbio.src import elegir_src


def test_src_area_chica():
    codigo, razon = elegir_src([-89.5, 20.5, -88.5, 21.3])
    assert codigo == "EPSG:32616"
    assert "16" in razon


def test_src_area_chica_sur():
    assert elegir_src([-70.5, -33.6, -70.0, -33.2])[0] == "EPSG:32719"


def test_src_cruza_zonas():
    codigo, _ = elegir_src([-118.6, 14.3, -86.5, 32.8])
    assert codigo == "EPSG:6372"


def test_src_zona_chica_que_cruza_borde_utm_en_mexico():
    # -96 es el borde entre las zonas 14 y 15
    assert elegir_src([-96.5, 17.0, -95.5, 18.0])[0] == "EPSG:6372"


def test_src_fuera_mexico_pide_confirmar():
    codigo, razon = elegir_src([-100.0, 30.0, -80.0, 40.0])
    assert codigo == "EPSG:4326"
    assert "confirm" in razon.lower()


def test_src_cruza_ecuador_no_usa_utm():
    codigo, _ = elegir_src([-78.5, -0.5, -78.0, 0.5])
    assert codigo == "EPSG:4326"


def test_registrar_capa(tmp_path):
    capa = tmp_path / "03_capas" / "vector" / "tierra.gpkg"
    registrar_capa(tmp_path, capa, "EPSG:6372", "INEGI", "Libre uso")
    registrar_capa(tmp_path, tmp_path / "03_capas" / "vector" / "mar.gpkg", "EPSG:4326", "Natural Earth",
                   "Dominio público")
    texto = (tmp_path / "03_capas" / "capas.json").read_text(encoding="utf-8")
    datos = json.loads(texto)
    assert len(datos) == 2
    assert datos[0]["ruta"] == "03_capas/vector/tierra.gpkg"
    assert datos[0]["crs"] == "EPSG:6372"
    assert set(datos[0]) == {"ruta", "crs", "fuente", "licencia", "fecha"}
    assert "Dominio público" in texto  # ensure_ascii=False


def test_registrar_capa_misma_ruta_reemplaza(tmp_path):
    capa = tmp_path / "03_capas" / "vector" / "tierra.gpkg"
    registrar_capa(tmp_path, capa, "EPSG:6372", "INEGI", "Libre uso")
    registrar_capa(tmp_path, tmp_path / "03_capas" / "otra.gpkg", "EPSG:6372", "INEGI", "Libre uso")
    registrar_capa(tmp_path, capa, "EPSG:32616", "INEGI", "Libre uso")  # cambio de SRC: misma ruta
    datos = json.loads((tmp_path / "03_capas" / "capas.json").read_text(encoding="utf-8"))
    assert [(d["ruta"], d["crs"]) for d in datos] == [("03_capas/vector/tierra.gpkg", "EPSG:32616"),
                                                    ("03_capas/otra.gpkg", "EPSG:6372")]


def test_src_no_afirma_que_el_area_esta_en_mexico():
    # auditoría M9: la prueba es un rectángulo; una caja de Belice o Guatemala también cabe en él
    _, razon = elegir_src([-92.3, 13.7, -88.2, 17.9])  # Guatemala, cruza las zonas 15 y 16
    assert "está en México" not in razon and "rectángulo" in razon
    _, razon = elegir_src([-100.0, 30.0, -80.0, 40.0])
    assert "fuera de México" not in razon and "rectángulo" in razon
