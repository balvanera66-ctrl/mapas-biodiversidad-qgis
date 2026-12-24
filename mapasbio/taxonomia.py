"""Resolución taxonómica contra Catalogue of Life (COL XR), el catálogo vigente de GBIF."""
from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path

import requests

URL = "https://api.gbif.org/v2/species/match"
URL_OCURRENCIAS = "https://api.gbif.org/v1/occurrence/search"
FUENTE = "Catalogue of Life eXtended Release"
# sin checklistKey la API de GBIF usa su Backbone, que no se actualiza desde 2023
COL_XR = "7ddf754f-d193-4cc9-b351-99906754a03b"
COLUMNAS = ["nombre_original", "nombre_aceptado", "autoridad", "estado",
            "confianza", "fuente", "fecha_consulta", "nota"]
_SINONIMOS = {"SYNONYM", "HETEROTYPIC_SYNONYM", "HOMOTYPIC_SYNONYM", "PROPARTE_SYNONYM"}
_PARENTESIS = re.compile(r"\([^)]*\)")
_ANIO = re.compile(r",?\s*\b\d{4}\b")


def _limpiar(nombre: str) -> str:
    # shortcut: autores sin paréntesis ni año (p. ej. "Bufo marinus L.") se envían tal cual; GBIF los tolera
    nombre = _ANIO.sub("", _PARENTESIS.sub("", nombre))
    return " ".join(nombre.split())


def nivel(clasificacion: list[dict], rango: str) -> dict:
    """El taxón de ese rango (`{"key", "name", "rank"}`) en una clasificación de COL; {} si no está."""
    return next((c for c in clasificacion if c.get("rank") == rango), {})


def _fila(original: str, r: dict, hoy: str) -> dict:
    usado, diagnostico = r.get("usage") or {}, r.get("diagnostics") or {}
    tipo, estado_col = diagnostico.get("matchType", "NONE"), usado.get("status", "")
    confianza = diagnostico.get("confidence", 0)
    aceptado, autoridad = "", ""
    if tipo == "NONE":
        estado = "NO_ENCONTRADO"
    else:
        # aceptado: conservar el nombre consultado (puede ser infraespecífico); sinónimo: especie aceptada
        aceptado = usado.get("canonicalName", "")
        if estado_col != "ACCEPTED":
            aceptado = nivel(r.get("classification") or [], "SPECIES").get("name") or aceptado
        if tipo in ("FUZZY", "HIGHERRANK") or confianza < 90:
            estado = "REVISAR"
        elif estado_col in _SINONIMOS:
            estado = "SINONIMO"
        elif estado_col == "ACCEPTED":
            estado = "ACEPTADO"
        else:  # provisional, sinónimo ambiguo, mal aplicado…
            estado = "REVISAR"
        valido = usado if estado_col == "ACCEPTED" else r.get("acceptedUsage") or {}
        if estado != "REVISAR" and valido.get("canonicalName") == aceptado:
            autoridad = (valido.get("authorship") or "").strip()
    return {"nombre_original": original, "nombre_aceptado": aceptado, "autoridad": autoridad,
            "estado": estado, "confianza": confianza, "fuente": FUENTE, "fecha_consulta": hoy, "nota": ""}


def _pedir(obtener, url, params=None):
    try:
        resp = obtener(url, params=params, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as e:
        raise RuntimeError(f"sin conexión o error del servicio GBIF ({url}): {e}") from e


def resolver_nombres(nombres: list[str], obtener=requests.get) -> list[dict]:
    hoy = date.today().isoformat()
    filas = []
    for n in nombres:
        r = _pedir(obtener, URL, {"scientificName": _limpiar(n), "checklistKey": COL_XR})
        filas.append(_fila(n, r, hoy))
    return filas


def revisar_en_area(filas: list[dict], bbox: list[float], obtener=requests.get, umbral: float = 0.25) -> list[str]:
    """Compara el nombre aceptado con sus congéneres registrados en GBIF dentro del área.

    El catálogo resuelve nombres sin mirar la geografía: en Yucatán dio Bufo marinus → Rhinella
    marina, pero ahí la especie es R. horribilis (separada en 2016). Si el nombre aceptado tiene menos
    de `umbral` de los registros del género en el área y otra especie tiene más, la fila pasa a
    REVISAR con una nota de conteos, para confirmar la distribución en el catálogo del grupo.
    Devuelve los avisos (uno por fila marcada).
    """
    oeste, sur, este, norte = bbox
    avisos = []
    for f in filas:
        if f["estado"] not in ("ACEPTADO", "SINONIMO") or not f.get("nombre_aceptado"):
            continue
        m = _pedir(obtener, URL, {"scientificName": f["nombre_aceptado"], "checklistKey": COL_XR})
        taxones = m.get("classification") or []
        especie, genero = nivel(taxones, "SPECIES").get("key"), nivel(taxones, "GENUS").get("key")
        if not (especie and genero):
            continue
        datos = _pedir(obtener, URL_OCURRENCIAS, {
            "genusKey": genero, "checklistKey": COL_XR,
            "decimalLatitude": f"{sur},{norte}", "decimalLongitude": f"{oeste},{este}",
            "hasCoordinate": "true", "occurrenceStatus": "PRESENT", "limit": 0,
            "facet": "speciesKey", "facetLimit": 20})
        conteos = {c["name"]: c["count"] for fc in datos.get("facets", [])
                   if fc.get("field") == "SPECIES_KEY" for c in fc.get("counts", [])}
        total, propio = sum(conteos.values()), conteos.get(especie, 0)
        otros = {k: n for k, n in conteos.items() if k != especie}
        if not total or not otros or propio >= umbral * total or max(otros.values()) <= propio:
            continue
        clave = max(otros, key=otros.get)
        otro = _pedir(obtener, URL, {"usageKey": clave, "checklistKey": COL_XR})
        otro = (otro.get("usage") or {}).get("canonicalName", clave)
        f["estado"] = "REVISAR"
        f["nota"] = (f"en el área (GBIF): {f['nombre_aceptado']}: {propio}, {otro}: {otros[clave]} "
                     f"de {total} registros del género; puede ser solo otra especie del género que vive en el área, "
                     "una separación reciente o un nombre de otra región: confirmar en el catálogo del grupo")
        avisos.append(f"{f['nombre_original']}: {f['nota']}")
    return avisos


def guardar_tabla(filas: list[dict], ruta_proyecto: Path) -> Path:
    destino = Path(ruta_proyecto) / "01_taxonomia" / "nombres.csv"
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS)
        w.writeheader()
        w.writerows(filas)
    return destino


def nombres_aprobados(filas, aprobadas: list[str]) -> dict[str, str]:
    """nombre_original -> nombre_aceptado de los nombres que se pueden usar (Aprobación 2).

    `filas`: las de nombres.csv (dicts). Cuentan los ACEPTADO y los SINONIMO con la línea aprobada
    `nombre: <original> → <aceptado> (` en la bitácora; REVISAR y NO_ENCONTRADO no cuentan (el
    taxónomo los pasa a ACEPTADO o SINONIMO al aplicar la decisión aprobada).
    """
    salida = {}
    for f in filas:
        original, aceptado, estado = (f.get(k) if isinstance(f.get(k), str) else ""
                                      for k in ("nombre_original", "nombre_aceptado", "estado"))
        original, aceptado = original.strip(), aceptado.strip()
        if not (original and aceptado):
            continue
        if estado == "ACEPTADO" or (estado == "SINONIMO" and any(
                a.startswith(f"nombre: {original} → {aceptado} (") for a in aprobadas)):
            salida[original] = aceptado
    return salida
