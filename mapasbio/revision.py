"""Revisor de calidad de un proyecto terminado y redacción del párrafo de métodos (sin QGIS)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional

try:
    from typing import TypedDict
except ImportError:  # pragma: no cover
    from typing_extensions import TypedDict

import pandas as pd

from mapasbio.proyecto import aprobaciones, cargar_config
from mapasbio.src import elegir_src

Problema = TypedDict("Problema", {"gravedad": str, "tema": str, "detalle": str})

_ORDEN = ["ALTA", "MEDIA", "BAJA"]
FRASE_IA = ("El procesamiento y la cartografía se apoyaron en Claude (Anthropic) mediante el plugin "
            "mapas-biodiversidad-qgis; todas las decisiones fueron revisadas y aprobadas por los autores.")
_ORIGINAL = re.compile(r"^(.+?)_(\d{4}-\d{2}-\d{2})(?:_\d+)?\.csv$")


def _json(ruta: Path):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _config(ruta: Path) -> dict:
    try:
        return cargar_config(ruta)
    except OSError:
        return {}


def _nombres(ruta: Path):
    try:
        return pd.read_csv(ruta / "01_taxonomia" / "nombres.csv", encoding="utf-8", dtype=str).fillna("")
    except (OSError, pd.errors.EmptyDataError):
        return None


def _src_proyecto(config: dict) -> Optional[str]:
    if config.get("src"):
        return str(config["src"])
    bbox = (config.get("area") or {}).get("bbox") or []
    return elegir_src([float(x) for x in bbox])[0] if len(bbox) == 4 else None


def revisar_proyecto(ruta: Path) -> List[Problema]:
    ruta = Path(ruta)
    config = _config(ruta)
    ps: List[Problema] = []

    def add(g, tema, detalle):
        ps.append({"gravedad": g, "tema": tema, "detalle": detalle})

    nombres = _nombres(ruta)
    if nombres is None:
        add("ALTA", "Taxonomía", "Taxonomía no realizada: falta 01_taxonomia/nombres.csv.")
    else:
        mal = nombres[nombres["estado"].isin(["REVISAR", "NO_ENCONTRADO"])]
        for _, f in mal.iterrows():
            add("ALTA", "Taxonomía", f"Nombre sin resolver: {f['nombre_original']} ({f['estado']}).")

    excl = _json(ruta / "02_depuracion" / "exclusiones.json") or {}
    try:
        aprobadas = aprobaciones(ruta)
    except OSError:
        aprobadas = []
    for m in excl.get("motivos", []):
        if not any(f"exclusión: {m}" in a for a in aprobadas):
            add("ALTA", "Depuración", f"Exclusión sin aprobación en la bitácora: {m}.")

    mapa = _json(ruta / "05_mapas" / "mapa.json")
    if not isinstance(mapa, dict):
        add("ALTA", "Mapa", "Mapa no exportado: falta 05_mapas/mapa.json.")
    else:
        for k in ("qgz", "png", "pdf"):
            if not mapa.get(k) or not (ruta / mapa[k]).exists():
                add("ALTA", "Mapa", f"Falta la exportación {k}.")
        if mapa.get("faltantes"):
            add("ALTA", "Mapa", "Elementos faltantes en la composición: " + ", ".join(mapa["faltantes"]) + ".")

    capas = _json(ruta / "03_capas" / "capas.json") or []
    src = _src_proyecto(config)
    for c in capas:
        if src and c.get("crs") != src:
            add("MEDIA", "SRC", f"La capa {c.get('ruta')} está en {c.get('crs')} y el proyecto usa {src}.")
    sin = [c.get("ruta", "?") for c in capas if not c.get("fuente") or not c.get("licencia")]
    if sin:
        add("MEDIA", "Capas sin fuente o licencia", ", ".join(sin))

    sin_credito = []
    try:
        cred = pd.read_csv(ruta / "05_mapas" / "creditos.csv", encoding="utf-8", dtype=str).fillna("")
    except (OSError, pd.errors.EmptyDataError):
        cred = pd.DataFrame(columns=["imagen", "credito"])
    sin_credito += [r["imagen"] for _, r in cred.iterrows() if not r["credito"].strip()]
    con = set(cred["imagen"])
    for s in (mapa or {}).get("siluetas", []) if isinstance(mapa, dict) else []:
        s = s.get("imagen") if isinstance(s, dict) else s
        if s not in con:
            sin_credito.append(str(s))
    if sin_credito:
        add("MEDIA", "Imágenes sin crédito", ", ".join(sin_credito))

    scripts = ruta / "scripts"
    if not scripts.is_dir() or not any(p.is_file() for p in scripts.iterdir()):
        add("BAJA", "Scripts", "No hay scripts en scripts/: el flujo no es reproducible.")

    return sorted(ps, key=lambda p: _ORDEN.index(p["gravedad"]))  # sorted es estable


def redactar_metodos(ruta: Path, version_qgis: Optional[str] = None) -> str:
    ruta = Path(ruta)
    config = _config(ruta)
    frases = []

    fechas = {}
    originales = ruta / "00_originales"
    for p in sorted(originales.glob("*.csv")) if originales.is_dir() else []:
        m = _ORIGINAL.match(p.name)
        if m:
            fechas.setdefault(m.group(1), []).append(m.group(2))
    fuentes = list(dict.fromkeys(list(config.get("fuentes") or []) + list(fechas)))
    if fuentes:
        partes = [f"{f} (descargado el {', '.join(fechas[f])})" if f in fechas else str(f) for f in fuentes]
        frases.append("Los registros de presencia se obtuvieron de " + "; ".join(partes) + ".")

    nombres = _nombres(ruta)
    if nombres is not None and len(nombres):
        aut = ", ".join(sorted({x for x in nombres.get("fuente", []) if x})) or "la autoridad taxonómica consultada"
        sinon = int((nombres["estado"] == "SINONIMO").sum())
        frases.append(f"Los nombres científicos se validaron con {aut}: se resolvieron {len(nombres)} nombres, "
                      f"{sinon} de ellos sinónimos actualizados al nombre aceptado.")

    excl = _json(ruta / "02_depuracion" / "exclusiones.json")
    if excl and excl.get("motivos"):
        c = excl.get("conteos", {})
        det = "; ".join(f"{m} ({c.get(m, 0)} registros)" for m in excl["motivos"])
        frases.append("La depuración excluyó, con aprobación de los autores, los registros con los criterios: " + det + ".")

    src = _src_proyecto(config)
    if src:
        frases.append(f"El sistema de referencia de coordenadas del proyecto fue {src}.")

    frases.append(f"Los mapas se elaboraron en {'QGIS ' + version_qgis if version_qgis else 'QGIS (versión LTR)'}.")
    frases.append(FRASE_IA)
    return " ".join(frases)


def escribir_informe(ruta: Path, problemas: List[Problema], metodos: str) -> Path:
    ruta = Path(ruta)
    filas = "\n".join(f"| {p['gravedad']} | {p['tema']} | {p['detalle'].replace('|', '/')} |" for p in problemas)
    tabla = ("| Gravedad | Tema | Detalle |\n|---|---|---|\n" + filas) if problemas else "Sin problemas detectados."
    destino = ruta / "informes" / "revision.md"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(f"# Revisión de calidad\n\n## Problemas\n\n{tabla}\n\n## Párrafo de métodos\n\n{metodos}\n",
                       encoding="utf-8")
    return destino
