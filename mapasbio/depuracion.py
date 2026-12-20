"""Lectura del CSV de campo y depuración de registros (marcar, aprobar, excluir)."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from mapasbio.descarga import COLUMNAS

MOTIVOS = ("coord_vacia", "fuera_de_rango", "coord_cero", "precision_baja",
           "duplicado", "atipico_geografico", "fuera_de_fechas")
_SINONIMOS = {
    "lat": {"lat", "latitud", "latitude", "decimallatitude"},
    "lon": {"lon", "longitud", "longitude", "decimallongitude", "lng"},
    "especie": {"especie", "species", "scientificname", "nombrecientifico"},
    "fecha": {"fecha", "eventdate", "date"},
    "id_registro": {"idregistro"},
    "institucion": {"institucion"},
    "incertidumbre_m": {"incertidumbrem"},
}
_DMS = re.compile(r"[°'\"]|[NSEWOnsewo]")


def _norm(nombre: str) -> str:
    s = unicodedata.normalize("NFKD", str(nombre))
    return re.sub(r"[\s_\-]", "", "".join(c for c in s if not unicodedata.combining(c)).lower())


def _numero(serie: pd.Series, nombre: str) -> pd.Series:
    serie = serie.str.strip()
    if serie.str.contains(_DMS).any():
        raise ValueError(f"La columna {nombre} parece estar en grados, minutos y segundos; "
                         "conviértela a grados decimales antes de importarla.")
    num = pd.to_numeric(serie.str.replace(",", ".", regex=False), errors="coerce")
    malos = serie[(serie != "") & num.isna()]
    if len(malos):
        raise ValueError(f"Valores no numéricos en {nombre}: {malos.iloc[0]!r}")
    return num


def leer_csv_campo(ruta: Path) -> pd.DataFrame:
    texto = Path(ruta).read_text(encoding="utf-8-sig")
    cab = texto.splitlines()[0] if texto else ""
    sep = ";" if cab.count(";") > cab.count(",") else ","
    crudo = pd.read_csv(Path(ruta), sep=sep, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    col = {}
    for c in crudo.columns:
        for destino, nombres in _SINONIMOS.items():
            if _norm(c) in nombres and destino not in col:
                col[destino] = c
    for obligatoria in ("lat", "lon"):
        if obligatoria not in col:
            raise ValueError(f"El CSV no tiene columna de {'latitud' if obligatoria == 'lat' else 'longitud'}.")
    n = len(crudo)
    vacio = pd.Series([""] * n, index=crudo.index)
    out = pd.DataFrame({d: crudo[col[d]] if d in col else vacio for d in COLUMNAS})
    out["lat"] = _numero(out["lat"], "latitud")
    out["lon"] = _numero(out["lon"], "longitud")
    sin_id = out["id_registro"].str.strip() == ""
    out.loc[sin_id, "id_registro"] = [f"campo-{i + 1}" for i in np.flatnonzero(sin_id)]
    out["fuente"] = "campo"
    return out[COLUMNAS].reset_index(drop=True)


def _haversine_km(lat, lon, lat0, lon0):
    la, lo, la0, lo0 = map(np.radians, (lat, lon, lat0, lon0))
    a = np.sin((la - la0) / 2) ** 2 + np.cos(la0) * np.cos(la) * np.sin((lo - lo0) / 2) ** 2
    return 12742 * np.arcsin(np.sqrt(a))


def marcar_registros(df: pd.DataFrame, fechas: tuple[str, str] | None = None) -> pd.DataFrame:
    out = df.copy().reset_index(drop=True)
    lat = pd.to_numeric(out["lat"], errors="coerce")
    lon = pd.to_numeric(out["lon"], errors="coerce")
    ok = lat.notna() & lon.notna()
    m = {"coord_vacia": ~ok}
    m["fuera_de_rango"] = ok & ((lat.abs() > 90) | (lon.abs() > 180))
    m["coord_cero"] = ok & (lat == 0) & (lon == 0)
    # shortcut: aproximación sin tabla de centroides; agregar tablas de centroides e instituciones en v2.
    m["precision_baja"] = ok & (lat.round(2) == lat) & (lon.round(2) == lon)
    clave = pd.DataFrame({"e": out["especie"], "a": lat.round(4), "o": lon.round(4), "f": out["fecha"]})
    m["duplicado"] = ok & clave.duplicated(keep="first")
    atip = pd.Series(False, index=out.index)
    valido = ok & ~m["fuera_de_rango"]
    for _, idx in out[valido].groupby("especie").groups.items():
        if len(idx) < 10:
            continue
        d = _haversine_km(lat[idx].to_numpy(), lon[idx].to_numpy(), lat[idx].median(), lon[idx].median())
        med = np.median(d)
        mad = np.median(np.abs(d - med))
        if mad > 0:
            atip[idx] = d > med + 3 * mad
    m["atipico_geografico"] = atip
    fdt = pd.Series(False, index=out.index)
    if fechas:
        f = pd.to_datetime(out["fecha"].astype(str).str[:10], errors="coerce", format="%Y-%m-%d")
        fdt = f.notna() & ((f < pd.Timestamp(fechas[0])) | (f > pd.Timestamp(fechas[1])))
    m["fuera_de_fechas"] = fdt
    for k in MOTIVOS:
        out[f"marca_{k}"] = m[k].astype(bool)
    out["motivos"] = out[[f"marca_{k}" for k in MOTIVOS]].apply(
        lambda r: "; ".join(k for k in MOTIVOS if r[f"marca_{k}"]), axis=1)
    return out


def aplicar_exclusiones(df: pd.DataFrame, motivos_aprobados: list[str]) -> pd.DataFrame:
    desconocidos = [x for x in motivos_aprobados if x not in MOTIVOS]
    if desconocidos:
        raise ValueError(f"Motivos desconocidos: {desconocidos}")
    quitar = pd.Series(False, index=df.index)
    for k in motivos_aprobados:
        quitar |= df[f"marca_{k}"]
    return df[~quitar].reset_index(drop=True)


def resumen(df: pd.DataFrame) -> dict[str, int]:
    return {k: int(df[f"marca_{k}"].sum()) for k in MOTIVOS}


def guardar_depuracion(marcado: pd.DataFrame, limpio: pd.DataFrame,
                       motivos_aprobados: list[str], ruta_proyecto: Path) -> Path:
    carpeta = Path(ruta_proyecto) / "02_depuracion"
    carpeta.mkdir(parents=True, exist_ok=True)
    marcado.to_csv(carpeta / "registros_marcados.csv", index=False, encoding="utf-8")
    destino = carpeta / "limpio.csv"
    limpio.to_csv(destino, index=False, encoding="utf-8")
    datos = {"motivos": list(motivos_aprobados),
             "conteos": {k: int(marcado[f"marca_{k}"].sum()) for k in motivos_aprobados}}
    (carpeta / "exclusiones.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino
