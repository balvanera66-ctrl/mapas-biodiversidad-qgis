"""Descarga de registros de GBIF e iNaturalist."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import requests

COLUMNAS = ["id_registro", "especie", "lat", "lon", "fecha", "fuente", "institucion", "incertidumbre_m"]
# Las descargas agregan coord_oculta (bool): True si la fuente publicó coordenadas desplazadas a
# propósito (iNaturalist obscurecido/privado). No está en COLUMNAS porque el CSV de campo no la trae.
_OCULTA = "coord_oculta"
URL_GBIF = "https://api.gbif.org/v1/occurrence/search"
URL_INAT = "https://api.inaturalist.org/v1/observations"
_TOPE_GBIF = 100000  # la API de búsqueda de GBIF no pagina más allá de offset+limit = 100000
_CABECERAS = {"User-Agent": "mapas-biodiversidad-qgis/0.1"}


def _pedir(obtener, url, params, fuente):
    try:
        resp = obtener(url, params=params, headers=_CABECERAS, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except requests.RequestException as e:
        raise RuntimeError(f"sin conexión o error del servicio {fuente}: {e}") from e


def _tabla(filas: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(filas, columns=COLUMNAS + [_OCULTA])
    df[_OCULTA] = df[_OCULTA].astype(bool)
    return df


def descargar_gbif(nombre_aceptado: str, bbox: list[float], obtener=requests.get) -> pd.DataFrame:
    oeste, sur, este, norte = bbox
    filas, offset, truncado = [], 0, False
    while True:
        limite = min(300, _TOPE_GBIF - offset)
        datos = _pedir(obtener, URL_GBIF, {
            "scientificName": nombre_aceptado, "hasCoordinate": "true",
            "occurrenceStatus": "PRESENT",  # sin esto GBIF también devuelve registros de ausencia
            "decimalLongitude": f"{oeste},{este}", "decimalLatitude": f"{sur},{norte}",
            "limit": limite, "offset": offset}, "GBIF")
        for r in datos.get("results", []):
            filas.append({"id_registro": r.get("gbifID", r.get("key")),
                          "especie": r.get("species") or r.get("scientificName"),
                          "lat": r.get("decimalLatitude"), "lon": r.get("decimalLongitude"),
                          "fecha": r.get("eventDate"), "fuente": "GBIF",
                          "institucion": r.get("institutionCode"),
                          "incertidumbre_m": r.get("coordinateUncertaintyInMeters"), _OCULTA: False})
        offset += limite
        if datos.get("endOfRecords", True) or not datos.get("results"):
            break
        if offset >= _TOPE_GBIF:
            truncado = datos.get("count", 0) > _TOPE_GBIF
            break
    df = _tabla(filas)
    df.attrs["truncado"] = truncado  # si es True, recomendar la descarga oficial de GBIF con DOI
    return df


def descargar_inaturalist(nombre_aceptado: str, bbox: list[float], obtener=requests.get,
                          por_pagina: int = 200) -> pd.DataFrame:
    oeste, sur, este, norte = bbox
    filas, ultimo = [], 0
    while True:
        datos = _pedir(obtener, URL_INAT, {
            "taxon_name": nombre_aceptado, "swlat": sur, "swlng": oeste, "nelat": norte,
            "nelng": este, "quality_grade": "research", "per_page": por_pagina,
            "order_by": "id", "order": "asc", "id_above": ultimo}, "iNaturalist")
        res = datos.get("results", [])
        for r in res:
            # sin ubicación: lat/lon NaN. Obscurecidos: coordenadas al azar dentro de una celda de
            # ~0.2°, no NaN; se marcan con coord_oculta y su precisión pública (más grande).
            coords = (r.get("geojson") or {}).get("coordinates") or [None, None]
            oculta = bool(r.get("obscured")) or any(
                r.get(k) in ("obscured", "private") for k in ("geoprivacy", "taxon_geoprivacy"))
            precision = r.get("public_positional_accuracy")
            filas.append({"id_registro": r["id"], "especie": (r.get("taxon") or {}).get("name"),
                          "lat": coords[1], "lon": coords[0], "fecha": r.get("observed_on"),
                          "fuente": "iNaturalist", "institucion": "iNaturalist",
                          "incertidumbre_m": r.get("positional_accuracy") if precision is None else precision,
                          _OCULTA: oculta})
        if len(res) < por_pagina:
            break
        ultimo = res[-1]["id"]
    df = _tabla(filas)
    df[["lat", "lon"]] = df[["lat", "lon"]].apply(pd.to_numeric, errors="coerce")
    return df


def marcar_copias_no_vigentes(df: pd.DataFrame, obtener=requests.get,
                              aprobados: dict[str, str] | None = None) -> pd.DataFrame:
    """Marca las copias (p. ej. de SNIB) de observaciones de iNaturalist que ya no sostienen el registro.

    Para cada fila con `url_origen` a una observación de iNaturalist que no está en la descarga de
    iNaturalist del proyecto, consulta su estado actual: se marca `observacion_no_vigente` si ya no
    existe, si no es de grado de investigación o si su taxón ya no es la `especie` de la fila.
    El taxón se compara a rango de especie (una subespecie de la misma especie sigue vigente) y,
    con `aprobados` (mapasbio.taxonomia.nombres_aprobados), por su nombre aceptado aprobado (un
    sinónimo aprobado también). Agrega el motivo a `motivos`.
    """
    from mapasbio.depuracion import (  # circular
        _claves_aprobadas, _clave, agregar_motivo, binomio_de_trinomio, nombre_aprobado)

    claves = _claves_aprobadas(aprobados or {})

    def especie(nombre):  # a rango de especie solo un trinomio simple; híbridos, cf., etc. quedan tal cual
        aceptado, _ = nombre_aprobado(nombre, claves, subir_a_especie=True)
        return _clave(aceptado or binomio_de_trinomio(nombre) or nombre)

    out = df.copy()
    marca = pd.Series(False, index=out.index)
    if "url_origen" in out:
        obs = out["url_origen"].fillna("").astype(str).str.extract(r"inaturalist\.org/observations/(\d+)")[0]
        presentes = set(out.loc[out["fuente"].astype(str).str.lower() == "inaturalist", "id_registro"].astype(str))
        revisar = obs.notna() & ~obs.isin(presentes)
        pendientes = sorted(set(obs[revisar]), key=int)
        vigentes = {}
        for i in range(0, len(pendientes), 200):
            datos = _pedir(obtener, URL_INAT, {"id": ",".join(pendientes[i:i + 200]), "per_page": 200}, "iNaturalist")
            for o in datos.get("results", []):
                vigentes[str(o["id"])] = (o.get("quality_grade"), (o.get("taxon") or {}).get("name"))
        for k in out.index[revisar]:
            grado, taxon = vigentes.get(obs[k], (None, None))
            marca[k] = not (grado == "research" and taxon and especie(taxon) == especie(out.at[k, "especie"]))
    out["marca_observacion_no_vigente"] = marca.astype(bool)
    return agregar_motivo(out, "observacion_no_vigente")


def guardar_crudo(df: pd.DataFrame, ruta_proyecto, fuente: str) -> Path:
    carpeta = Path(ruta_proyecto) / "00_originales"
    carpeta.mkdir(parents=True, exist_ok=True)
    base, n = f"{fuente}_{date.today().isoformat()}", 1
    destino = carpeta / f"{base}.csv"
    while destino.exists():
        n += 1
        destino = carpeta / f"{base}_{n}.csv"
    df.to_csv(destino, index=False, encoding="utf-8")
    return destino
