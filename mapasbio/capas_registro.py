"""Registro de capas del proyecto en 03_capas/capas.json (sin dependencias de QGIS)."""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path


def registrar_capa(ruta_proyecto: Path, ruta_capa: Path, crs: str, fuente: str, licencia: str) -> None:
    proyecto = Path(ruta_proyecto)
    archivo = proyecto / "03_capas" / "capas.json"
    archivo.parent.mkdir(parents=True, exist_ok=True)
    datos = json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else []
    ruta = Path(ruta_capa)
    try:
        ruta = ruta.resolve().relative_to(proyecto.resolve())
    except ValueError:
        pass  # capa fuera del proyecto: se guarda la ruta tal cual
    nueva = {"ruta": ruta.as_posix(), "crs": crs, "fuente": fuente,
             "licencia": licencia, "fecha": date.today().isoformat()}
    # misma ruta (p. ej. al cambiar el SRC): se reemplaza en su lugar, no se duplica
    i = next((i for i, d in enumerate(datos) if isinstance(d, dict) and d.get("ruta") == nueva["ruta"]), None)
    if i is None:
        datos.append(nueva)
    else:
        datos[i] = nueva
    temporal = archivo.with_suffix(".json.tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporal, archivo)
