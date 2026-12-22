"""Correcciones a mano de los registros (mover, borrar, agregar puntos) con aprobación y motivo (sin QGIS).

Lo que el usuario cambia en la capa "Registros" queda en 02_depuracion/correcciones_pendientes.csv hasta
que se aprueba (pasa a correcciones_manuales.csv con motivo y fecha) o se rechaza (se borra y el punto
vuelve a como estaba). Las aprobadas se aplican después de la depuración aprobada (limpio.csv).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from mapasbio.proyecto import escribir_atomico, escribir_temporal, reemplazar, registrar

COLUMNAS = ["id_registro", "accion", "lat_antes", "lon_antes", "lat", "lon", "especie", "motivo", "fecha"]
PENDIENTES = "02_depuracion/correcciones_pendientes.csv"
MANUALES = "02_depuracion/correcciones_manuales.csv"
PUNTOS = "05_mapas/estado/puntos.csv"  # limpio + aprobadas: contra esto se buscan los cambios (EPSG:4326)
CAPA = "05_mapas/estado/capa.csv"  # PUNTOS + pendientes: lo que muestra la capa mientras se decide
RECHAZADAS = "05_mapas/estado/rechazadas.csv"  # siguen en la capa hasta rehacerla: no se vuelven a pedir
TOLERANCIA = 1e-7  # grados


def leer(proyecto: Path, relativa: str) -> pd.DataFrame:
    archivo = Path(proyecto) / relativa
    if not archivo.exists():
        return pd.DataFrame(columns=COLUMNAS)
    return pd.read_csv(archivo, dtype=str, keep_default_na=False, encoding="utf-8")


def _csv(df: pd.DataFrame):
    return lambda archivo: df.to_csv(archivo, index=False, encoding="utf-8")


def _guardar(proyecto: Path, relativa: str, df: pd.DataFrame) -> None:
    escribir_atomico(Path(proyecto) / relativa, _csv(df.reindex(columns=COLUMNAS)))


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
        if fila.sum() > 1:  # p. ej. un gbifID igual a un id de iNaturalist: no se corrigen los dos
            fuentes = ", ".join(df.loc[fila, "fuente"].astype(str)) if "fuente" in df else "?"
            raise ValueError(f"Corrección '{accion}' del registro {ident}: ese id_registro está repetido en los "
                             f"puntos ({fila.sum()} registros; fuentes: {fuentes}) y no se sabe cuál corregir. "
                             "Los id deben ser únicos: revisa la unión de fuentes del depurador.")
        if accion == "mover":
            df.loc[fila, "lat"] = float(c["lat"])
            df.loc[fila, "lon"] = float(c["lon"])
        elif accion == "borrar":
            df = df[~fila]
        else:
            raise ValueError(f"Acción de corrección no válida: {accion} (registro {ident})")
    return df.reset_index(drop=True)


def coordenada_valida(lat, lon) -> bool:
    """lat y lon son números en grados dentro de ±90 y ±180 (vacío, "NA" o fuera de rango: no)."""
    try:
        return abs(float(lat)) <= 90 and abs(float(lon)) <= 180  # NaN da False
    except (TypeError, ValueError):
        return False


def puntos_corregidos(proyecto: Path, puntos) -> tuple[Path, int]:
    """Escribe en PUNTOS los puntos (normalmente limpio.csv) con las correcciones aprobadas; da su ruta y
    cuántas filas quedaron fuera por no tener coordenadas válidas (no se pueden dibujar; siguen en puntos)."""
    df = aplicar_correcciones(_leer_csv(Path(proyecto) / puntos), leer(proyecto, MANUALES))
    if {"lat", "lon"} <= set(df.columns):  # sin esas columnas, cargar_puntos da el error claro
        validas = pd.Series([coordenada_valida(a, b) for a, b in zip(df["lat"], df["lon"])], index=df.index, dtype=bool)
    else:
        validas = pd.Series(True, index=df.index, dtype=bool)
    destino = Path(proyecto) / PUNTOS
    destino.parent.mkdir(parents=True, exist_ok=True)
    escribir_atomico(destino, _csv(df[validas]))
    return destino, int((~validas).sum())


def _leer_csv(archivo: Path) -> pd.DataFrame:
    return pd.read_csv(archivo, dtype=str, keep_default_na=False, encoding="utf-8")


def con_pendientes(proyecto: Path) -> Path:
    """Escribe en CAPA los PUNTOS con las correcciones pendientes encima y da su ruta."""
    destino = Path(proyecto) / CAPA
    escribir_atomico(destino, _csv(aplicar_correcciones(_leer_csv(Path(proyecto) / PUNTOS), leer(proyecto, PENDIENTES))))
    return destino


def _misma(a, b) -> bool:
    """El mismo cambio: misma acción, mismo registro (los agregados se reconocen por lugar) y mismo lugar."""
    if a["accion"] != b["accion"] or (a["accion"] != "agregar" and str(a["id_registro"]) != str(b["id_registro"])):
        return False
    return a["accion"] == "borrar" or (abs(float(a["lat"]) - float(b["lat"])) <= TOLERANCIA
                                       and abs(float(a["lon"]) - float(b["lon"])) <= TOLERANCIA)


def _ultimo_manual(proyecto: Path) -> int:
    ids = pd.concat([leer(proyecto, MANUALES)["id_registro"], leer(proyecto, PENDIENTES)["id_registro"]])
    numeros = ids.astype(str).str.extract(r"^manual-(\d+)$")[0].dropna().astype(int)
    return int(numeros.max()) if len(numeros) else 0


def guardar_pendientes(proyecto: Path, filas: pd.DataFrame) -> int:
    """Reemplaza las pendientes por filas (todo lo que hoy difiere de lo esperado) menos lo ya rechazado;
    un punto agregado sin identificador conserva el manual-<n> que ya tenía pendiente o recibe uno nuevo.
    Devuelve cuántas quedaron."""
    filas = filas.reindex(columns=COLUMNAS).astype(object).fillna("").astype(str).reset_index(drop=True)
    rechazadas = leer(proyecto, RECHAZADAS).to_dict("records")
    queda = [not any(_misma(f, r) for r in rechazadas) for f in filas.to_dict("records")]
    filas = filas[pd.Series(queda, index=filas.index, dtype=bool)].reset_index(drop=True)
    previas = [p for p in leer(proyecto, PENDIENTES).to_dict("records") if p["accion"] == "agregar"]
    n = _ultimo_manual(proyecto)
    for i in filas.index[(filas["accion"] == "agregar") & (filas["id_registro"] == "")]:
        previa = next((p for p in previas if _misma(filas.loc[i], p)), None)
        if previa is not None:
            previas.remove(previa)
            filas.at[i, "id_registro"] = previa["id_registro"]
        else:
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
    todas = elegidas if manuales.empty else pd.concat([manuales, elegidas])
    escrituras = [(MANUALES, todas.drop_duplicates(["id_registro", "accion"], keep="last").reindex(columns=COLUMNAS)),
                  (PENDIENTES, resto.reindex(columns=COLUMNAS))]
    puntos = Path(proyecto) / PUNTOS
    if puntos.exists():  # lo aprobado pasa a ser lo esperado: no se vuelve a detectar como cambio
        base = _leer_csv(puntos)
        existe = elegidas["id_registro"].isin(base["id_registro"]) if "id_registro" in base else False
        nuevas = elegidas[(elegidas["accion"] == "agregar") != existe]  # lo que ya está en la base no se repite
        escrituras.append((PUNTOS, aplicar_correcciones(base, nuevas)))
    # todo a temporales primero (un error no deja nada a medias); la línea (APROBADO) va antes de reemplazar:
    # si un archivo no se puede reemplazar (abierto en Excel), una corrección en manuales siempre tiene su línea
    pares = []
    try:
        for relativa, df in escrituras:
            pares.append((escribir_temporal(Path(proyecto) / relativa, _csv(df)), Path(proyecto) / relativa))
        registrar(proyecto, f"(MANUAL) corrección de registros: {_detalle(elegidas)}; motivo: {motivo.strip()}",
                  aprobado=True)
    except BaseException:
        for t, _ in pares:
            t.unlink(missing_ok=True)
        raise
    try:
        reemplazar(pares)
    except BaseException as e:  # la línea (APROBADO) ya está: que la bitácora diga que no quedó guardada
        registrar(proyecto, f"(MANUAL) la corrección de registros {_detalle(elegidas)} no se pudo guardar completa "
                            f"({type(e).__name__}: {e}); cierra el archivo y vuelve a aprobar")
        raise
    return len(elegidas)


def rechazar(proyecto: Path, ids: list[str]) -> int:
    """Quita esas correcciones de pendientes; el punto vuelve a como estaba al rehacer la capa
    (restaurar_registros o componer_mapa) y hasta entonces no se vuelve a pedir."""
    elegidas, resto = _elegir(proyecto, ids)
    rechazadas = leer(proyecto, RECHAZADAS)
    _guardar(proyecto, RECHAZADAS, elegidas if rechazadas.empty else pd.concat([rechazadas, elegidas]))
    _guardar(proyecto, PENDIENTES, resto)
    registrar(proyecto, f"(MANUAL) corrección de registros rechazada: {_detalle(elegidas)}")
    return len(elegidas)
