"""NOM-059: las dos listas, su vigencia y la búsqueda de nombres. Sin red."""
from collections import Counter
from datetime import date

import pandas as pd
import pytest

from mapasbio.nom059 import _indice, _partes, consultar, guardar_estatus, leer_lista, lista_vigente
from mapasbio.taxonomia import COLUMNAS, guardar_tabla


def test_conteos_2026():
    assert Counter(leer_lista("2026")["categoria"]) == {"Pr": 1170, "A": 943, "P": 599, "E": 47}


def test_conteos_2010():
    # modificación del DOF 2019-11-14 con la fe de erratas del 2020-03-04 (tres filas)
    lista = leer_lista("2010")
    assert Counter(lista["categoria"]) == {"Pr": 1183, "A": 912, "P": 535, "E": 48}
    cat = dict(zip(lista["nombre"], lista["categoria"]))
    assert (cat["Cupressus guadalupensis"], cat["Geonoma interrupta subsp. magnifica"],
            cat["Conocarpus erectus"]) == ("P", "A", "A")


def test_cambio_de_lista():
    assert lista_vigente(date(2027, 6, 18)) == "2010" and lista_vigente(date(2027, 6, 19)) == "2026"


@pytest.mark.parametrize("n", ["Ambystoma mexicanum", "Ambystoma mexicanum (Shaw & Nodder, 1798)", "PANTHERA ONCA",
                               "Panthera onca Linnaeus, 1758"])
def test_listadas(n):
    r = consultar([n], date(2027, 7, 1))
    assert r["categoria_hoy"] == "P" and r["coincidencia"] == "nombre"


def test_categoria_de_hoy_segun_la_fecha():
    antes = consultar(["Junco bairdi"], date(2027, 6, 18))
    despues = consultar(["Junco bairdi"], date(2027, 6, 19))
    assert (antes["categoria_2010"], antes["categoria_2026"]) == ("Pr", "A")
    assert antes["categoria_hoy"] == "Pr" and despues["categoria_hoy"] == "A"


def test_sinonimo_por_confirmar():
    r = consultar(["Ischnoglossa nivalis"], date(2026, 12, 22))
    assert r["coincidencia"] == "sinónimo por confirmar"
    assert r["categoria_2026"] and "Leptonycteris nivalis" in r["detalle"]


def test_solo_subespecie():
    r = consultar(["Ursus arctos"])
    assert r["coincidencia"] == "solo subespecie" and r["categoria_2010"] == "E"
    assert "Ursus arctos subsp. horribilis" in r["detalle"]


@pytest.mark.parametrize("n", ["Ursus arctos horribilis", "Ursus arctos subsp. horribilis",
                               "Ursus arctos horribilis Ord, 1815"])
def test_subespecie_listada_es_nombre(n):
    r = consultar([n])
    assert r["coincidencia"] == "nombre" and r["categoria_2010"] == "E"


def test_subespecie_no_listada_de_una_especie_listada():
    assert consultar(["Panthera onca veraecrucis"])["coincidencia"] == "nombre"


def test_el_nombre_gana_al_sinonimo():
    r = consultar(["Ischnoglossa nivalis", "Panthera onca"])
    assert r["coincidencia"] == "nombre" and r["categoria_2026"] == "P"


@pytest.mark.parametrize("n, lista, cat", [
    ("Lepus altamirae", "2026", "P"),  # el DOF publica "Lepus Lepus altamirae"
    ("Triglochin maritima", "2010", "A"),  # el DOF publica "Triglochin marítima"
    ("Triglochin marítima", "2010", "A"),
])
def test_erratas_del_dof_no_esconden_especies(n, lista, cat):
    r = consultar([n])
    assert r[f"categoria_{lista}"] == cat and r[f"coincidencia_{lista}"] == "nombre"


@pytest.mark.parametrize("n, fila", [  # sinónimos que el DOF publica con un signo de más, pegados o partidos
    ("Echinocereus freudenbergeri", "Echinocereus longisetus subsp. freudenbergeri"),
    ("Anota mcalli", "Phrynosoma mcallii"),
    ("Laemanctus deborrei", "Laemanctus longipes"),
])
def test_sinonimos_mal_escritos_en_el_dof_se_reconocen(n, fila):
    r = consultar([n])
    assert r["coincidencia"] == "sinónimo por confirmar" and fila in r["detalle"]


def test_dos_sinonimos_unidos_con_y_se_indexan_aparte():
    # consultar da el nombre "Dalbergia calderonii", listado; el sinónimo se ve en el índice
    assert _indice("2010")[1][("dalbergia calderonii", "molinae")][0][1] == "Dalbergia calycina"


@pytest.mark.parametrize("n", ["Caretta caretta", "Caretta caretta caretta", "Gorilla gorilla gorilla"])
def test_tautonimos_no_pierden_el_epiteto(n):
    assert _partes(n) == (" ".join(n.split()[:2]).lower(), (n.split() + [""])[2])


