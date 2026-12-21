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
           "duplicado", "atipico_geografico", "fuera_de_fechas", "coord_oculta", "incertidumbre_alta")
# en_mar la marca mapasbio.qgis.capas.marcar_en_mar (requiere QGIS), no marcar_registros.
MOTIVOS_EXCLUIBLES = MOTIVOS + ("en_mar",)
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


def marcar_registros(df: pd.DataFrame, fechas: tuple[str, str] | None = None,
                     umbral_incertidumbre_m: float = 10000, decimales_duplicado: int = 4) -> pd.DataFrame:
    """Marca (no borra) cada registro con los motivos de MOTIVOS.

    decimales_duplicado: 4 ≈ 11 m, 3 ≈ 110 m (misma especie, coordenada redondeada y fecha).
    umbral_incertidumbre_m: incertidumbre declarada desde la que se marca incertidumbre_alta.
    """
    out = df.copy().reset_index(drop=True)
    lat = pd.to_numeric(out["lat"], errors="coerce")
    lon = pd.to_numeric(out["lon"], errors="coerce")
    ok = lat.notna() & lon.notna()
    m = {"coord_vacia": ~ok}
    m["fuera_de_rango"] = ok & ((lat.abs() > 90) | (lon.abs() > 180))
    m["coord_cero"] = ok & (lat == 0) & (lon == 0)
    # shortcut: aproximación sin tabla de centroides; agregar tablas de centroides e instituciones en v2.
    m["precision_baja"] = ok & (lat.round(2) == lat) & (lon.round(2) == lon)
    clave = pd.DataFrame({"e": out["especie"], "a": lat.round(decimales_duplicado),
                          "o": lon.round(decimales_duplicado), "f": out["fecha"]})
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
    # columna coord_oculta de las descargas; leída de CSV y unida con campo puede ser texto o NaN
    oculta = out["coord_oculta"] if "coord_oculta" in out else pd.Series(False, index=out.index)
    oculta = oculta.astype(str).str.strip().str.lower().isin(["true", "1"])
    # una copia (p. ej. GBIF) de un registro oculto lleva la misma coordenada desplazada
    grupo = clave["e"].astype(str) + "|" + clave["a"].astype(str) + "|" + clave["o"].astype(str) + "|" + clave["f"].astype(str)
    m["coord_oculta"] = oculta | (ok & oculta.groupby(grupo).transform("any"))
    incert = pd.to_numeric(out["incertidumbre_m"], errors="coerce") if "incertidumbre_m" in out \
        else pd.Series(np.nan, index=out.index)
    m["incertidumbre_alta"] = ok & (incert >= umbral_incertidumbre_m)
    for k in MOTIVOS:
        out[f"marca_{k}"] = m[k].astype(bool)
    marcas = pd.DataFrame({k: _marca(out, k) for k in MOTIVOS_EXCLUIBLES})  # conserva marca_en_mar previa
    out["motivos"] = marcas.apply(lambda r: "; ".join(k for k in MOTIVOS_EXCLUIBLES if r[k]), axis=1)
    return out


def _marca(df: pd.DataFrame, motivo: str) -> pd.Series:
    """Columna marca_<motivo>; si falta, nadie está marcado."""
    col = f"marca_{motivo}"
    return df[col].fillna(False).astype(bool) if col in df else pd.Series(False, index=df.index)


def _validar(motivos: list[str]) -> None:
    desconocidos = [x for x in motivos if x not in MOTIVOS_EXCLUIBLES]
    if desconocidos:
        raise ValueError(f"Motivos desconocidos: {desconocidos}")


def aplicar_exclusiones(df: pd.DataFrame, motivos_aprobados: list[str]) -> pd.DataFrame:
    _validar(motivos_aprobados)
    quitar = pd.Series(False, index=df.index)
    for k in motivos_aprobados:
        quitar |= _marca(df, k)
    return df[~quitar].reset_index(drop=True)


def resumen(df: pd.DataFrame) -> dict[str, int]:
    return {k: int(_marca(df, k).sum()) for k in MOTIVOS_EXCLUIBLES}


def guardar_depuracion(marcado: pd.DataFrame, limpio: pd.DataFrame,
                       motivos_aprobados: list[str], ruta_proyecto: Path) -> Path:
    _validar(motivos_aprobados)
    carpeta = Path(ruta_proyecto) / "02_depuracion"
    carpeta.mkdir(parents=True, exist_ok=True)
    marcado.to_csv(carpeta / "registros_marcados.csv", index=False, encoding="utf-8")
    destino = carpeta / "limpio.csv"
    limpio.to_csv(destino, index=False, encoding="utf-8")
    datos = {"motivos": list(motivos_aprobados),
             "conteos": {k: int(_marca(marcado, k).sum()) for k in motivos_aprobados},  # se traslapan
             "total": len(marcado), "conservados": len(limpio)}
    (carpeta / "exclusiones.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino
