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
import yaml

from mapasbio.proyecto import aprobaciones, cargar_config
from mapasbio.src import elegir_src

Problema = TypedDict("Problema", {"gravedad": str, "tema": str, "detalle": str})

_ORDEN = ["ALTA", "MEDIA", "BAJA"]
FRASE_IA = ("El procesamiento y la cartografía se apoyaron en Claude (Anthropic) mediante el plugin "
            "mapas-biodiversidad-qgis; todas las decisiones fueron revisadas y aprobadas por los autores.")
_ORIGINAL = re.compile(r"^(.+?)_(\d{4}-\d{2}-\d{2})(?:_\d+)?\.csv$")


def _json(ruta: Path, tipo):
    """(datos, error): error None si el archivo falta (se omite) o se lee bien; texto si existe pero no sirve."""
    if not ruta.exists():
        return None, None
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, f"{ruta.name} no se puede leer ({type(e).__name__})."
    if not isinstance(datos, tipo):
        return None, f"{ruta.name} tiene un formato inesperado."
    return datos, None


def _config(ruta: Path):
    try:
        c = cargar_config(ruta)
    except FileNotFoundError:
        return {}, None
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as e:
        return {}, f"proyecto.yaml no se puede leer ({type(e).__name__})."
    return (c, None) if isinstance(c, dict) else ({}, "proyecto.yaml tiene un formato inesperado.")


def _csv(ruta: Path, columnas):
    if not ruta.exists():
        return None, None
    try:
        df = pd.read_csv(ruta, encoding="utf-8", dtype=str).fillna("")
    except pd.errors.EmptyDataError:
        df = pd.DataFrame(columns=columnas)
    except (OSError, ValueError, pd.errors.ParserError) as e:
        return None, f"{ruta.name} no se puede leer ({type(e).__name__})."
    if not set(columnas) <= set(df.columns):
        return None, f"{ruta.name} no tiene las columnas esperadas: {', '.join(columnas)}."
    return df, None


def _src_proyecto(config: dict) -> Optional[str]:
    if config.get("src"):
        return str(config["src"])
    bbox = (config.get("area") or {}).get("bbox") or []
    try:
        return elegir_src([float(x) for x in bbox])[0] if len(bbox) == 4 else None
    except (TypeError, ValueError, AttributeError):
        return None


def _aprobadas(ruta: Path) -> List[str]:
    try:
        return aprobaciones(ruta)
    except OSError:
        return []


def revisar_proyecto(ruta: Path) -> List[Problema]:
    ruta = Path(ruta)
    ps: List[Problema] = []

    def add(g, tema, detalle):
        ps.append({"gravedad": g, "tema": tema, "detalle": detalle})

    def ok(dato_error, tema):
        dato, error = dato_error
        if error:
            add("ALTA", tema, error)
        return dato

    config = ok(_config(ruta), "Configuración") or {}

    nombres, err = _csv(ruta / "01_taxonomia" / "nombres.csv", ["nombre_original", "estado"])
    if err:
        add("ALTA", "Taxonomía", err)
    elif nombres is None:
        add("ALTA", "Taxonomía", "Taxonomía no realizada: falta 01_taxonomia/nombres.csv.")
    else:
        for _, f in nombres[nombres["estado"].isin(["REVISAR", "NO_ENCONTRADO"])].iterrows():
            add("ALTA", "Taxonomía", f"Nombre sin resolver: {f['nombre_original']} ({f['estado']}).")
        esp = config.get("especies") or []
        faltan = [e for e in esp if e not in set(nombres["nombre_original"])] if isinstance(esp, list) else []
        if nombres.empty or faltan:
            add("ALTA", "Taxonomía incompleta",
                "Especies sin resultado en nombres.csv: " + (", ".join(map(str, faltan)) or "(archivo vacío)") + ".")

    excl = ok(_json(ruta / "02_depuracion" / "exclusiones.json", dict), "Depuración") or {}
    aprobadas = _aprobadas(ruta)
    motivos = excl.get("motivos", [])
    for m in motivos if isinstance(motivos, list) else []:
        if f"exclusión: {m}" not in aprobadas:  # coincidencia exacta (R12)
            add("ALTA", "Depuración", f"Exclusión sin aprobación en la bitácora: {m}.")

    mapa_err = _json(ruta / "05_mapas" / "mapa.json", dict)
    mapa = ok(mapa_err, "Mapa")
    if mapa is not None:
        for k in ("qgz", "png", "pdf"):
            v = mapa.get(k)
            if not isinstance(v, str) or not v or not (ruta / v).exists():
                add("ALTA", "Mapa", f"Falta la exportación {k}.")
        if mapa.get("faltantes"):
            add("ALTA", "Mapa", "Elementos faltantes en la composición: "
                + ", ".join(map(str, mapa["faltantes"])) + ".")
    elif mapa_err[1] is None:
        add("ALTA", "Mapa", "Mapa no exportado: falta 05_mapas/mapa.json.")

    capas = ok(_json(ruta / "03_capas" / "capas.json", list), "Capas") or []
    if any(not isinstance(c, dict) for c in capas):
        add("ALTA", "Capas", "capas.json tiene un formato inesperado.")
        capas = [c for c in capas if isinstance(c, dict)]
    src = _src_proyecto(config)
    for c in capas:
        if src and c.get("crs") != src:
            add("MEDIA", "SRC", f"La capa {c.get('ruta')} está en {c.get('crs')} y el proyecto usa {src}.")
    sin = [str(c.get("ruta", "?")) for c in capas if not c.get("fuente") or not c.get("licencia")]
    if sin:
        add("MEDIA", "Capas sin fuente o licencia", ", ".join(sin))

    cred = ok(_csv(ruta / "05_mapas" / "creditos.csv", ["imagen", "credito"]), "Créditos")
    if cred is None:
        cred = pd.DataFrame(columns=["imagen", "credito"])
    sin_credito = [r["imagen"] for _, r in cred.iterrows() if not r["credito"].strip()]
    con = set(cred["imagen"])
    sil = mapa.get("siluetas", []) if mapa else []
    for s in sil if isinstance(sil, list) else []:
        s = s.get("imagen") if isinstance(s, dict) else s
        if s not in con:
            sin_credito.append(str(s))
    if sin_credito:
        add("MEDIA", "Imágenes sin crédito", ", ".join(sin_credito))

    scripts = ruta / "scripts"
    if not scripts.is_dir() or not any(p.is_file() for p in scripts.iterdir()):
        add("BAJA", "Scripts", "No hay scripts en scripts/: el flujo no es reproducible.")

    return sorted(ps, key=lambda p: _ORDEN.index(p["gravedad"]))  # sorted es estable


