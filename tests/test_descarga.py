import numpy as np
import pandas as pd
import pytest
import requests

from mapasbio.descarga import COLUMNAS, descargar_gbif, descargar_inaturalist, guardar_crudo, marcar_copias_no_vigentes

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
    assert list(df.columns) == COLUMNAS + ["coord_oculta", "basisOfRecord", "datasetKey", "license",
                                           "distanceFromCentroidInMeters",
                                           "informationWithheld", "titular"]
    assert df.loc[0, "fuente"] == "GBIF"
    assert llamadas[0]["decimalLongitude"] == "-100.0,-90.0"
    assert llamadas[0]["decimalLatitude"] == "15.0,25.0"
    assert llamadas[1]["offset"] == 300 and llamadas[0]["hasCoordinate"] == "true"
    assert llamadas[0]["occurrenceStatus"] == "PRESENT"  # GBIF devuelve ausencias si no se filtra
    assert not df["coord_oculta"].any()
    assert not df.attrs.get("truncado")


def test_gbif_busca_y_nombra_con_el_catalogo_vigente():
    # Accipiter cooperii pasó a Astur: el catálogo viejo daba 831 registros en México y el vigente 40447,
    # con `species` vacía (es la del catálogo viejo) y la especie en `classifications`
    col = "7ddf754f-d193-4cc9-b351-99906754a03b"
    r = {**gbif_reg(1), "species": "Accipiter cooperii", "classifications": {col: {"classification": [
        {"key": "G", "name": "Astur", "rank": "GENUS"}, {"key": "E", "name": "Astur cooperii", "rank": "SPECIES"}]}}}
    a_genero = {**gbif_reg(2), "species": None, "scientificName": "Astur Lacépède, 1799", "classifications": {
        col: {"classification": [{"key": "G", "name": "Astur", "rank": "GENUS"}]}}}
    llamadas = []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append(params)
        return Resp({"results": [r, a_genero, gbif_reg(3)], "endOfRecords": True, "count": 3})

    df = descargar_gbif("Astur cooperii", BBOX, obtener=obtener)
    assert llamadas[0]["checklistKey"] == col
    # sin classifications se usa species, y a género el nombre publicado
    assert list(df["especie"]) == ["Astur cooperii", "Astur Lacépède, 1799", "Rhinella marina"]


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
    assert list(df.columns) == COLUMNAS + ["coord_oculta", "license", "titular"]
    assert df.loc[0, "lat"] == 19.4 and df.loc[0, "lon"] == -99.1
    assert pd.isna(df.loc[1, "lat"])
    assert (df["fuente"] == "iNaturalist").all()
    assert llamadas[0][0]["swlat"] == 15.0 and llamadas[0][0]["nelng"] == -90.0
    assert "User-Agent" in llamadas[0][1]


def test_inat_obscurecido_marca_coord_oculta_y_usa_precision_publica():
    base = {"taxon": {"name": "A b"}, "geojson": {"coordinates": [-99.1, 19.4]}, "observed_on": "2021-05-05"}
    res = [{**base, "id": 1, "obscured": True, "positional_accuracy": 5, "public_positional_accuracy": 28000},
           {**base, "id": 2, "obscured": False, "geoprivacy": "private", "positional_accuracy": 7},
           {**base, "id": 3, "taxon_geoprivacy": "obscured", "positional_accuracy": 8},
           {**base, "id": 4, "obscured": False, "geoprivacy": None, "positional_accuracy": 9,
            "public_positional_accuracy": 9}]

    def obtener(url, params=None, headers=None, timeout=None):
        return Resp({"results": res})

    df = descargar_inaturalist("A b", BBOX, obtener=obtener, por_pagina=10)
    assert df["coord_oculta"].tolist() == [True, True, True, False]
    assert df["incertidumbre_m"].tolist() == [28000, 7, 8, 9]


