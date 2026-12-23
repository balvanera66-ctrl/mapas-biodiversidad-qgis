"""Esfuerzo de observación: dónde se ha registrado el grupo con el que se compara la especie.

Si nadie reporta arácnidos en una sierra, que falte la especie ahí no dice nada. Un conteo o un mosaico
que falla detiene todo: tomarlo como "cero registros" arruinaría el modelo sin que nadie lo note.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests
from affine import Affine

from mapasbio.descarga import _pedir
from mapasbio.taxonomia import COL_XR, URL, URL_OCURRENCIAS, _limpiar

URL_MOSAICOS = "https://api.gbif.org/v2/map/occurrence/density/6/{x}/{y}.mvt"
_LADO = 180 / 64  # grados que mide un mosaico de zoom 6 en EPSG:4326
_PIXELES = 512
_PROPORCION_MAXIMA = 0.05  # con un grupo que la especie domina, la corrección borraría la señal


def proponer_grupo(especie: str, bbox: list[float], obtener=requests.get, dormir=time.sleep) -> dict:
    """El grupo más cercano (de género a clase) en el que la especie es 5 % o menos de los registros.

    `opciones` trae todos los grupos con registros en el área, del más cercano al más amplio. Si ninguno
    cumple, `cumple` es False y se propone el más amplio para que el usuario elija. Sin registros de la
    especie ninguno cumple: la proporción no dice nada.
    """
    oeste, sur, este, norte = bbox
    m = _pedir(obtener, URL, {"scientificName": _limpiar(especie), "checklistKey": COL_XR}, "GBIF, nombres", dormir)
    taxones = m.get("classification") or []
    rangos = [t.get("rank") for t in taxones]
    if (m.get("diagnostics") or {}).get("matchType", "NONE") in ("NONE", "FUZZY") or "SPECIES" not in rangos:
        raise ValueError(f"No se encontró la especie «{especie}» en Catalogue of Life; revisa el nombre.")
    i = rangos.index("SPECIES")

    def contar(clave):
        datos = _pedir(obtener, URL_OCURRENCIAS, {
            "taxonKey": clave, "checklistKey": COL_XR,
            "decimalLatitude": f"{sur},{norte}", "decimalLongitude": f"{oeste},{este}",
            "hasCoordinate": "true", "occurrenceStatus": "PRESENT", "limit": 0},
            f"GBIF, conteo de {clave}", dormir)
        try:
            return datos["count"]
        except (KeyError, TypeError) as e:
            raise RuntimeError(f"respuesta sin conteo del servicio GBIF, conteo de {clave}") from e

    propios = contar(taxones[i]["key"])
    opciones = []
    # de género hacia arriba: un subgénero, sección o serie es un grupo demasiado parecido a la especie.
    # Hasta la clase: más arriba se mezclan observadores distintos y el grupo ya no mide el esfuerzo.
    if "GENUS" in rangos[:i]:
        arriba = taxones[:rangos.index("GENUS") + 1]
    else:
        arriba = [t for t in taxones[:i] if not any(p in t["rank"] for p in ("SUBGENUS", "SECTION", "SERIES"))]
    if "CLASS" in rangos[:i]:
        arriba = [t for t in arriba if rangos.index(t["rank"]) >= rangos.index("CLASS")]
    for t in reversed(arriba):
        total = contar(t["key"])
        if total:
            opciones.append({"clave": t["key"], "nombre": t["name"], "rango": t["rank"], "registros": total,
                             "proporcion": propios / total,
                             "cumple": propios > 0 and propios / total <= _PROPORCION_MAXIMA})
    if not opciones:
        raise ValueError(f"GBIF no tiene en el área registros de ningún grupo de «{especie}».")
    elegido = next((o for o in opciones if o["cumple"]), opciones[-1])
    return {**elegido, "registros_especie": propios, "opciones": opciones}


def _varint(b: bytes, i: int) -> tuple[int, int]:
    n = desplazamiento = 0
    while True:
        c = b[i]
        i += 1
        n |= (c & 127) << desplazamiento
        desplazamiento += 7
        if c < 128:
            return n, i


def _campos(b: bytes):
    """(número, valor) de cada campo de un mensaje protobuf."""
    i = 0
    while i < len(b):
        etiqueta, i = _varint(b, i)
        tipo = etiqueta & 7
        if tipo == 0:
            valor, i = _varint(b, i)
        else:
            if tipo == 2:
                largo, i = _varint(b, i)
            elif tipo in (1, 5):
                largo = 8 if tipo == 1 else 4
            else:
                raise ValueError(f"tipo de campo {tipo}")
            if i + largo > len(b):
                raise ValueError("respuesta cortada")
            valor, i = b[i:i + largo], i + largo
        yield etiqueta >> 3, valor


def _puntos(mosaico: bytes) -> list[tuple[int, int]]:
    """Píxeles (px, py) con registros en la capa `occurrence` de un mosaico vectorial."""
    for numero, capa in _campos(mosaico):
        campos = list(_campos(capa)) if numero == 3 else []
        if (1, b"occurrence") in campos:
            break
    else:
        raise ValueError("no trae la capa occurrence")
    extension = dict(campos).get(5)
    if extension != _PIXELES:
        raise ValueError(f"extensión {extension} en vez de {_PIXELES}")
    puntos = []
    for numero, rasgo in campos:
        if numero != 2:
            continue
        rasgo = dict(_campos(rasgo))
        if rasgo.get(3) != 1:
            raise ValueError("trae una geometría que no es de puntos")
        geometria, i, x, y = rasgo[4], 0, 0, 0
        while i < len(geometria):
            orden, i = _varint(geometria, i)
            if orden & 7 != 1:  # MoveTo
                raise ValueError("orden de geometría inesperada")
            for _ in range(orden >> 3):
                dx, i = _varint(geometria, i)
                dy, i = _varint(geometria, i)
                x += (dx >> 1) ^ -(dx & 1)  # zigzag
                y += (dy >> 1) ^ -(dy & 1)
                puntos.append((x, y))
    return puntos


def celdas_con_registros(clave: str, bbox: list[float], transform: Affine, forma: tuple[int, int],
                         obtener=requests.get, dormir=time.sleep) -> np.ndarray:
    """Rejilla bool (`forma`, `transform` en EPSG:4326): celdas del área donde GBIF tiene registros del grupo.

    El servicio de mapas incluye también los registros con coordenada oculta o imprecisa del grupo.
    """
    oeste, sur, este, norte = bbox
    if oeste >= este or sur >= norte:
        raise ValueError(f"bbox inválido {bbox}: debe ser [lon_min, lat_min, lon_max, lat_max].")
    mosaicos = [(x, y)
                for x in range(int((oeste + 180) // _LADO), min(int((este + 180) // _LADO), 127) + 1)
                for y in range(int((90 - norte) // _LADO), min(int((90 - sur) // _LADO), 63) + 1)]

    def bajar(mosaico):
        x, y = mosaico
        fuente = f"GBIF, mosaico {x}/{y}"
        resp = _pedir(obtener, URL_MOSAICOS.format(x=x, y=y),
                      {"srs": "EPSG:4326", "taxonKey": clave, "checklistKey": COL_XR}, fuente, dormir, lambda r: r)
        if resp.status_code == 204:  # sin registros en este mosaico
            return []
        try:
            puntos = _puntos(resp.content)
        except (ValueError, IndexError, KeyError, TypeError, AttributeError) as e:
            raise RuntimeError(f"respuesta ilegible del servicio {fuente}: {e}") from e
        # fuera de 0..511 es el margen del mosaico: esos puntos los trae el mosaico vecino
        return [(-180 + (x + (px + 0.5) / _PIXELES) * _LADO, 90 - (y + (py + 0.5) / _PIXELES) * _LADO)
                for px, py in puntos if 0 <= px < _PIXELES and 0 <= py < _PIXELES]

    rejilla = np.zeros(forma, dtype=bool)
    with ThreadPoolExecutor(4) as hilos:
        bajados = list(hilos.map(bajar, mosaicos))
    for puntos in bajados:
        for lon, lat in puntos:
            columna, fila = ~transform * (lon, lat)
            if oeste <= lon <= este and sur <= lat <= norte and 0 <= fila < forma[0] and 0 <= columna < forma[1]:
                rejilla[int(fila), int(columna)] = True
    # una clave que el servicio no conoce también da 204; el grupo propuesto siempre tiene registros en el área
    if not rejilla.any():
        raise RuntimeError(f"ningún mosaico del área trae registros del grupo {clave}; revisa la clave y el área.")
    return rejilla
