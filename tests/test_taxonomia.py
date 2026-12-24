import requests
import pytest

from mapasbio.taxonomia import guardar_tabla, resolver_nombres, revisar_en_area

COL_XR = "7ddf754f-d193-4cc9-b351-99906754a03b"


def match(usado, tipo="EXACT", confianza=98, aceptado=None, clasificacion=()):
    """Respuesta de /v2/species/match: `usado` y `aceptado` = (clave, nombre, autoría, rango, estado)."""
    def uso(u):
        clave, nombre, autoria, rango, estado = u
        return {"key": clave, "name": f"{nombre} {autoria}".strip(), "canonicalName": nombre,
                "authorship": autoria, "rank": rango, "status": estado}
    r = {"usage": uso(usado), "diagnostics": {"matchType": tipo, "confidence": confianza},
         "classification": [{"key": k, "name": n, "rank": g} for k, n, g in clasificacion]}
    if aceptado:
        r["acceptedUsage"] = uso(aceptado)
    return r


CLASIF = [("78MK", "Rhinella", "GENUS"), ("4S7NY", "Rhinella marina", "SPECIES")]
MARINA = ("4S7NY", "Rhinella marina", "(Linnaeus, 1758)", "SPECIES", "ACCEPTED")
BUFO = match(("NP9Y", "Bufo marinus", "(Linnaeus, 1758)", "SPECIES", "SYNONYM"), aceptado=MARINA, clasificacion=CLASIF)
FUZZY = match(("NP9X", "Bufo marinis", "", "SPECIES", "SYNONYM"), "FUZZY", 94, MARINA, CLASIF)
NADA = {"diagnostics": {"matchType": "NONE"}, "synonym": False, "classification": []}  # sin confidence ni usage
ACEPTADO = match(MARINA, confianza=99, clasificacion=CLASIF)
GENERO = match(("78MK", "Rhinella", "Fitzinger, 1826", "GENUS", "ACCEPTED"), "HIGHERRANK", 95, clasificacion=CLASIF[:1])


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
            consultas.append(params["scientificName"])
        return Resp(datos)
    return obtener


def test_sinonimo():
    f = resolver_nombres(["Bufo marinus"], falso(BUFO))[0]
    assert f["estado"] == "SINONIMO" and f["nombre_aceptado"] == "Rhinella marina"
    assert f["nombre_original"] == "Bufo marinus" and f["fuente"] == "Catalogue of Life eXtended Release"
    assert f["autoridad"] == "(Linnaeus, 1758)"  # la del aceptado: la columna quedaba vacía en la primera corrida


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


def test_consulta_el_catalogo_vigente():
    # GBIF Backbone no se actualiza desde 2023: "Astur cooperii" daba una planta (Ericameria cooperi)
    vistas = []

    def obtener(url, params=None, timeout=None):
        vistas.append((url, params))
        return Resp(ACEPTADO)
    resolver_nombres(["Rhinella marina"], obtener)
    assert vistas == [("https://api.gbif.org/v2/species/match",
                       {"scientificName": "Rhinella marina", "checklistKey": COL_XR})]


def test_subespecie_aceptada_conserva_trinomio():
    r = match(("S", "Canis lupus baileyi", "Nelson & Goldman, 1929", "SUBSPECIES", "ACCEPTED"), confianza=97,
              clasificacion=[("G", "Canis", "GENUS"), ("E", "Canis lupus", "SPECIES")])
    f = resolver_nombres(["Canis lupus baileyi"], falso(r))[0]
    assert f["estado"] == "ACEPTADO"
    assert f["nombre_aceptado"] == "Canis lupus baileyi"
    assert f["autoridad"] == "Nelson & Goldman, 1929"


def test_sinonimo_de_subespecie_sube_a_especie_sin_autoridad_ajena():
    r = match(("X", "Lupus baileyi", "", "SPECIES", "SYNONYM"),
              aceptado=("S", "Canis lupus baileyi", "Nelson & Goldman, 1929", "SUBSPECIES", "ACCEPTED"),
              clasificacion=[("G", "Canis", "GENUS"), ("E", "Canis lupus", "SPECIES")])
    f = resolver_nombres(["Lupus baileyi"], falso(r))[0]
    assert f["nombre_aceptado"] == "Canis lupus" and f["autoridad"] == ""


@pytest.mark.parametrize("estado", ["PROVISIONALLY_ACCEPTED", "AMBIGUOUS_SYNONYM", "MISAPPLIED"])
def test_estados_dudosos_de_col_a_revisar(estado):
    r = match(("X", "Bufo marinus", "", "SPECIES", estado), aceptado=MARINA, clasificacion=CLASIF)
    assert resolver_nombres(["Bufo marinus"], falso(r))[0]["estado"] == "REVISAR"


def por_url(respuestas):
    """GBIF falso que responde según el final de la URL."""
    def obtener(url, params=None, timeout=None):
        for fin, datos in respuestas.items():
            if url.endswith(fin):
                return Resp(datos(params) if callable(datos) else datos)
        raise AssertionError(f"URL inesperada: {url}")
    return obtener


def _gbif_area(conteos):
    otra = match(("4S7NB", "Rhinella horribilis", "(Wiegmann, 1833)", "SPECIES", "ACCEPTED"))

    def ocurrencias(params):
        assert params["checklistKey"] == COL_XR and params["genusKey"] == "78MK"  # claves de COL, no números
        return {"count": sum(conteos.values()), "facets": [
            {"field": "SPECIES_KEY", "counts": [{"name": k, "count": n} for k, n in conteos.items()]}]}
    return por_url({"/v2/species/match": lambda p: otra if p.get("usageKey") == "4S7NB" else ACEPTADO,
                    "/occurrence/search": ocurrencias})


def _fila_sinonimo():
    return {"nombre_original": "Bufo marinus", "nombre_aceptado": "Rhinella marina", "autoridad": "",
            "estado": "SINONIMO", "confianza": 98, "fuente": "GBIF Backbone Taxonomy", "fecha_consulta": "x"}


def test_revisar_en_area_detecta_separacion():
    # primera corrida real: en Yucatán GBIF tenía 244 registros de R. marina y 919 de R. horribilis
    filas = [_fila_sinonimo()]
    avisos = revisar_en_area(filas, [-92.5, 17.8, -86.7, 21.7], _gbif_area({"4S7NB": 919, "4S7NY": 244}))
    assert filas[0]["estado"] == "REVISAR" and len(avisos) == 1
    assert "Rhinella horribilis: 919" in filas[0]["nota"] and "Rhinella marina: 244" in filas[0]["nota"]
    # prueba del paso 6: con el ajolote (Ambystoma altamirani en el área) la nota sugería solo separación o error
    assert "otra especie del género que vive en el área" in filas[0]["nota"]


def test_revisar_en_area_sin_problema():
    filas = [_fila_sinonimo()]
    assert revisar_en_area(filas, [-92.5, 17.8, -86.7, 21.7], _gbif_area({"4S7NY": 900, "4S7NB": 30})) == []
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
