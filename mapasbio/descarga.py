"""Descarga de registros de GBIF e iNaturalist."""
from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from mapasbio.taxonomia import COL_XR, nivel

COLUMNAS = ["id_registro", "especie", "lat", "lon", "fecha", "fuente", "institucion", "incertidumbre_m"]
# Las descargas agregan coord_oculta (bool): True si la fuente publicó coordenadas desplazadas a
# propósito (iNaturalist obscurecido/privado, o GBIF que lo declara en informationWithheld). No está en
# COLUMNAS porque el CSV de campo no la trae.
_OCULTA = "coord_oculta"
# GBIF agrega sus columnas Darwin Core tal cual: basisOfRecord (fósiles y ejemplares vivos se marcan
# base_no_silvestre), datasetKey y license (para el derived dataset con DOI, ver conteo_derived_dataset),
# distanceFromCentroidInMeters (cerca_de_centroide, ver mapasbio.sospechosas) e informationWithheld
# (coordenada_oculta). `titular` es rightsHolder o, si falta, recordedBy (ver mapasbio.licencias).
EXTRAS_GBIF = ["basisOfRecord", "datasetKey", "license", "distanceFromCentroidInMeters", "informationWithheld",
               "titular"]
URL_GBIF = "https://api.gbif.org/v1/occurrence/search"
URL_INAT = "https://api.inaturalist.org/v1/observations"
_TOPE_GBIF = 100000  # la API de búsqueda de GBIF no pagina más allá de offset+limit = 100000
URL_GBIF_DATASET = "https://api.gbif.org/v1/dataset/"
URL_GBIF_REGISTRO = "https://api.gbif.org/v1/occurrence/"
# GBIF publica las observaciones de grado de investigación de iNaturalist en este conjunto
INAT_EN_GBIF = "50c9509d-22c7-4a22-a47d-8c48425ef4a7"
_CABECERAS = {"User-Agent": "mapas-biodiversidad-qgis/0.1"}
_REINTENTOS = 3  # esperas de 1, 2 y 4 s (o lo que pida Retry-After)
_ESPERA_MAX = 60  # si el servicio pide esperar más, se falla con un error claro en vez de colgarse


def _pedir(obtener, url, params, fuente, dormir=time.sleep, leer=lambda r: r.json()):
    """JSON de una petición (o lo que saque `leer` de la respuesta);
    reintenta timeouts, caídas de conexión, 429 y 5xx. `fuente` nombra la página.
    """
    for intento in range(_REINTENTOS + 1):
        try:
            resp = obtener(url, params=params, headers=_CABECERAS, timeout=30)
            resp.raise_for_status()
            return leer(resp)
        except requests.RequestException as e:
            codigo = getattr(e.response, "status_code", None)
            pasajero = isinstance(e, (requests.Timeout, requests.ConnectionError)) or codigo == 429 or \
                (codigo or 0) >= 500
            if not pasajero or intento == _REINTENTOS:
                raise RuntimeError(f"sin conexión o error del servicio {fuente} tras {intento + 1} "
                                   f"{'intento' if intento == 0 else 'intentos'}: {e}") from e
            pide = str(getattr(e.response, "headers", {}).get("Retry-After", "")).strip()
            if pide.isdigit() and int(pide) > _ESPERA_MAX:
                raise RuntimeError(f"el servicio {fuente} pide esperar {int(pide)} s antes de otra petición; "
                                   "vuelve a intentarlo más tarde (no se guardó nada).") from e
            dormir(max(2 ** intento, int(pide)) if pide.isdigit() else 2 ** intento)


def coordenada_oculta(informacion) -> bool:
    """El informationWithheld de GBIF dice que la coordenada se desplazó (la incertidumbre sola no basta)."""
    return "coordinate uncertainty increased" in str(informacion).lower()


def _tabla(filas: list[dict], extras: tuple = ()) -> pd.DataFrame:
    df = pd.DataFrame(filas, columns=COLUMNAS + [_OCULTA] + list(extras))
    df[_OCULTA] = df[_OCULTA].astype(bool)
    return df