def test_inat_pagina_con_id_above():
    pags = [{"results": [{"id": 1}, {"id": 2}]}, {"results": [{"id": 3}]}]
    llamadas = []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append(dict(params))
        return Resp(pags[len(llamadas) - 1])

    df = descargar_inaturalist("X y", BBOX, obtener=obtener, por_pagina=2, dormir=lambda s: None)
    assert len(df) == 3
    assert llamadas[0]["id_above"] == 0 and llamadas[1]["id_above"] == 2


def test_sin_resultados():
    def obtener(url, params=None, headers=None, timeout=None):
        return Resp({"results": [], "endOfRecords": True, "count": 0})

    for f in (descargar_gbif, descargar_inaturalist):
        df = f("X y", BBOX, obtener=obtener)
        assert df.empty and list(df.columns)[:len(COLUMNAS) + 1] == COLUMNAS + ["coord_oculta"]


def test_error_de_red_no_escribe(tmp_path):
    def obtener(url, params=None, headers=None, timeout=None):
        raise requests.ConnectionError("caído")

    for f in (descargar_gbif, descargar_inaturalist):
        with pytest.raises(RuntimeError, match="sin conexión"):
            f("X y", BBOX, obtener=obtener, dormir=lambda s: None)
    assert list(tmp_path.iterdir()) == []


def test_guardar_crudo_no_sobrescribe(tmp_path):
    df = pd.DataFrame([{c: "á" for c in COLUMNAS}])
    a = guardar_crudo(df, tmp_path, "GBIF")
    b = guardar_crudo(df, tmp_path, "GBIF")
    c = guardar_crudo(df, tmp_path, "GBIF")
    assert a.parent.name == "00_originales"
    assert b.name.endswith("_2.csv") and c.name.endswith("_3.csv")
    assert a.read_text(encoding="utf-8").count("á") == len(COLUMNAS)


def test_copias_de_inaturalist_no_vigentes():
    # segunda corrida real: SNIB conservaba 26 observaciones de NaturaLista que ya no eran de grado de
    # investigación o ya no eran la especie (o se borraron)
    df = pd.DataFrame({
        "fuente": ["iNaturalist", "SNIB-CONABIO", "SNIB-CONABIO", "SNIB-CONABIO", "SNIB-CONABIO", "GBIF"],
        "id_registro": ["1", "a", "b", "c", "d", "e"],
        "especie": ["P a"] * 6,
        "url_origen": ["", "https://www.inaturalist.org/observations/1", "https://www.inaturalist.org/observations/2",
                       "https://www.inaturalist.org/observations/3", "https://www.inaturalist.org/observations/4", ""]})
    respuesta = {"results": [{"id": 2, "quality_grade": "research", "taxon": {"name": "P a"}},
                             {"id": 3, "quality_grade": "needs_id", "taxon": {"name": "P a"}}]}  # 4 ya no existe
    consultas = []
    def obtener(url, params=None, headers=None, timeout=None):
        consultas.append(params["id"])
        return Resp(respuesta)
    out = marcar_copias_no_vigentes(df, obtener=obtener)
    assert out["marca_observacion_no_vigente"].tolist() == [False, False, False, True, True, False]
    assert consultas == ["2,3,4"]  # la 1 ya está en la descarga de iNaturalist: no se consulta


def _copias_snib(especie, taxones):
    df = pd.DataFrame({"fuente": ["SNIB-CONABIO"] * len(taxones), "id_registro": [f"s{i}" for i in range(len(taxones))],
                       "especie": [especie] * len(taxones), "motivos": [""] * len(taxones),
                       "url_origen": [f"https://www.inaturalist.org/observations/{i + 1}" for i in range(len(taxones))]})
    respuesta = {"results": [{"id": i + 1, "quality_grade": "research", "taxon": {"name": t}}
                             for i, t in enumerate(taxones)]}
    return df, (lambda url, params=None, headers=None, timeout=None: Resp(respuesta))


