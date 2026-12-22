"""Genera mapasbio/datos/capitales.csv y centroides.csv desde Natural Earth (dominio público).

Uso (requiere internet): python herramientas/generar_referencias.py
Los GeoJSON se leen en memoria; solo se escriben las dos tablas.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import requests

URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/{}.geojson"
DATOS = Path(__file__).resolve().parent.parent / "mapasbio" / "datos"


def _entidades(nombre: str) -> list[dict]:
    resp = requests.get(URL.format(nombre), headers={"User-Agent": "mapas-biodiversidad-qgis/0.1"}, timeout=300)
    resp.raise_for_status()
    return resp.json()["features"]


def _centroide(geometria: dict) -> tuple[float, float]:
    """(lat, lon) ponderado por área de todas las partes; los huecos restan.

    shortcut: área plana en grados (como el centroide de un SIG en EPSG:4326); para un centro
    geodésico habría que proyectar cada país.
    """
    poligonos = geometria["coordinates"] if geometria["type"] == "MultiPolygon" else [geometria["coordinates"]]
    areas, xs, ys = [], [], []
    for anillos in poligonos:
        for i, anillo in enumerate(anillos):
            p = np.asarray(anillo, dtype=float)
            x0, y0 = p[0]
            x, y = p[:, 0] - x0, p[:, 1] - y0  # relativo al primer vértice: evita perder precisión
            cruz = x[:-1] * y[1:] - x[1:] * y[:-1]
            area = cruz.sum() / 2
            if area == 0:
                continue
            areas.append(abs(area) if i == 0 else -abs(area))
            xs.append(x0 + ((x[:-1] + x[1:]) * cruz).sum() / (6 * area))
            ys.append(y0 + ((y[:-1] + y[1:]) * cruz).sum() / (6 * area))
    xs = np.array(xs)
    if xs.max() - xs.min() > 180:  # partes a ambos lados del antimeridiano (Fiyi, Rusia, EE. UU.)
        xs = np.where(xs < 0, xs + 360, xs)
    lon = np.average(xs, weights=areas)
    return float(np.average(ys, weights=areas)), float((lon + 180) % 360 - 180)


def _guardar(filas: list[dict], columnas: list[str], nombre: str) -> None:
    df = pd.DataFrame(filas, columns=columnas)
    df[["lat", "lon"]] = df[["lat", "lon"]].round(5)
    df = df.sort_values(columnas, kind="stable")
    DATOS.mkdir(exist_ok=True)
    with open(DATOS / nombre, "w", encoding="utf-8", newline="") as f:
        df.to_csv(f, index=False, lineterminator="\n")
    print(nombre, len(df))


def main() -> None:
    capitales = []
    for e in _entidades("ne_10m_populated_places_simple"):
        p = e["properties"]
        if "capital" in p["featurecla"].lower():
            lon, lat = e["geometry"]["coordinates"]
            capitales.append({"nombre": p["name"], "pais": p["adm0name"], "lat": lat, "lon": lon})
    _guardar(capitales, ["nombre", "pais", "lat", "lon"], "capitales.csv")

    centroides = []
    for archivo, tipo in (("ne_10m_admin_0_countries", "pais"), ("ne_10m_admin_1_states_provinces", "estado")):
        for e in _entidades(archivo):
            p = {k.lower(): v for k, v in e["properties"].items()}  # admin_0 usa mayúsculas
            # país en español; estado con su nombre local (name_es llama "México" a la Ciudad de México)
            nombre = p.get("name_es") or p["admin"] if tipo == "pais" else p.get("name")
            if not nombre:  # islotes sueltos sin nombre en admin_1: no son un estado
                continue
            if nombre == "Distrito Federal" and p["admin"] == "Mexico":  # nombre anterior a 2016
                nombre = "Ciudad de México"
            lat, lon = _centroide(e["geometry"])
            centroides.append({"nombre": nombre, "tipo": tipo,
                               "pais": p["admin"], "lat": lat, "lon": lon})
    _guardar(centroides, ["nombre", "tipo", "pais", "lat", "lon"], "centroides.csv")


if __name__ == "__main__":
    main()
