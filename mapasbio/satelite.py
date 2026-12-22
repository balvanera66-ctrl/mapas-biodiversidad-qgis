"""Percepción remota: búsqueda STAC (Planetary Computer), NDVI y composiciones con máscara de nubes."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds

URL_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"

COMPOSICIONES = {
    "sentinel-2-l2a": {
        "color_natural": ["B04", "B03", "B02"], "falso_color": ["B08", "B04", "B03"],
        "rojo": "B04", "nir": "B08", "nubes": "SCL", "clases_nube": [3, 8, 9, 10],
    },
    "landsat-c2-l2": {
        "color_natural": ["red", "green", "blue"], "falso_color": ["nir08", "red", "green"],
        "rojo": "red", "nir": "nir08", "nubes": "qa_pixel", "bits_nube": [1, 3, 4],
    },
}


def buscar_escenas(bbox, fechas, coleccion, max_nubes=20, cliente=None):
    if coleccion not in COMPOSICIONES:
        raise ValueError(f"Colección no soportada: {coleccion}. Use {sorted(COMPOSICIONES)}")
    try:
        if cliente is None:
            import planetary_computer
            import pystac_client
            cliente = pystac_client.Client.open(URL_STAC, modifier=planetary_computer.sign_inplace)
        items = list(cliente.search(
            collections=[coleccion], bbox=list(bbox), datetime=f"{fechas[0]}/{fechas[1]}",
            query={"eo:cloud_cover": {"lt": max_nubes}}).items())
    except (OSError, ConnectionError) as e:  # requests/urllib3 errors derivan de OSError
        raise RuntimeError(f"sin conexión al catálogo STAC: {e}") from e
    except Exception as e:  # APIError de pystac_client (401, 5xx): se traduce; un error propio, no
        if not type(e).__module__.startswith("pystac_client"):
            raise
        raise RuntimeError(f"el catálogo STAC respondió con un error: {e}") from e
    escenas = [{"id": i.id, "fecha": str(i.properties["datetime"])[:10],
                "nubes": float(i.properties["eo:cloud_cover"]), "coleccion": coleccion,
                "baseline": i.properties.get("s2:processing_baseline"),
                "assets": {k: a.href for k, a in i.assets.items()}} for i in items]
    return sorted(escenas, key=lambda e: e["nubes"])


def ndvi(rojo, nir):
    rojo = np.asarray(rojo, dtype=np.float32)
    nir = np.asarray(nir, dtype=np.float32)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = (nir - rojo) / (nir + rojo)
    r[(nir + rojo) == 0] = np.nan
    return r.astype(np.float32)


def _coleccion(escena):
    for nombre, c in COMPOSICIONES.items():
        if c["nubes"] in escena["assets"]:
            return nombre
    raise ValueError("No se reconoce la colección de la escena (falta SCL o qa_pixel)")


def _leer(href, bbox, forma=None):
    """Lee la ventana de bbox (EPSG:4326). Con `forma`, remuestrea (vecino más cercano) a esa forma."""
    with rasterio.open(href) as src:
        win = from_bounds(*transform_bounds("EPSG:4326", src.crs, *bbox), transform=src.transform)
        win = win.round_offsets().round_lengths()
        if forma is None:
            return src.read(1, window=win, boundless=True), src.window_transform(win), src.crs, src.nodata
        return src.read(1, window=win, boundless=True, out_shape=forma,
                        resampling=rasterio.enums.Resampling.nearest)


def _mascara(escena, coleccion, bbox, forma):
    c = COMPOSICIONES[coleccion]
    qa = _leer(escena["assets"][c["nubes"]], bbox, forma)
    if "clases_nube" in c:
        return np.isin(qa, c["clases_nube"])
    # bit 0 = relleno (fuera de la escena), además de nube dilatada/nube/sombra
    return ((qa[..., None] >> np.array([0] + c["bits_nube"])) & 1).any(axis=-1)


def _validar_salida(salida):
    salida = Path(salida)
    if "00_originales" in salida.parts:
        raise ValueError("No se escribe en 00_originales/: los datos originales son de solo lectura")
    salida.parent.mkdir(parents=True, exist_ok=True)
    return salida


def _escribir(salida, arrays, transform, crs, dtype, nodata):
    with rasterio.open(salida, "w", driver="GTiff", height=arrays[0].shape[0], width=arrays[0].shape[1],
                       count=len(arrays), dtype=dtype, crs=crs, transform=transform,
                       nodata=nodata, compress="deflate") as d:
        for i, a in enumerate(arrays, 1):
            d.write(a.astype(dtype), i)
    return salida


def componer(escena, bandas, bbox, salida):
    salida = _validar_salida(salida)
    coleccion = _coleccion(escena)
    leidas = [_leer(escena["assets"][b], bbox) for b in bandas]
    _, transform, crs, _ = leidas[0]
    forma = leidas[0][0].shape
    nube = _mascara(escena, coleccion, bbox, forma)
    arrays = [np.where(nube, 0, a[0]) for a in leidas]  # nodata 0 para bandas uint16
    return _escribir(salida, arrays, transform, crs, leidas[0][0].dtype, 0)


def _tiene_offset_s2(escena):
    """Baseline >= 04.00 (adquiridas desde 2022-01-25) llevan offset de 1000."""
    baseline = escena.get("baseline")
    if baseline:
        return str(baseline) >= "04.00"
    return escena["fecha"] >= "2022-01-25"


def calcular_ndvi_raster(escena, bbox, salida):
    salida = _validar_salida(salida)
    coleccion = _coleccion(escena)
    c = COMPOSICIONES[coleccion]
    rojo, transform, crs, nodata = _leer(escena["assets"][c["rojo"]], bbox)
    nir = _leer(escena["assets"][c["nir"]], bbox, rojo.shape)
    nd = 0 if nodata is None else nodata
    vacio = (rojo == nd) | (nir == nd) | _mascara(escena, coleccion, bbox, rojo.shape)
    rojo, nir = rojo.astype(np.float32), nir.astype(np.float32)
    if coleccion == "landsat-c2-l2":  # reflectancia: DN*0.0000275-0.2 (escala C2 L2)
        rojo, nir = rojo * 0.0000275 - 0.2, nir * 0.0000275 - 0.2
    elif _tiene_offset_s2(escena):  # BOA_ADD_OFFSET: reflectancia = (DN-1000)/10000
        rojo, nir = rojo - 1000, nir - 1000
    r = ndvi(rojo, nir)
    r[vacio] = np.nan
    return _escribir(salida, [r], transform, crs, "float32", np.nan)
