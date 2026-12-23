"""Casos de una enfermedad por estado o municipio: tablas propias, Anuario de Morbilidad y dengue de la DGE; propuesta,
tasas, clases y resultados en 08_zoonosis/ (sin QGIS).

Los lectores regresan (df, avisos), con df de columnas clave, anio y casos. Solo salen conteos: ni los avisos ni los
errores repiten folios, fechas o nombres de pacientes.
"""
from __future__ import annotations

import difflib
import hashlib
import io
import itertools
import json
import re
import secrets
import sqlite3
import struct
import unicodedata
import zipfile
from contextlib import closing
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import requests
from rasterio.warp import transform as proyectar

from . import modelo
from .descarga import _pedir
from .nom059 import consultar
from .proyecto import aprobaciones, escribir_atomico, escribir_temporal, reemplazar
from .web import _anios, _nombres, _una_linea

_DGE = "https://datosabiertos.salud.gob.mx/gobmx/salud/datos_abiertos/"
URL_ANUARIO = _DGE + "Anuarios/Anuario_{}.zip"
URL_DENGUE = _DGE + "etv/datos_abiertos_dengue.zip"
_ESTATUS = {"confirmados": ["2"], "confirmados_y_probables": ["1", "2"]}
_COL_CASOS = ("casos", "total", "n")
_COL_ANIO = ("ano", "anio")
_COL_CLAVE = ("clave", "cvegeo", "clave_inegi", "cve", "clave_mun", "clave_ent")
_COL_NOMBRE = ("nombre", "nomgeo")
_COL_DESGLOSE = ("sexo", "edad", "grupo_edad", "grupo_de_edad")


def _norm(texto: str) -> str:
    """Sin acentos, mayúsculas ni espacios sobrantes."""
    sin = unicodedata.normalize("NFKD", str(texto))
    return " ".join("".join(c for c in sin if not unicodedata.combining(c)).lower().split())


def _leer_csv(datos: bytes, nombre: str, **opciones) -> pd.DataFrame:
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = datos.decode("latin-1")
    cabecera = texto.partition("\n")[0]
    sep = max((",", ";", "\t"), key=cabecera.count)  # empate: coma
    df = pd.read_csv(io.StringIO(texto), sep=sep, dtype=str, keep_default_na=False, **opciones)
    if not isinstance(df.index, pd.RangeIndex):  # pandas tomó las primeras columnas como índice y corrió las demás
        raise ValueError(f"{nombre}: hay filas con más campos que el encabezado (¿una coma de más al final?).")
    return df


def _csv_de(archivo: Path) -> bytes:
    """Bytes del CSV: el archivo mismo o el único CSV de un ZIP."""
    archivo = Path(archivo)
    if archivo.suffix.lower() != ".zip":
        return archivo.read_bytes()
    with zipfile.ZipFile(archivo) as z:
        dentro = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if len(dentro) != 1:
            raise ValueError(f"{archivo.name} debía traer un CSV y trae {len(dentro)}.")
        return z.read(dentro[0])


def _enteros(serie: pd.Series, que: str, donde: str, patron: str = r"\d+") -> pd.Series:
    """Convierte a entero («3» o «3.0»); el índice de la serie es el de la fila de datos."""
    hallado = serie.str.strip().str.extract(rf"^({patron})(?:\.0+)?$")[0]
    if hallado.isna().any():
        i = hallado[hallado.isna()].index[0]
        raise ValueError(f"{donde}, fila {i + 2}: {que} «{serie[i]}» no es válido.")
    return hallado.astype(int)


