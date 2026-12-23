"""Licencia y titular de cada registro (sin QGIS). Ayuda a cumplir las licencias; no es una opinión legal."""
from __future__ import annotations

import re
import time
from pathlib import Path

import pandas as pd
import requests

from mapasbio.descarga import URL_GBIF, URL_INAT, _pedir
from mapasbio.proyecto import escribir_atomico

_CLAVE = ["id_registro", "fuente"]
_DATOS = ["license", "titular"]
_NO_COMERCIAL = re.compile(r"(^|-)(nc|non-?commercial|no-comercial|sin-fines-(de-lucro|lucrativos))($|-)")
# Se compara el texto completo: "cc-by-nd" o "cc-by con condiciones" no son "cc-by".
_COMERCIAL = re.compile(
    r"(cc0|cc-zero|cc-by(-sa)?)(-\d-\d)?(-mx)?"
    r"|https?-creativecommons-org-(licenses-by(-sa)?|publicdomain-(zero|mark))(-\d-\d)?(-mx)?(-legalcode)?"
    r"|dominio-público|public-domain|sin-restricciones|licencia-copernicus-dem")


def permite_comercial(licencia) -> bool | None:
    """True si la licencia permite uso comercial, False si es NC, None si está vacía, es ND o no se conoce."""
    if not isinstance(licencia, str):
        return None
    texto = "-".join(p for p in re.split(r"[\W_]+", licencia.lower()) if p)
    if _NO_COMERCIAL.search(texto):
        return False
    return True if _COMERCIAL.fullmatch(texto) else None


def _leer_csv(archivo: Path) -> pd.DataFrame:
    return pd.read_csv(archivo, dtype=str, keep_default_na=False, encoding="utf-8")


def _claves(df: pd.DataFrame) -> list[tuple[str, str]]:
    """(id_registro, fuente en minúsculas): el mismo id puede existir en GBIF y en iNaturalist."""
    return [(str(i), str(f).lower()) for i, f in zip(df["id_registro"], df["fuente"])]


def _consultadas(ruta: Path) -> pd.DataFrame:
    archivo = Path(ruta) / "02_depuracion" / "licencias.csv"
    return _leer_csv(archivo) if archivo.exists() else pd.DataFrame(columns=_CLAVE + _DATOS)


def _columna(df: pd.DataFrame, nombre: str) -> list[str]:
    return df[nombre].fillna("").astype(str).tolist() if nombre in df else [""] * len(df)


def leer_licencias(ruta: Path, df: pd.DataFrame) -> pd.DataFrame:
    """Copia de df con `license` y `titular`: de sus columnas o, si vienen vacías, de 02_depuracion/licencias.csv
    por id_registro y fuente; "" si no se saben."""
    previas = _consultadas(ruta)
    previas = dict(zip(_claves(previas), previas[_DATOS].values.tolist()))
    claves, out = _claves(df), df.copy()
    for i, nombre in enumerate(_DATOS):
        out[nombre] = [v or previas.get(k, ["", ""])[i] for v, k in zip(_columna(df, nombre), claves)]
    return out


def _resultados(datos, servicio: str) -> list:
    """Los `results` de la respuesta. Sin esa lista es un error, no un "no existe": quedaría vacío para siempre."""
    if not isinstance(datos, dict) or not isinstance(datos.get("results"), list):
        raise RuntimeError(f"{servicio}: la respuesta no trae la lista de registros; vuelve a intentarlo más tarde "
                           "(no se guardó nada).")
    return datos["results"]


def _gbif(ids: list[str], obtener, dormir, pagina: int) -> dict:
    servicio = f"GBIF, licencias, bloque {pagina}"
    datos = _pedir(obtener, URL_GBIF, [("gbifId", i) for i in ids] + [("limit", 300)], servicio, dormir)
    return {str(r.get("gbifID", r.get("key"))): (r.get("license"), r.get("rightsHolder") or r.get("recordedBy"))
            for r in _resultados(datos, servicio)}


def _inaturalist(ids: list[str], obtener, dormir, pagina: int) -> dict:
    if pagina > 1:
        dormir(1)  # iNaturalist pide no más de una petición por segundo
    servicio = f"iNaturalist, licencias, bloque {pagina}"
    datos = _pedir(obtener, URL_INAT, {"id": ",".join(ids), "per_page": 200}, servicio, dormir)
    return {str(r["id"]): (r.get("license_code"), (r.get("user") or {}).get("name")
                           or (r.get("user") or {}).get("login"))
            for r in _resultados(datos, servicio)}


def completar_licencias(ruta: Path, obtener=requests.get, dormir=time.sleep) -> Path:
    """Escribe 02_depuracion/licencias.csv (id_registro, fuente, license, titular) con lo que falte de los
    registros de GBIF e iNaturalist de limpio.csv, que no se modifica.

    Falta el registro sin `titular` en limpio.csv que no esté ya en licencias.csv. Las demás fuentes (campo,
    SNIB, manual) no se consultan. Un registro que se pide y el servicio no devuelve queda con los campos
    vacíos, para no volver a pedirlo. Si una petición falla, no se escribe nada.
    """
    limpio = _leer_csv(Path(ruta) / "02_depuracion" / "limpio.csv")
    previas = _consultadas(ruta)
    vistas = set(_claves(previas))
    pendientes: dict[str, dict[str, str]] = {"gbif": {}, "inaturalist": {}}  # fuente -> {id: fuente como viene}
    for (ident, fuente), original, titular in zip(_claves(limpio), limpio["fuente"], _columna(limpio, "titular")):
        if fuente in pendientes and ident.isdigit() and not titular and (ident, fuente) not in vistas:
            pendientes[fuente][ident] = original

    filas = []
    for fuente, pedir, bloque in (("gbif", _gbif, 100), ("inaturalist", _inaturalist, 200)):
        ids = list(pendientes[fuente])
        for i in range(0, len(ids), bloque):
            parte = ids[i:i + bloque]
            hallados = pedir(parte, obtener, dormir, i // bloque + 1)
            filas += [(k, pendientes[fuente][k], *hallados.get(k, ("", ""))) for k in parte]
    todas = pd.concat([previas, pd.DataFrame(filas, columns=_CLAVE + _DATOS)], ignore_index=True)
    return escribir_atomico(Path(ruta) / "02_depuracion" / "licencias.csv",
                            lambda archivo: todas.to_csv(archivo, index=False, encoding="utf-8"))


def guardar_titulares(ruta: Path) -> Path:
    """Escribe 06_web/titulares.csv (fuente, license, titular) para dar crédito junto al mapa público.

    Es para publicarse: solo esas tres columnas de limpio.csv y licencias.csv, sin repetir y en orden alfabético (el
    orden de los registros también es un dato). Los registros sin titular no salen."""
    df = leer_licencias(ruta, _leer_csv(Path(ruta) / "02_depuracion" / "limpio.csv"))[["fuente", *_DATOS]]
    df = df.apply(lambda c: c.str.strip())
    df = df[df["titular"] != ""].drop_duplicates().sort_values(["fuente", *_DATOS])
    return escribir_atomico(Path(ruta) / "06_web" / "titulares.csv",
                            lambda archivo: df.to_csv(archivo, index=False, encoding="utf-8"))
