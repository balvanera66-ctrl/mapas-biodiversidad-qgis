import requests
import pytest

from mapasbio.taxonomia import guardar_tabla, resolver_nombres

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
