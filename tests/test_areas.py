import numpy as np
import pandas as pd
import pytest

from mapasbio.areas import aoo_km2, calcular_areas, eoo_km2, guardar_areas
from mapasbio.descarga import descargar_gbif


def _areas(puntos, oculta=None):
    """Tabla de una especie a partir de pares (lat, lon)."""
    df = pd.DataFrame(puntos, columns=["lat", "lon"]).assign(especie="Rhinella marina")
    if oculta is not None:
        df["coord_oculta"] = oculta
    return calcular_areas(df)


def test_aoo_cuenta_celdas_y_minimiza_el_origen():
    assert aoo_km2(np.array([0.0]), np.array([0.0])) == 4
    assert aoo_km2(np.array([1900.0, 2100.0]), np.array([500.0, 500.0])) == 4   # una celda con otro origen
    assert aoo_km2(np.array([0.0, 10000.0]), np.array([0.0, 0.0])) == 8


def test_eoo_cuadrado_y_alineados():
    x, y = np.array([0, 10000, 10000, 0, 5000.0]), np.array([0, 0, 10000, 10000, 5000.0])
    assert eoo_km2(x, y) == pytest.approx(100)
    assert eoo_km2(np.array([0, 1, 2.0]), np.array([0, 1, 2.0])) == 0
    assert eoo_km2(np.array([0, 10000.0]), np.array([0, 0.0])) == 0


def test_area_real_en_grados():
    # rectángulo de 1° x 1° junto al ecuador: ~12 309 km² en el elipsoide WGS84
    assert _areas([(0, 0), (0, 1), (1, 1), (1, 0)]).eoo_km2[0] == pytest.approx(12309, rel=0.005)


def test_area_a_caballo_del_antimeridiano():
    assert _areas([(0, 179.5), (0, -179.5), (1, -179.5), (1, 179.5)]).eoo_km2[0] == pytest.approx(12309, rel=0.005)


def test_un_registro_iguala_eoo_a_aoo():
    f = _areas([(20, -90)]).iloc[0]
    assert (f.aoo_km2, f.eoo_km2, f.eoo_igualada) == (4, 4, True)


def test_cuenta_coordenadas_distintas():
    f = _areas([(20, -90), (20, -90), (21, -90), ("", -90), ("NA", "NA"), (95, -90)]).iloc[0]
    assert (f.registros, f.coordenadas_distintas, f.aoo_km2) == (3, 2, 8)


def test_ocultos_no_cuentan_para_aoo():
    f = _areas([(20, -90), (21, -90), (21, -89)], oculta=[False, False, True]).iloc[0]
    assert f.aoo_km2 == 8 and f.ocultos == 1 and f.eoo_km2 > 1000


def test_la_copia_de_un_oculto_y_el_texto_de_csv_tambien_cuentan_como_ocultos():
    df = pd.DataFrame({"especie": "a", "lat": ["20", "21", "22"], "lon": ["-90"] * 3,
                       "coord_oculta": ["True", "", "False"], "marca_coord_oculta": ["", "1", None]})
    f = calcular_areas(df).iloc[0]
    assert (f.ocultos, f.aoo_km2) == (2, 4)


def test_todos_ocultos_deja_aoo_vacia():
    f = _areas([(20, -90)], oculta=[True]).iloc[0]
    assert pd.isna(f.aoo_km2)
    assert (f.eoo_km2, f.eoo_igualada) == (0, False)


def test_una_fila_por_especie_sin_las_que_no_tienen_coordenadas():
    df = pd.DataFrame({"especie": ["b", "a", "c", ""], "lat": ["20", "21", "", "20"], "lon": ["-90"] * 4})
    assert list(calcular_areas(df).especie) == ["a", "b"]


def _proyecto(tmp_path, limpio):
    (tmp_path / "02_depuracion").mkdir()
    (tmp_path / "02_depuracion" / "limpio.csv").write_text(limpio, encoding="utf-8")
    return tmp_path


def test_guardar_aplica_las_correcciones_y_no_da_categorias(tmp_path):
    p = _proyecto(tmp_path, "id_registro,especie,lat,lon\n1,Rhinella marina,20,-90\n2,Rhinella marina,21,-89\n")
    (p / "02_depuracion" / "correcciones_manuales.csv").write_text(
        "id_registro,accion,lat_antes,lon_antes,lat,lon,especie,motivo,fecha\n"
        "2,borrar,21,-89,,,,error,2026-12-22\n", encoding="utf-8")
    destino = guardar_areas(p)
    assert destino == p / "informes" / "areas_uicn.csv"
    t = pd.read_csv(destino, encoding="utf-8", dtype=str)
    assert list(t.columns) == ["especie", "registros", "coordenadas_distintas", "ocultos", "aoo_km2", "eoo_km2", "eoo_igualada"]
    assert (t.registros[0], t.aoo_km2[0]) == ("1", "4")
    assert not set(t.to_numpy().ravel()) & {"CR", "EN", "VU"}


def test_guardar_sin_limpio_da_error_claro(tmp_path):
    with pytest.raises(FileNotFoundError, match="Falta 02_depuracion/limpio.csv"):
        guardar_areas(tmp_path)


def test_un_oculto_de_gbif_llega_a_calcular_areas():
    registros = [{"gbifID": i, "species": "X y", "decimalLatitude": 20 + i, "decimalLongitude": -90}
                 for i in (0, 1)]
    registros[1]["informationWithheld"] = "Coordinate uncertainty increased to 30615m to protect threatened taxon"

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"results": registros, "endOfRecords": True}

    df = descargar_gbif("X y", [-91, 19, -89, 22], obtener=lambda *a, **k: Resp())
    f = calcular_areas(df).iloc[0]
    assert (f.registros, f.ocultos, f.aoo_km2) == (2, 1, 4)