def test_no_vigentes_agrega_motivo_y_compara_a_rango_de_especie():
    # auditoría I9: no se agregaba el motivo y una subespecie o un sinónimo aprobado contaban como "ya no es la especie"
    df, obtener = _copias_snib("Rhinella horribilis", ["Rhinella horribilis horribilis", "Rhinella marina",
                                                       "Incilius valliceps", "Rhinella horribilis"])
    out = marcar_copias_no_vigentes(df, obtener=obtener,
                                    aprobados={"Rhinella marina": "Rhinella horribilis"})
    assert out["marca_observacion_no_vigente"].tolist() == [False, False, True, False]
    assert out["motivos"].tolist() == ["", "", "observacion_no_vigente", ""]
    sin_aprobados = marcar_copias_no_vigentes(df, obtener=obtener)
    assert sin_aprobados["marca_observacion_no_vigente"].tolist() == [False, True, True, False]
    otra_vez = marcar_copias_no_vigentes(sin_aprobados, obtener=obtener,
                                         aprobados={"Rhinella marina": "Rhinella horribilis"})
    assert otra_vez["motivos"].tolist() == ["", "", "observacion_no_vigente", ""]  # sin repetir ni dejar la vieja


# --- Auditoría 2026-12-22, tanda B2 ---

class RespHttp(Resp):
    def __init__(self, codigo, cabeceras=None):
        super().__init__({})
        self.status_code, self.headers = codigo, cabeceras or {}

    def raise_for_status(self):
        raise requests.HTTPError(f"{self.status_code} Error", response=self)


def _falla_y_luego(errores):
    """obtener que devuelve/lanza cada elemento de `errores` y después una página buena de GBIF."""
    llamadas = []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append(params)
        if len(llamadas) <= len(errores):
            e = errores[len(llamadas) - 1]
            if isinstance(e, Exception):
                raise e
            return e
        return Resp({"results": [gbif_reg(1)], "endOfRecords": True, "count": 1})
    return obtener, llamadas


def test_reintenta_ante_timeout_y_conexion_con_espera_exponencial():
    # I5: un fallo pasajero en la página 150 perdía toda la descarga
    obtener, llamadas = _falla_y_luego([requests.Timeout("lento"), requests.ConnectionError("caído")])
    esperas = []
    df = descargar_gbif("X y", BBOX, obtener=obtener, dormir=esperas.append)
    assert len(df) == 1 and len(llamadas) == 3
    assert esperas == [1, 2]


def test_reintenta_429_y_5xx_y_respeta_retry_after():
    obtener, _ = _falla_y_luego([RespHttp(429, {"Retry-After": "7"}), RespHttp(503)])
    esperas = []
    assert len(descargar_gbif("X y", BBOX, obtener=obtener, dormir=esperas.append)) == 1
    assert esperas == [7, 2]


def test_error_400_no_se_reintenta():
    obtener, llamadas = _falla_y_luego([RespHttp(400)])
    with pytest.raises(RuntimeError, match="sin conexión o error del servicio"):
        descargar_gbif("X y", BBOX, obtener=obtener, dormir=lambda s: None)
    assert len(llamadas) == 1


def test_siempre_falla_error_claro_con_la_pagina():
    paginas = [{"results": [gbif_reg(1)], "endOfRecords": False, "count": 900}]
    llamadas = []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append(params)
        if len(llamadas) == 1:
            return Resp(paginas[0])
        raise requests.Timeout("lento")

    esperas = []
    with pytest.raises(RuntimeError, match=r"GBIF, página 2.*4 intentos"):
        descargar_gbif("X y", BBOX, obtener=obtener, dormir=esperas.append)
    assert len(llamadas) == 5 and esperas == [1, 2, 4]


def test_inat_pausa_entre_paginas():
    pags = [{"results": [{"id": 1}, {"id": 2}]}, {"results": [{"id": 3}, {"id": 4}]}, {"results": []}]
    llamadas, esperas = [], []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append(params)
        return Resp(pags[len(llamadas) - 1])

    descargar_inaturalist("X y", BBOX, obtener=obtener, por_pagina=2, dormir=esperas.append)
    assert len(llamadas) == 3 and esperas == [1, 1]  # iNaturalist pide ≤ 1 petición por segundo


