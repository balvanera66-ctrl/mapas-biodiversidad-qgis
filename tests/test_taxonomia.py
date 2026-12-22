import requests
import pytest

from mapasbio.taxonomia import guardar_tabla, resolver_nombres, revisar_en_area

BUFO = {"scientificName": "Bufo marinus (Linnaeus, 1758)", "canonicalName": "Bufo marinus",
        "rank": "SPECIES", "status": "SYNONYM", "confidence": 98, "matchType": "EXACT",
        "species": "Rhinella marina"}
FUZZY = {"scientificName": "Bufo marinis", "canonicalName": "Bufo marinis", "rank": "SPECIES",
         "status": "SYNONYM", "confidence": 94, "matchType": "FUZZY", "species": "Rhinella marina"}
NADA = {"confidence": 100, "matchType": "NONE"}
ACEPTADO = {"scientificName": "Rhinella marina (Linnaeus, 1758)", "canonicalName": "Rhinella marina",
            "rank": "SPECIES", "status": "ACCEPTED", "confidence": 99, "matchType": "EXACT",
            "species": "Rhinella marina"}
GENERO = {"scientificName": "Bufo", "canonicalName": "Bufo", "rank": "GENUS", "status": "ACCEPTED",
          "confidence": 95, "matchType": "HIGHERRANK"}


class Resp:
    def __init__(self, datos):
        self.datos = datos

    def raise_for_status(self):
        pass

    def json(self):
        return self.datos


def falso(datos, consultas=None):
    def obtener(url, params=None, timeout=None):
        if consultas is not None:
            consultas.append(params["name"])
        return Resp(datos)
    return obtener


def test_sinonimo():
    f = resolver_nombres(["Bufo marinus"], falso(BUFO))[0]
    assert f["estado"] == "SINONIMO" and f["nombre_aceptado"] == "Rhinella marina"
    assert f["nombre_original"] == "Bufo marinus" and f["fuente"] == "GBIF Backbone Taxonomy"


def test_aceptado_con_autoridad():
    f = resolver_nombres(["Rhinella marina"], falso(ACEPTADO))[0]
    assert f["estado"] == "ACEPTADO" and f["autoridad"] == "(Linnaeus, 1758)"


def test_fuzzy_revisar():
    assert resolver_nombres(["Bufo marinis"], falso(FUZZY))[0]["estado"] == "REVISAR"


def test_rango_superior_revisar():
    assert resolver_nombres(["Bufo xx"], falso(GENERO))[0]["estado"] == "REVISAR"


def test_no_encontrado():
    assert resolver_nombres(["Xxx yyy"], falso(NADA))[0]["estado"] == "NO_ENCONTRADO"


def test_nombre_con_autor():
    q = []
    a = resolver_nombres(["Bufo marinus (Linnaeus, 1758)"], falso(BUFO, q))[0]
    b = resolver_nombres(["Bufo marinus"], falso(BUFO, q))[0]
    assert q == ["Bufo marinus", "Bufo marinus"]
    assert a["estado"] == b["estado"] and a["nombre_aceptado"] == b["nombre_aceptado"]


def test_guardar_tabla(tmp_path):
    filas = resolver_nombres(["Bufo marinus"], falso(BUFO))
    p = guardar_tabla(filas, tmp_path)
    assert p == tmp_path / "01_taxonomia" / "nombres.csv"
    assert "Rhinella marina" in p.read_text(encoding="utf-8")


def test_error_de_red_no_escribe(tmp_path):
    def roto(*a, **k):
        raise requests.ConnectionError("x")
    with pytest.raises(RuntimeError, match="sin conexión"):
        resolver_nombres(["Bufo marinus"], roto)
    assert not (tmp_path / "01_taxonomia" / "nombres.csv").exists()


def test_subespecie_aceptada_conserva_trinomio():
    r = {"scientificName": "Canis lupus baileyi Nelson & Goldman, 1929", "canonicalName": "Canis lupus baileyi",
         "rank": "SUBSPECIES", "status": "ACCEPTED", "confidence": 97, "matchType": "EXACT",
         "species": "Canis lupus"}
    f = resolver_nombres(["Canis lupus baileyi"], falso(r))[0]
    assert f["estado"] == "ACEPTADO"
    assert f["nombre_aceptado"] == "Canis lupus baileyi"
    assert f["autoridad"] == "Nelson & Goldman, 1929"