def _n(n: int, sing: str, plur: str) -> str:
    return f"{n} {sing if n == 1 else plur}"


def redactar_metodos(ruta: Path, version_qgis: Optional[str] = None) -> str:
    ruta = Path(ruta)
    config, _ = _config(ruta)
    frases = []

    fechas = {}
    originales = ruta / "00_originales"
    for p in sorted(originales.glob("*.csv")) if originales.is_dir() else []:
        m = _ORIGINAL.match(p.name)
        if m:
            fechas.setdefault(m.group(1), []).append(m.group(2))
    fuentes = config.get("fuentes") or []
    fuentes = list(dict.fromkeys((fuentes if isinstance(fuentes, list) else []) + list(fechas)))
    if fuentes:
        partes = [f"{f} (descargado el {', '.join(fechas[f])})" if f in fechas else str(f) for f in fuentes]
        frases.append("Los registros de presencia se obtuvieron de " + "; ".join(partes) + ".")

    nombres, _ = _csv(ruta / "01_taxonomia" / "nombres.csv", ["nombre_original", "estado"])
    if nombres is not None and len(nombres):
        aut = ", ".join(sorted({x for x in nombres.get("fuente", []) if x})) or "la autoridad taxonómica consultada"
        res = nombres[nombres["estado"].isin(["ACEPTADO", "SINONIMO"])]
        sinon = int((res["estado"] == "SINONIMO").sum())
        pend = len(nombres) - len(res)
        f = (f"Los nombres científicos se validaron con {aut}: se {'resolvió' if len(res) == 1 else 'resolvieron'} "
             f"{_n(len(res), 'nombre', 'nombres')}, {_n(sinon, 'de ellos sinónimo actualizado', 'de ellos sinónimos actualizados')} "
             "al nombre aceptado")
        if pend:
            f += f"; {_n(pend, 'quedó pendiente', 'quedaron pendientes')} de revisión"
        frases.append(f + ".")

    excl, _ = _json(ruta / "02_depuracion" / "exclusiones.json", dict)
    motivos = (excl or {}).get("motivos")
    if motivos and isinstance(motivos, list):
        c = excl.get("conteos", {})
        c = c if isinstance(c, dict) else {}
        aprobadas = _aprobadas(ruta)
        si = [m for m in motivos if f"exclusión: {m}" in aprobadas]
        no = [m for m in motivos if m not in si]
        det = lambda ms: "; ".join(f"{m} ({_n(c.get(m, 0), 'registro', 'registros')})" for m in ms)
        if si:
            frases.append("La depuración excluyó, con aprobación de los autores, los registros con los criterios: " + det(si) + ".")
        if no:
            frases.append("Criterios de exclusión sin aprobación registrada: " + det(no) + ".")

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
