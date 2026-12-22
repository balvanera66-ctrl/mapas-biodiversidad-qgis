import pandas as pd

from mapasbio.descarga import INAT_EN_GBIF
from mapasbio.sospechosas import DATOS, descargar_instituciones, marcar_sospechosas

_capitales = pd.read_csv(DATOS / "capitales.csv", encoding="utf-8")
_m = _capitales[(_capitales.nombre == "Mérida") & (_capitales.pais == "Mexico")].iloc[0]
MERIDA = (float(_m.lat), float(_m.lon))


def _df(**cambios):
    fila = {"id_registro": "1", "especie": "X y", "lat": 20.0, "lon": -95.0, "fuente": "GBIF",
            "datasetKey": "k1", "url_origen": None, "distanceFromCentroidInMeters": None, "motivos": ""}
    return pd.DataFrame([{**fila, **cambios}])


class Resp:
    def __init__(self, datos):
        self.datos = datos

    def raise_for_status(self):
        pass

    def json(self):
        return self.datos


def test_museo_en_capital_se_marca_y_observacion_no():
    df = pd.concat([_df(lat=MERIDA[0], lon=MERIDA[1]),
                    _df(lat=MERIDA[0], lon=MERIDA[1], fuente="iNaturalist"),
                    _df(lat=MERIDA[0], lon=MERIDA[1], datasetKey=INAT_EN_GBIF),
                    _df(lat=MERIDA[0], lon=MERIDA[1], fuente="SNIB-CONABIO",
                        url_origen="https://www.inaturalist.org/observations/1"),
                    _df(lat=MERIDA[0], lon=MERIDA[1], fuente="SNIB-CONABIO",
                        url_origen="https://www.naturalista.mx/observations/2")], ignore_index=True)
    out = marcar_sospechosas(df)
    assert list(out["marca_cerca_de_capital"]) == [True, False, False, False, False]
    assert out["motivos"][0] == "cerca_de_capital"
    assert out["referencia_cercana"][0] == "Mérida (capital), 0 m" and out["referencia_cercana"][1] == ""


def test_centroide_por_tabla_y_por_campo_de_gbif():
    # lejos de toda referencia, pero GBIF dice que está a 500 m de un centroide; 1500 m no se marca
    df = pd.concat([_df(distanceFromCentroidInMeters=500), _df(distanceFromCentroidInMeters="1500")],
                   ignore_index=True)
    out = marcar_sospechosas(df)
    assert list(out["marca_cerca_de_centroide"]) == [True, False]
    assert out["referencia_cercana"][0] == "centroide según GBIF, 500 m"
    c = pd.read_csv(DATOS / "centroides.csv", encoding="utf-8")
    y = c[(c.nombre == "Yucatán") & (c.pais == "Mexico")].iloc[0]
    out = marcar_sospechosas(_df(lat=y.lat + 0.003, lon=y.lon))  # ~334 m
    assert out["referencia_cercana"][0] == "Yucatán (centroide de estado), 334 m"


def test_institucion_a_100_m():
    inst = pd.DataFrame({"nombre": ["Museo"], "lat": [20.0], "lon": [-95.0]})
    df = pd.concat([_df(lat=20.0005, lon=-95.0), _df(lat=20.002, lon=-95.0)], ignore_index=True)  # 56 y 222 m
    out = marcar_sospechosas(df, inst)
    assert list(out["marca_cerca_de_institucion"]) == [True, False]
    assert out["referencia_cercana"][0] == "Museo (institución), 56 m"


def test_sin_instituciones_no_evaluado():
    out = marcar_sospechosas(_df())
    assert "marca_cerca_de_institucion" not in out and "marca_cerca_de_capital" in out
    # evaluado sin ninguna en el área: la columna existe y no marca
    vacia = pd.DataFrame(columns=["nombre", "lat", "lon"])
    assert list(marcar_sospechosas(_df(), vacia)["marca_cerca_de_institucion"]) == [False]


def test_repetir_no_duplica_y_sin_coordenada_no_falla():
    df = pd.concat([_df(lat=MERIDA[0], lon=MERIDA[1]), _df(lat=None, lon=None)], ignore_index=True)
    dos = marcar_sospechosas(marcar_sospechosas(df))
    assert list(dos["motivos"]) == ["cerca_de_capital", ""]


def test_entradas_raras():
    # texto, fuera de rango, índice salteado, sin columnas opcionales y tabla vacía
    df = pd.DataFrame({"lat": ["abc", 200.0, str(MERIDA[0])], "lon": [-89.0, MERIDA[1], str(MERIDA[1])]},
                      index=[7, 3, 9])
    out = marcar_sospechosas(df)
    assert list(out["marca_cerca_de_capital"]) == [False, False, True] and list(out.index) == [7, 3, 9]
    assert list(out["motivos"]) == ["", "", "cerca_de_capital"] and "motivos" not in df
    assert len(marcar_sospechosas(_df().iloc[0:0])) == 0


def test_descargar_instituciones_pagina_y_filtra():
    paginas = [{"results": [{"name": "Dentro", "latitude": 20.0, "longitude": -89.0},
                            {"name": "Sin coordenada"},
                            {"name": "Fuera", "latitude": 40.0, "longitude": -89.0}], "endOfRecords": False},
               {"results": [{"name": "Cero", "latitude": 0.0, "longitude": 0.0}], "endOfRecords": True}]
    pedidas = []

    def obtener(url, params=None, headers=None, timeout=None):
        assert url == "https://api.gbif.org/v1/grscicoll/institution" and params["active"] == "true"
        pedidas.append(params["offset"])
        return Resp(paginas[len(pedidas) - 1])

    out = descargar_instituciones([-90, -1, 1, 22], obtener=obtener)  # el bbox incluye 0,0
    assert list(out.columns) == ["nombre", "lat", "lon"] and list(out["nombre"]) == ["Dentro"]
    assert pedidas == [0, 1000]


def test_copia_de_inaturalist_por_institucion_no_se_marca():
    # crudos de GBIF sin datasetKey: la copia se reconoce por su institutionCode
    df = _df(lat=MERIDA[0], lon=MERIDA[1], institucion=" INATURALIST ").drop(columns="datasetKey")
    assert list(marcar_sospechosas(df)["marca_cerca_de_capital"]) == [False]
