"""Opciones del mapa en 05_mapas/opciones_mapa.json (editables a mano; sin QGIS)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ARCHIVO = "05_mapas/opciones_mapa.json"
_FORMATO_FONDO = b"fondo 2\n"  # el 1 podía llevar los límites exactos del mapa: hay que exportarlo de nuevo


def leer_opciones(proyecto: Path) -> dict:
    archivo = Path(proyecto) / ARCHIVO
    if not archivo.exists():
        return {}
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    if not isinstance(datos, dict):
        raise ValueError(f"{ARCHIVO} debe ser un objeto JSON ({{...}}).")
    return datos


def guardar_opciones(proyecto: Path, opciones: dict) -> Path:
    archivo = Path(proyecto) / ARCHIVO
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = archivo.with_suffix(".json.tmp")
    # default=str: las rutas (Path) se guardan como texto
    temporal.write_text(json.dumps(opciones, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(temporal, archivo)
    return archivo


def huella_fondo(ruta: Path) -> str:
    """sha256 de opciones_mapa.json, mapa.qgz y capas.json (fuentes y licencias; puede faltar): si no es la de
    fondo.json, el fondo del mapa web está atrasado."""
    ruta = Path(ruta)
    capas = ruta / "03_capas" / "capas.json"
    return hashlib.sha256(_FORMATO_FONDO + (ruta / ARCHIVO).read_bytes() + (ruta / "05_mapas" / "mapa.qgz").read_bytes()
                          + (capas.read_bytes() if capas.exists() else b"")).hexdigest()
