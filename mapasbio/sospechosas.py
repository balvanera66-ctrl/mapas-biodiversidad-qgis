"""Marca coordenadas que quizá no son el sitio de colecta: capital, centroide o institución."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from mapasbio.depuracion import _haversine_km, agregar_motivo
from mapasbio.descarga import INAT_EN_GBIF, _pedir

# tablas de Natural Earth (dominio público), generadas con herramientas/generar_referencias.py
DATOS = Path(__file__).resolve().parent / "datos"
URL_INSTITUCIONES = "https://api.gbif.org/v1/grscicoll/institution"
_OBSERVACION = r"(?:inaturalist\.org|naturalista\.mx)/observations/\d+"


def descargar_instituciones(bbox: list[float], obtener=requests.get, dormir=time.sleep) -> pd.DataFrame:
    """Instituciones activas de GRSciColl (nombre, lat, lon) dentro de bbox. RuntimeError sin conexión."""
    oeste, sur, este, norte = bbox
    filas, offset = [], 0
    while True:
        datos = _pedir(obtener, URL_INSTITUCIONES, {"active": "true", "limit": 1000, "offset": offset},
                       f"GRSciColl, página {offset // 1000 + 1}", dormir)
        for r in datos.get("results", []):
            lat, lon = r.get("latitude"), r.get("longitude")
            if lat is None or lon is None or (lat == 0 and lon == 0):
                continue
            if sur <= lat <= norte and oeste <= lon <= este:
                filas.append({"nombre": r.get("name"), "lat": lat, "lon": lon})
        offset += 1000
        if datos.get("endOfRecords", True) or not datos.get("results"):
            return pd.DataFrame(filas, columns=["nombre", "lat", "lon"])


def _columna(df: pd.DataFrame, nombre: str) -> pd.Series:
    return df[nombre] if nombre in df else pd.Series(None, index=df.index, dtype=object)


def _mas_cercana(lat: np.ndarray, lon: np.ndarray, ref: pd.DataFrame, bloque: int = 500):
    """(metros, posición en ref) de la referencia más cercana a cada punto; inf si no hay o el punto es NaN."""
    metros, cual = np.full(len(lat), np.inf), np.zeros(len(lat), dtype=int)
    rlat, rlon = ref["lat"].to_numpy(float), ref["lon"].to_numpy(float)
    if len(ref):
        for i in range(0, len(lat), bloque):
            d = _haversine_km(lat[i:i + bloque, None], lon[i:i + bloque, None], rlat[None, :], rlon[None, :])
            d = np.where(np.isnan(d), np.inf, d)
            cual[i:i + bloque] = d.argmin(axis=1)
            metros[i:i + bloque] = d.min(axis=1) * 1000
    return metros, cual


def marcar_sospechosas(df: pd.DataFrame, instituciones: pd.DataFrame | None = None,
                       umbral_capital_m: float = 1000, umbral_centroide_m: float = 1000,
                       umbral_institucion_m: float = 100) -> pd.DataFrame:
    """Marca (no borra) cerca_de_capital, cerca_de_centroide y cerca_de_institucion.

    Agrega marca_<motivo>, el motivo en `motivos` y `referencia_cercana`. Córrelo después de
    marcar_registros. Las observaciones de iNaturalist no se marcan: las ubica quien observa. Tampoco
    sus copias, reconocidas por datasetKey, institucion "iNaturalist" o url_origen. instituciones: tabla de descargar_instituciones; None = no evaluado (sin columna).
    """
    out = df.copy()
    lat = pd.to_numeric(out["lat"], errors="coerce")
    lon = pd.to_numeric(out["lon"], errors="coerce")
    observacion = (_columna(out, "fuente").astype(str).str.strip().str.lower().eq("inaturalist")
                   | _columna(out, "datasetKey").eq(INAT_EN_GBIF)
                   # institutionCode de GBIF: crudos sin datasetKey
                   | _columna(out, "institucion").astype(str).str.strip().str.lower().eq("inaturalist")
                   | _columna(out, "url_origen").fillna("").astype(str).str.contains(_OBSERVACION))
    evaluar = ((lat.abs() <= 90) & (lon.abs() <= 180) & ~((lat == 0) & (lon == 0)) & ~observacion).to_numpy()
    la, lo = np.where(evaluar, lat, np.nan), np.where(evaluar, lon, np.nan)

    leer = lambda n: pd.read_csv(DATOS / n, encoding="utf-8", keep_default_na=False)
    capitales, centroides = leer("capitales.csv"), leer("centroides.csv")
    criterios = [("cerca_de_capital", capitales, ["capital"] * len(capitales), umbral_capital_m),
                 ("cerca_de_centroide", centroides,
                  ["centroide de " + ("país" if t == "pais" else t) for t in centroides["tipo"]],
                  umbral_centroide_m)]
    if instituciones is not None:
        criterios.append(("cerca_de_institucion", instituciones, ["institución"] * len(instituciones),
                          umbral_institucion_m))
    referencias = [[] for _ in range(len(out))]
    for motivo, ref, tipos, umbral in criterios:
        metros, cual = _mas_cercana(la, lo, ref)
        marca = metros <= umbral
        nombres = ref["nombre"].tolist()
        for i in np.flatnonzero(marca):
            referencias[i].append(f"{nombres[cual[i]]} ({tipos[cual[i]]}), {metros[i]:.0f} m")
        if motivo == "cerca_de_centroide":
            gbif = pd.to_numeric(_columna(out, "distanceFromCentroidInMeters"), errors="coerce").to_numpy(float)
            solo_gbif = evaluar & ~marca & (gbif <= umbral)
            for i in np.flatnonzero(solo_gbif):
                referencias[i].append(f"centroide según GBIF, {gbif[i]:.0f} m")
            marca = marca | solo_gbif
        out[f"marca_{motivo}"] = marca
        out = agregar_motivo(out, motivo)
    out["referencia_cercana"] = ["; ".join(r) for r in referencias]
    return out
