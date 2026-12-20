import pandas as pd
import pytest
import requests

from mapasbio.descarga import COLUMNAS, descargar_gbif, descargar_inaturalist, guardar_crudo

BBOX = [-100.0, 15.0, -90.0, 25.0]


class Resp:
    def __init__(self, datos):
        self.datos = datos

    def raise_for_status(self):
        pass

    def json(self):
        return self.datos


def gbif_reg(i):
    return {"gbifID": str(i), "species": "Rhinella marina", "decimalLatitude": 19.0 + i,
            "decimalLongitude": -99.0, "eventDate": "2020-01-01", "institutionCode": "UNAM",
            "coordinateUncertaintyInMeters": 10.0}


def test_gbif_paginacion():
    paginas = [{"results": [gbif_reg(1), gbif_reg(2)], "endOfRecords": False, "count": 3},
               {"results": [gbif_reg(3)], "endOfRecords": True, "count": 3}]
    llamadas = []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append(params)
        return Resp(paginas[len(llamadas) - 1])

    df = descargar_gbif("Rhinella marina", BBOX, obtener=obtener)
    assert len(df) == 3
    assert list(df.columns) == COLUMNAS
    assert df.loc[0, "fuente"] == "GBIF"
    assert llamadas[0]["decimalLongitude"] == "-100.0,-90.0"
    assert llamadas[0]["decimalLatitude"] == "15.0,25.0"
    assert llamadas[1]["offset"] == 300 and llamadas[0]["hasCoordinate"] == "true"
    assert not df.attrs.get("truncado")


def test_gbif_truncado_si_pasa_el_tope():
    def obtener(url, params=None, headers=None, timeout=None):
        return Resp({"results": [gbif_reg(1)], "endOfRecords": False, "count": 250000})

    df = descargar_gbif("X y", BBOX, obtener=obtener)
    assert df.attrs["truncado"] is True


def test_inat_normaliza_columnas():
    r1 = {"id": 5, "taxon": {"name": "Rhinella marina"}, "geojson": {"coordinates": ["-99.1", "19.4"]},
          "observed_on": "2021-05-05", "positional_accuracy": 20}
    r2 = {"id": 9, "taxon": {"name": "Rhinella marina"}, "geojson": None, "observed_on": None,
          "positional_accuracy": None}
    llamadas = []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append((params, headers))
        return Resp({"results": [r1, r2]})

    df = descargar_inaturalist("Rhinella marina", BBOX, obtener=obtener, por_pagina=3)
    assert list(df.columns) == COLUMNAS
    assert df.loc[0, "lat"] == 19.4 and df.loc[0, "lon"] == -99.1
    assert pd.isna(df.loc[1, "lat"])
    assert (df["fuente"] == "iNaturalist").all()
    assert llamadas[0][0]["swlat"] == 15.0 and llamadas[0][0]["nelng"] == -90.0
    assert "User-Agent" in llamadas[0][1]


def test_inat_pagina_con_id_above():
    pags = [{"results": [{"id": 1}, {"id": 2}]}, {"results": [{"id": 3}]}]
    llamadas = []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append(dict(params))
        return Resp(pags[len(llamadas) - 1])

    df = descargar_inaturalist("X y", BBOX, obtener=obtener, por_pagina=2)
    assert len(df) == 3
    assert llamadas[0]["id_above"] == 0 and llamadas[1]["id_above"] == 2


def test_sin_resultados():
    def obtener(url, params=None, headers=None, timeout=None):
        return Resp({"results": [], "endOfRecords": True, "count": 0})

    for f in (descargar_gbif, descargar_inaturalist):
        df = f("X y", BBOX, obtener=obtener)
        assert df.empty and list(df.columns) == COLUMNAS


def test_error_de_red_no_escribe(tmp_path):
    def obtener(url, params=None, headers=None, timeout=None):
        raise requests.ConnectionError("caído")

    for f in (descargar_gbif, descargar_inaturalist):
        with pytest.raises(RuntimeError, match="sin conexión"):
            f("X y", BBOX, obtener=obtener)
    assert list(tmp_path.iterdir()) == []


def test_guardar_crudo_no_sobrescribe(tmp_path):
    df = pd.DataFrame([{c: "á" for c in COLUMNAS}])
    a = guardar_crudo(df, tmp_path, "GBIF")
    b = guardar_crudo(df, tmp_path, "GBIF")
    c = guardar_crudo(df, tmp_path, "GBIF")
    assert a.parent.name == "00_originales"
    assert b.name.endswith("_2.csv") and c.name.endswith("_3.csv")
    assert a.read_text(encoding="utf-8").count("á") == len(COLUMNAS)
