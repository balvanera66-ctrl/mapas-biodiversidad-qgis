"""Esfuerzo de observación: grupo de comparación y celdas con registros del servicio de mapas de GBIF."""
from __future__ import annotations

import pytest
import requests
from affine import Affine

from mapasbio import esfuerzo

BBOX = [-118.5, 14.4, -86.6, 32.8]
SIN_ESPERA = lambda s: None  # noqa: E731


class Resp:
    def __init__(self, datos=None, status=200, content=b""):
        self.datos, self.status_code, self.content, self.headers = datos, status, content, {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def json(self):
        return self.datos


# --- grupo de comparación ---

CLASIFICACION = [{"rank": r, "key": k, "name": n} for r, k, n in [
    ("CLASS", "CCQKT", "Arachnida"), ("ORDER", "RN", "Araneae"), ("FAMILY", "CVNXY", "Salticidae"),
    ("SPECIES", "4D82R", "Paraphidippus aurantius")]]


def gbif(cuentas, tipo="EXACT", clasificacion=CLASIFICACION, pedidos=None):
    def obtener(url, params=None, **kw):
        if "species/match" in url:
            return Resp({"diagnostics": {"matchType": tipo}, "classification": clasificacion})
        if pedidos is not None:
            pedidos.append(dict(params))
        return Resp({"count": cuentas[params["taxonKey"]]})
    return obtener


def test_grupo_mas_cercano_con_5_por_ciento():
    pedidos = []
    obtener = gbif({"4D82R": 5206, "CVNXY": 20424, "RN": 99115, "CCQKT": 183076}, pedidos=pedidos)
    g = esfuerzo.proponer_grupo("Paraphidippus aurantius (Lucas, 1833)", BBOX, obtener)
    assert (g["clave"], g["nombre"], g["rango"], g["cumple"]) == ("CCQKT", "Arachnida", "CLASS", True)
    assert (g["registros"], g["registros_especie"]) == (183076, 5206)
    assert g["proporcion"] == pytest.approx(0.028, abs=0.001)
    assert [o["nombre"] for o in g["opciones"]] == ["Salticidae", "Araneae", "Arachnida"]
    # especie y grupos se cuentan con los mismos parámetros
    assert len({tuple(sorted((k, v) for k, v in p.items() if k != "taxonKey")) for p in pedidos}) == 1
    assert pedidos[0]["hasCoordinate"] == "true" and pedidos[0]["decimalLongitude"] == "-118.5,-86.6"


def test_el_mas_cercano_que_cumple_gana_a_los_amplios():
    g = esfuerzo.proponer_grupo("x y", BBOX, gbif({"4D82R": 10, "CVNXY": 100, "RN": 200, "CCQKT": 9000}))
    assert (g["clave"], g["proporcion"]) == ("RN", 0.05)  # 5 % justo cumple


def test_ningun_grupo_cumple():
    g = esfuerzo.proponer_grupo("x y", BBOX, gbif({"4D82R": 90, "CVNXY": 100, "RN": 200, "CCQKT": 300}))
    assert g["cumple"] is False and g["clave"] == "CCQKT"
    assert [o["clave"] for o in g["opciones"]] == ["CVNXY", "RN", "CCQKT"]


@pytest.mark.parametrize("tipo,clasificacion", [
    ("NONE", []), ("HIGHERRANK", CLASIFICACION[:3]), ("FUZZY", CLASIFICACION)])
def test_especie_no_encontrada(tipo, clasificacion):
    with pytest.raises(ValueError, match="Nada inexistente"):
        esfuerzo.proponer_grupo("Nada inexistente", BBOX, gbif({}, tipo, clasificacion))


def test_grupo_sin_registros_en_el_area():
    with pytest.raises(ValueError, match="Nada raro"):
        esfuerzo.proponer_grupo("Nada raro", BBOX, gbif({"4D82R": 0, "CVNXY": 0, "RN": 0, "CCQKT": 0}))


@pytest.mark.parametrize("con_genero", [True, False])
def test_nunca_propone_subgenero_ni_seccion(con_genero):
    arriba = [("FAMILY", "F", "Culicidae")] + ([("GENUS", "G", "Aedes")] if con_genero else [])
    clasificacion = [{"rank": r, "key": k, "name": n} for r, k, n in arriba + [
        ("SUBGENUS", "SG", "Stegomyia"), ("SECTION", "SE", "s"), ("SERIES", "SR", "r"),
        ("SPECIES", "E", "Aedes aegypti")]]
    g = esfuerzo.proponer_grupo("Aedes aegypti", BBOX, gbif(
        {"E": 1, "SG": 100, "SE": 100, "SR": 100, "G": 100, "F": 1000}, clasificacion=clasificacion))
    assert g["clave"] == ("G" if con_genero else "F")
    assert [o["clave"] for o in g["opciones"]] == (["G", "F"] if con_genero else ["F"])


def test_especie_sin_registros_ningun_grupo_cumple():
    g = esfuerzo.proponer_grupo("x y", BBOX, gbif({"4D82R": 0, "CVNXY": 100, "RN": 200, "CCQKT": 300}))
    assert g["cumple"] is False and not any(o["cumple"] for o in g["opciones"])
    assert (g["clave"], g["registros_especie"], len(g["opciones"])) == ("CCQKT", 0, 3)


def test_conteo_sin_count():
    def obtener(url, params=None, **kw):
        if "species/match" in url:
            return Resp({"diagnostics": {"matchType": "EXACT"}, "classification": CLASIFICACION})
        return Resp({"message": "otra cosa"})

    with pytest.raises(RuntimeError, match="conteo"):
        esfuerzo.proponer_grupo("x y", BBOX, obtener)


def test_no_sube_de_clase():  # Rhinella horribilis en la península, cifras reales
    clasificacion = [{"rank": r, "key": k, "name": k} for r, k in [
        ("MEGACLASS", "Tetrapoda"), ("CLASS", "Amphibia"), ("ORDER", "Anura"), ("FAMILY", "Bufonidae"),
        ("GENUS", "Rhinella"), ("SPECIES", "Rhinella horribilis")]]
    g = esfuerzo.proponer_grupo("Rhinella horribilis", BBOX, gbif(
        {"Rhinella horribilis": 1035, "Rhinella": 1392, "Bufonidae": 4470, "Anura": 15144, "Amphibia": 15503,
         "Tetrapoda": 5179247}, clasificacion=clasificacion))
    assert (g["clave"], g["rango"], g["cumple"]) == ("Amphibia", "CLASS", False)
    assert [o["clave"] for o in g["opciones"]] == ["Rhinella", "Bufonidae", "Anura", "Amphibia"]


# --- celdas con registros ---

def varint(n):
    b = bytearray()
    while True:
        b.append(n & 127 | (128 if n > 127 else 0))
        n >>= 7
        if not n:
            return bytes(b)


def campo(num, v):
    if isinstance(v, int):
        return varint(num << 3) + varint(v)
    return varint(num << 3 | 2) + varint(len(v)) + v


def mosaico(puntos, extension=512):
    """Una capa 'occurrence' con una sola geometría MoveTo de len(puntos) puntos."""
    geo, x0, y0 = varint(len(puntos) << 3 | 1), 0, 0
    for x, y in puntos:
        for d in (x - x0, y - y0):
            geo += varint(d << 1 if d >= 0 else (-d << 1) - 1)
        x0, y0 = x, y
    rasgo = campo(3, 1) + campo(4, geo)
    return campo(3, campo(15, 2) + campo(1, b"occurrence") + campo(2, rasgo) + campo(5, extension))


# rejilla de 0.1° sobre una ventana que contiene el mosaico z6 (22, 12): lon -118.125..-115.3125, lat 53.4375..56.25
T = Affine(0.1, 0, -119, 0, -0.1, 57)
FORMA = (50, 50)
VENTANA = [-119, 52, -114, 57]


def mapas(mosaicos, pedidos=None):
    def obtener(url, params=None, **kw):
        x, y = url.removesuffix(".mvt").split("/")[-2:]
        if pedidos is not None:
            pedidos.append((int(x), int(y), params))
        m = mosaicos.get((int(x), int(y)))
        return Resp(status=204) if m is None else Resp(content=m)
    return obtener


def celdas(puntos, bbox=VENTANA, **kw):
    r = esfuerzo.celdas_con_registros("CCQKT", bbox, T, FORMA, mapas({(22, 12): mosaico(puntos, **kw)}), SIN_ESPERA)
    return sorted((int(f), int(c)) for f, c in zip(*r.nonzero()))


def celda(px, py):
    lon, lat = -180 + (22 + (px + .5) / 512) * 2.8125, 90 - (12 + (py + .5) / 512) * 2.8125
    return int((57 - lat) / 0.1), int((lon + 119) / 0.1)


def test_celda_correcta():
    assert celdas([(0, 0)]) == [(7, 8)] == [celda(0, 0)]  # lon -118.12, lat 56.247


def test_varias_geometrias():
    puntos = [(500, 500), (200, 300), (10, 20)]  # deltas negativos en zigzag
    assert celdas(puntos) == sorted(celda(*p) for p in puntos) and len(celdas(puntos)) == 3


def test_borde_del_mosaico():
    margen = [(-64, 10), (10, -1), (512, 10), (10, 575)]  # es del mosaico vecino
    assert celdas(margen + [(256, 256)]) == [celda(256, 256)]
    assert celdas([(0, 0), (511, 511)]) == sorted([celda(0, 0), celda(511, 511)])
    assert celdas([(0, 0), (511, 511)], bbox=[-119, 56, -117, 57]) == [celda(0, 0)]  # fuera del área no entra


def test_varios_mosaicos_y_parametros():
    pedidos = []
    r = esfuerzo.celdas_con_registros("CCQKT", VENTANA, T, FORMA, mapas(
        {(22, 12): mosaico([(256, 256)]), (21, 13): mosaico([(511, 0)])}, pedidos), SIN_ESPERA)
    assert int(r.sum()) == 2 and r.dtype == bool and r.shape == FORMA
    assert sorted({(x, y) for x, y, _ in pedidos}) == [(x, y) for x in (21, 22, 23) for y in (11, 12, 13)]
    assert pedidos[0][2] == {"srs": "EPSG:4326", "taxonKey": "CCQKT", "checklistKey": esfuerzo.COL_XR}


def test_204_es_cero():
    r = esfuerzo.celdas_con_registros("CCQKT", VENTANA, T, FORMA, mapas({(22, 12): mosaico([(256, 256)])}),
                                      SIN_ESPERA)
    assert r.shape == FORMA and r.sum() == 1  # los demás mosaicos (204) quedan en cero


def test_todos_los_mosaicos_vacios_detiene():
    with pytest.raises(RuntimeError, match="ningún mosaico"):
        esfuerzo.celdas_con_registros("ZZZ", VENTANA, T, FORMA, mapas({}), SIN_ESPERA)


@pytest.mark.parametrize("puntos,bbox", [([(-64, 10), (512, 10)], VENTANA), ([(511, 511)], [-119, 56, -117, 57])])
def test_puntos_solo_fuera_del_area_detiene(puntos, bbox):
    with pytest.raises(RuntimeError, match="ningún mosaico"):
        celdas(puntos, bbox=bbox)


@pytest.mark.parametrize("bbox", [[-114, 52, -119, 57], [-119, 57, -114, 52], [-119, 52, -119, 57],
                                  [-119, 52, -114, 52]])
def test_bbox_invertido(bbox):
    pedidos = []
    with pytest.raises(ValueError, match="bbox"):
        esfuerzo.celdas_con_registros("CCQKT", bbox, T, FORMA, mapas({}, pedidos), SIN_ESPERA)
    assert not pedidos


def test_error_detiene():
    intentos = []

    def obtener(url, **kw):
        if url.endswith("/22/12.mvt"):
            intentos.append(url)
            return Resp(status=500)
        return Resp(status=204)

    with pytest.raises(RuntimeError, match="22/12"):
        esfuerzo.celdas_con_registros("CCQKT", VENTANA, T, FORMA, obtener, SIN_ESPERA)
    assert len(intentos) == 4


@pytest.mark.parametrize("contenido", [
    b"", b"<html>mantenimiento</html>", mosaico([(1, 1)])[:-3], mosaico([(1, 1)], extension=4096),
    campo(3, campo(1, b"otra") + campo(5, 512)),
    campo(3, campo(1, b"occurrence") + campo(5, 512) + campo(2, campo(3, 3) + campo(4, b"\x09\x02\x02\x0f"))),
])
def test_respuesta_ilegible_detiene(contenido):
    with pytest.raises(RuntimeError, match="22/12"):
        esfuerzo.celdas_con_registros("CCQKT", VENTANA, T, FORMA, mapas({(22, 12): contenido}), SIN_ESPERA)
