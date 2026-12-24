"""Textos y registros del mapa final (sin dependencias de QGIS)."""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path

ELEMENTOS_OBLIGATORIOS = ("titulo", "mapa", "escala", "norte", "leyenda", "cuadricula",
                          "mapa_ubicacion", "src", "fuentes", "autor")
# Okabe-Ito: paleta categórica apta para daltonismo.
PALETA = ("#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7", "#000000")


def proteger_originales(salida) -> None:
    if "00_originales" in Path(salida).resolve().parts:
        raise ValueError(f"No se escribe dentro de 00_originales/: {salida}")


def _relativa(ruta, proyecto: Path) -> str:
    ruta = Path(ruta)
    try:
        return ruta.resolve().relative_to(Path(proyecto).resolve()).as_posix()
    except ValueError:
        return ruta.as_posix()  # fuera del proyecto: se guarda tal cual


def leer_capas(ruta_proyecto: Path) -> list:
    archivo = Path(ruta_proyecto) / "03_capas" / "capas.json"
    if not archivo.exists():
        return []
    return json.loads(archivo.read_text(encoding="utf-8"))


def es_original(capa: dict) -> bool:
    return str(capa.get("ruta", "")).startswith("00_originales/")


def capas_por_omision(capas: list) -> list:
    """Las de capas.json que se dibujan si no se eligen: los originales (p. ej. el clima) solo se registran."""
    return [c for c in capas if not es_original(c)]


def fuentes_de_registros(proyecto: Path, puntos, por_omision: list) -> list:
    """Fuentes de los registros que se dibujan (los puntos con las correcciones aprobadas y coordenadas válidas),
    de la más a la menos usada; sin columna "fuente", las del plan (por_omision)."""
    from mapasbio.correcciones import MANUALES, _leer_csv, aplicar_correcciones, coordenada_valida, leer

    df = aplicar_correcciones(_leer_csv(Path(proyecto) / puntos), leer(proyecto, MANUALES))
    if "fuente" not in df or not {"lat", "lon"} <= set(df.columns):
        return list(por_omision)
    df = df[[coordenada_valida(a, b) for a, b in zip(df["lat"], df["lon"])]]
    usadas = df["fuente"].fillna("").astype(str).str.strip()
    return list(usadas[usadas != ""].value_counts().index) or list(por_omision)


def texto_fuentes(capas: list, fuentes_registros: list, creditos_siluetas: list = None) -> str:
    vistas = []
    for c in capas:
        par = f"{c.get('fuente', '')} ({c.get('licencia', '')})"
        if par not in vistas:
            vistas.append(par)
    linea1 = "; ".join(vistas) or "(sin capas registradas)"
    linea2 = ", ".join(str(f) for f in fuentes_registros or []) or "(sin fuentes)"
    texto = f"Fuentes: {linea1}\nRegistros: {linea2}"
    if creditos_siluetas:  # atribución CC-BY impresa en el mapa (R11)
        texto += "\nSiluetas: " + "; ".join(creditos_siluetas)
    return texto


def texto_autor(autor: str, institucion: str, anio: int) -> str:
    partes = [p for p in (autor, institucion) if p]  # sin institución no queda "Autor – , 2026"
    return f"{' – '.join(partes)}, {anio}" if partes else str(anio)


def texto_src(authid: str, descripcion: str) -> str:
    return f"SRC: {authid} – {descripcion}"


def intervalo_grados(extension: float) -> float:
    """Intervalo 'redondo' de la cuadrícula para que quepan como máximo 6 líneas en la extensión (grados)."""
    for paso in (0.01, 0.02, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 30):
        if extension / paso <= 6:
            return paso
    return 30


def guardar_resultado(ruta_proyecto: Path, resultado: dict) -> Path:
    """Escribe 05_mapas/mapa.json con rutas relativas al proyecto."""
    proyecto = Path(ruta_proyecto)
    datos = {k: (v if k == "faltantes" else _relativa(v, proyecto)) for k, v in resultado.items()}
    archivo = proyecto / "05_mapas" / "mapa.json"
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = archivo.with_suffix(".json.tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporal, archivo)
    return archivo


def registrar_credito(ruta_proyecto: Path, imagen, credito: str) -> Path:
    proyecto = Path(ruta_proyecto)
    archivo = proyecto / "05_mapas" / "creditos.csv"
    archivo.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not archivo.exists()
    fila = [_relativa(imagen, proyecto), credito]
    if not nuevo:  # rehacer la composición vuelve a poner la misma silueta: una fila por silueta y crédito
        with open(archivo, encoding="utf-8", newline="") as f:
            if fila in list(csv.reader(f)):
                return archivo
    with open(archivo, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(["imagen", "credito"])
        w.writerow(fila)
    return archivo
