"""NOM-059: las dos listas, su vigencia y la búsqueda de nombres. Sin red."""
from collections import Counter
from datetime import date

import pandas as pd
import pytest

from mapasbio.nom059 import consultar, guardar_estatus, leer_lista, lista_vigente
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
    assert r["categoria_2010"] == "" and r["categoria_2026"] and r["categoria_hoy"] == ""
    assert "Leptonycteris nivalis" in r["detalle"] and "2010: no está en la lista" in r["detalle"]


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
