"""AOO y EOO por especie, como apoyo para el artículo (sin QGIS). No es una evaluación de riesgo.

Reglas de las Red List Guidelines de la UICN, versión 16 (marzo de 2024), secciones 4.9 y 4.10; ver
referencias/fuentes.md. Aquí nunca se asigna una categoría: el cálculo cubre solo los registros del
área de estudio.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from mapasbio.correcciones import MANUALES, aplicar_correcciones, coordenada_valida, leer
from mapasbio.proyecto import escribir_atomico

CELDA_M = 2000
SALIDA = "informes/areas_uicn.csv"
COLUMNAS = ["especie", "registros", "coordenadas_distintas", "ocultos", "aoo_km2", "eoo_km2", "eoo_igualada"]


def aoo_km2(x: np.ndarray, y: np.ndarray) -> int:
    """Área de las celdas de 2 × 2 km ocupadas por los puntos (metros): la menor entre varios orígenes."""
    # shortcut: 10 × 10 orígenes cada 200 m, no el mínimo exacto; afinar el paso si un valor queda junto a un umbral
    corridas = range(0, CELDA_M, CELDA_M // 10)
    celdas = min(len(np.unique(np.floor(np.column_stack((x + dx, y + dy)) / CELDA_M), axis=0))
                 for dx in corridas for dy in corridas)
    return celdas * (CELDA_M // 1000) ** 2


def eoo_km2(x: np.ndarray, y: np.ndarray) -> float:
    """Área del polígono convexo mínimo (metros); 0 con menos de tres puntos o todos alineados."""
    puntos = sorted(set(zip(x.tolist(), y.tolist())))

    def cadena(orden):  # cadena monótona de Andrew: media envolvente, sin su último punto
        h = []
        for px, py in orden:
            while len(h) > 1 and ((h[-1][0] - h[-2][0]) * (py - h[-2][1])
                                  <= (h[-1][1] - h[-2][1]) * (px - h[-2][0])):
                h.pop()
            h.append((px, py))
        return h[:-1]

    h = cadena(puntos) + cadena(puntos[::-1])
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(h, h[1:] + h[:1]))) / 2 / 1e6


def _en_metros(lat: np.ndarray, lon: np.ndarray):
    """x, y en una proyección que conserva áreas (Lambert acimutal) centrada en los registros."""
    # longitudes relativas a la primera: una especie a caballo de ±180° no se centra al otro lado del mundo
    lon0 = lon[0] + (((lon - lon[0] + 180) % 360) - 180).mean()
    crs = f"+proj=laea +lat_0={lat.mean()} +lon_0={lon0} +datum=WGS84 +units=m"
    from rasterio.warp import transform  # aquí: web.py lo importa en el Python de QGIS, sin rasterio
    x, y = transform("EPSG:4326", crs, lon.tolist(), lat.tolist())
    return np.asarray(x), np.asarray(y)


def _si(df: pd.DataFrame, columna: str) -> pd.Series:
    """Columna de sí/no como la dejan las descargas y los CSV (True, "True", "1", vacío); si falta, no."""
    if columna not in df:
        return pd.Series(False, index=df.index)
    return df[columna].astype(str).str.strip().str.lower().isin(["true", "1"])


def calcular_areas(df: pd.DataFrame) -> pd.DataFrame:
    """Una fila por especie (columnas COLUMNAS) a partir de especie, lat y lon (grados).

    Los ocultos (coord_oculta, o marca_coord_oculta para sus copias) están desplazados unos 20 km o más:
    no cuentan para la AOO (vacía si no queda ninguno), sí para la EOO. No cuentan los registros sin
    coordenadas válidas ni sin nombre de especie.
    """
    validas = [coordenada_valida(a, b) for a, b in zip(df["lat"], df["lon"])]
    df = df.assign(oculto=_si(df, "coord_oculta") | _si(df, "marca_coord_oculta"))
    df = df[np.array(validas, dtype=bool) & (df["especie"].fillna("").astype(str) != "").to_numpy()]
    filas = []
    for especie, g in df.groupby("especie"):
        lat, lon = g["lat"].astype(float).to_numpy(), g["lon"].astype(float).to_numpy()
        x, y = _en_metros(lat, lon)
        visibles = ~g["oculto"].to_numpy(dtype=bool)
        aoo = aoo_km2(x[visibles], y[visibles]) if visibles.any() else None
        eoo = eoo_km2(x, y)
        igualada = aoo is not None and eoo < aoo  # la AOO es un área dentro de la EOO
        filas.append({"especie": especie, "registros": len(g), "coordenadas_distintas": len(set(zip(lat, lon))),
                      "ocultos": int((~visibles).sum()), "aoo_km2": aoo,
                      "eoo_km2": float(aoo) if igualada else round(eoo, 2), "eoo_igualada": igualada})
    return pd.DataFrame(filas, columns=COLUMNAS).astype({"aoo_km2": "Int64"})


def guardar_areas(ruta: Path) -> Path:
    """Escribe informes/areas_uicn.csv con los registros del mapa final: limpio.csv más las correcciones
    aprobadas. Hay que volver a llamarla si cualquiera de los dos cambia."""
    limpio = Path(ruta) / "02_depuracion" / "limpio.csv"
    if not limpio.exists():
        raise FileNotFoundError(f"Falta 02_depuracion/limpio.csv en {ruta}: genera el limpio (Aprobación 3) "
                                "antes de calcular las áreas.")
    df = pd.read_csv(limpio, dtype=str, keep_default_na=False, encoding="utf-8")
    faltan = [c for c in ("especie", "lat", "lon") if c not in df]
    if faltan:
        raise ValueError(f"02_depuracion/limpio.csv no tiene las columnas: {', '.join(faltan)}.")
    areas = calcular_areas(aplicar_correcciones(df, leer(ruta, MANUALES)))
    destino = Path(ruta) / SALIDA
    destino.parent.mkdir(parents=True, exist_ok=True)
    return escribir_atomico(destino, lambda t: areas.to_csv(t, index=False, encoding="utf-8"))