def test_gbif_conserva_base_dataset_y_licencia():
    # I6 e I7: basisOfRecord para base_no_silvestre; datasetKey y license para el derived dataset (DOI)
    r = {**gbif_reg(1), "basisOfRecord": "FOSSIL_SPECIMEN", "datasetKey": "k1",
         "license": "http://creativecommons.org/licenses/by/4.0/legalcode",
         "distanceFromCentroidInMeters": 500}
    df = descargar_gbif("X y", BBOX, obtener=lambda *a, **k: Resp({"results": [r], "endOfRecords": True}))
    assert list(df.columns) == COLUMNAS + ["coord_oculta", "basisOfRecord", "datasetKey", "license",
                                           "distanceFromCentroidInMeters",
                                           "informationWithheld", "titular"]
    assert df.loc[0, "distanceFromCentroidInMeters"] == 500
    assert df.loc[0, "basisOfRecord"] == "FOSSIL_SPECIMEN" and df.loc[0, "datasetKey"] == "k1"
    assert df.loc[0, "license"].endswith("by/4.0/legalcode")


def test_conteo_derived_dataset_solo_registros_de_gbif():
    # I7, revisión ronda 1: solo cuentan las filas con datasetKey real de GBIF; las de la API de iNaturalist
    # no se pueden verificar (GBIF solo recibe parte, según licencia) y se cuentan aparte
    from mapasbio.descarga import INAT_EN_GBIF, conteo_derived_dataset
    limpio = pd.DataFrame({
        "id_registro": ["1", "2", "3", "4", "77", "78", "a", "c1", "9"],
        "fuente": ["GBIF", "GBIF", "GBIF", "GBIF", "iNaturalist", "iNaturalist", "SNIB-CONABIO", "campo", "GBIF"],
        "datasetKey": ["k1", "k1", np.nan, INAT_EN_GBIF, np.nan, np.nan, np.nan, np.nan, np.nan]})
    pedidas = []

    def obtener(url, params=None, headers=None, timeout=None):
        pedidas.append(url)
        if url.endswith("/occurrence/9"):
            return RespHttp(404)  # GBIF ya no tiene el registro
        if "/occurrence/" in url:
            return Resp({"key": 3, "datasetKey": "k2"})
        return Resp({"title": {"k1": "Colección A", "k2": "Colección B"}.get(url.rsplit("/", 1)[1],
                                                                              "iNaturalist Research-grade Observations")})

    t = conteo_derived_dataset(limpio, obtener=obtener, dormir=lambda s: None)
    assert list(t.columns) == ["datasetKey", "count", "titulo"]
    assert t.values.tolist() == [["k1", 2, "Colección A"], [INAT_EN_GBIF, 1, "iNaturalist Research-grade Observations"],
                                 ["k2", 1, "Colección B"]]
    assert t["count"].sum() == 4  # sin las 2 de la API de iNaturalist
    assert t.attrs["inat_sin_verificar"] == 2 and t.attrs["faltan"] == ["9"]
    assert sum(u.endswith("/occurrence/3") for u in pedidas) == 1  # solo el que no traía datasetKey


def test_conteo_derived_dataset_error_de_red_no_se_esconde():
    from mapasbio.descarga import conteo_derived_dataset
    limpio = pd.DataFrame({"id_registro": ["3"], "fuente": ["GBIF"], "datasetKey": [np.nan]})
    with pytest.raises(RuntimeError, match="registro 3"):
        conteo_derived_dataset(limpio, obtener=lambda *a, **k: RespHttp(503), dormir=lambda s: None)