def descargar_gbif(nombre_aceptado: str, bbox: list[float], obtener=requests.get,
                   dormir=time.sleep) -> pd.DataFrame:
    oeste, sur, este, norte = bbox
    filas, offset, truncado, pagina = [], 0, False, 0
    while True:
        pagina += 1
        limite = min(300, _TOPE_GBIF - offset)
        datos = _pedir(obtener, URL_GBIF, {
            "scientificName": nombre_aceptado, "checklistKey": COL_XR, "hasCoordinate": "true",
            "occurrenceStatus": "PRESENT",  # sin esto GBIF también devuelve registros de ausencia
            "decimalLongitude": f"{oeste},{este}", "decimalLatitude": f"{sur},{norte}",
            "limit": limite, "offset": offset}, f"GBIF, página {pagina}", dormir)
        for r in datos.get("results", []):
            # `species` es la del Backbone viejo; la del catálogo vigente viene en classifications
            taxones = ((r.get("classifications") or {}).get(COL_XR) or {}).get("classification") or []
            filas.append({"id_registro": r.get("gbifID", r.get("key")),
                          "especie": nivel(taxones, "SPECIES").get("name") or r.get("species")
                          or r.get("scientificName"),
                          "lat": r.get("decimalLatitude"), "lon": r.get("decimalLongitude"),
                          "fecha": r.get("eventDate"), "fuente": "GBIF",
                          "institucion": r.get("institutionCode"),
                          "incertidumbre_m": r.get("coordinateUncertaintyInMeters"),
                          _OCULTA: coordenada_oculta(r.get("informationWithheld")),
                          **{k: r.get(k) for k in EXTRAS_GBIF},
                          "titular": r.get("rightsHolder") or r.get("recordedBy")})
        offset += limite
        if datos.get("endOfRecords", True) or not datos.get("results"):
            break
        if offset >= _TOPE_GBIF:
            truncado = datos.get("count", 0) > _TOPE_GBIF
            break
    df = _tabla(filas, EXTRAS_GBIF)
    df.attrs["truncado"] = truncado  # si es True, recomendar la descarga oficial de GBIF con DOI
    return df


def descargar_inaturalist(nombre_aceptado: str, bbox: list[float], obtener=requests.get,
                          por_pagina: int = 200, dormir=time.sleep) -> pd.DataFrame:
    oeste, sur, este, norte = bbox
    filas, ultimo, pagina = [], 0, 0
    while True:
        if pagina:
            dormir(1)  # iNaturalist pide no más de una petición por segundo
        pagina += 1
        datos = _pedir(obtener, URL_INAT, {
            "taxon_name": nombre_aceptado, "swlat": sur, "swlng": oeste, "nelat": norte,
            "nelng": este, "quality_grade": "research", "per_page": por_pagina,
            "order_by": "id", "order": "asc", "id_above": ultimo}, f"iNaturalist, página {pagina}", dormir)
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
                          _OCULTA: oculta,
                          # license_code nulo = todos los derechos reservados: queda vacío
                          "license": r.get("license_code"),
                          "titular": (r.get("user") or {}).get("name") or (r.get("user") or {}).get("login")})
        if len(res) < por_pagina:
            break
        ultimo = res[-1]["id"]
    df = _tabla(filas, ("license", "titular"))
    df[["lat", "lon"]] = df[["lat", "lon"]].apply(pd.to_numeric, errors="coerce")
    return df


def marcar_copias_no_vigentes(df: pd.DataFrame, obtener=requests.get,
                              aprobados: dict[str, str] | None = None, dormir=time.sleep) -> pd.DataFrame:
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
            if i:
                dormir(1)  # iNaturalist pide no más de una petición por segundo
            datos = _pedir(obtener, URL_INAT, {"id": ",".join(pendientes[i:i + 200]), "per_page": 200},
                           f"iNaturalist, página {i // 200 + 1}", dormir)
            for o in datos.get("results", []):
                vigentes[str(o["id"])] = (o.get("quality_grade"), (o.get("taxon") or {}).get("name"))
        for k in out.index[revisar]:
            grado, taxon = vigentes.get(obs[k], (None, None))
            marca[k] = not (grado == "research" and taxon and especie(taxon) == especie(out.at[k, "especie"]))
    out["marca_observacion_no_vigente"] = marca.astype(bool)
    return agregar_motivo(out, "observacion_no_vigente")