@pytest.mark.parametrize("n, c10, c26, comun", [
    ("Lampropeltis getula", "nombre", "sinónimo por confirmar", "sinónimo por confirmar"),
    ("Lepus californicus", "solo subespecie", "solo subespecie", "solo subespecie"),
    ("Ischnoglossa nivalis", "sinónimo por confirmar", "sinónimo por confirmar", "sinónimo por confirmar"),
    ("Panthera onca", "nombre", "nombre", "nombre"),
])
def test_certeza_por_lista_y_la_general_es_la_mas_debil(n, c10, c26, comun):
    r = consultar([n])
    assert (r["coincidencia_2010"], r["coincidencia_2026"], r["coincidencia"]) == (c10, c26, comun)


def test_no_listada():
    r = consultar(["Rhinella horribilis", "Bufo marinus"])
    assert r["categoria_hoy"] == "" and r["coincidencia"] == ""
    assert "no significa que no esté en riesgo" in r["detalle"]


@pytest.mark.parametrize("n", ["", "Ambystoma", "Ambystoma sp.", None])
def test_nombre_incompleto_no_coincide(n):
    assert consultar([n])["coincidencia"] == ""


def test_guardar_estatus_una_fila_por_aceptado_y_busca_el_original(tmp_path):
    base = {c: "" for c in COLUMNAS}
    guardar_tabla([{**base, "nombre_original": "Ambystoma mexicanum", "nombre_aceptado": "Siredon prueba"},
                   {**base, "nombre_original": "Otro nombre", "nombre_aceptado": "Siredon prueba"},
                   {**base, "nombre_original": "Panthera onca", "estado": "NO_ENCONTRADO"}], tmp_path)
    ruta = guardar_estatus(tmp_path, date(2026, 12, 22))
    assert ruta == tmp_path / "01_taxonomia" / "nom059.csv"
    df = pd.read_csv(ruta, encoding="utf-8", dtype=str).fillna("")
    assert list(df["nombre_aceptado"]) == ["Siredon prueba", "Panthera onca"]
    assert list(df["categoria_hoy"]) == ["P", "P"] and list(df["coincidencia"]) == ["nombre", "nombre"]
    assert "Otro nombre" in df["nombres_buscados"][0]
    assert list(df["coincidencia_2010"]) == list(df["coincidencia_2026"]) == ["nombre", "nombre"]


def test_el_sinonimo_de_una_lista_busca_en_la_otra():
    r = consultar(["Boa imperator"], date(2026, 12, 22))  # la de 2010 la tiene como Boa constrictor
    assert (r["categoria_2010"], r["coincidencia_2010"], r["categoria_hoy"]) == ("A", "sinónimo por confirmar", "A")
    assert r["coincidencia_2026"] == "nombre" and r["coincidencia"] == "sinónimo por confirmar"
    assert "Boa constrictor imperator" in r["detalle"] and "Boa constrictor (A)" in r["detalle"]


def test_el_sinonimo_de_2026_tambien_sirve_desde_un_nombre_de_2010():
    r = consultar(["Helianthium bolivianum"], date(2026, 12, 22))  # 2026 la escribe Helanthium
    assert r["coincidencia_2010"] == "nombre" and r["coincidencia_2026"] == "sinónimo por confirmar"
    assert r["categoria_2026"] and "Echinodorus bolivianus" in r["detalle"]


def test_lo_hallado_directo_en_las_dos_listas_no_cambia():
    r = consultar(["Junco bairdi"], date(2026, 12, 22))
    assert r["detalle"] == "2010: nombre: Junco bairdi (Pr); 2026: nombre: Junco bairdi (A)"


def test_no_hallada_se_dice_de_los_nombres_buscados():
    assert "con los nombres buscados" in consultar(["Rhinella marina"])["detalle"]
    assert "2010: no está en la lista con los nombres buscados" in consultar(["Phylloporus guzmanii"])["detalle"]


@pytest.mark.parametrize("n, lista, cat", [
    ("Ariocarpus fissuratus", "2026", "P"),  # A. bravoanus (P), además de A. kotschoubeyanus (Pr)
    ("Peromyscus gambelii", "2010", "E"),  # P. maniculatus cineritius (E), además de las subespecies A
    ("Tillandsia malzinei", "2010", "A"),  # hallada solo por una variedad de Vriesea malzinei
])
def test_por_alias_cuentan_todos_los_resultados_y_quedan_por_confirmar(n, lista, cat):
    r = consultar([n], date(2026, 12, 22))
    assert (r[f"categoria_{lista}"], r[f"coincidencia_{lista}"]) == (cat, "sinónimo por confirmar")
    assert r["coincidencia"] in ("sinónimo por confirmar", "solo subespecie")  # la otra lista manda si es más débil
