"""Modelo de distribución de una especie: propuesta, corrida con lo aprobado y resultados en 07_modelos/ (sin QGIS).

La salida es idoneidad climática relativa; no es probabilidad de presencia. Nada de lo que se escribe aquí lleva las
coordenadas ni los identificadores de los registros: solo conteos y mapas. Eso no los hace seguros: con idoneidad.tif,
zonas_muestreo.csv y modelo.json, quien ya tenga casi todos los registros puede repetir el ajuste y deducir el cuadro de ~1 km de los que falten.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import platform
import re
import secrets
import sqlite3
import struct
import unicodedata
from contextlib import closing
from datetime import date
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import rasterio
import requests
import yaml
from rasterio.features import geometry_mask
from rasterio.warp import transform as proyectar

from mapasbio import __version__, esfuerzo, maxent
from mapasbio.areas import _si
from mapasbio.clima import VARIABLES, bajar_clima, leer_pila
from mapasbio.nom059 import consultar, mayor_riesgo
from mapasbio.proyecto import aprobaciones, cargar_config, escribir_atomico, escribir_temporal, reemplazar
from mapasbio.web import _nombres, _para_uso_comercial, _registros, _una_linea

INCERTIDUMBRE_MAXIMA = 1000  # metros: el tamaño de un cuadro
MAPAS = ("idoneidad.tif", "confianza.tif", "zonas_muestreo.tif", "zonas_muestreo.csv", "variables.csv", "respuestas.png")
SECRETO = "02_depuracion/secreto_modelos.txt"
_FONDO = 10_000
_FONDO_ESCASO = 1000
_MUESTRA = 100_000  # celdas del área con las que se comparan las variables entre sí
_BLOQUE = 200_000
_DESVIACION = 0.2
_CUADRO = 0.1  # grados, en zonas_muestreo.csv
_NOTA = "No considera caminos, permisos, propiedad ni seguridad."
_GRADOS = ("bio01", "bio02", "bio05", "bio06", "bio07", "bio10", "bio11")
_MILIMETROS = ("bio12", "bio13", "bio14", "bio16", "bio17")


def carpeta(ruta: Path, especie: str) -> Path:
    texto = unicodedata.normalize("NFKD", _una_linea(especie)).encode("ascii", "ignore").decode()
    nombre = re.sub(r"[^A-Za-z0-9-]+", "_", texto).strip("_")
    if not nombre:
        raise ValueError(f"No se puede hacer una carpeta con el nombre «{especie}».")
    return Path(ruta) / "07_modelos" / nombre


# --- polígonos ---

def _anillos(b: bytes, i: int = 0):
    """(polígonos, dónde sigue) de una geometría WKB; cada polígono es una lista de anillos (n, 2)."""
    orden = "<" if b[i] else ">"
    tipo, n = struct.unpack_from(orden + "II", b, i + 1)
    ejes = (2, 3, 3, 4)[tipo // 1000]  # con altura, con medida o con las dos
    i += 9
    if tipo % 1000 in (6, 7):  # multipolígono o colección
        partes = []
        for _ in range(n):
            p, i = _anillos(b, i)
            partes += p
        return partes, i
    if tipo % 1000 != 3:
        raise ValueError("tiene geometrías que no son polígonos")
    anillos = []
    for _ in range(n):
        puntos, = struct.unpack_from(orden + "I", b, i)
        anillos.append(np.frombuffer(b, orden + "f8", puntos * ejes, i + 4).reshape(-1, ejes)[:, :2])
        i += 4 + puntos * ejes * 8
    return [anillos] if anillos else [], i


def _en_grados(anillo: np.ndarray, crs) -> np.ndarray:
    """Anillo en EPSG:4326. Un lado recto en otra proyección es una curva en grados: antes se parte en tramos."""
    if crs == rasterio.CRS.from_epsg(4326):
        return anillo
    largo = np.hypot(*np.diff(anillo, axis=0).T)
    n = np.maximum(np.ceil(largo / ((np.ptp(anillo, axis=0).max() or 1) / 500)), 1).astype(int)
    lado = np.repeat(np.arange(len(n)), n)
    donde = np.append(lado + (np.arange(n.sum()) - np.repeat(n.cumsum() - n, n)) / n[lado], len(n))
    x, y = (np.interp(donde, np.arange(len(anillo)), eje) for eje in anillo.T)
    return np.column_stack(proyectar(crs, "EPSG:4326", x, y))


def _poligonos(ruta: Path, donde: str, que: str) -> tuple[str, list[dict]]:
    """(ruta relativa al proyecto, polígonos en EPSG:4326 como GeoJSON) de un GeoPackage del proyecto.

    Fuera de QGIS no hay con qué leer vectores (geopandas solo viene con elapid): un GeoPackage es una base SQLite.
    """
    archivo, _, capa = str(donde).partition("|layername=")
    completa = (Path(ruta) / archivo).resolve()
    try:
        relativa = completa.relative_to(Path(ruta).resolve()).as_posix()
    except ValueError:
        raise ValueError(f"{que}: {donde} debe estar dentro del proyecto.") from None
    if not completa.is_file():
        raise ValueError(f"{que}: no existe {relativa} en el proyecto.")
    if completa.suffix.lower() != ".gpkg":
        raise ValueError(f"{que}: {relativa} no es un GeoPackage (.gpkg); guárdala así con QGIS.")
    try:
        with closing(sqlite3.connect(completa.as_uri() + "?mode=ro", uri=True)) as con:
            capas = {t: (c, s) for t, c, s in con.execute(
                "select table_name, column_name, srs_id from gpkg_geometry_columns")}
            if not capa and len(capas) == 1:
                capa, = capas
            if capa not in capas:
                raise ValueError(f"{que}: elige una capa de {relativa} ({', '.join(sorted(capas))}) agregando "
                                 "|layername=<capa> a la ruta.")
            columna, srs = capas[capa]
            organizacion, codigo, wkt = con.execute("select organization, organization_coordsys_id, definition from "
                                                    "gpkg_spatial_ref_sys where srs_id = ?", (srs,)).fetchone()
            citar = lambda nombre: '"' + nombre.replace('"', '""') + '"'  # noqa: E731
            blobs = [b for b, in con.execute(f"select {citar(columna)} from {citar(capa)}") if b]
        crs = (rasterio.CRS.from_epsg(codigo) if organizacion.upper() == "EPSG" else rasterio.CRS.from_wkt(wkt))
        poligonos = []
        for b in blobs:
            if not b[3] & 16:  # vacía
                poligonos += _anillos(b, 8 + (0, 32, 48, 48, 64)[b[3] >> 1 & 7])[0]
        poligonos = [[_en_grados(a, crs) for a in p] for p in poligonos]
    except (sqlite3.Error, struct.error, IndexError, TypeError, rasterio.errors.CRSError) as e:
        raise ValueError(f"{que}: no se pudo leer {relativa}: {e}") from e
    except ValueError as e:
        raise ValueError(str(e) if str(e).startswith(que) else f"{que}: {relativa} {e}") from e
    if not poligonos:
        raise ValueError(f"{que}: {relativa} no tiene polígonos.")
    if not all(np.isfinite(a).all() for p in poligonos for a in p):
        raise ValueError(f"{que}: {relativa} no se puede pasar a grados; revisa su sistema de referencia.")
    return relativa + (f"|layername={capa}" if "|layername=" in str(donde) else ""), [
        {"type": "Polygon", "coordinates": [a.tolist() for a in p]} for p in poligonos]


def _config(ruta: Path) -> dict:
    try:
        cfg = cargar_config(ruta)
        if not isinstance(cfg, dict):
            raise TypeError("no es una lista de campos")
    except (yaml.YAMLError, UnicodeDecodeError, TypeError, RecursionError) as e:
        raise ValueError(f"proyecto.yaml no se puede leer ({type(e).__name__}): corrígelo y vuelve a intentarlo.") from e
    return cfg


def _area(ruta: Path) -> tuple[dict, list[dict]]:
    """({"tipo", "poligono", "bbox"}, polígonos) del área de proyecto.yaml; sin polígono, el rectángulo."""
    area = _config(ruta).get("area")
    area = area if isinstance(area, dict) else {}
    if area.get("poligono"):
        relativa, poligonos = _poligonos(ruta, area["poligono"], "area.poligono")
        puntos = np.array([punto for p in poligonos for punto in p["coordinates"][0]])
        bbox = [*puntos.min(axis=0).tolist(), *puntos.max(axis=0).tolist()]
        return {"tipo": "polígono", "poligono": relativa, "bbox": bbox}, poligonos
    try:
        oeste, sur, este, norte = bbox = [float(x) for x in area.get("bbox") or []]
        if not (-180 <= oeste < este <= 180 and -90 <= sur < norte <= 90):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("Falta el área en proyecto.yaml: area.poligono, o area.bbox como [oeste, sur, este, norte] en "
                         "grados.") from None
    esquinas = [[oeste, sur], [este, sur], [este, norte], [oeste, norte], [oeste, sur]]
    return {"tipo": "bbox", "poligono": None, "bbox": bbox}, [{"type": "Polygon", "coordinates": [esquinas]}]


# --- datos del modelo ---

def _dentro(area: list[dict], tierra: list[dict], forma, transform) -> np.ndarray:
    """Celdas que tocan el área y la tierra firme."""
    a, t = (geometry_mask(p, forma, transform, all_touched=True, invert=True) for p in (area, tierra))
    if not (a & t).any():
        raise ValueError("El área y la capa de tierra firme no coinciden en ninguna celda: revisa las dos capas.")
    return a & t


def _de_la_especie(ruta: Path, especie: str) -> pd.DataFrame:
    df = _registros(ruta)
    propios = df[df["especie"] == especie].reset_index(drop=True)
    if propios.empty:
        raise ValueError(f"No hay registros de «{especie}» en limpio.csv con las correcciones aprobadas. Especies: "
                         f"{', '.join(sorted(df['especie'].unique())) or 'ninguna'}.")
    return propios


def _cuadros(ruta, especie, df, dentro, con_clima, transform, comercial) -> tuple[np.ndarray, dict]:
    """(celdas con registros que entran al modelo, conteos). Cada registro quitado cuenta en una sola causa."""
    incertidumbre = pd.to_numeric(df["incertidumbre_m"], errors="coerce")
    df = df.assign(sin_dato=incertidumbre.isna())
    quitados, total = {}, len(df)

    def quitar(causa, malos):
        nonlocal df
        quitados[causa] = int(malos.sum())
        df = df[~malos]

    quitar("coordenada_oculta", _si(df, "coord_oculta") | _si(df, "marca_coord_oculta"))
    quitar("incertidumbre_mayor_de_1_km", incertidumbre[df.index] > INCERTIDUMBRE_MAXIMA)
    columna = np.floor((df["lon"].astype(float) - transform.c) / transform.a).astype(int)
    fila = np.floor((df["lat"].astype(float) - transform.f) / transform.e).astype(int)
    alto, ancho = dentro.shape
    df = df.assign(celda=fila * ancho + columna)
    en_rejilla = fila.between(0, alto - 1) & columna.between(0, ancho - 1)
    # fuera de la rejilla se consulta la celda 0, que no cuenta
    quitar("fuera_del_area_o_de_tierra", ~(en_rejilla & dentro.ravel()[df["celda"].where(en_rejilla, 0)]))
    quitar("sin_clima", ~pd.Series(con_clima.ravel()[df["celda"]], index=df.index, dtype=bool))
    if comercial:
        quedan = _para_uso_comercial(ruta, df, {"capas": []}, f"modelo de {especie}")
        quitados["sin_permiso_comercial"] = len(df) - len(quedan)
        df = quedan
    celdas = np.unique(df["celda"].to_numpy("int64"))
    return celdas, {"total": total, "quitados": quitados, "usados": len(df), "sin_incertidumbre": int(df["sin_dato"].sum()),
                    "repetidos_en_su_cuadro": len(df) - len(celdas), "cuadros": len(celdas)}


def _secreto(ruta: Path) -> str:
    archivo = ruta / SECRETO
    secreto = archivo.read_text(encoding="utf-8").strip() if archivo.exists() else ""
    if not secreto:
        raise ValueError(f"{SECRETO} falta o está vacío: bórralo si existe, vuelve a correr modelo.proponer y aprueba la "
                         "línea nueva.")
    return secreto


def _huella(d: SimpleNamespace) -> str:
    """Resumen de los datos. Lleva el secreto del proyecto porque la línea se comparte: sin él, quien conoce casi todos los
    registros encontraría el que falta probando celda por celda."""
    resumen = hashlib.sha256(json.dumps([d.secreto, d.area, list(d.variables), d.grupo["clave"], bool(d.comercial),
                                         d.dominio.shape]).encode("utf-8"))
    for a in (d.celdas.astype("<i8"), np.packbits(d.dominio), np.packbits(d.esfuerzo)):
        resumen.update(a.tobytes())
    return resumen.hexdigest()


def _linea(d: SimpleNamespace) -> str:
    area = d.area["poligono"] or ", ".join(f"{x:g}" for x in d.area["bbox"])
    return _una_linea(f"modelo de {d.especie}: área {area}; variables {', '.join(d.variables)}; comparado con "
                      f"{d.grupo['nombre']} (datos {_huella(d)[:8]})")


def _km2(fila, transform) -> np.ndarray:
    """Superficie de una celda de esa fila (sobre la esfera)."""
    norte = np.radians(transform.f + np.asarray(fila) * transform.e)
    return 6371.0088 ** 2 * math.radians(transform.a) * (np.sin(norte) - np.sin(norte + math.radians(transform.e)))


def _centros(celdas, ancho: int, transform) -> tuple[np.ndarray, np.ndarray]:
    """lon, lat del centro de cada celda (número de celda, contando por filas)."""
    fila, columna = np.divmod(celdas, ancho)
    return transform.c + (columna + 0.5) * transform.a, transform.f + (fila + 0.5) * transform.e


def _tabla(pila: np.ndarray, celdas, variables) -> pd.DataFrame:
    return pd.DataFrame(pila.reshape(len(pila), -1)[:, celdas].T, columns=list(variables))


def _comparacion(d: SimpleNamespace) -> np.ndarray:
    """Hasta 10 000 celdas del área con registros del grupo."""
    celdas = np.flatnonzero(d.esfuerzo & d.dominio)
    if len(celdas) > _FONDO:
        celdas = np.sort(np.random.default_rng(1).choice(celdas, _FONDO, replace=False))
    return celdas


# --- propuesta ---

def _elegir_variables(pila, dentro, prioridad) -> tuple[list[str], list[dict]]:
    """(elegidas, quitadas y a cuál se parecen), primero las de `prioridad` y luego en el orden de clima.VARIABLES."""
    malas = [str(v) for v in prioridad if v not in VARIABLES]
    if malas:
        raise ValueError(f"Variables desconocidas en prioridad: {', '.join(malas)}. Hay {', '.join(VARIABLES)}.")
    celdas = np.flatnonzero(dentro)
    if len(celdas) > _MUESTRA:
        celdas = np.random.default_rng(1).choice(celdas, _MUESTRA, replace=False)
    X, orden = _tabla(pila, celdas, VARIABLES), list(dict.fromkeys([*prioridad, *VARIABLES]))
    elegidas = maxent.quitar_repetidas(X, orden)
    r = X.corr()
    quitadas = []
    for i, v in enumerate(orden):
        if v not in elegidas:
            otra = r.loc[v, [e for e in elegidas if e in orden[:i]]].abs().idxmax()
            quitadas.append({"variable": v, "nombre": VARIABLES[v], "se_parece_a": otra,
                             "correlacion": round(float(r.loc[v, otra]), 3)})
    return elegidas, quitadas


def _elegir_grupo(propuesto: dict, grupo: str | None) -> dict:
    if grupo is None:
        return propuesto
    elegido = next((o for o in propuesto["opciones"] if grupo in (o["clave"], o["nombre"])), None)
    if elegido is None:
        opciones = ", ".join(f"{o['nombre']} ({o['clave']})" for o in propuesto["opciones"])
        raise ValueError(f"El grupo «{grupo}» no es una de las opciones: {opciones}.")
    return {**propuesto, **elegido}


def _avisos(cuadros: int, fondo: int, grupo: dict, nom059: dict) -> list[str]:
    avisos = []
    if cuadros < 20:
        avisos.append(f"Hay {cuadros} cuadros con registros y hacen falta 20: no se modelará. Queda el mapa de registros.")
    elif cuadros < 50:
        avisos.append(f"Hay {cuadros} cuadros con registros; con menos de 50 el modelo será débil en el mejor de los casos.")
    if not grupo["cumple"]:
        opciones = "; ".join(f"{o['nombre']} {o['proporcion'] * 100:.1f} %" for o in grupo["opciones"])
        avisos.append(f"{grupo['nombre']} no cumple como grupo de comparación: la especie debe ser 5 % o menos de sus "
                      f"registros y tener alguno en GBIF en el área. Opciones: {opciones}.")
    if fondo < _FONDO_ESCASO:
        avisos.append(f"Solo hay {fondo} celdas de comparación (con registros de {grupo['nombre']}); con menos de 1 000 el "
                      "resultado es poco estable.")
    listas = [f"{k[-4:]}: {nom059[k]}" for k in ("categoria_2010", "categoria_2026") if nom059[k]]
    if listas:
        avisos.append(f"La especie está en la NOM-059-SEMARNAT ({'; '.join(listas)}): el mapa puede guiar a quien colecta.")
    return avisos


def _json(datos: dict):
    texto = json.dumps(datos, ensure_ascii=False, indent=2, allow_nan=False)
    return lambda archivo: archivo.write_text(texto, encoding="utf-8")


def _raster(a: np.ndarray, transform, nodata, descripcion: str):
    def escribir(archivo):
        with rasterio.open(archivo, "w", driver="GTiff", height=a.shape[0], width=a.shape[1], count=1, dtype=a.dtype,
                           crs="EPSG:4326", transform=transform, nodata=nodata, compress="deflate") as d:
            d.write(a, 1)
            d.set_band_description(1, descripcion)
    return escribir


def _temporales(destino: Path, escribir: dict) -> list[tuple[Path, Path]]:
    pares = []
    try:
        for nombre, f in escribir.items():
            pares.append((escribir_temporal(destino / nombre, f), destino / nombre))
    except BaseException:
        for t, _ in pares:
            t.unlink(missing_ok=True)
        raise
    return pares


def proponer(ruta: Path, especie: str, tierra: str, prioridad: list[str] = (), grupo: str | None = None,
             comercial: bool = False, obtener=requests.get, rehacer: bool = False) -> dict:
    """Prepara el modelo y escribe 07_modelos/<especie>/propuesta.json (y esfuerzo.tif) para que el usuario decida.

    `tierra`: capa de tierra firme del proyecto (GeoPackage). `prioridad`: variables que deben quedar antes que otras que
    se les parezcan. `grupo`: clave o nombre de una de las opciones, en lugar del propuesto. No entrena nada: eso lo hace
    `ajustar` cuando la línea de `linea_modelo` está aprobada en la bitácora. Si ya hay un modelo al día lanza ValueError
    sin bajar ni escribir nada, salvo con `rehacer=True`.
    """
    ruta, especie = Path(ruta), _una_linea(especie)
    destino = carpeta(ruta, especie)
    if not rehacer and not atrasado(ruta, destino):
        raise ValueError(f"Ya hay un modelo de {especie} aprobado y al día. Volver a proponer lo puede dejar atrasado: aun con "
                         "las mismas decisiones, si los datos de GBIF cambiaron habrá que aprobar y ajustar otra vez. Pregunta "
                         "al usuario y, solo con su sí, usa rehacer=True.")
    df = _de_la_especie(ruta, especie)
    area, poligonos = _area(ruta)
    tierra, firme = _poligonos(ruta, tierra, "tierra firme")
    archivos = bajar_clima(ruta, area["bbox"])
    pila, transform = leer_pila(archivos)
    dentro = _dentro(poligonos, firme, pila.shape[1:], transform)
    elegidas, quitadas = _elegir_variables(pila, dentro, prioridad)
    con_clima = np.isfinite(pila[[list(VARIABLES).index(v) for v in elegidas]]).all(axis=0)
    del pila
    celdas, registros = _cuadros(ruta, especie, df, dentro, con_clima, transform, comercial)
    propuesto = _elegir_grupo(esfuerzo.proponer_grupo(especie, area["bbox"], obtener), grupo)
    visto = esfuerzo.celdas_con_registros(propuesto["clave"], area["bbox"], transform, dentro.shape, obtener)
    if not (ruta / SECRETO).exists():
        escribir_atomico(ruta / SECRETO, lambda t: t.write_text(secrets.token_hex(16), encoding="utf-8"))
    d = SimpleNamespace(secreto=_secreto(ruta), especie=especie, area=area, grupo=propuesto,
                        variables={v: VARIABLES[v] for v in elegidas},
                        comercial=bool(comercial), dominio=dentro & con_clima, transform=transform, celdas=celdas,
                        esfuerzo=visto)
    con_grupo = int((d.esfuerzo & d.dominio).sum())
    nom059 = consultar(_nombres(ruta).get(especie, [especie]))
    propuesta = {
        "especie": especie, "fecha": date.today().isoformat(), "linea": _linea(d), "registros": registros,
        "area": {**area, "km2": round(float((_km2(np.arange(dentro.shape[0]), transform) * d.dominio.sum(axis=1)).sum()))},
        "rejilla": list(transform)[:6], "tierra": tierra, "prioridad": list(prioridad),
        "variables": d.variables, "variables_quitadas": quitadas,
        "clima": {v: archivos[v].relative_to(ruta).as_posix() for v in elegidas},
        "grupo": propuesto, "comparacion": {"celdas": con_grupo, "usadas": min(con_grupo, _FONDO)},
        "nom059": mayor_riesgo([nom059["categoria_2010"], nom059["categoria_2026"]]) or None,
        "comercial": d.comercial, "avisos": _avisos(len(celdas), con_grupo, propuesto, nom059)}
    (destino / "esfuerzo.tif.aux.xml").unlink(missing_ok=True)  # estadísticas que deja QGIS
    reemplazar(_temporales(destino, {
        "esfuerzo.tif": _raster(visto.astype("uint8"), transform, None, f"Celdas con registros de {propuesto['nombre']}"),
        "propuesta.json": _json(propuesta)}))
    return propuesta


def _cargar(ruta: Path, especie: str) -> tuple[dict, SimpleNamespace]:
    """(propuesta.json, lo que hoy entraría al modelo con esas decisiones). No usa red."""
    especie = _una_linea(especie)
    destino, rehacer = carpeta(ruta, especie), "vuelve a correr modelo.proponer y revisa la propuesta con el usuario."
    if not (destino / "propuesta.json").exists():
        raise ValueError(f"Falta la propuesta del modelo de {especie}: corre modelo.proponer.")
    p = json.loads((destino / "propuesta.json").read_text(encoding="utf-8"))
    if p["especie"] != especie:
        raise ValueError(f"La propuesta de {destino.name} es de {p['especie']}, no de {especie}: {rehacer}")
    area, poligonos = _area(ruta)
    if area != {k: p["area"][k] for k in area}:
        raise ValueError(f"El área del proyecto cambió después de la propuesta del modelo de {especie}: {rehacer}")
    _, firme = _poligonos(ruta, p["tierra"], "tierra firme")
    pila, leida = leer_pila({v: ruta / a for v, a in p["clima"].items()})
    transform = rasterio.Affine(*p["rejilla"])  # la de la propuesta: las de los archivos difieren en el decimal 14
    with rasterio.open(destino / "esfuerzo.tif") as r:
        visto = r.read(1) == 1
        if r.shape != pila.shape[1:] or not all(t.almost_equals(transform, precision=1e-6) for t in (r.transform, leida)):
            raise ValueError(f"esfuerzo.tif o el clima no están en la rejilla de la propuesta: {rehacer}")
    dentro, con_clima = _dentro(poligonos, firme, visto.shape, transform), np.isfinite(pila).all(axis=0)
    celdas, registros = _cuadros(ruta, especie, _de_la_especie(ruta, especie), dentro, con_clima, transform, p["comercial"])
    return p, SimpleNamespace(secreto=_secreto(ruta), especie=especie, area=area, variables=p["variables"], grupo=p["grupo"],
                              comercial=p["comercial"], dominio=dentro & con_clima, transform=transform, celdas=celdas,
                              esfuerzo=visto, pila=pila, registros=registros)


def linea_modelo(ruta: Path, especie: str) -> str:
    """Línea con la que el usuario aprueba las decisiones de la propuesta; si cambian los registros, el área, la tierra
    firme o la propuesta, la línea también."""
    return _linea(_cargar(Path(ruta), especie)[1])


def linea_final(carpeta: Path) -> str:
    """Línea con la que el usuario aprueba el resultado de esa carpeta de 07_modelos/, ya visto el veredicto y los mapas.
    Lleva el mismo código que la línea de la propuesta."""
    m = json.loads((Path(carpeta) / "modelo.json").read_text(encoding="utf-8"))
    return f"modelo aprobado: {m['especie']} (datos {m['linea'].rpartition('(datos ')[2].rstrip(')')})"


def atrasado(ruta: Path, carpeta: Path) -> bool:
    """True si modelo.json de esa carpeta de 07_modelos/ no existe o no corresponde a los datos y la propuesta de hoy
    (tampoco si uno de los dos no se puede leer). ValueError si el que no se puede leer es proyecto.yaml."""
    archivo = Path(carpeta) / "modelo.json"
    if not archivo.exists():
        return True
    if (Path(ruta) / "proyecto.yaml").exists():
        _config(ruta)
    try:
        m = json.loads(archivo.read_text(encoding="utf-8"))
        return linea_modelo(ruta, m["especie"]) != m["linea"]
    except (OSError, ValueError,  # falta un archivo, cambió el área o hay correcciones pendientes
            LookupError, TypeError, AttributeError, RecursionError):  # de una versión anterior o mal formado
        return True


# --- corrida ---

def _predecir(final, por_zona, pila, dominio, X_fondo) -> tuple[np.ndarray, np.ndarray]:
    """Rejillas de idoneidad (NaN fuera del área) y de confianza (0 fuera; 1 confiable, 2 los modelos de las zonas no
    coinciden, 3 clima fuera de lo observado)."""
    idoneidad = np.full(dominio.size, np.nan, "float32")
    confianza = np.zeros(dominio.size, "uint8")
    celdas = np.flatnonzero(dominio)
    for i in range(0, len(celdas), _BLOQUE):
        bloque = celdas[i:i + _BLOQUE]
        X = _tabla(pila, bloque, X_fondo.columns)
        idoneidad[bloque] = final.predict(X)
        desviacion = np.std([m.predict(X) for m in por_zona], axis=0)
        confianza[bloque] = np.select([maxent.fuera_de_lo_observado(X, X_fondo), desviacion > _DESVIACION], [3, 2], 1)
    return idoneidad.reshape(dominio.shape), confianza.reshape(dominio.shape)


def _cerca_del_grupo(visto: np.ndarray) -> np.ndarray:
    """Celdas con registros del grupo y sus 8 vecinas: el píxel de GBIF (~0.6 km) no coincide con la celda del clima."""
    from scipy.ndimage import binary_dilation
    return binary_dilation(visto, np.ones((3, 3), bool))


def _zonas_de_muestreo(idoneidad, zonas, transform) -> pd.DataFrame:
    """Las celdas de `zonas` por cuadros de 0.1°, de mayor a menor superficie × idoneidad media."""
    celdas = np.flatnonzero(zonas)
    lon, lat = _centros(celdas, zonas.shape[1], transform)
    df = pd.DataFrame({"i": np.floor(np.round(lat / _CUADRO, 6)), "j": np.floor(np.round(lon / _CUADRO, 6)),
                       "km2": _km2(celdas // zonas.shape[1], transform), "idoneidad": idoneidad.ravel()[celdas].astype(float)})
    t = df.groupby(["i", "j"], as_index=False).agg(km2=("km2", "sum"), idoneidad_media=("idoneidad", "mean"))
    t = t.iloc[np.argsort(-(t["km2"] * t["idoneidad_media"]).to_numpy(), kind="stable")]
    return pd.DataFrame({"lat_centro": ((t["i"] + 0.5) * _CUADRO).round(2), "lon_centro": ((t["j"] + 0.5) * _CUADRO).round(2),
                         "km2": t["km2"].round(1), "idoneidad_media": t["idoneidad_media"].round(3), "nota": _NOTA})


def _importancia(final, X, y) -> pd.DataFrame:
    # la función de elapid (permutation_importance_scores) es esta misma, pero no deja fijar la semilla
    from sklearn.inspection import permutation_importance
    baja = permutation_importance(final, X, y, n_repeats=10, random_state=1, n_jobs=1).importances
    t = pd.DataFrame({"variable": X.columns, "nombre": [VARIABLES[v] for v in X.columns],
                      "importancia": baja.mean(axis=1).round(4), "desviacion": baja.std(axis=1).round(4)})
    return t.sort_values("importancia", ascending=False, kind="stable")


def _respuestas(final, X, y):
    """Dibuja la respuesta a cada variable, con las demás en su promedio en los cuadros de la especie."""
    from matplotlib.figure import Figure
    columnas = min(X.shape[1], 3)
    filas = math.ceil(X.shape[1] / columnas)
    figura = Figure(figsize=(3.4 * columnas, 3 * filas), layout="constrained")
    paneles = figura.subplots(filas, columnas, squeeze=False, sharey=True).ravel()
    for panel, v in zip(paneles, X.columns):
        valores = np.linspace(X.loc[y == 0, v].min(), X.loc[y == 0, v].max(), 100)
        curva = pd.DataFrame([X[y == 1].mean()] * 100).assign(**{v: valores})[X.columns]
        panel.plot(valores, final.predict(curva), color="#0072B2")
        unidad = " (°C)" if v in _GRADOS else " (mm)" if v in _MILIMETROS else ""
        panel.set_xlabel(f"{VARIABLES[v]}{unidad}\n{v}", fontsize=8)
        panel.set_ylim(0, 1)
        panel.grid(alpha=0.3)
    for panel in paneles[X.shape[1]:]:
        panel.set_visible(False)
    figura.supylabel("Idoneidad climática relativa", fontsize=9)
    return lambda archivo: figura.savefig(archivo, format="png", dpi=200)


def _apartar_metodos(destino: Path) -> Path | None:
    """Nombre libre para conservar metodos.md, si no se puede demostrar que sigue como lo dejó `ajustar`."""
    archivo = destino / "metodos.md"
    if not archivo.exists():
        return None
    try:
        suya = json.loads((destino / "modelo.json").read_text(encoding="utf-8"))["metodos_sha256"]
    except (OSError, ValueError, LookupError, TypeError, RecursionError):  # falta, está dañado o es de una versión anterior
        suya = None
    if hashlib.sha256(archivo.read_bytes()).hexdigest() == suya:
        return None
    nombres = (destino / f"metodos_anterior{f'_{n}' if n > 1 else ''}.md" for n in itertools.count(1))
    return next(a for a in nombres if not a.exists())


def _publicar(destino: Path, escribir: dict) -> Path | None:
    """Cambia la corrida anterior por la nueva; si algo falla (p. ej. un archivo abierto en Excel) queda la anterior.

    Los archivos viejos se apartan antes de poner los nuevos, modelo.json primero: nunca se ven mezclados. Las carpetas
    mapa_* no se tocan. Da dónde quedó el metodos.md anterior, si el autor pudo haber escrito en él.
    """
    conservado, pares = _apartar_metodos(destino), _temporales(destino, escribir)
    nombres = ("modelo.json", "metodos.md", *MAPAS, *(f"{n}.aux.xml" for n in MAPAS))  # .aux.xml: estadísticas de QGIS
    viejos = [(destino / n, conservado if n == "metodos.md" and conservado else destino / f"{n}.viejo")
              for n in nombres if (destino / n).exists()]
    apartados = []
    try:
        for archivo, viejo in viejos:
            os.replace(archivo, viejo)
            apartados.append((archivo, viejo))
        reemplazar(pares)
    except BaseException:
        for temporal, nuevo in pares:
            temporal.unlink(missing_ok=True)
            if len(apartados) == len(viejos):  # si no, lo que está ahí todavía es lo anterior
                nuevo.unlink(missing_ok=True)
        for archivo, viejo in apartados:
            os.replace(viejo, archivo)
        raise
    for n in nombres:
        (destino / f"{n}.viejo").unlink(missing_ok=True)
    return conservado


def _redondear(x):
    """Las medidas de `maxent.validar` a 3 decimales: con todos ayudarían a deducir registros."""
    if isinstance(x, dict):
        return {k: _redondear(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_redondear(v) for v in x]
    return round(x, 3) if isinstance(x, float) else x


def ajustar(ruta: Path, especie: str) -> dict:
    """Entrena y valida con lo aprobado, escribe los resultados en 07_modelos/<especie>/ y da el contenido de modelo.json;
    en `avisos` dice además si apartó un metodos.md con cambios.

    ValueError si la línea de `linea_modelo` no está aprobada en la bitácora o si los datos cambiaron desde la propuesta.
    Con veredicto «no usar» o «no se modela» solo quedan modelo.json y metodos.md.
    """
    maxent.nuevo(["linear"], 1.0)  # sin elapid se detiene aquí
    ruta = Path(ruta)
    p, d = _cargar(ruta, especie)
    linea, cuadros = _linea(d), len(d.celdas)
    if linea != p["linea"]:
        raise ValueError(f"Los datos del modelo de {d.especie} cambiaron después de la propuesta: vuelve a correr "
                         "modelo.proponer, enseña la propuesta nueva al usuario y registra su línea si la aprueba.")
    if linea not in aprobaciones(ruta):
        raise ValueError(f"Falta que el usuario apruebe el modelo. Línea que falta en la bitácora:\n{linea}")

    r, por_zona = {}, []
    veredicto, motivos = maxent.veredicto(cuadros, {}) if cuadros < 20 else (None, [])
    if not veredicto:
        fondo = _comparacion(d)
        X = _tabla(d.pila, np.r_[d.celdas, fondo], d.variables)
        y = np.r_[np.ones(cuadros, int), np.zeros(len(fondo), int)]
        ancho = d.dominio.shape[1]
        try:
            zona, centros = maxent.zonas(*_centros(d.celdas, ancho, d.transform))
            r = maxent.validar(X, y, np.r_[zona, maxent.asignar(*_centros(fondo, ancho, d.transform), centros)])
        except ValueError as e:
            if str(e) != maxent._SIN_ZONAS:
                raise
            veredicto, motivos = "no se modela", [str(e)]
        else:
            por_zona = r.pop("modelos_por_zona")
            veredicto, motivos = maxent.veredicto(cuadros, r)

    m = {**p, "fecha": date.today().isoformat(), "fecha_grupo": p["fecha"], "registros": d.registros,
         "veredicto": veredicto, "motivos": motivos,
         **{k: _redondear(r.get(k)) for k in ("ajustes", "elegido", "auc", "boyce", "omision")}, "corte": None,
         "cuadros_propios_en_zonas": None, "semilla": 1,
         "versiones": {"python": platform.python_version(), "mapasbio": __version__,
                       **{k: version(k) for k in ("elapid", "scikit-learn", "scipy", "numpy", "pandas", "rasterio")}}}
    escribir, importancia = {}, None
    if veredicto in ("débil", "útil"):
        final = maxent.nuevo(r["elegido"]["funciones"], r["elegido"]["suavizado"]).fit(X, y)
        # con todos sus decimales sería la predicción de una presencia, y en idoneidad.tif señalaría su celda
        m["corte"] = max(round(maxent.corte_10(final.predict(X[y == 1])), 2), 0.01)
        idoneidad, confianza = _predecir(final, por_zona, d.pila, d.dominio, X[y == 0])
        zonas = (idoneidad >= np.float32(m["corte"])) & (confianza == 1) & ~_cerca_del_grupo(d.esfuerzo)
        m["cuadros_propios_en_zonas"] = int(zonas.ravel()[d.celdas].sum())
        tabla, importancia = _zonas_de_muestreo(idoneidad, zonas, d.transform), _importancia(final, X, y)
        csv = lambda t: lambda archivo: t.to_csv(archivo, index=False, encoding="utf-8")  # noqa: E731
        escribir = {
            "idoneidad.tif": _raster(idoneidad, d.transform, np.nan, "Idoneidad climática relativa"),
            "confianza.tif": _raster(confianza, d.transform, 0, "1 confiable; 2 cambia mucho entre zonas de validación; "
                                                                "3 clima fuera de lo observado"),
            "zonas_muestreo.tif": _raster(np.where(d.dominio, zonas, 255).astype("uint8"), d.transform, 255,
                                          "1 zona para muestrear; 0 lo demás"),
            "zonas_muestreo.csv": csv(tabla), "variables.csv": csv(importancia), "respuestas.png": _respuestas(final, X, y)}
    metodos = _metodos(m, importancia, r.get("zonas")).encode("utf-8")
    m["metodos_sha256"] = hashlib.sha256(metodos).hexdigest()
    conservado = _publicar(carpeta(ruta, d.especie), {
        **escribir, "metodos.md": lambda archivo: archivo.write_bytes(metodos), "modelo.json": _json(m)})
    if conservado:  # solo en lo que se devuelve: es de esta corrida, no del modelo
        return {**m, "avisos": [*m["avisos"], f"metodos.md tenía cambios o no se pudo saber si los tenía: quedó en "
                                              f"{conservado.name} y metodos.md es nuevo. Pasa a una copia lo que se haya escrito."]}
    return m


# --- métodos ---

_ES = {"linear": "lineales", "quadratic": "cuadráticas", "hinge": "de bisagra"}
_CAUSAS = {"coordenada_oculta": "con coordenada oculta", "incertidumbre_mayor_de_1_km": "con incertidumbre mayor de 1 km",
           "fuera_del_area_o_de_tierra": "fuera del área o de tierra firme", "sin_clima": "en celdas sin datos de clima",
           "sin_permiso_comercial": "sin permiso para uso comercial"}
_POR_COMPLETAR = "**por completar**"


def _lista(x: list[str]) -> str:
    return " y ".join([", ".join(x[:-1]), x[-1]] if len(x) > 1 else x)


def _medidas(m: dict) -> str:
    def rango(k, nombre, f):
        v = m[k]
        return f"{nombre} {f(v['promedio'])} (de {f(v['min'])} a {f(v['max'])})"
    return "; ".join([rango("auc", "AUC", "{:.3f}".format), rango("boyce", "índice de Boyce", "{:.3f}".format),
                      rango("omision", "omisión", lambda x: f"{x * 100:.1f} %")])


def _metodos(m: dict, importancia: pd.DataFrame | None, zonas: list[dict] | None) -> str:
    """metodos.md: párrafo, límites y tabla ODMAP. Lo que solo sabe el autor queda «por completar». `zonas`: las de
    `maxent.validar`; None si no se ajustó."""
    reg, grupo, area = m["registros"], m["grupo"], m["area"]
    con_mapas, modelado = importancia is not None, m["elegido"] is not None
    quitados = "; ".join(f"{n} {_CAUSAS[k]}" for k, n in reg["quitados"].items() if n) or "ninguno"
    donde = (f"el polígono {area['poligono']}" if area["poligono"] else
             "el rectángulo {:g}, {:g}, {:g}, {:g} (oeste, sur, este, norte)".format(*area["bbox"]))
    variables = ", ".join(f"{n} ({v})" for v, n in m["variables"].items())
    fuera = ", ".join(f"{q['variable']} (por {q['se_parece_a']})" for q in m["variables_quitadas"]) or "ninguna"
    registros = (f"De {reg['total']} registros con coordenadas {'se usaron' if modelado else 'quedaron'} {reg['usados']}, "
                 f"que ocupan {reg['cuadros']} cuadros de ~1 km (uno por cuadro; {reg['repetidos_en_su_cuadro']} repetidos). "
                 f"Se quitaron: {quitados}.")
    sin_dato = (f"{reg['sin_incertidumbre']} de los {reg['usados']} registros que quedaron están sin incertidumbre declarada: "
                "pueden estar a más de 1 km de su cuadro.")
    usadas, celdas = m["comparacion"]["usadas"], m["comparacion"]["celdas"]
    comparacion = (f"{usadas} celdas {f'elegidas al azar entre las {celdas}' if usadas < celdas else 'del área'} con registros "
                   f"de {grupo['nombre']} en GBIF")
    proporcion = (f"La especie es {grupo['proporcion'] * 100:.1f} % de los registros de {grupo['nombre']} en GBIF; se cuenta en "
                  "el rectángulo que encierra el área.")
    clima = "CHELSA-bioclim 2.1, promedio 1981-2010, ~1 km"
    preparado = (f"área: {donde}, {area['km2']} km² aproximados de tierra firme ({m['tierra']}); clima: {clima} "
                 "(Brun et al. 2022a, 2022b)")
    seleccion = (f"De 15 variables se dejaron {len(m['variables'])}: {variables}; se quitaron las que se parecen a otra ya "
                 "elegida (correlación mayor de 0.7 en valor absoluto, medida en hasta 100 000 celdas del área al azar)."
                 + (f" Se dio prioridad a {', '.join(m['prioridad'])}." if m["prioridad"] else ""))
    servicio = f"servicio de mapas de GBIF, consultado el {m['fecha_grupo']}"
    if modelado:
        inicio = ("Se estimó la idoneidad climática relativa" if con_mapas else
                  "Se evaluó un modelo de idoneidad climática relativa, que no se debe usar,")
        parrafo = [f"{inicio} de *{m['especie']}*. {preparado[0].upper()}{preparado[1:]}. {registros} Para corregir el esfuerzo "
                   f"de observación, la especie se comparó con {comparacion}, y no con todo el territorio ({servicio}). "
                   f"{proporcion} {seleccion}"]
    else:
        parrafo = [f"No se estimó la idoneidad climática de *{m['especie']}*: {'; '.join(m['motivos'])}.",
                   f"Lo que se había preparado: {preparado}. {registros} Grupo de comparación previsto: {comparacion} "
                   f"({servicio}). {proporcion} {seleccion}"]
    ajuste = validacion = no_evaluadas = probados = reparto = "no se ajustó ningún modelo"
    if modelado:
        elegido = f"funciones {' y '.join(_ES[f] for f in m['elegido']['funciones'])}, suavizado {m['elegido']['suavizado']:g}"
        evaluadas = [z for z in zonas if z["evaluada"]]
        no_evaluadas = "; ".join(f"zona {z['zona'] + 1}: {z['presencias']} cuadros de la especie y {z['fondo']} de comparación"
                                 for z in zonas if not z["evaluada"])
        probados = (f"3 juegos de funciones ({'; '.join(_lista([_ES[f] for f in fs]) for fs in maxent._FUNCIONES)} (18 por "
                    f"variable)), cada uno con suavizado {_lista([f'{s:g}' for s in maxent._SUAVIZADOS])} (multiplica la "
                    "regularización)")
        reparto = ("k-means (semilla 1) sobre las coordenadas de los cuadros de la especie (la longitud, por el coseno de la "
                   "latitud media), hasta 5 grupos. Mientras alguno tenga "
                   f"menos de {maxent._PRESENCIAS_POR_ZONA} cuadros, se quita el más chico y sus cuadros pasan al grupo de "
                   "centro más cercano, sin mover los centros. Cada celda de comparación va a la zona del centro más cercano. Se "
                   f"evalúan las zonas con al menos {maxent._PRESENCIAS_POR_ZONA} cuadros de la especie y al menos "
                   f"{maxent._FONDO_POR_ZONA} de comparación")
        ajuste = (f"Maxent con elapid {m['versiones']['elapid']}, salida cloglog y semilla {m['semilla']}, con la "
                  "regularización de Maxent (un peso por función, como el paquete maxnet de R). Se probaron 9 ajustes y se "
                  f"eligió el más sencillo a menos de un error estándar del mejor Boyce: {elegido}.")
        validacion = (f"Validación por zonas geográficas (Roberts et al. 2017): {len(zonas)} zonas, {len(evaluadas)} "
                      f"evaluadas, cada una con un modelo entrenado sin ella. Promedio y rango entre zonas: {_medidas(m)}. "
                      "AUC contra las celdas de comparación; Boyce continuo, 101 ventanas (Hirzel et al. 2006); la omisión usa "
                      "como corte el 10 % más bajo de las presencias de entrenamiento.")
        parrafo.append(f"{ajuste} {validacion}")
    prediccion = "No hay mapas: el veredicto no lo permite."
    if con_mapas:
        prediccion = (f"Idoneidad climática relativa, de 0 a 1 (no es probabilidad de presencia), con todas las presencias y el "
                      f"ajuste elegido. Corte: {m['corte']:.2f} (10 % más bajo de las presencias), redondeado a 2 "
                      "decimales (mínimo 0.01).")
        parrafo.append(prediccion)
    limites = [
        "El clima es de 1981-2010 y muchos registros pueden ser más recientes.", sin_dato,
        "Las celdas de comparación incluyen registros de GBIF con coordenada oculta o imprecisa."]
    if modelado:
        limites += [
            "El mismo reparto en zonas eligió el ajuste y lo evaluó: las medidas son algo optimistas.",
            "El modelo solo vale dentro del área. Si la especie vive también fuera de ella, describe una parte de su "
            f"distribución, no toda. ¿Vive fuera, y pudo llegar a toda el área?: {_POR_COMPLETAR}."]
    if modelado and no_evaluadas:
        limites.append("Zonas sin evaluar por tener muy pocos datos (sí se usaron para entrenar a las demás): "
                       f"{no_evaluadas}.")
    if not grupo["cumple"]:
        limites.append((f"La especie es {grupo['proporcion'] * 100:.1f} % de los registros de {grupo['nombre']} en GBIF, más de "
                        "5 %: la corrección del esfuerzo puede borrar parte de la señal." if grupo["proporcion"] else
                        "GBIF no tiene en el área ningún registro de la especie: no se sabe qué parte de los registros de "
                        f"{grupo['nombre']} es, ni si el grupo sirve para corregir el esfuerzo."))
    if m["veredicto"] == "no usar":
        limites.append("Hay dos explicaciones posibles y estos datos no dicen cuál es: que la especie viva en casi todos los "
                       "climas del área y el clima no la distinga, o que los registros o las variables no basten para "
                       "describir dónde vive.")
    if con_mapas:
        limites += [
            "Las zonas para muestrear tienen idoneidad por encima del corte, confianza 1 y ningún registro del grupo en el "
            "cuadro ni en sus 8 vecinos. Se piden también los vecinos porque el píxel del mapa de GBIF (~0.6 km) no coincide con "
            "el cuadro del clima (~1 km), y un registro puede quedar en el de al lado.",
            "zonas_muestreo.csv no considera caminos, permisos, propiedad ni seguridad.",
            "El clima fuera de lo observado (confianza 3) se busca variable por variable: no detecta combinaciones nuevas de "
            "valores que por separado sí se observaron.",
            "Los archivos del modelo no llevan escritas las coordenadas ni los identificadores de los registros, pero con "
            "idoneidad.tif (o su copia en mapa_idoneidad/), zonas_muestreo.csv y modelo.json, quien ya tenga casi todos los registros puede deducir "
            "el cuadro de ~1 km de los que falten. No se ha medido si también se puede con los mapas en PNG o PDF."]
        if (importancia["importancia"] < 0.01).any():
            limites.append("Que una variable casi no pese no significa que ese clima no importe para la especie, solo que aquí "
                           "no agrega información a las demás.")
    if m["cuadros_propios_en_zonas"]:
        limites.append(f"Las zonas para muestrear incluyen {m['cuadros_propios_en_zonas']} cuadros donde el proyecto "
                       "tiene registros de la especie y el mapa de GBIF no tiene ninguno del grupo, ni en los 8 vecinos: ahí ya "
                       "se ha encontrado.")
    odmap = [
        ("Visión general", "Autoría y contacto", _POR_COMPLETAR), ("Visión general", "Objetivo del estudio", _POR_COMPLETAR),
        ("Visión general", "Especie", f"*{m['especie']}*"), ("Visión general", "Área", f"{donde}, {area['km2']} km² aproximados"),
        ("Visión general", "Por qué esa área y supuestos biológicos", _POR_COMPLETAR),
        ("Visión general", "Programas", ", ".join(f"{k} {v}" for k, v in m["versiones"].items())),
        ("Visión general", "Disponibilidad de datos y código", _POR_COMPLETAR),
        ("Datos", "Registros", f"{registros} {sin_dato}"),
        ("Datos", "Fuentes y periodo de los registros", f"las de los métodos del proyecto; periodo {_POR_COMPLETAR}"),
        ("Datos", "Comparación", f"{comparacion}. {proporcion}"), ("Datos", "Clima", clima),
        ("Modelo", "Variables", variables), ("Modelo", "Variables quitadas", fuera), ("Modelo", "Ajuste", ajuste),
        ("Modelo", "Ajustes probados", probados),
        ("Evaluación", "Cómo se hicieron las zonas", reparto),
        ("Evaluación", "Validación", validacion),
        ("Evaluación", "Veredicto", "; ".join([m["veredicto"], *m["motivos"]])
         + ". Los cortes son una decisión del programa, no una norma"),
        ("Predicción", "Salida", prediccion),
        ("Predicción", "Extrapolación", "fuera del rango de los datos de entrenamiento (cuadros de la especie y celdas de "
         "comparación), cada función se queda en el valor límite que tuvo en ellos (clamp)" if con_mapas else "sin mapas"),
        ("Predicción", "Incertidumbre", "confianza.tif: 1 confiable; 2 desviación estándar mayor de "
         f"{_DESVIACION} entre los modelos por zona; 3 clima fuera del rango de las celdas de comparación" if con_mapas
         else "sin mapas"),
        ("Predicción", "Uso previsto", _POR_COMPLETAR)]
    partes = [f"# Métodos del modelo de *{m['especie']}*",
              "Completa este archivo en una copia, con otro nombre: si se repite el ajuste, se hace de nuevo.",
              f"Veredicto: **{m['veredicto']}**"
              + (f" ({'; '.join(m['motivos'])})" if m["motivos"] else "") + ".", "## Párrafo", *parrafo]
    if con_mapas:
        partes += ["## Variables", "Cuánto baja el AUC al revolver cada variable (promedio de 10 veces, con los datos de "
                   "entrenamiento). La forma de cada respuesta está en respuestas.png, con las demás variables en su promedio "
                   "en los cuadros de la especie.",
                   "\n".join(f"- {f.nombre} ({f.variable}): {f.importancia:.3f}" for f in importancia.itertuples())]
    barra = "\\|"  # una ruta con |layername= partiría la fila
    partes += [
        "## Límites", "\n".join(f"- {x}" for x in limites),
        "## Tabla ODMAP", "Apartados de ODMAP (Zurell et al. 2020).",
        "\n".join(["| Apartado | Elemento | Contenido |", "|---|---|---|",
                   *(f"| {' | '.join(x.replace('|', barra) for x in f)} |" for f in odmap)]),
        "## Referencias", "\n".join([
            "- Brun, P., Zimmermann, N. E., Hari, C., Pellissier, L. y Karger, D. N. (2022a). CHELSA-BIOCLIM+ A novel set of "
            "global climate-related predictors at kilometre-resolution. EnviDat. https://doi.org/10.16904/envidat.332",
            "- Brun, P., Zimmermann, N. E., Hari, C., Pellissier, L. y Karger, D. N. (2022b). Global climate-related "
            "predictors at kilometer resolution for the past and future. *Earth System Science Data*, 14, 5573–5603. "
            "https://doi.org/10.5194/essd-14-5573-2022",
            f"- GBIF.org ({m['fecha_grupo']}). Registros de {grupo['nombre']} por celda, servicio de mapas "
            "(https://api.gbif.org/v2/map/occurrence/density), con la taxonomía de Catalogue of Life.",
            "- Zurell, D., Franklin, J., König, C., Bouchet, P. J., Dormann, C. F., Elith, J., et al. (2020). A standard "
            "protocol for reporting species distribution models. *Ecography*, 43(9), 1261-1277. "
            "https://doi.org/10.1111/ecog.04960"] + ([
                f"- elapid {m['versiones']['elapid']}, paquete de Python.",
                "- Hirzel, A. H., Le Lay, G., Helfer, V., Randin, C. y Guisan, A. (2006). Evaluating the ability of habitat "
                "suitability models to predict species presences. *Ecological Modelling*, 199(2), 142-152. "
                "https://doi.org/10.1016/j.ecolmodel.2006.05.017",
                "- Roberts, D. R., Bahn, V., Ciuti, S., Boyce, M. S., Elith, J., Guillera-Arroita, G., et al. (2017). "
                "Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. "
                "*Ecography*, 40(8), 913-929. https://doi.org/10.1111/ecog.02881"]
                if modelado else []))]
    return "\n\n".join(partes) + "\n"
