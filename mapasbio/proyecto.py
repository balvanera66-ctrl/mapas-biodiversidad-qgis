"""Carpeta de proyecto, configuración y bitácora."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml

CARPETAS = (
    "00_originales",
    "01_taxonomia",
    "02_depuracion",
    "03_capas/raster",
    "03_capas/vector",
    "04_satelite",
    "05_mapas",
    "scripts",
    "informes",
)
_PLANTILLA = (
    Path(__file__).resolve().parent.parent
    / "skills" / "mapas-biodiversidad" / "referencias" / "plantilla-proyecto.yaml"
)
_ENCABEZADO = "# Bitácora del proyecto\n\n"


def crear_proyecto(ruta: Path, config: dict) -> Path:
    """Crea lo que falte; nunca modifica archivos existentes."""
    ruta = Path(ruta)
    for c in CARPETAS:
        (ruta / c).mkdir(parents=True, exist_ok=True)
    yaml_p = ruta / "proyecto.yaml"
    if not yaml_p.exists():
        base = yaml.safe_load(_PLANTILLA.read_text(encoding="utf-8")) or {}
        base.update(config)
        with open(yaml_p, "x", encoding="utf-8") as f:
            yaml.safe_dump(base, f, allow_unicode=True, sort_keys=False)
    bit = ruta / "bitacora.md"
    if not bit.exists():
        bit.write_text(_ENCABEZADO, encoding="utf-8")
    return ruta


def cargar_config(ruta: Path) -> dict:
    texto = (Path(ruta) / "proyecto.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(texto) or {}


def registrar(ruta: Path, accion: str, aprobado: bool = False) -> None:
    marca = datetime.now().strftime("%Y-%m-%d %H:%M")
    tipo = "APROBADO" if aprobado else "ACCIÓN"
    accion = " ".join(accion.split())  # una sola línea por registro
    with open(Path(ruta) / "bitacora.md", "a", encoding="utf-8") as f:
        f.write(f"- [{marca}] ({tipo}) {accion}\n")


def aprobaciones(ruta: Path) -> list[str]:
    salida = []
    for linea in (Path(ruta) / "bitacora.md").read_text(encoding="utf-8").splitlines():
        if linea.startswith("- [") and "] (APROBADO) " in linea:
            salida.append(linea.split("] (APROBADO) ", 1)[1])
    return salida