def _contar(df: pd.DataFrame, avisos: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Quita las claves que no son unidades (municipio 999, entidades 33-35 y 97-99) y suma por clave y año."""
    ent = df.clave.str[:2]
    fuera = ent.isin(["33", "34", "35", "97", "98", "99"]) | ((df.clave.str.len() == 5) & (df.clave.str[2:] == "999"))
    if df.casos[fuera].sum():
        avisos.append(f"se excluyeron {df.casos[fuera].sum()} casos sin entidad o municipio especificado "
                      "(o de residencia en el extranjero)")
    df = df[~fuera].groupby(["clave", "anio"], as_index=False).casos.sum()  # groupby deja ordenado
    return df.astype({"clave": str, "anio": int, "casos": int}), avisos


def leer_tabla(archivo: Path, nivel: str, nombres: dict[str, str] | None = None) -> tuple[pd.DataFrame, list[str]]:
    """Tabla propia (CSV o .xlsx) con clave INEGI, año y casos; o una fila por paciente, que se cuenta.

    `nombres` (clave → nombre del INEGI) solo sirve para avisar si la columna de nombre no coincide.
    """
    archivo = Path(archivo)
    if nivel not in ("estado", "municipio"):
        raise ValueError(f"nivel «{nivel}» no válido: usa «estado» o «municipio».")
    donde = archivo.name
    if archivo.suffix.lower() in (".xlsx", ".xls"):
        try:
            if archivo.suffix.lower() == ".xls":
                raise ImportError("formato .xls")
            import openpyxl  # noqa: F401  (opcional)
        except ImportError as e:
            raise ValueError(f"No se puede leer {donde}: guárdalo desde Excel como «CSV UTF-8» y vuelve a "
                             "intentarlo.") from e
        crudo = pd.read_excel(archivo, dtype=str, keep_default_na=False)
    else:
        crudo = _leer_csv(archivo.read_bytes(), donde, skip_blank_lines=False)
    crudo = crudo.fillna("")
    crudo.columns = [_norm(c).replace(" ", "_") for c in crudo.columns]
    crudo = crudo[crudo.apply(lambda c: c.str.strip()).ne("").any(axis=1)]  # el índice conserva la fila original
    if crudo.empty:
        raise ValueError(f"{donde} no trae filas de datos.")

    col_casos = next((c for c in _COL_CASOS if c in crudo), None)
    col_anio = next((c for c in _COL_ANIO if c in crudo), None)
    # la fecha de corte o de actualización es de la tabla, no de un paciente
    fechas = [c for c in crudo if c.startswith("fecha") and not c.startswith(("fecha_corte", "fecha_actualizacion"))]
    paciente = bool(fechas) or "folio" in crudo

    col_clave = next((c for c in _COL_CLAVE if c in crudo), None)
    por_descarte = col_clave is None
    if por_descarte:
        otras = {col_casos, col_anio, "folio", *fechas, *_COL_NOMBRE, *_COL_DESGLOSE}
        posibles = [c for c in crudo if c not in otras and crudo[c].str.strip().str.fullmatch(r"\d{1,5}").all()]
        if len(posibles) != 1:
            raise ValueError(f"{donde}: no se sabe cuál es la columna de la clave del INEGI; llámala «clave».")
        col_clave = posibles[0]

    if col_casos is None:
        conocidas = {col_clave, col_anio, "folio", *_COL_NOMBRE, *_COL_DESGLOSE}
        for c in crudo:
            llenos = crudo[c].str.strip()[lambda v: v != ""]
            if (c not in conocidas and not c.startswith("fecha") and len(llenos)
                    and llenos.str.fullmatch(r"-?\d+(?:[.,]\d+)*").all()):
                raise ValueError(f"{donde}: falta la columna de casos y «{c}» trae números; si son los casos, "
                                 "llámala «casos».")

    if col_anio:
        anios = _enteros(crudo[col_anio], "el año", donde, r"(?:19|20)\d\d")
    elif col_casos is None and len(fechas) == 1 and "nac" not in fechas[0]:
        hallado = crudo[fechas[0]].str.strip().str.extract(r"^(?:((?:19|20)\d\d)-\d|\d{1,2}/\d{1,2}/((?:19|20)\d\d))")
        anios = hallado[0].fillna(hallado[1])
        if anios.isna().any():
            raise ValueError(f"{donde}, fila {anios[anios.isna()].index[0] + 2}: no se puede sacar el año de la "
                             "fecha; agrega una columna «año».")
        anios = anios.astype(int)
    else:
        raise ValueError(f"{donde}: falta la columna del año; llámala «año».")

    original = crudo[col_clave].str.strip().str.replace(r"\.0+$", "", regex=True)
    largo = original.str.len()
    mala = ~original.str.fullmatch(r"\d{1,2}|\d{4,5}")
    if mala.any():
        i = mala[mala].index[0]
        raise ValueError(f"{donde}, fila {i + 2}: la clave «{original[i]}» no es del INEGI (2 dígitos de estado o "
                         "5 de estado y municipio).")
    n_est, n_mun = original[largo <= 2].str.zfill(2).nunique(), original[largo >= 4].str.zfill(5).nunique()
    if (n_mun if nivel == "estado" else n_est):
        raise ValueError(f"{donde}: hay {n_est} claves de estado y {n_mun} de municipio, y el nivel pedido es "
                         f"{nivel}.")
    claves = original.str.zfill(2 if nivel == "estado" else 5)
    avisos = []
    if por_descarte:
        avisos.append(f"se usó la columna «{col_clave}» como clave del INEGI")
    if (claves != original).any():
        n = claves[claves != original].nunique()
        avisos.append(("se completó 1 clave" if n == 1 else f"se completaron {n} claves") + " con ceros a la izquierda")
    df = pd.DataFrame({"clave": claves, "anio": anios})

    if col_casos:
        df["casos"] = _enteros(crudo[col_casos], "el número de casos", donde)
        llave = pd.concat([df[["clave", "anio"]], crudo[[c for c in _COL_DESGLOSE if c in crudo]]], axis=1)
        repetida = llave.duplicated()
        if repetida.any():
            i = repetida[repetida].index[0]
            raise ValueError(f"{donde}, fila {i + 2}: fila repetida para la clave {df.clave[i]} en {df.anio[i]}.")
    else:
        if not paciente and not df.duplicated().any():
            raise ValueError(f"{donde}: falta la columna de casos; llámala «casos».")
        df["casos"] = 1
        avisos.append(f"no hay columna de casos: se tomó una fila por paciente y se contaron {len(df)} filas")

    # solo en tablas agregadas: en una de pacientes, «nombre» sería el de la persona
    col_nombre = next((c for c in _COL_NOMBRE if c in crudo), None)
    if nombres and col_nombre and col_casos and not paciente:
        distintos = {}
        for clave, dado in zip(df.clave, crudo[col_nombre]):
            a, b = _norm(dado), _norm(nombres.get(clave, ""))
            if a and b and not (a.startswith(b) or b.startswith(a)):
                distintos[clave] = f"{clave} dice «{dado}» y es «{nombres[clave]}»"
        if distintos:
            avisos.append("nombres que no coinciden con su clave (se unió por la clave): " + "; ".join(
                distintos.values()))
    return _contar(df, avisos)


def leer_anuario(archivos: dict[int, Path], enfermedad: str | list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Casos por estado y año de los ZIP del Anuario de Morbilidad.

    `enfermedad` es su DES_DIAGNO completo, o una lista de ellos para sumarlos (p. ej. Chagas aguda y crónica).
    """
    pedidas = [enfermedad] if isinstance(enfermedad, str) else list(enfermedad)
    if not pedidas:
        raise ValueError("Falta el nombre de la enfermedad.")
    buscadas = {_norm(n) for n in pedidas}
    partes, todos, sumados = [], {}, {}
    for anio, archivo in sorted(archivos.items()):
        crudo = _leer_csv(_csv_de(archivo), Path(archivo).name)
        for columna in ("CVE_ESTADO", "DES_DIAGNO", "ACUMULADO", "PERIODO"):
            if columna not in crudo:
                raise ValueError(f"Falta la columna {columna} en el Anuario {anio} ({Path(archivo).name}).")
        otros = set(crudo.PERIODO.str.strip()) - {str(anio)}
        if otros:
            raise ValueError(f"{Path(archivo).name} se pidió como {anio} y trae {', '.join(sorted(otros))}.")
        todos[anio] = {_norm(n): n for n in sorted(set(crudo.DES_DIAGNO))}
        filas = crudo[crudo.DES_DIAGNO.map(_norm).isin(buscadas)]
        sumados.update(dict.fromkeys(filas.DES_DIAGNO))
        partes.append(pd.DataFrame({
            "clave": filas.CVE_ESTADO.str.strip().str.zfill(2), "anio": anio,
            "casos": _enteros(filas.ACUMULADO, "ACUMULADO", f"Anuario {anio}")}))
    errores = []
    for pedida in pedidas:
        faltan = [a for a, nombres in todos.items() if _norm(pedida) not in nombres]
        if not faltan and todos:
            continue
        palabras = {p for p in re.findall(r"\w{4,}", _norm(pedida)) if p != "enfermedad"}
        parecidos = []
        for anio, normales in todos.items():
            hallados = [n for k, n in normales.items() if any(p in k for p in palabras)] or [
                normales[k] for k in difflib.get_close_matches(_norm(pedida), normales, n=5, cutoff=0.5)]
            parecidos.append(f"{anio}: {'; '.join(hallados) or 'ninguno parecido'}")
        errores.append(f"«{pedida}» no está con ese nombre en el Anuario de "
                       f"{', '.join(map(str, faltan)) or 'ningún año'}. Nombres parecidos por año. "
                       + " | ".join(parecidos))
    if errores:
        raise ValueError(" ".join(errores))
    avisos = [f"se sumaron los diagnósticos: {'; '.join(sumados)}"] if len(buscadas) > 1 else []
    return _contar(pd.concat(partes, ignore_index=True), avisos)


def leer_dengue(archivo: Path, estatus: str = "confirmados",
                nivel: str = "municipio") -> tuple[pd.DataFrame, list[str]]:
    """Casos por municipio (o estado) de residencia y año de inicio de síntomas (base abierta de dengue, ZIP o CSV).

    Por estado cuentan también los casos sin municipio especificado.
    """
    if estatus not in _ESTATUS:
        raise ValueError(f"estatus «{estatus}» no válido: usa «confirmados» o «confirmados_y_probables».")
    columnas = ["ENTIDAD_RES", "MUNICIPIO_RES", "FECHA_SIGN_SINTOMAS", "ESTATUS_CASO"]
    crudo = _leer_csv(_csv_de(archivo), Path(archivo).name, usecols=lambda c: c in columnas)
    for columna in columnas:
        if columna not in crudo:
            raise ValueError(f"Falta la columna {columna} en {Path(archivo).name}.")
    raros = set(crudo.ESTATUS_CASO) - {"", "1", "2", "3"}
    if raros:
        raise ValueError(f"ESTATUS_CASO trae valores desconocidos ({', '.join(sorted(raros))}): revisa el "
                         "diccionario de la base.")
    crudo = crudo[crudo.ESTATUS_CASO.isin(_ESTATUS[estatus])]
    anio = crudo.FECHA_SIGN_SINTOMAS.str.extract(r"^((?:19|20)\d\d)-")[0]
    avisos = [f"se excluyeron {anio.isna().sum()} casos sin fecha de inicio de síntomas"] if anio.isna().any() else []
    crudo, anio = crudo[anio.notna()], anio.dropna()
    ent, mun = crudo.ENTIDAD_RES.str.strip(), crudo.MUNICIPIO_RES.str.strip()
    # lo que no sea número cuenta como no especificado
    ent = ent.where(ent.str.fullmatch(r"\d{1,2}"), "99").str.zfill(2)
    mun = mun.where(mun.str.fullmatch(r"\d{1,3}"), "999").str.zfill(3)
    clave = ent if nivel == "estado" else ent + mun
    return _contar(pd.DataFrame({"clave": clave, "anio": anio, "casos": 1}), avisos)


def _bajar(ruta: Path, url: str, obtener) -> Path:
    """Baja un ZIP a 00_originales/casos/ con la fecha en el nombre; si ya está igual, regresa el que había."""
    try:
        datos = _pedir(obtener, url, None, "DGE", leer=lambda r: r.content)
    except RuntimeError as e:
        raise ValueError(f"No se pudo bajar {url}: {e}") from e
    if not zipfile.is_zipfile(io.BytesIO(datos)):
        raise ValueError(f"No se pudo bajar {url}: lo que llegó no es un ZIP.")
    carpeta = Path(ruta) / "00_originales" / "casos"
    carpeta.mkdir(parents=True, exist_ok=True)
    base = url.rsplit("/", 1)[1][:-4]
    for previo in sorted(carpeta.glob(f"{base}_*.zip")):
        if previo.read_bytes() == datos:
            return previo
    archivo, n = carpeta / f"{base}_{date.today().isoformat()}.zip", 1
    while archivo.exists():
        n += 1
        archivo = carpeta / f"{base}_{date.today().isoformat()}_{n}.zip"
    return escribir_atomico(archivo, lambda temporal: Path(temporal).write_bytes(datos))


def bajar_anuario(ruta: Path, anios: list[int], obtener=requests.get) -> dict[int, Path]:
    """Baja el Anuario de Morbilidad de cada año."""
    return {anio: _bajar(ruta, URL_ANUARIO.format(anio), obtener) for anio in anios}


def bajar_dengue(ruta: Path, obtener=requests.get) -> Path:
    """Baja la base vigente de dengue (solo el año en curso)."""
    return _bajar(ruta, URL_DENGUE, obtener)


# --- propuesta y resultados ---

_FUENTES = ("tabla", "anuario", "dengue")
_INESTABLE = 5  # casos en el periodo
_POR_MIL = 100_000
_DGE_LICENCIA = ("Términos de Libre Uso de Datos Abiertos de la DGE (https://www.gob.mx/salud/documentos/terminos-de-"
                 "libre-uso-de-datos-abiertos-de-la-direccion-general-de-epidemiologia)")


def carpeta(ruta: Path, enfermedad: str, anios: list[int]) -> Path:
    texto = unicodedata.normalize("NFKD", _una_linea(enfermedad)).encode("ascii", "ignore").decode()
    nombre = re.sub(r"[^A-Za-z0-9-]+", "_", texto).strip("_")
    if not nombre or not anios:
        raise ValueError(f"No se puede hacer una carpeta con la enfermedad «{enfermedad}» y los años {list(anios)}.")
    return Path(ruta) / "08_zoonosis" / f"{nombre}_{min(anios)}-{max(anios)}"


def cortes_jenks(valores: list[float], n: int = 5) -> list[float]:
    """Límite superior de cada clase de cortes naturales (Fisher-Jenks); con pocos valores distintos, una por valor."""
    u, peso = np.unique(np.asarray(valores, float), return_counts=True)
    if len(u) <= n:
        return u.tolist()
    s0, s1, s2 = (np.r_[0, np.cumsum(peso * u ** e)] for e in (0, 1, 2))

    def costo(i, j):  # suma de cuadrados de las desviaciones de u[i..j]
        return s2[j + 1] - s2[i] - (s1[j + 1] - s1[i]) ** 2 / (s0[j + 1] - s0[i])

    mejor, desde = costo(0, np.arange(len(u))), []
    for k in range(1, n):
        nuevo, inicio = np.full(len(u), np.inf), np.zeros(len(u), int)
        for j in range(k, len(u)):
            i = np.arange(k, j + 1)
            total = mejor[i - 1] + costo(i, j)
            inicio[j], nuevo[j] = i[total.argmin()], total.min()
        mejor = nuevo
        desde.append(inicio)
    j, cortes = len(u) - 1, [u[-1]]
    for inicio in reversed(desde):
        j = inicio[j] - 1
        cortes.append(u[j])
    return [float(c) for c in cortes[::-1]]


def _cortes(valores: list[float], pedidos) -> list[float]:
    if pedidos == "jenks":
        return cortes_jenks(valores)
    if pedidos == "cuantiles":
        return np.unique(np.quantile(valores, np.arange(1, 6) / 5)).tolist() if valores else []
    if (isinstance(pedidos, str) or not 1 <= len(pedidos) <= 5 or pedidos[0] <= 0
            or any(a >= b for a, b in zip(pedidos, pedidos[1:])) or (valores and pedidos[-1] < max(valores))):
        raise ValueError(f"cortes {pedidos!r} no válidos: usa «jenks», «cuantiles» o de 1 a 5 límites superiores "
                         f"crecientes, mayores que 0 y que lleguen al valor más alto ({max(valores, default=0):g}).")
    return [float(c) for c in pedidos]


def _en_proyecto(ruta: Path, donde, que: str) -> tuple[Path, str]:
    """(archivo, ruta relativa al proyecto)."""
    archivo = (ruta / str(donde)).resolve()
    try:
        relativa = archivo.relative_to(ruta.resolve()).as_posix()
    except ValueError:
        raise ValueError(f"{que}: {donde} debe estar dentro del proyecto.") from None
    if not archivo.is_file():
        raise ValueError(f"{que}: no existe {relativa} en el proyecto.")
    return archivo, relativa


def _en_casos(ruta: Path, donde, que: str) -> str:
    """Ruta relativa de una base de casos: puede ser por paciente y solo vive en 00_originales/casos/."""
    relativa = _en_proyecto(ruta, donde, que)[1]
    if not relativa.startswith("00_originales/casos/"):
        raise ValueError(f"{que}: copia {relativa} a 00_originales/casos/ y da esa ruta.")
    return relativa


def _marco(ruta: Path, limites: str, nivel: str) -> dict[str, tuple[str, list[tuple]]]:
    """{CVEGEO: (NOMGEO, [(oeste, sur, este, norte) de cada polígono, en grados])} de la capa del nivel."""
    donde, _, capa = str(limites).partition("|layername=")
    if not donde:
        raise ValueError("Faltan los límites: un GeoPackage del Marco Geoestadístico dentro del proyecto.")
    archivo, relativa = _en_proyecto(ruta, donde, "límites")
    unidades = {}
    try:
        with closing(sqlite3.connect(archivo.as_uri() + "?mode=ro", uri=True)) as con:
            capas = {t: (c, s) for t, c, s in con.execute(
                "select table_name, column_name, srs_id from gpkg_geometry_columns")}
            if not capa:
                sufijo = "ent" if nivel == "estado" else "mun"
                posibles = [t for t in capas if t.lower().endswith(sufijo)] or list(capas)
                capa = posibles[0] if len(posibles) == 1 else ""
            if capa not in capas:
                raise ValueError(f"límites: elige una capa de {relativa} ({', '.join(sorted(capas))}) con "
                                 "|layername=<capa>.")
            columna, srs = capas[capa]
            organizacion, codigo, wkt = con.execute("select organization, organization_coordsys_id, definition from "
                                                    "gpkg_spatial_ref_sys where srs_id = ?", (srs,)).fetchone()
            citar = lambda nombre: '"' + nombre.replace('"', '""') + '"'  # noqa: E731
            filas = con.execute(f"select CVEGEO, NOMGEO, {citar(columna)} from {citar(capa)}").fetchall()
        crs = (rasterio.CRS.from_epsg(codigo) if organizacion.upper() == "EPSG" else rasterio.CRS.from_wkt(wkt))
        for clave, nombre, b in filas:
            if not b or b[3] & 16:  # vacía
                continue
            largo = 2 if nivel == "estado" else 5
            if len(str(clave)) != largo:
                raise ValueError(f"límites: la capa {capa} no es de {nivel}s: CVEGEO «{clave}» no tiene {largo} dígitos.")
            for poligono in modelo._anillos(b, 8 + (0, 32, 48, 48, 64)[b[3] >> 1 & 7])[0]:
                x, y = poligono[0][:, 0], poligono[0][:, 1]
                if crs != rasterio.CRS.from_epsg(4326):
                    x, y = proyectar(crs, "EPSG:4326", x.tolist(), y.tolist())
                unidades.setdefault(str(clave), (str(nombre), []))[1].append((min(x), min(y), max(x), max(y)))
    except (sqlite3.Error, struct.error, IndexError, TypeError, rasterio.errors.CRSError) as e:
        raise ValueError(f"límites: no se pudo leer {relativa} (debe ser un GeoPackage con CVEGEO y NOMGEO): {e}") from e
    if not unidades:
        raise ValueError(f"límites: {relativa} no tiene polígonos.")
    return unidades


@lru_cache(maxsize=2)  # el Excel nacional tarda en leerse
def _leer_conapo(archivo: str, _mtime: int) -> pd.DataFrame:
    try:
        import openpyxl  # noqa: F401  (opcional)
    except ImportError as e:
        raise ValueError('Para leer la población de CONAPO instala openpyxl: pip install "mapasbio[zoonosis]". '
                         "Sin él se puede pedir la medida «casos».") from e
    tabla = pd.read_excel(archivo, usecols=lambda c: _norm(c) in ("clave", "ano", "pob_mit_mun"))
    tabla.columns = [_norm(c) for c in tabla.columns]
    if len(tabla.columns) != 3:
        raise ValueError(f"{Path(archivo).name} no trae las columnas CLAVE, AÑO y POB_MIT_MUN: no hay población "
                         "municipal; se puede pedir la medida «casos».")
    return tabla.dropna().astype("int64")


def _poblacion(archivo: Path, nivel: str, anios: list[int]) -> tuple[dict[str, int], list[str]]:
    """({clave: suma de la población de cada año del periodo}, avisos); un año que falta usa el más cercano."""
    tabla = _leer_conapo(str(archivo), archivo.stat().st_mtime_ns)
    t = tabla.pivot_table(index="clave", columns="ano", values="pob_mit_mun", aggfunc="sum")
    total, faltan = 0, {}
    for anio in anios:
        valores = t[anio] if anio in t else pd.Series(np.nan, t.index)
        sin = valores.isna()
        if sin.any():
            cercanos = sorted(t.columns, key=lambda a: (abs(a - anio), a))
            valores = valores.fillna(t[cercanos].bfill(axis=1).iloc[:, 0])
            faltan[anio] = int(sin.sum())
        total = total + valores
    claves = total.index.astype(str).str.zfill(5)
    total.index = claves.str[:2] if nivel == "estado" else claves
    total = total.groupby(level=0).sum()
    avisos = ([f"sin población de CONAPO para {', '.join(map(str, faltan))} en alguna unidad: se usó el año disponible "
               "más cercano"] if faltan else [])
    return {k: int(v) for k, v in total.items()}, avisos


def registros_de(ruta: Path, especie: str, periodo: list[int] | None = None) -> pd.DataFrame:
    """Registros depurados de la especie (con las correcciones aprobadas); con `periodo`, solo los de esos años."""
    df = modelo._de_la_especie(Path(ruta), especie)
    if periodo:
        anios = [_anios([f]) for f in df["fecha"]]
        df = df[[bool(a) and a[0] >= min(periodo) and a[1] <= max(periodo) for a in anios]]
    return df


def _toca(a: tuple, b: tuple) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _modelo_al_dia(ruta: Path, especie: str) -> str:
    """Línea final del modelo de la especie, que debe estar aprobado, al día y con mapa de idoneidad."""
    c = modelo.carpeta(ruta, especie)
    if modelo.atrasado(ruta, c) or not (c / "idoneidad.tif").exists():
        raise ValueError(f"No hay un modelo de {especie} al día con mapa de idoneidad: córrelo (paso 4) o usa "
                         "encima=\"registros\".")
    linea = modelo.linea_final(c)
    if linea not in aprobaciones(ruta):
        raise ValueError(f"El modelo de {especie} no está aprobado. Línea que falta en la bitácora:\n{linea}")
    return linea


def _calcular(ruta: Path, d: dict) -> dict:
    """Todo lo que sale de las decisiones `d` y los datos de hoy. No usa red."""
    anios, nivel, medida = d["anios"], d["nivel"], d["medida"]
    unidades = _marco(ruta, d["limites"], nivel)
    if d["fuente"] == "tabla":
        archivo, _ = _en_proyecto(ruta, d["archivos"][0], "tabla")
        df, avisos = leer_tabla(archivo, nivel, {k: v[0] for k, v in unidades.items()})
    elif d["fuente"] == "anuario":
        archivos = {a: _en_proyecto(ruta, f, "Anuario")[0] for a, f in zip(anios, d["archivos"])}
        df, avisos = leer_anuario(archivos, d["diagnosticos"])
    else:
        archivo, _ = _en_proyecto(ruta, d["archivos"][0], "dengue")
        df, avisos = leer_dengue(archivo, d["estatus"], nivel)

    sin_filas = sorted(set(anios) - set(df.anio))
    df = df[df.anio.isin(anios)]
    if df.empty or (sin_filas and d["fuente"] == "dengue"):
        raise ValueError(f"La fuente no trae casos de {', '.join(map(str, sin_filas))}: ajusta el periodo (la base "
                         "vigente de dengue solo trae el año en curso).")
    if sin_filas:
        avisos.append(f"la fuente no trae filas de {', '.join(map(str, sin_filas))}: cuentan como 0 casos")

    area, poligonos = modelo._area(ruta)
    # shortcut: rectángulo, no geometría exacta; si una unidad vecina entra de más, cambiar a geometría
    rects = [(*np.min(p["coordinates"][0], axis=0), *np.max(p["coordinates"][0], axis=0)) for p in poligonos]
    dentro = sorted(k for k, (_, propios) in unidades.items() if any(_toca(a, b) for a in propios for b in rects))
    if not dentro:
        raise ValueError("Ninguna unidad de los límites toca el área del proyecto.")
    sin_unir = [{"clave": r.clave, "anio": int(r.anio), "casos": int(r.casos)}
                for r in df[~df.clave.isin(unidades)].itertuples()]
    # un estado válido (01-32) que el GeoPackage no trae no es una clave desconocida: solo se cuenta
    estados = {k[:2] for k in unidades}
    otros = [x for x in sin_unir if "01" <= x["clave"][:2] <= "32" and x["clave"][:2] not in estados]
    sin_unir = [x for x in sin_unir if x not in otros]
    if otros:
        avisos.append(f"{sum(x['casos'] for x in otros)} casos de estados fuera de los límites")
    if sin_unir:
        avisos.append("claves que no están en los límites (no se pintan): "
                      + "; ".join(f"{x['clave']} en {x['anio']} ({x['casos']} casos)" for x in sin_unir))
    conteos = df.groupby("clave").casos.sum()
    con_filas = set(conteos.index)
    if d["fuente"] == "tabla" and set(dentro) - con_filas:
        n = len(set(dentro) - con_filas)
        avisos.append(("1 unidad sin filas en la tabla se cuenta" if n == 1 else
                       f"{n} unidades sin filas en la tabla se cuentan") + " con 0 casos")

    poblacion = {}
    if d["poblacion"]:
        archivo, _ = _en_proyecto(ruta, d["poblacion"], "población")
        try:
            poblacion, mas = _poblacion(archivo, nivel, anios)
            avisos += mas
        except ValueError as e:
            if medida == "tasa":
                raise
            avisos.append(f"sin columna de población: {e}")
    if medida == "tasa" and not any(k in poblacion for k in dentro):
        raise ValueError("No hay población para estas unidades: indica el Excel de CONAPO en `poblacion`, o pide la "
                         "medida «casos».")

    filas = []
    for k in dentro:
        n, pob = int(conteos.get(k, 0)), poblacion.get(k)
        tasa = n / pob * _POR_MIL if pob else None
        aviso = []
        if poblacion and not pob:
            aviso.append("sin población")
        if medida == "tasa" and tasa is not None and 0 < n < _INESTABLE:
            aviso.append(f"menos de {_INESTABLE} casos: tasa inestable")
        filas.append({"clave": k, "nombre": unidades[k][0], "casos": n, "poblacion": pob, "tasa": tasa,
                      "valor": tasa if medida == "tasa" else n, "aviso": "; ".join(aviso)})
    cortes = _cortes([f["valor"] for f in filas if f["valor"]], d["cortes"])
    for f in filas:
        v = f.pop("valor")
        f["clase"] = "sin dato" if v is None else "0" if v == 0 else str(1 + int(np.searchsorted(cortes, v)))
    sin_dato = [f["clave"] for f in filas if "sin población" in f["aviso"]]
    if sin_dato:
        avisos.append(f"unidades sin población (tasa vacía): {', '.join(sin_dato)}")
    inestables = [f["clave"] for f in filas if "inestable" in f["aviso"]]
    if inestables:
        n = len(inestables)
        avisos.append(f"{n} {'unidad' if n == 1 else 'unidades'} con 1 a {_INESTABLE - 1} casos en total: su tasa es "
                      "inestable")

    registros, datos_registros, lineas_modelo, anios_reg = {}, [], [], []
    for especie in d["especies"]:
        r = registros_de(ruta, especie, anios if d["solo_periodo"] else None)
        registros[especie] = len(r)
        if r.empty:
            avisos.append(f"{especie}: ningún registro en el periodo de los casos")
        columnas = [c for c in ("especie", "id_registro", "lat", "lon", "fecha", "coord_oculta", "marca_coord_oculta")
                    if c in r]
        datos_registros += sorted(r[columnas].values.tolist())
        anios_reg += _anios(r["fecha"])
        nom = consultar(_nombres(ruta).get(especie, [especie]))
        if nom["categoria_2010"] or nom["categoria_2026"]:
            avisos.append(f"{especie} está en la NOM-059-SEMARNAT: cuida cómo se publican sus puntos")
        if d["encima"] == "modelo":
            lineas_modelo.append(_modelo_al_dia(ruta, especie))

    # el secreto del proyecto, como en el modelo: la línea se comparte y sin él se podría adivinar un registro
    secreto = ""
    if d["especies"]:
        if not (ruta / modelo.SECRETO).exists():
            escribir_atomico(ruta / modelo.SECRETO, lambda t: t.write_text(secrets.token_hex(16), encoding="utf-8"))
        secreto = modelo._secreto(ruta)
    huella = hashlib.sha256(json.dumps(
        [secreto, area, d, df.values.tolist(), {k: poblacion.get(k) for k in dentro}, sorted(unidades), dentro,
         datos_registros, lineas_modelo], ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    especies = f"{', '.join(d['especies'])} ({d['encima']})" if d["especies"] else "ninguna"
    linea = _una_linea(f"zoonosis: {d['enfermedad']} {min(anios)}-{max(anios)}; fuente {d['fuente']}; nivel {nivel}; "
                       f"medida {medida}; especies {especies}; datos {huella[:8]}")
    return {**d, "linea": linea, "filas": filas, "cortes_pedidos": d["cortes"], "cortes": cortes, "avisos": avisos,
            "sin_unir": sin_unir, "inestables": inestables, "area": area,
            "unidades": {"total": len(filas), "sin_unir": len({x["clave"] for x in sin_unir}),
                         "sin_casos": sum(f["casos"] == 0 for f in filas)},
            "anios_casos": [int(df.anio.min()), int(df.anio.max())],
            "anios_registros": [min(anios_reg), max(anios_reg)] if anios_reg else [],
            "especies_registros": registros}


def proponer(ruta: Path, enfermedad: str, fuente: str, nivel: str, anios: list[int], medida: str = "tasa",
             especies: list[str] = (), encima: str = "registros", tabla: str | None = None,
             estatus: str = "confirmados", limites: str = "", poblacion: str = "", solo_periodo: bool = False,
             obtener=requests.get, diagnosticos: list[str] | None = None, cortes="jenks") -> dict:
    """Escribe propuesta.json en la carpeta de la enfermedad para que el usuario decida; baja el Anuario o el dengue.

    `anios`: todos los años del periodo. Con fuente «dengue», `tabla` es una base histórica en vez de bajar la vigente.
    `tabla`, `limites` y `poblacion`: rutas dentro del proyecto. `diagnosticos`:
    nombres del Anuario que se suman (por omisión, `enfermedad`). `cortes`: «jenks», «cuantiles» o límites propios.
    """
    ruta, enfermedad = Path(ruta), _una_linea(enfermedad)
    anios = sorted({int(a) for a in anios})
    destino = carpeta(ruta, enfermedad, anios)
    especies = list(dict.fromkeys(_una_linea(e) for e in ([especies] if isinstance(especies, str) else especies)))
    if anios != list(range(anios[0], anios[-1] + 1)):
        raise ValueError(f"Da todos los años del periodo, p. ej. list(range({anios[0]}, {anios[-1] + 1})).")
    for nombre, valor, validos in (("fuente", fuente, _FUENTES), ("nivel", nivel, ("estado", "municipio")),
                                   ("medida", medida, ("tasa", "casos")), ("encima", encima, ("registros", "modelo")),
                                   ("estatus", estatus, tuple(_ESTATUS))):
        if valor not in validos:
            raise ValueError(f"{nombre} «{valor}» no válido: usa {' o '.join(validos)}.")
    if len(especies) > 5:
        raise ValueError(f"Van hasta 5 especies encima y son {len(especies)}.")
    if encima == "modelo":
        if len(especies) != 1:
            raise ValueError("El mapa del modelo va con una sola especie; con varias, usa encima=\"registros\".")
        _modelo_al_dia(ruta, especies[0])
    if fuente == "anuario" and nivel != "estado":
        raise ValueError("El Anuario de Morbilidad solo da datos por estado.")
    if medida == "tasa" and not poblacion:
        raise ValueError("Falta la población de CONAPO (`poblacion`) para la tasa; sin ella pide la medida «casos».")

    if fuente == "tabla":
        if not tabla:
            raise ValueError("Falta `tabla`: la ruta de tu tabla dentro del proyecto (00_originales/casos/).")
        archivos = [_en_casos(ruta, tabla, "tabla")]
    elif fuente == "anuario":
        bajados = bajar_anuario(ruta, anios, obtener)
        archivos = [bajados[a].relative_to(ruta).as_posix() for a in anios]
    elif tabla:  # base histórica de dengue que da el usuario, con las mismas columnas
        archivos = [_en_casos(ruta, tabla, "dengue")]
    else:
        archivos = [bajar_dengue(ruta, obtener).relative_to(ruta).as_posix()]
    decisiones = {
        "enfermedad": enfermedad, "fuente": fuente, "nivel": nivel, "anios": anios, "medida": medida,
        "especies": especies, "encima": encima, "estatus": estatus, "solo_periodo": bool(solo_periodo),
        "diagnosticos": list(diagnosticos or [enfermedad]), "cortes": cortes if isinstance(cortes, str) else list(cortes),
        "limites": str(limites), "poblacion": str(poblacion), "archivos": archivos}
    p = _calcular(ruta, decisiones)
    del p["filas"]
    p = {"fecha": date.today().isoformat(), **p, "decisiones": decisiones}
    texto = json.dumps(p, ensure_ascii=False, indent=2, default=float)
    escribir_atomico(destino / "propuesta.json", lambda t: t.write_text(texto, encoding="utf-8"))
    return p


def _cargar(ruta: Path, destino: Path) -> tuple[dict, dict]:
    """(propuesta.json, lo que hoy sale de sus decisiones)."""
    archivo = Path(destino) / "propuesta.json"
    if not archivo.exists():
        raise ValueError(f"Falta la propuesta de {Path(destino).name}: corre casos.proponer.")
    p = json.loads(archivo.read_text(encoding="utf-8"))
    return p, _calcular(Path(ruta), p["decisiones"])


def linea_zoonosis(ruta: Path, carpeta: Path) -> str:
    """Línea con la que el usuario aprueba la propuesta; cambia si cambian las decisiones o los datos."""
    return _cargar(ruta, carpeta)[1]["linea"]


def _fecha(relativa: str, archivo: Path) -> str:
    hallada = re.search(r"\d{4}-\d\d-\d\d", Path(relativa).name)
    if hallada:
        return f"descargado el {hallada[0]}"
    return f"archivo del {date.fromtimestamp(archivo.stat().st_mtime).isoformat()}"


def _metodos(ruta: Path, m: dict) -> str:
    anios, fuente = m["anios"], m["fuente"]
    periodo = f"{anios[0]}-{anios[-1]}"
    fuentes = [f"- {r} ({_fecha(r, ruta / r)})" for r in m["archivos"]]
    nombre_fuente = {"tabla": "Tabla propia (su origen y si se puede publicar constan en la bitácora del proyecto)",
                     "anuario": f"Anuario de Morbilidad de la DGE, diagnósticos: {'; '.join(m['diagnosticos'])}",
                     "dengue": "Base abierta de dengue de la DGE, casos "
                               + ("confirmados" if m["estatus"] == "confirmados" else "confirmados y probables")}[fuente]
    licencias = [f"- Casos: {_DGE_LICENCIA}. Fuente: SSA/DGE/SINAVE."] if fuente != "tabla" else [
        "- Casos: tabla propia; la licencia depende de su origen."]
    licencias += ["- Límites: Términos de Libre Uso de la Información del INEGI "
                  "(https://www.inegi.org.mx/inegi/terminos.html). Fuente: INEGI, Marco Geoestadístico."]
    donde = m["limites"].partition("|layername=")[0]
    fuentes.append(f"- {m['limites']} ({_fecha(donde, ruta / donde)}): Marco Geoestadístico del INEGI")
    if m["poblacion"]:
        fuentes.append(f"- {m['poblacion']} ({_fecha(m['poblacion'], ruta / m['poblacion'])}): población de CONAPO")
        licencias.append("- Población: SGCONAPO (2024). Reconstrucción y proyecciones de la población de los municipios "
                         "de México, 1990-2040. La página de descarga no declara licencia; la misma serie en "
                         "datos.gob.mx se publica con CC BY 4.0.")
    metodo = {"jenks": "cortes naturales (Jenks)", "cuantiles": "cuantiles"}.get(
        m["cortes_pedidos"] if isinstance(m["cortes_pedidos"], str) else "", "cortes propios")
    medida = ("Tasa anual promedio por 100 000 habitantes: casos del periodo ÷ suma de la población de cada año × "
              "100 000." if m["medida"] == "tasa" else "Conteo de casos del periodo (no es una tasa).")
    nombres = {f["clave"]: f["nombre"] for f in m["filas"]}
    lista = lambda x: "\n".join(x) if x else "Ninguna."  # noqa: E731
    especies = [f"- *{e}*: {n} registros" for e, n in m["especies_registros"].items()]
    rango = "{}-{}".format(*m["anios_registros"]) if m["anios_registros"] else "sin fecha"
    partes = [
        f"# Métodos: {m['enfermedad']}, {periodo}",
        f"Casos por {m['nivel']}. {nombre_fuente}. Años con casos: {m['anios_casos'][0]}-{m['anios_casos'][1]}. Entran "
        f"las {m['unidades']['total']} unidades cuyo rectángulo toca el área del proyecto.",
        "## Fuentes", lista(fuentes),
        "## Medida y clases",
        f"{medida} La columna de población de casos.csv es la suma de la población de cada año (personas-año).",
        f"Clases sobre los valores mayores que cero, por {metodo}; límites superiores: "
        f"{', '.join(f'{c:.4g}' for c in m['cortes']) or 'ninguno (sin valores mayores que cero)'}. El cero va en su "
        "propia clase y «sin dato» aparte.",
        "## Especies encima",
        lista(especies) + (f"\nSe muestran como {m['encima']}. Años de los registros: {rango}; "
                           f"{'solo los del periodo de los casos' if m['solo_periodo'] else 'todos los depurados'}."
                           if especies else ""),
        "La superposición de la especie y los casos es una coincidencia en el mapa: no mide relación entre la especie "
        "y los casos ni muestra que la especie los cause.",
        "## Claves sin unir",
        lista([f"- {x['clave']} ({x['anio']}): {x['casos']} casos" for x in m["sin_unir"]]),
        f"## Unidades con 1 a {_INESTABLE - 1} casos (tasa inestable)",
        lista([f"- {k} {nombres[k]}" for k in m["inestables"]]),
        "## Avisos", lista([f"- {a}" for a in m["avisos"]]),
        "## Licencias", lista(licencias),
        "## Línea aprobada", m["linea"]]
    return "\n\n".join(partes) + "\n"


def generar(ruta: Path, carpeta: Path) -> dict:
    """Escribe casos.csv y metodos.md con lo aprobado y regresa el resumen. Sin la línea aprobada no escribe nada."""
    ruta, destino = Path(ruta), Path(carpeta)
    p, m = _cargar(ruta, destino)
    if m["linea"] != p["linea"]:
        raise ValueError("Los datos cambiaron después de la propuesta: vuelve a correr casos.proponer, enseña la "
                         "propuesta nueva al usuario y registra su línea si la aprueba.")
    if m["linea"] not in aprobaciones(ruta):
        raise ValueError(f"Falta que el usuario apruebe. Línea que falta en la bitácora:\n{m['linea']}")
    tabla = pd.DataFrame(m["filas"], columns=["clave", "nombre", "casos", "poblacion", "tasa", "clase", "aviso"])
    tabla["poblacion"] = tabla["poblacion"].astype("Int64")
    tabla["tasa"] = tabla["tasa"].astype(float).round(4)
    texto, metodos = tabla.to_csv(index=False, lineterminator="\n"), _metodos(ruta, m)
    pares = []
    try:
        for nombre, contenido in (("casos.csv", texto), ("metodos.md", metodos)):
            pares.append((escribir_temporal(destino / nombre, lambda t: t.write_text(contenido, encoding="utf-8")),
                          destino / nombre))
    except BaseException:
        for t, _ in pares:
            t.unlink(missing_ok=True)
        raise
    previo = destino / "metodos.md"
    if previo.exists() and previo.read_text(encoding="utf-8") != metodos:  # el autor pudo haber escrito en él
        nombres = (destino / f"metodos_anterior{f'_{n}' if n > 1 else ''}.md" for n in itertools.count(1))
        next(a for a in nombres if not a.exists()).write_bytes(previo.read_bytes())
    reemplazar(pares)
    return {"enfermedad": m["enfermedad"], "periodo": [m["anios"][0], m["anios"][-1]], "fuente": m["fuente"],
            "nivel": m["nivel"], "medida": m["medida"], "unidades": m["unidades"], "especies": m["especies_registros"],
            "avisos": m["avisos"], "archivos": ["casos.csv", "metodos.md"]}


def atrasado(ruta: Path, carpeta: Path) -> bool:
    """True si casos.csv y metodos.md no existen o no salen de la propuesta y los datos de hoy. ValueError si el que no
    se puede leer es proyecto.yaml."""
    destino = Path(carpeta)
    if not (destino / "casos.csv").exists() or not (destino / "metodos.md").exists():
        return True
    if (Path(ruta) / "proyecto.yaml").exists():
        modelo._config(Path(ruta))
    try:
        return f"\n{linea_zoonosis(ruta, destino)}\n" not in (destino / "metodos.md").read_text(encoding="utf-8")
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError, zipfile.BadZipFile):
        return True
