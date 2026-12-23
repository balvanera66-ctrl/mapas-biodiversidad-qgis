"""Carpeta de proyecto, configuración y bitácora."""
from __future__ import annotations

import hashlib
import os
import re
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
    "06_web",
    "07_modelos",
    "08_zoonosis",
    "scripts",
    "informes",
)
_PLANTILLA = (
    Path(__file__).resolve().parent.parent
    / "skills" / "mapas-biodiversidad" / "referencias" / "plantilla-proyecto.yaml"
)
_APROBADO = re.compile(r"^- \[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\] \(APROBADO\) (.+)$")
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
        texto = yaml.safe_dump(base, allow_unicode=True, sort_keys=False)
        with open(yaml_p, "x", encoding="utf-8") as f:
            f.write(texto)
    bit = ruta / "bitacora.md"
    if not bit.exists():
        bit.write_text(_ENCABEZADO, encoding="utf-8")
    return ruta


def cargar_config(ruta: Path) -> dict:
    texto = (Path(ruta) / "proyecto.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(texto) or {}


def clave_fuente(f) -> str:
    """"iNaturalist/NaturaLista" (proyecto.yaml) y "iNaturalist" (prefijo del crudo) son la misma fuente."""
    return str(f).split("/")[0].strip().casefold()


def escribir_temporal(archivo: Path, escribir) -> Path:
    """Llama escribir(temporal) con un archivo junto a archivo y da el temporal (para reemplazar)."""
    archivo = Path(archivo)
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = archivo.with_name(archivo.name + ".tmp")
    try:
        escribir(temporal)
    except BaseException:
        temporal.unlink(missing_ok=True)
        raise
    return temporal


def reemplazar(pares) -> None:
    """os.replace de cada (temporal, destino) en orden; si uno falla (p. ej. abierto en Excel), borra los
    temporales que quedan y relanza: cada archivo queda entero, el viejo o el nuevo."""
    pares = list(pares)
    for i, (temporal, destino) in enumerate(pares):
        try:
            os.replace(temporal, destino)
        except BaseException:
            for t, _ in pares[i:]:
                Path(t).unlink(missing_ok=True)
            raise


def huella_mapa_casos(carpeta: Path, linea: str) -> str:
    """De lo que sale el mapa de casos: casos.csv y la línea de la propuesta (especies, registros y `encima`)."""
    return hashlib.sha256((Path(carpeta) / "casos.csv").read_bytes() + linea.encode("utf-8")).hexdigest()


def escribir_atomico(archivo: Path, escribir) -> Path:
    """Escribe archivo de una vez: escribir(temporal) y luego os.replace; un corte no lo deja a medias."""
    reemplazar([(escribir_temporal(archivo, escribir), archivo)])
    return Path(archivo)


def registrar(ruta: Path, accion: str, aprobado: bool = False) -> None:
    marca = datetime.now().strftime("%Y-%m-%d %H:%M")
    tipo = "APROBADO" if aprobado else "ACCIÓN"
    accion = " ".join(accion.split())  # una sola línea por registro
    with open(Path(ruta) / "bitacora.md", "a", encoding="utf-8") as f:
        f.write(f"- [{marca}] ({tipo}) {accion}\n")


def aprobaciones(ruta: Path) -> list[str]:
    salida = []
    for linea in (Path(ruta) / "bitacora.md").read_text(encoding="utf-8").splitlines():
        m = _APROBADO.match(linea)
        if m:
            salida.append(m.group(1))
    return salida