def por_url(respuestas):
    """GBIF falso que responde según el final de la URL."""
    def obtener(url, params=None, timeout=None):
        for fin, datos in respuestas.items():
            if url.endswith(fin):
                return Resp(datos(params) if callable(datos) else datos)
        raise AssertionError(f"URL inesperada: {url}")
    return obtener


def test_sinonimo_trae_autoridad_del_aceptado():
    # primera corrida real: la columna autoridad quedaba vacía para los sinónimos
    obtener = por_url({"/match": {**BUFO, "acceptedUsageKey": 5216933},
                       "/species/5216933": {"canonicalName": "Rhinella marina", "authorship": "(Linnaeus, 1758)"}})
    f = resolver_nombres(["Bufo marinus"], obtener)[0]
    assert f["estado"] == "SINONIMO" and f["autoridad"] == "(Linnaeus, 1758)"


def _gbif_area(conteos):
    return por_url({
        "/match": {"usageKey": 1, "speciesKey": 1, "genusKey": 10, "canonicalName": "Rhinella marina"},
        "/occurrence/search": {"count": sum(conteos.values()), "facets": [
            {"field": "SPECIES_KEY", "counts": [{"name": k, "count": n} for k, n in conteos.items()]}]},
        "/species/2": {"canonicalName": "Rhinella horribilis"}})


def _fila_sinonimo():
    return {"nombre_original": "Bufo marinus", "nombre_aceptado": "Rhinella marina", "autoridad": "",
            "estado": "SINONIMO", "confianza": 98, "fuente": "GBIF Backbone Taxonomy", "fecha_consulta": "x"}


def test_revisar_en_area_detecta_separacion():
    # primera corrida real: en Yucatán GBIF tenía 244 registros de R. marina y 919 de R. horribilis
    filas = [_fila_sinonimo()]
    avisos = revisar_en_area(filas, [-92.5, 17.8, -86.7, 21.7], _gbif_area({"2": 919, "1": 244}))
    assert filas[0]["estado"] == "REVISAR" and len(avisos) == 1
    assert "Rhinella horribilis: 919" in filas[0]["nota"] and "Rhinella marina: 244" in filas[0]["nota"]


def test_revisar_en_area_sin_problema():
    filas = [_fila_sinonimo()]
    assert revisar_en_area(filas, [-92.5, 17.8, -86.7, 21.7], _gbif_area({"1": 900, "2": 30})) == []
    assert filas[0]["estado"] == "SINONIMO"


def test_revisar_en_area_sin_registros_del_genero():
    filas = [_fila_sinonimo()]
    assert revisar_en_area(filas, [-92.5, 17.8, -86.7, 21.7], _gbif_area({})) == []
    assert filas[0]["estado"] == "SINONIMO"


def test_nombres_aprobados_solo_aceptados_y_sinonimos_aprobados():
    from mapasbio.taxonomia import nombres_aprobados
    filas = [{"nombre_original": "Bufo marinus", "nombre_aceptado": "Rhinella horribilis", "estado": "SINONIMO"},
             {"nombre_original": "Rhinella marina", "nombre_aceptado": "Rhinella horribilis", "estado": "SINONIMO"},
             {"nombre_original": "Incilius valliceps", "nombre_aceptado": "Incilius valliceps", "estado": "ACEPTADO"},
             {"nombre_original": "Bufo x", "nombre_aceptado": "Bufo y", "estado": "REVISAR"},
             {"nombre_original": "Foo bar", "nombre_aceptado": float("nan"), "estado": "NO_ENCONTRADO"}]
    # la primera aprobación (a R. marina) quedó superada: no aprueba Bufo marinus -> R. horribilis
    aprobadas = ["nombre: Bufo marinus → Rhinella marina (GBIF Backbone Taxonomy)",
                 "nombre: Rhinella marina → Rhinella horribilis (Amphibian Species of the World)",
                 "nombre: Bufo x → Bufo y (catálogo)"]  # REVISAR: el taxónomo aún no la aplicó en nombres.csv
    assert nombres_aprobados(filas, aprobadas) == {"Rhinella marina": "Rhinella horribilis",
                                                   "Incilius valliceps": "Incilius valliceps"}
