"""Casos de una enfermedad por estado o municipio: tablas propias, Anuario de Morbilidad y dengue de la DGE.

Los lectores regresan (df, avisos), con df de columnas clave, anio y casos. Solo salen conteos: ni los avisos ni los
errores repiten folios, fechas o nombres de pacientes.
"""
from __future__ import annotations

import difflib
import io
import re
import unicodedata
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import requests

from .descarga import _pedir
from .proyecto import escribir_atomico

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
    if col_clave is None:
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
    if (claves != original).any():
        avisos.append(f"se completaron {claves[claves != original].nunique()} claves con ceros a la izquierda")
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


def leer_dengue(archivo: Path, estatus: str = "confirmados") -> tuple[pd.DataFrame, list[str]]:
    """Casos por municipio de residencia y año de inicio de síntomas (base abierta de dengue, ZIP o CSV)."""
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
    return _contar(pd.DataFrame({"clave": ent + mun, "anio": anio, "casos": 1}), avisos)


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