def conteo_derived_dataset(limpio: pd.DataFrame, obtener=requests.get, dormir=time.sleep,
                           usados=None) -> pd.DataFrame:
    """datasetKey, count y titulo de los registros de GBIF de limpio.csv, para registrar un "derived
    dataset" con DOI en GBIF (https://www.gbif.org/derived-dataset/register). Misma forma que
    informes/gbif_derived_dataset.csv de los proyectos.

    Solo cuentan las filas de fuente GBIF, con su `datasetKey` (las copias de iNaturalist en GBIF ya
    traen el de "iNaturalist Research-grade Observations"); si falta (crudos de antes) se consulta por
    su id. Las observaciones bajadas de la API de iNaturalist NO cuentan: GBIF solo recibe parte de
    ellas (licencias CC0, CC BY y CC BY-NC, con retraso) y la descarga no dice cuáles; su número queda
    en attrs["inat_sin_verificar"]. Campo, SNIB y UNAM no están en GBIF. Un registro que GBIF ya no
    tiene (404) no detiene la tabla: su id queda en attrs["faltan"]. Lee limpio.csv con
    dtype={"id_registro": str}.

    usados: ruta de informes/gbif_registros_usados.csv (gbifID, datasetKey) de una corrida anterior; si
    existe, los registros que aparecen ahí toman su datasetKey sin consultar a GBIF.
    """
    fuente = limpio["fuente"].fillna("").astype(str).str.lower()
    clave = limpio["datasetKey"] if "datasetKey" in limpio else pd.Series(None, index=limpio.index, dtype=object)
    clave = clave.where(fuente == "gbif").astype(object)
    if usados is not None and Path(usados).exists():
        previos = pd.read_csv(usados, dtype=str, keep_default_na=False, encoding="utf-8")
        if not {"gbifID", "datasetKey"} <= set(previos.columns):
            raise ValueError(f"{Path(usados).name} debe tener las columnas gbifID y datasetKey; "
                             f"tiene {list(previos.columns)}.")
        previos = previos[previos["datasetKey"].str.strip() != ""].drop_duplicates("gbifID")
        vacia = (fuente == "gbif") & (clave.isna() | (clave.astype(str).str.strip() == ""))
        conocida = limpio["id_registro"].astype(str).map(previos.set_index("gbifID")["datasetKey"])
        clave = clave.where(~(vacia & conocida.notna()), conocida)
    faltan = []
    # shortcut: una consulta por registro de GBIF sin datasetKey ni par en usados; con miles conviene volver a descargar
    for k in limpio.index[(fuente == "gbif") & (clave.isna() | (clave.astype(str).str.strip() == ""))]:
        idr = str(limpio.at[k, "id_registro"])
        try:
            clave[k] = _pedir(obtener, URL_GBIF_REGISTRO + idr, {}, f"GBIF, registro {idr}", dormir)["datasetKey"]
        except RuntimeError as e:
            if getattr(getattr(e.__cause__, "response", None), "status_code", None) != 404:
                raise
            clave[k] = None
            faltan.append(idr)
    conteo = clave.dropna().groupby(clave.dropna()).size()
    tabla = pd.DataFrame({"datasetKey": conteo.index, "count": conteo.values})
    tabla = tabla.sort_values("count", ascending=False, kind="stable").reset_index(drop=True)
    tabla["titulo"] = [_pedir(obtener, URL_GBIF_DATASET + k, {}, f"GBIF, conjunto {k}", dormir).get("title", "")
                       for k in tabla["datasetKey"]]
    tabla.attrs["inat_sin_verificar"] = int((fuente == "inaturalist").sum())
    tabla.attrs["faltan"] = faltan
    return tabla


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
