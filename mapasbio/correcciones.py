"""Correcciones a mano de los registros (mover, borrar, agregar puntos) con aprobación y motivo (sin QGIS).

Lo que el usuario cambia en la capa "Registros" queda en 02_depuracion/correcciones_pendientes.csv hasta
que se aprueba (pasa a correcciones_manuales.csv con motivo y fecha) o se rechaza (se borra y el punto
vuelve a como estaba). Las aprobadas se aplican después de la depuración aprobada (limpio.csv).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from mapasbio.proyecto import registrar

COLUMNAS = ["id_registro", "accion", "lat_antes", "lon_antes", "lat", "lon", "especie", "motivo", "fecha"]
PENDIENTES = "02_depuracion/correcciones_pendientes.csv"
MANUALES = "02_depuracion/correcciones_manuales.csv"
PUNTOS = "05_mapas/estado/puntos.csv"  # lo último que se escribió en registros.gpkg (grados, EPSG:4326)
TOLERANCIA = 1e-7  # grados


def leer(proyecto: Path, relativa: str) -> pd.DataFrame:
    archivo = Path(proyecto) / relativa
    if not archivo.exists():
        return pd.DataFrame(columns=COLUMNAS)
    return pd.read_csv(archivo, dtype=str, keep_default_na=False, encoding="utf-8")


def _guardar(proyecto: Path, relativa: str, df: pd.DataFrame) -> None:
    archivo = Path(proyecto) / relativa
    archivo.parent.mkdir(parents=True, exist_ok=True)
    df.reindex(columns=COLUMNAS).to_csv(archivo, index=False, encoding="utf-8")


def aplicar_correcciones(limpio: pd.DataFrame, correcciones: pd.DataFrame) -> pd.DataFrame:
    """limpio con las correcciones aplicadas en orden (no lo muta). ValueError si un registro no existe."""
    df = limpio.astype(object)  # copia; lat/lon pueden venir como texto
    for c in correcciones.to_dict("records"):
        ident, accion = str(c["id_registro"]), c["accion"]
        if accion == "agregar":
            nueva = {"id_registro": ident, "especie": c.get("especie", ""), "lat": float(c["lat"]),
                     "lon": float(c["lon"]), "fuente": "manual"}
            df = pd.concat([df, pd.DataFrame([nueva], dtype=object)], ignore_index=True)
            continue
        fila = df["id_registro"].astype(str) == ident if "id_registro" in df else pd.Series(False, index=df.index)
        if not fila.any():
            raise ValueError(f"Corrección '{accion}' de un registro que no existe en los puntos: {ident}")
        if accion == "mover":
            df.loc[fila, "lat"] = float(c["lat"])
            df.loc[fila, "lon"] = float(c["lon"])
        elif accion == "borrar":
            df = df[~fila]
        else:
            raise ValueError(f"Acción de corrección no válida: {accion} (registro {ident})")
    return df.reset_index(drop=True)


def puntos_corregidos(proyecto: Path, puntos) -> Path:
    """Escribe en PUNTOS los puntos (normalmente limpio.csv) con las correcciones aprobadas y da su ruta."""
    limpio = pd.read_csv(Path(proyecto) / puntos, dtype=str, keep_default_na=False, encoding="utf-8")
    destino = Path(proyecto) / PUNTOS
    destino.parent.mkdir(parents=True, exist_ok=True)
    aplicar_correcciones(limpio, leer(proyecto, MANUALES)).to_csv(destino, index=False, encoding="utf-8")
    return destino


def _ultimo_manual(proyecto: Path) -> int:
    ids = pd.concat([leer(proyecto, MANUALES)["id_registro"], leer(proyecto, PENDIENTES)["id_registro"]])
    numeros = ids.astype(str).str.extract(r"^manual-(\d+)$")[0].dropna().astype(int)
    return int(numeros.max()) if len(numeros) else 0


def guardar_pendientes(proyecto: Path, filas: pd.DataFrame) -> int:
    """Reemplaza las pendientes por filas (todo lo que hoy difiere de lo esperado); los puntos agregados
    sin identificador reciben manual-<n>. Devuelve cuántas quedaron."""
    filas = filas.reindex(columns=COLUMNAS).astype(object).fillna("").astype(str).reset_index(drop=True)
    n = _ultimo_manual(proyecto)
    for i in filas.index[(filas["accion"] == "agregar") & (filas["id_registro"] == "")]:
        n += 1
        filas.at[i, "id_registro"] = f"manual-{n}"
    _guardar(proyecto, PENDIENTES, filas)
    return len(filas)


def _elegir(proyecto: Path, ids: list[str]):
    pendientes = leer(proyecto, PENDIENTES)
    ids = [str(i) for i in ids]
    faltan = [i for i in ids if i not in set(pendientes["id_registro"])]
    if not ids or faltan:
        raise ValueError(f"No hay correcciones pendientes con esos identificadores: {', '.join(faltan) or '(ninguno)'}")
    elegidas = pendientes["id_registro"].isin(ids)
    return pendientes[elegidas], pendientes[~elegidas]


def _detalle(filas: pd.DataFrame) -> str:
    return ", ".join(f"{f['accion']} {f['id_registro']}" for f in filas.to_dict("records"))


def aprobar(proyecto: Path, ids: list[str], motivo: str) -> int:
    """Pasa esas correcciones de pendientes a manuales con motivo y fecha; se anota como aprobado."""
    if not motivo or not motivo.strip():
        raise ValueError("Falta el motivo: cada corrección de registros se aprueba con su motivo.")
    elegidas, resto = _elegir(proyecto, ids)
    elegidas = elegidas.assign(motivo=motivo.strip(), fecha=date.today().isoformat())
    manuales = leer(proyecto, MANUALES)
    _guardar(proyecto, MANUALES, elegidas if manuales.empty else pd.concat([manuales, elegidas]))
    _guardar(proyecto, PENDIENTES, resto)
    registrar(proyecto, f"(MANUAL) corrección de registros: {_detalle(elegidas)}; motivo: {motivo.strip()}",
              aprobado=True)
    return len(elegidas)


def rechazar(proyecto: Path, ids: list[str]) -> int:
    """Quita esas correcciones de pendientes (el punto vuelve a como estaba al rehacer la capa)."""
    elegidas, resto = _elegir(proyecto, ids)
    _guardar(proyecto, PENDIENTES, resto)
    registrar(proyecto, f"(MANUAL) corrección de registros rechazada: {_detalle(elegidas)}")
    return len(elegidas)