def test_retry_after_mayor_de_60_s_falla_claro():
    obtener, llamadas = _falla_y_luego([RespHttp(429, {"Retry-After": "86400"})])
    esperas = []
    with pytest.raises(RuntimeError, match="pide esperar 86400 s"):
        descargar_gbif("X y", BBOX, obtener=obtener, dormir=esperas.append)
    assert esperas == [] and len(llamadas) == 1


def test_conteo_derived_dataset_usa_gbif_registros_usados(tmp_path):
    # revisión: una consulta por registro de GBIF sin datasetKey; informes/gbif_registros_usados.csv
    # (gbifID, datasetKey) ya tiene los pares y evita las consultas
    from mapasbio.descarga import conteo_derived_dataset
    limpio = pd.DataFrame({"id_registro": ["3", "4", "5"], "fuente": ["GBIF"] * 3, "datasetKey": [np.nan] * 3})
    usados = tmp_path / "gbif_registros_usados.csv"
    usados.write_text("gbifID,datasetKey\n3,k1\n4,k1\n", encoding="utf-8")
    pedidas = []

    def obtener(url, params=None, headers=None, timeout=None):
        pedidas.append(url)
        if "/occurrence/" in url:
            return Resp({"datasetKey": "k2"})
        return Resp({"title": url.rsplit("/", 1)[1]})

    t = conteo_derived_dataset(limpio, obtener=obtener, dormir=lambda s: None, usados=usados)
    assert t[["datasetKey", "count"]].values.tolist() == [["k1", 2], ["k2", 1]]
    assert [u for u in pedidas if "/occurrence/" in u] == [u for u in pedidas if u.endswith("/occurrence/5")]
    assert len([u for u in pedidas if "/occurrence/" in u]) == 1
    t = conteo_derived_dataset(limpio, obtener=obtener, dormir=lambda s: None, usados=tmp_path / "no.csv")
    assert t[["datasetKey", "count"]].values.tolist() == [["k2", 3]]  # sin el archivo: consulta cada uno
    usados.write_text("id,clave\n3,k1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="gbifID"):
        conteo_derived_dataset(limpio, obtener=obtener, dormir=lambda s: None, usados=usados)


@pytest.mark.parametrize("aviso, oculta", [
    ("Coordinate uncertainty increased to 30615m to protect threatened taxon", True),
    ("COORDINATE UNCERTAINTY INCREASED to 28000m at the request of the observer", True),
    ("Locality withheld", False),
    (None, False),
])
def test_gbif_marca_ocultas_por_information_withheld(aviso, oculta):
    r = {**gbif_reg(1), "coordinateUncertaintyInMeters": 30615}  # la incertidumbre sola no basta
    if aviso is not None:
        r["informationWithheld"] = aviso
    df = descargar_gbif("X y", BBOX, obtener=lambda *a, **k: Resp({"results": [r], "endOfRecords": True}))
    assert df["coord_oculta"].tolist() == [oculta] and df.loc[0, "informationWithheld"] == aviso


def test_gbif_titular_es_rights_holder_o_recorded_by():
    res = [{**gbif_reg(1), "rightsHolder": "Museo", "recordedBy": "Ana"}, {**gbif_reg(2), "recordedBy": "Beto"},
           gbif_reg(3)]
    df = descargar_gbif("X y", BBOX, obtener=lambda *a, **k: Resp({"results": res, "endOfRecords": True}))
    assert df["titular"].fillna("").tolist() == ["Museo", "Beto", ""]


def test_inat_licencia_y_titular():
    res = [{"id": 1, "license_code": "cc-by-nc", "user": {"name": "Ana Pérez", "login": "ana"}},
           {"id": 2, "license_code": None, "user": {"name": "", "login": "beto"}}, {"id": 3}]
    df = descargar_inaturalist("X y", BBOX, obtener=lambda *a, **k: Resp({"results": res}))
    assert df["license"].fillna("").tolist() == ["cc-by-nc", "", ""]
    assert df["titular"].fillna("").tolist() == ["Ana Pérez", "beto", ""]
