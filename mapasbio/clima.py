"""Clima de CHELSA-bioclim 2.1 (1981-2010): baja solo el recorte del área (sin QGIS)."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window, from_bounds

from mapasbio.capas_registro import registrar_capa
from mapasbio.mapa_textos import leer_capas
from mapasbio.proyecto import escribir_atomico

# 15 de las 19, en orden de preferencia. bio08, bio09, bio18 y bio19 quedan fuera (ver fuentes.md).
VARIABLES = {
    "bio01": "temperatura media anual",
    "bio12": "precipitación anual",
    "bio04": "estacionalidad de la temperatura",
    "bio15": "estacionalidad de la precipitación",
    "bio05": "temperatura máxima del mes más cálido",
    "bio06": "temperatura mínima del mes más frío",
    "bio07": "amplitud anual de la temperatura",
    "bio02": "amplitud diurna media",
    "bio03": "isotermalidad",
    "bio13": "precipitación del mes más lluvioso",
    "bio14": "precipitación del mes más seco",
    "bio16": "precipitación del trimestre más lluvioso",
    "bio17": "precipitación del trimestre más seco",
    "bio10": "temperatura media del trimestre más cálido",
    "bio11": "temperatura media del trimestre más frío",
}
_URL = ("/vsicurl/https://zhc-c.s3.cloud.switch.ch/chelsa02/chelsa/global/bioclim/"
        "{v}/1981-2010/CHELSA_{v}_1981-2010_V.2.1.tif")
_FUENTE = ("CHELSA-bioclim 2.1, 1981-2010: Brun, P., Zimmermann, N. E., Hari, C., Pellissier, L. y Karger, D. N. "
           "(2022). CHELSA-BIOCLIM+. EnviDat. https://doi.org/10.16904/envidat.332")


def bajar_clima(ruta: Path, bbox: list[float], abrir=rasterio.open) -> dict[str, Path]:
    """Guarda en 00_originales/capas/chelsa/ el recorte de cada variable para bbox [lon_min, lat_min,
    lon_max, lat_max] y lo registra en capas.json. Lo ya bajado no se vuelve a pedir."""
    ruta = Path(ruta)
    bbox = [float(x) for x in bbox]
    marca = hashlib.sha1(json.dumps(bbox).encode()).hexdigest()[:8]
    registradas = {c.get("ruta") for c in leer_capas(ruta)}
    archivos = {}
    for v, nombre in VARIABLES.items():
        relativa = f"00_originales/capas/chelsa/{v}_{marca}.tif"
        archivo = archivos[v] = ruta / relativa
        nuevo = not archivo.exists()
        if nuevo:
            try:
                _recortar(_URL.format(v=v), bbox, archivo, abrir)
            except Exception as e:
                raise RuntimeError(f"No se pudo bajar {v} ({nombre}) de CHELSA: {e}. Vuelve a intentarlo: "
                                   "las variables ya bajadas no se piden otra vez.") from e
        if nuevo or relativa not in registradas:  # así la fecha registrada es la de la descarga
            registrar_capa(ruta, archivo, "EPSG:4326", _FUENTE, "CC0 1.0")
    return archivos


def _recortar(url: str, bbox: list[float], destino: Path, abrir) -> None:
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_TIMEOUT=60):
        with abrir(url) as r:
            w = from_bounds(*bbox, transform=r.transform)
            # hacia afuera, en la rejilla original: el recorte cubre todo el bbox. Las rejillas de CHELSA difieren entre
            # sí en el decimal 14: sin redondear, un bbox en el borde de una celda daría recortes de distinto tamaño
            col, fila = (math.floor(round(x, 6)) for x in (w.col_off, w.row_off))
            ventana = Window(col, fila, math.ceil(round(w.col_off + w.width, 6)) - col,
                             math.ceil(round(w.row_off + w.height, 6)) - fila).intersection(Window(0, 0, r.width, r.height))
            datos = r.read(1, window=ventana)
            perfil = {"driver": "GTiff", "height": datos.shape[0], "width": datos.shape[1], "count": 1,
                      "dtype": datos.dtype, "crs": r.crs, "transform": r.window_transform(ventana),
                      "nodata": r.nodata, "compress": "deflate"}
            escalas, desplazamientos = r.scales, r.offsets

    def escribir(temporal):
        with rasterio.open(temporal, "w", **perfil) as d:
            d.write(datos, 1)
            d.scales, d.offsets = escalas, desplazamientos

    escribir_atomico(destino, escribir)


def leer_pila(archivos: dict[str, Path]) -> tuple[np.ndarray, rasterio.Affine]:
    """Pila float32 (n, alto, ancho) en unidades reales (°C, mm...), con NaN donde no hay dato."""
    pila, transform = [], None
    for archivo in archivos.values():
        with rasterio.open(archivo) as r:
            if transform and (r.shape != pila[0].shape or not r.transform.almost_equals(transform, precision=1e-6)):
                raise ValueError(f"{Path(archivo).name} no está en la misma rejilla que las demás variables.")
            a = r.read(1, masked=True)
            transform = transform or r.transform  # siempre la de la primera, difieren en el decimal 14
            pila.append((a.astype("float32") * r.scales[0] + r.offsets[0]).filled(np.nan).astype("float32"))
    return np.stack(pila), transform
