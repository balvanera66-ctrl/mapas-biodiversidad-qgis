"""Resolución taxonómica contra GBIF Backbone Taxonomy."""
from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path

import requests

URL = "https://api.gbif.org/v1/species/match"
FUENTE = "GBIF Backbone Taxonomy"
COLUMNAS = ["nombre_original", "nombre_aceptado", "autoridad", "estado",
            "confianza", "fuente", "fecha_consulta"]
_SINONIMOS = {"SYNONYM", "HETEROTYPIC_SYNONYM", "HOMOTYPIC_SYNONYM", "PROPARTE_SYNONYM"}
_PARENTESIS = re.compile(r"\([^)]*\)")
_ANIO = re.compile(r",?\s*\b\d{4}\b")


def _limpiar(nombre: str) -> str:
    # shortcut: autores sin paréntesis ni año (p. ej. "Bufo marinus L.") se envían tal cual; GBIF los tolera
    nombre = _ANIO.sub("", _PARENTESIS.sub("", nombre))
    return " ".join(nombre.split())


def _fila(original: str, r: dict, hoy: str) -> dict:
    tipo, estado_gbif = r.get("matchType", "NONE"), r.get("status", "")
    confianza = r.get("confidence", 0)
    aceptado, autoridad = "", ""
    if tipo == "NONE":
        estado = "NO_ENCONTRADO"
    else:
        # aceptado: conservar el nombre consultado (puede ser infraespecífico); sinónimo: especie aceptada
        aceptado = r.get("canonicalName", "") if estado_gbif == "ACCEPTED" else r.get("species") or r.get("canonicalName", "")
        if tipo in ("FUZZY", "HIGHERRANK") or confianza < 90 or estado_gbif == "DOUBTFUL":
            estado = "REVISAR"
        elif estado_gbif in _SINONIMOS:
            estado = "SINONIMO"
        elif estado_gbif == "ACCEPTED":
            estado = "ACEPTADO"
        else:
            estado = "REVISAR"
        if estado == "ACEPTADO":
            autoridad = r.get("scientificName", "").replace(r.get("canonicalName", ""), "", 1).strip()
    return {"nombre_original": original, "nombre_aceptado": aceptado, "autoridad": autoridad,
            "estado": estado, "confianza": confianza, "fuente": FUENTE, "fecha_consulta": hoy}


def resolver_nombres(nombres: list[str], obtener=requests.get) -> list[dict]:
    hoy = date.today().isoformat()
    filas = []
    for n in nombres:
        try:
            resp = obtener(URL, params={"name": _limpiar(n), "verbose": "true"}, timeout=30)
            resp.raise_for_status()
            filas.append(_fila(n, resp.json(), hoy))
        except requests.RequestException as e:
            raise RuntimeError(f"sin conexión o error del servicio GBIF al consultar '{n}': {e}") from e
    return filas


def guardar_tabla(filas: list[dict], ruta_proyecto: Path) -> Path:
    destino = Path(ruta_proyecto) / "01_taxonomia" / "nombres.csv"
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS)
        w.writeheader()
        w.writerows(filas)
    return destino
