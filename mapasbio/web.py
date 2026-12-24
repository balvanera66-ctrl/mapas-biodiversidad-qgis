"""Mapa web en un solo archivo HTML: el privado con los puntos exactos y el público en cuadrícula (sin QGIS).

El archivo público no contiene, ni deja deducir, una localidad exacta: a la página solo llegan los cuadros ya
agrupados. Todo lo que se agregue a `_datos` para "publico" se publica.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import html
import json
import math
import re
import unicodedata
import warnings
from datetime import date
from pathlib import Path

import pandas as pd

from mapasbio.areas import _si
from mapasbio.correcciones import MANUALES, PENDIENTES, aplicar_correcciones, coordenada_valida, leer
from mapasbio.licencias import leer_licencias, permite_comercial
from mapasbio.mapa_opciones import huella_fondo, leer_opciones
from mapasbio.mapa_textos import PALETA, capas_por_omision, leer_capas
from mapasbio.nom059 import consultar, nombres_por_especie
from mapasbio.proyecto import aprobaciones, cargar_config, clave_fuente, escribir_atomico
from mapasbio.revision import _gbif_sin_evaluar

NIVELES = {"0.01°": 0.01, "0.1°": 0.1, "1°": 1.0, "no mostrar": None}
ARCHIVOS = {"privado": "PRIVADO_mapa.html", "publico": "publico_mapa.html"}
SE_QUITA = "mapa web: se quita lo que no permite uso comercial"
MAX_BYTES = 10_000_000  # muchos correos no aceptan más
MARCAS = {
    "coord_vacia": "sin coordenadas", "fuera_de_rango": "coordenadas fuera de rango",
    "coord_cero": "coordenadas en 0, 0", "precision_baja": "coordenadas con pocos decimales",
    "duplicado": "posible duplicado", "atipico_geografico": "lejos de los demás registros",
    "fuera_de_fechas": "fuera del periodo de estudio", "fecha_desconocida": "fecha desconocida o incompleta", "coord_oculta": "coordenada oculta por la fuente",
    "incertidumbre_alta": "incertidumbre alta", "base_no_silvestre": "fósil o ejemplar en cautiverio",
    "en_mar": "en el mar", "fuera_del_area": "fuera del área de estudio",
    "observacion_no_vigente": "observación de iNaturalist no vigente", "cerca_de_capital": "cerca de una capital",
    "cerca_de_centroide": "cerca del centro de un estado o país", "cerca_de_institucion": "cerca de una institución"}
_PREFIJO = "mapa web público: "
_PREFIJO_CAPAS = _PREFIJO + "ninguna de estas capas se hizo con los registros: "
_COLUMNAS = ["id_registro", "especie", "lat", "lon", "fecha", "fuente", "institucion", "incertidumbre_m", "motivos",
             "url_origen"]
# Solo estas fuentes salen con su nombre en la pública: la de un CSV de campo puede ser el nombre de una persona.
_FUENTES_PUBLICAS = {"gbif": "GBIF", "inaturalist": "iNaturalist", "naturalista": "iNaturalist",
                     "snib": "SNIB-CONABIO", "snib-conabio": "SNIB-CONABIO", "unam": "Datos abiertos UNAM",
                     "datos-abiertos-unam": "Datos abiertos UNAM"}
_ANIO = re.compile(r"(?<!\d)((?:1[5-9]|20)\d\d)(?:(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))?(?!\d)")  # también AAAAMMDD
_HORA = re.compile(r"(?<=\d)(?:T|\s+\d{1,2}:)[^/]*", re.I)  # "/" separa los extremos de un intervalo
_CC = re.compile(r"(?:https?-creativecommons-org-licenses|cc)-(by(?:-nc)?(?:-sa|-nd)?)(?:-(\d)-(\d))?(?:-legalcode)?"
                 r"|(?:https?-creativecommons-org-publicdomain-zero|cc-?0|cc-zero)(?:-(\d)-(\d))?(?:-legalcode)?")
_DOMINIO = re.compile(r"dominio-p[uú]blico|public-domain|https?-creativecommons-org-publicdomain-mark(-\d-\d)?")
_DUDA = re.compile(r"\([^)]*\)|\b(?:sp\.?\s*)?(?:cf|aff)\b\.?", re.I)  # "Rara cf. ficticia", "Rara (Sub) ficticia"


def _una_linea(texto) -> str:
    """Los espacios como los deja `registrar`, para comparar con la bitácora."""
    return " ".join(str(texto).split())


# --- registros ---

def _registros(ruta: Path) -> pd.DataFrame:
    """limpio.csv con las correcciones aprobadas y su licencia, solo lo que se puede dibujar."""
    pendientes = len(leer(ruta, PENDIENTES))
    if pendientes:
        raise ValueError(f"Hay correcciones de registros pendientes ({pendientes}): apruébalas con correcciones.aprobar "
                         "o recházalas con correcciones.rechazar, y vuelve a intentarlo.")
    limpio = pd.read_csv(ruta / "02_depuracion" / "limpio.csv", dtype=str, keep_default_na=False, encoding="utf-8")
    df = aplicar_correcciones(limpio, leer(ruta, MANUALES)).fillna("").astype(str)
    for c in _COLUMNAS:
        if c not in df:
            df[c] = ""
    df = df[[coordenada_valida(a, b) for a, b in zip(df["lat"], df["lon"])]].reset_index(drop=True)
    df["especie"] = df["especie"].map(_una_linea).replace("", "(sin especie)")
    df = leer_licencias(ruta, df)
    consultadas = (ruta / "02_depuracion" / "licencias.csv").exists()
    df["etiqueta"] = [_etiqueta_licencia(li, f, consultadas or bool(t))
                      for li, f, t in zip(df["license"], df["fuente"], df["titular"])]
    return df


def _partes_licencia(licencia: str) -> str:
    return "-".join(p for p in re.split(r"[\W_]+", licencia.lower()) if p)


def _nombre_licencia(licencia: str) -> str:
    """"http://creativecommons.org/licenses/by-nc/4.0/legalcode" → "CC BY-NC 4.0"; lo que no conoce queda igual."""
    m = _CC.fullmatch(_partes_licencia(licencia))
    if not m:
        return licencia
    tipo, a, b, c, d = m.groups()
    numero = f" {a}.{b}" if a else f" {c}.{d}" if c else ""
    return (f"CC {tipo.upper()}" if tipo else "CC0") + numero


def _etiqueta_licencia(licencia: str, fuente: str, consultada: bool) -> str:
    """`consultada`: el registro trae titular o ya se corrió completar_licencias; si no, vacía no significa reservada."""
    if licencia:
        return _nombre_licencia(licencia)
    clave = clave_fuente(fuente)
    if not consultada and clave in ("gbif", "inaturalist"):
        return "licencia sin consultar"
    return "sin licencia declarada (derechos reservados)" if clave == "inaturalist" else "licencia desconocida"


def _licencia_publica(licencia: str, etiqueta: str) -> str:
    """La etiqueta si es una de las conocidas; una licencia escrita a mano puede traer nombres, fechas o lugares."""
    if not licencia or _CC.fullmatch(_partes_licencia(licencia)):
        return etiqueta
    return "dominio público" if _DOMINIO.fullmatch(_partes_licencia(licencia)) else "otra licencia"


def _anios(fechas) -> list[int]:
    """[primero, último] de los años escritos en esas fechas, sin la hora ni años futuros; [] si no hay."""
    anios = [int(a) for f in fechas for a in _ANIO.findall(_HORA.sub(" ", str(f))) if int(a) <= date.today().year]
    return [min(anios), max(anios)] if anios else []


def _fuente_publica(fuente) -> str:
    return _FUENTES_PUBLICAS.get(re.sub(r"[\s_-]+", "-", clave_fuente(fuente)), "datos propios")


def agrupar(df: pd.DataFrame, niveles: dict[str, str]) -> tuple[list[dict], dict[str, int]]:
    """(cuadros, ocultos por especie). Cada cuadro: e especie, i y j fila y columna (la esquina suroeste es i·p, j·p),
    p tamaño en grados, n registros, a [año mínimo, año máximo] y f fuentes. Van ordenados por especie, i y j:
    el orden del archivo de registros también es un dato. Las especies "no mostrar" no salen ni se cuentan."""
    grupos: dict[tuple, list] = {}
    ocultos: dict[str, int] = {}
    df = df.assign(oculta=_si(df, "coord_oculta") | _si(df, "marca_coord_oculta"))
    for r in df.to_dict("records"):
        paso = NIVELES[niveles[r["especie"]]]
        if paso is None:
            continue
        if r["oculta"]:
            ocultos[r["especie"]] = ocultos.get(r["especie"], 0) + 1
            continue
        i, j = (math.floor(round(float(r[k]) / paso, 6)) for k in ("lat", "lon"))
        grupos.setdefault((r["especie"], i, j), []).append(r)
    cuadros = [{"e": e, "i": i, "j": j, "p": NIVELES[niveles[e]], "n": len(g), "a": _anios(r.get("fecha", "") for r in g),
                "f": sorted({_fuente_publica(r.get("fuente", "")) for r in g})}
               for (e, i, j), g in sorted(grupos.items(), key=lambda x: x[0])]
    return cuadros, ocultos


def _enlace(r: dict) -> str:
    fuente, ident = clave_fuente(r["fuente"]), r["id_registro"].strip()
    if re.fullmatch(r"[0-9]+", ident):
        if fuente == "gbif":
            return f"https://www.gbif.org/occurrence/{ident}"
        if fuente == "inaturalist":
            return f"https://www.inaturalist.org/observations/{ident}"
    url = r["url_origen"].strip()
    return url if re.match(r"https?://", url, re.I) else ""


def _metros(texto: str) -> str:
    try:
        return f"{float(texto):.10g} m"
    except ValueError:
        return texto


def _puntos(df: pd.DataFrame, indice: dict[str, int]) -> list[dict]:
    """Registros de la privada; las claves vacías se omiten (son miles)."""
    ocultas = _si(df, "coord_oculta") | _si(df, "marca_coord_oculta")
    puntos = []
    for r, oculta in zip(df.to_dict("records"), ocultas):
        p = {"e": indice[r["especie"]], "y": float(r["lat"]), "x": float(r["lon"]), "id": r["id_registro"], "d": r["fecha"],
             "a": _anios([r["fecha"]]), "f": r["fuente"] or "sin fuente", "s": r["institucion"],
             "u": _metros(r["incertidumbre_m"]), "m": [MARCAS.get(m, m.replace("_", " ")) for m in r["motivos"].split("; ")
                                                       if m], "l": r["etiqueta"], "t": r["titular"], "h": _enlace(r),
             "o": int(oculta)}
        puntos.append({k: v for k, v in p.items() if k in "exy" or v})
    return puntos


# --- lo aprobado ---

def _fondo(ruta: Path) -> tuple[dict, bytes]:
    archivo = ruta / "06_web" / "fondo" / "fondo.json"
    correr = f"corre mapasbio.qgis.web.exportar_fondo({json.dumps(str(ruta), ensure_ascii=False)}) con el Python de QGIS."
    if not archivo.exists():
        raise ValueError(f"Falta 06_web/fondo/fondo.json: {correr}")
    crudo = archivo.read_bytes()
    fondo = json.loads(crudo.decode("utf-8"))
    try:
        al_dia = fondo.get("huella") == huella_fondo(ruta)
    except FileNotFoundError as e:
        raise ValueError(f"Falta {Path(e.filename).name} en 05_mapas: haz el mapa con componer_mapa y luego {correr}") from e
    if not al_dia:
        raise ValueError("El mapa o capas.json cambiaron después de exportar el fondo web, o se exportó con una versión "
                         f"anterior del plugin: {correr}")
    return fondo, crudo


def linea_nivel(especie: str, nivel: str) -> str:
    if nivel not in NIVELES:
        raise ValueError(f"Nivel desconocido: {nivel}. Los niveles son {', '.join(NIVELES)}.")
    return f"{_PREFIJO}{_una_linea(especie)} a {nivel}"


def linea_capas(ruta: Path) -> str:
    """Línea con la que el usuario confirma que las capas del fondo no se hicieron con los registros (el programa no
    puede reconocer un ráster de densidad, una rejilla o un Voronoi). Lleva el resumen de los archivos que se
    publican: si uno cambia, hay que confirmarlo de nuevo."""
    ruta = Path(ruta)
    return _linea_capas(ruta, _fondo(ruta)[0])


def _linea_capas(ruta: Path, fondo: dict) -> str:
    resumen = hashlib.sha256()
    for a in fondo["imagenes"] + fondo["vectores"]:
        resumen.update((ruta / "06_web" / "fondo" / a["archivo"]).read_bytes())
    nombres = "; ".join(sorted(_una_linea(c["nombre"]) for c in fondo["capas"]))
    return f"{_PREFIJO_CAPAS}{nombres} (fondo {resumen.hexdigest()[:8]})"


def _nombres(ruta: Path) -> dict[str, list[str]]:
    archivo = ruta / "01_taxonomia" / "nombres.csv"
    if not archivo.exists():
        return {}
    with open(archivo, encoding="utf-8-sig", newline="") as f:
        return nombres_por_especie(csv.DictReader(f))


def _propuestos(ruta: Path, especies) -> dict[str, str]:
    nombres, salida = _nombres(ruta), {}
    for e in especies:
        c = consultar(nombres.get(e, [e]))
        salida[e] = "0.1°" if c["categoria_2010"] or c["categoria_2026"] else "0.01°"
    return salida


def proponer_niveles(ruta: Path) -> dict[str, str]:
    """Nivel propuesto de cada especie: 0.1° si está en alguna lista de la NOM-059 (también por confirmar); si no,
    0.01°. Es solo una propuesta: cada nivel lo aprueba el usuario."""
    ruta = Path(ruta)
    return _propuestos(ruta, sorted(_registros(ruta)["especie"].unique()))


def _ultimos_niveles(ruta: Path) -> dict[str, str]:
    """Último nivel aprobado de cada especie de la bitácora, tal como se escribió."""
    ultimos = {}
    for a in aprobaciones(ruta):
        if a.startswith(_PREFIJO) and not a.startswith(_PREFIJO_CAPAS):
            especie, _, nivel = a[len(_PREFIJO):].rpartition(" a ")
            ultimos[especie] = nivel
    return ultimos


def _niveles_aprobados(ruta: Path, especies: list[str]) -> dict[str, str]:
    ultimos = _ultimos_niveles(ruta)
    malos = [f"«{ultimos[e]}» ({e})" for e in especies if e in ultimos and ultimos[e] not in NIVELES]
    if malos:
        raise ValueError(f"La bitácora aprueba un nivel que no existe: {', '.join(malos)}. "
                         f"Los niveles son {', '.join(NIVELES)}.")
    faltan = [e for e in especies if e not in ultimos]
    if faltan:
        lineas = "\n".join(linea_nivel(e, n) for e, n in _propuestos(ruta, faltan).items())
        raise ValueError(f"Falta aprobar el nivel de cada especie en el mapa público (con el nivel propuesto; puede ser "
                         f"{', '.join(NIVELES)}):\n{lineas}")
    return {e: ultimos[e] for e in especies}


def _exigir_capas(ruta: Path, fondo: dict) -> None:
    if not fondo["capas"]:
        return
    linea = _linea_capas(ruta, fondo)
    if linea in aprobaciones(ruta):
        return
    sin_fuente = sorted({_una_linea(c["nombre"]) for c in fondo["capas"] if not c.get("fuente")})
    raise ValueError("Falta aprobar que ninguna capa del fondo se hizo con los registros, porque dejaría ver las "
                     "localidades. Cuentan como hechas con los registros: círculos o zonas alrededor de ellos (enteros o "
                     "recortados), polígonos que los envuelven, cuadrículas de presencia o riqueza, imágenes de densidad y "
                     f"modelos de distribución. Línea que falta:\n{linea}\n"
                     + (f"Estas capas no tienen fuente: {'; '.join(sin_fuente)}" if sin_fuente else
                        "Todas las capas tienen fuente."))


# --- uso comercial ---

def _sin_permiso(df: pd.DataFrame, fondo: dict) -> dict:
    capas = [{"nombre": c["nombre"], "licencia": c.get("licencia") or "licencia desconocida"} for c in fondo["capas"]
             if not permite_comercial(c.get("licencia"))]
    malos = df["etiqueta"][[not permite_comercial(li) for li in df["license"]]]
    return {"capas": capas, "registros": {k: int(n) for k, n in malos.value_counts().items()}}


def sin_permiso_comercial(ruta: Path) -> dict:
    """Lo que no permite uso comercial, o cuya licencia no se conoce: {"capas": [{"nombre", "licencia"}],
    "registros": {licencia: cuántos}}."""
    ruta = Path(ruta)
    return _sin_permiso(_registros(ruta), _fondo(ruta)[0])


def linea_permiso(ruta: Path) -> str:
    """Línea con la que el usuario dice que tiene permiso para lo que hoy lista `sin_permiso_comercial`; si la lista
    cambia, la línea también."""
    ruta = Path(ruta)
    return _linea_permiso(_registros(ruta), _fondo(ruta)[0])


def _linea_permiso(df: pd.DataFrame, fondo: dict, uso: str = "mapa web") -> str:
    capas = sorted([c["nombre"], c.get("licencia") or ""] for c in fondo["capas"] if not permite_comercial(c.get("licencia")))
    registros = sorted([i, f, li] for i, f, li in zip(df["id_registro"], df["fuente"], df["license"])
                       if not permite_comercial(li))
    resumen = hashlib.sha256(_json([capas, registros]).encode("utf-8")).hexdigest()[:8]
    return f"{uso}: con permiso para uso comercial de todo lo listado (lista {resumen})"


def _para_uso_comercial(ruta: Path, df: pd.DataFrame, fondo: dict, uso: str = "mapa web") -> pd.DataFrame:
    """df sin los registros que se decidió quitar. ValueError si falta la decisión o quitar una capa. `uso` encabeza
    las líneas de la decisión: la de un uso no vale para otro."""
    falta = _sin_permiso(df, fondo)
    if not falta["capas"] and not falta["registros"]:
        return df
    permiso, se_quita = _linea_permiso(df, fondo, uso), SE_QUITA.replace("mapa web", uso, 1)
    decision = next((a for a in reversed(aprobaciones(ruta))
                     if a == se_quita or a.startswith(permiso.rpartition(" (lista ")[0])), None)
    if decision == permiso:
        return df
    if decision != se_quita:  # sin decidir, o un permiso para otra lista
        lista = [f"- capa {c['nombre']}: {c['licencia']}" for c in falta["capas"]]
        lista += [f"- {n} registros: {li}" for li, n in falta["registros"].items()]
        raise ValueError("Esto no permite uso comercial, o su licencia no se conoce:\n" + "\n".join(lista)
                         + f"\nFalta aprobar una de estas dos líneas:\n{permiso}\n{se_quita}")
    if falta["capas"]:
        # exportar_fondo rehace todo: también se nombran las que ya se habían quitado, para que no vuelvan
        presentes = {str(c["ruta"]) for c in fondo["capas"]}
        pedidas = leer_opciones(ruta).get("capas")
        pedidas = [c if isinstance(c, dict) else {"ruta": c}
                   for c in (capas_por_omision(leer_capas(ruta)) if pedidas is None else pedidas)]
        nombres = {c["nombre"] for c in falta["capas"]} | {
            c.get("nombre") or Path(str(c["ruta"]).split("|layername=")[-1]).stem
            for c in pedidas if str(c["ruta"]) not in presentes}
        raise ValueError("Hay que quitar del fondo las capas que no permiten uso comercial. Con el Python de QGIS corre "
                         f"exportar_fondo({json.dumps(str(ruta), ensure_ascii=False)}, "
                         f"sin_capas={json.dumps(sorted(nombres), ensure_ascii=False)}) y vuelve a generar el mapa web.")
    return df[[bool(permite_comercial(li)) for li in df["license"]]].reset_index(drop=True)


# --- titulares ---

def guardar_titulares(ruta: Path) -> Path:
    """Escribe 06_web/titulares.csv (fuente, license, titular) para dar crédito junto al mapa público.

    Es para publicarse: la fuente y la licencia salen como en la página pública y las especies "no mostrar" no cuentan
    (ValueError si a alguna le falta su nivel). Sin repetir y en orden alfabético: el orden de los registros también es
    un dato. `titular` sale como lo escribió la fuente: hay que revisarlo."""
    ruta = Path(ruta)
    df = _registros(ruta)
    niveles = _niveles_aprobados(ruta, sorted(df["especie"].unique()))
    df = df[[NIVELES[niveles[e]] is not None for e in df["especie"]]]
    filas = sorted({(_fuente_publica(f), _licencia_publica(li, e), _una_linea(t))
                    for f, li, e, t in zip(df["fuente"], df["license"], df["etiqueta"], df["titular"]) if t.strip()})
    tabla = pd.DataFrame(filas, columns=["fuente", "license", "titular"])
    return escribir_atomico(ruta / "06_web" / "titulares.csv", lambda t: tabla.to_csv(t, index=False, encoding="utf-8"))


# --- la página ---

def _titulo(texto: str) -> list[list]:
    """[[texto, 1 si va en cursiva]]: del título solo se entiende <i>; cualquier otra etiqueta queda como texto."""
    partes, cursiva = [], 0
    for p in re.split(r"(</?i>)", texto):
        if p in ("<i>", "</i>"):
            cursiva = int(p == "<i>")
        elif p:
            partes.append([p, cursiva])
    return partes


def _titulo_generico(especies: list[str]) -> list[list]:
    partes = [["Registros de ", 0]]
    for e in especies:
        partes += [[e, 1], [", ", 0]]
    return partes[:-1]


def _clave_nombre(texto: str) -> str:
    """Minúsculas, sin acentos y con un espacio donde había otra cosa que letras y números."""
    texto = "".join(c for c in unicodedata.normalize("NFKD", texto.lower()) if not unicodedata.combining(c))
    return " ".join(re.split(r"[\W_]+", texto)).strip()


def _nombra(texto: str, ocultas, visibles) -> bool:
    """True si texto nombra, o parece nombrar, una especie oculta: completa, abreviada, pegada o con subgénero."""
    texto, visibles = _clave_nombre(texto), {_clave_nombre(v) for v in visibles}
    limpias = {_clave_nombre(_DUDA.sub(" ", n)) for n in ocultas}
    sin_autor = {" ".join(n.split()[:2]) for n in limpias}  # ni subespecie
    ocultas = ({_clave_nombre(n) for n in ocultas} | limpias | sin_autor) - visibles - {""}

    def esta(nombre: str) -> bool:
        genero, _, resto = nombre.partition(" ")
        formas = [nombre] + ([f"{genero[0]} {resto}", genero[0] + resto] if resto else [])
        return (any(re.search(rf"\b{re.escape(f)}\b", texto) for f in formas)
                or bool(resto) and (nombre.replace(" ", "") in texto.replace(" ", "")
                                    or re.search(rf"\b{re.escape(genero)} \w+ {re.escape(resto)}\b", texto) is not None))

    contienen = {n for n in ocultas if any(re.search(rf"\b{re.escape(v)}\b", n) for v in visibles)}
    if any(map(esta, contienen)):  # antes de borrar "A b" visible: con ella se iría parte de "A b c" oculta
        return True
    for v in sorted(visibles, key=len, reverse=True):  # "Rhinella" oculta no está en "Rhinella horribilis" visible
        texto = re.sub(rf"\b{re.escape(v)}\b", "|", texto)
    return any(map(esta, ocultas - contienen))


def _imagen(archivo: Path) -> str:
    tipo = "jpeg" if archivo.suffix == ".jpg" else "png"
    return f"data:image/{tipo};base64," + base64.b64encode(archivo.read_bytes()).decode("ascii")


def _json(datos) -> str:
    """JSON siempre igual para los mismos datos, y sin "<": no puede cerrar el <script> que lo lleva."""
    return json.dumps(datos, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).replace("<", "\\u003c")


def _datos(ruta: Path, version: str, comercial: bool) -> tuple[dict, str]:
    """(lo que lleva la página, su huella). La huella de la pública sale de los cuadros, no de los registros: con las
    coordenadas exactas se podría averiguar una localidad probando valores."""
    if version not in ARCHIVOS:
        raise ValueError(f"Versión desconocida: {version}. Es \"privado\" o \"publico\".")
    ruta = Path(ruta)
    publico = version == "publico"
    df = _registros(ruta)
    fondo, crudo = _fondo(ruta)
    niveles = {}
    if publico:
        niveles = _niveles_aprobados(ruta, sorted(df["especie"].unique()))
    usados = _para_uso_comercial(ruta, df, fondo) if comercial else df
    if publico:  # después de lo comercial: quitar capas cambia la línea
        _exigir_capas(ruta, fondo)
    no_mostrar = {e for e, n in niveles.items() if NIVELES[n] is None}
    df, usados = df[~df["especie"].isin(no_mostrar)], usados[~usados["especie"].isin(no_mostrar)]
    especies = sorted(usados["especie"].unique())
    indice = {e: k for k, e in enumerate(especies)}
    opciones, cfg = leer_opciones(ruta), cargar_config(ruta)

    capas = [{"nombre": c["nombre"], "fuente": c.get("fuente", ""), "licencia": c.get("licencia", "")}
             for c in fondo["capas"]]
    titulo = _titulo(str(opciones.get("titulo") or "")) or _titulo_generico(especies)
    # también las que ya no tienen registros en el mapa: la aprobación sigue vigente
    ocultas = {e for e, n in _ultimos_niveles(ruta).items() if n == "no mostrar"} if publico else set()
    if ocultas:
        ocultas |= {n for grupo in _nombres(ruta).values() if ocultas & set(grupo) for n in grupo}
        if _nombra("".join(t for t, _ in titulo), ocultas, especies):
            titulo = _titulo_generico(especies)
        malas = [c["nombre"] for c in capas if any(_nombra(t, ocultas, especies) for t in c.values())]
        if malas:
            raise ValueError(f"Estas capas nombran una especie que se aprobó no mostrar: {', '.join(malas)}. Cambia su "
                             "nombre en opciones_mapa.json o quítalas con sin_capas, y vuelve a correr exportar_fondo.")

    carpeta = ruta / "06_web" / "fondo"
    # exportar_fondo da las capas de abajo hacia arriba: primero las que quedaron dentro de fondo.jpg
    aparte = len(fondo["vectores"]) + sum(bool(i["apagable"]) for i in fondo["imagenes"])
    color = str(opciones.get("color_puntos") or "")
    if re.fullmatch(r"#[0-9a-fA-F]{8}", color):
        color = "#" + color[3:]  # QGIS escribe #AARRGGBB y el navegador lee #RRGGBBAA
    datos = {
        "version": version, "titulo": titulo, "quitados": len(usados) < len(df),
        "autor": " – ".join(str(cfg[k]) for k in ("autor", "institucion") if cfg.get(k)),
        "especies": [{"nombre": e, "color": color or PALETA[k % len(PALETA)],
                      **({"nivel": niveles[e]} if publico else {})} for e, k in indice.items()],
        "capas": capas, "en_imagen": [c["nombre"] for c in capas[:len(capas) - aparte]],
        "imagenes": [{"nombre": i["nombre"], "limites": i["limites"], "apagable": i["apagable"],
                      "datos": _imagen(carpeta / i["archivo"])} for i in fondo["imagenes"]],
        "vectores": [{**{k: v[k] for k in ("nombre", "color", "relleno", "opacidad")},
                      "geojson": json.loads((carpeta / v["archivo"]).read_text(encoding="utf-8"))}
                     for v in fondo["vectores"]],
        "zoom_max": fondo["zoom_max"]}
    if publico:
        cuadros, ocultos = agrupar(usados, niveles)
        datos["cuadros"] = [{**c, "e": indice[c["e"]]} for c in cuadros]
        datos["ocultos"] = [ocultos.get(e, 0) for e in especies]
        usados = usados[~(_si(usados, "coord_oculta") | _si(usados, "marca_coord_oculta"))]
        usados = usados.assign(etiqueta=[_licencia_publica(li, e) for li, e in zip(usados["license"], usados["etiqueta"])])
        if cuadros:  # acercar más no enseña nada: el cuadro más chico ya mediría 64 píxeles
            menor = min(c["p"] for c in cuadros)
            datos["zoom_max"] = min(fondo["zoom_max"], math.floor(math.log2(64 * 360 / 256 / menor)))
    else:
        datos["registros"] = _puntos(usados, indice)
        datos["omitidas"] = fondo["omitidas"]
    if usados.empty:
        raise ValueError(f"No queda ningún registro que dibujar en el mapa {version}: revisa los niveles aprobados, las "
                         "coordenadas ocultas y lo que se quitó por su licencia.")
    contar = lambda valores: [[k, int(n)] for k, n in sorted(valores.value_counts().items(),
                                                             key=lambda x: (-x[1], x[0]))]
    datos["licencias"] = contar(usados["etiqueta"])
    datos["fuentes"] = contar(usados["fuente"].map(_fuente_publica) if publico
                              else usados["fuente"].replace("", "sin fuente"))
    exclusiones = ruta / "02_depuracion" / "exclusiones.json"
    crudos = json.loads(exclusiones.read_text(encoding="utf-8")).get("crudos") if exclusiones.exists() else None
    datos["gbif_sin_evaluar"] = bool((usados["fuente"].map(clave_fuente) == "gbif").any()
                                     and _gbif_sin_evaluar(ruta, set(crudos) if crudos else None))
    return datos, hashlib.sha256(_json(datos).encode("utf-8") + crudo).hexdigest()


def huella(ruta: Path, version: str, comercial: bool) -> str:
    """La que tendría hoy la página; si no es la de su <meta name="mapasbio-huella">, el archivo está atrasado."""
    return _datos(ruta, version, comercial)[1]


def _pagina(datos: dict, marca: str, comercial: bool) -> str:
    carpeta = Path(__file__).with_name("plantillas")
    leer_plantilla = lambda nombre: (carpeta / nombre).read_text(encoding="utf-8")
    privado = datos["version"] == "privado"
    metas = {"huella": marca, "comercial": "si" if comercial else "no"}
    if not privado:
        metas["niveles"] = _json({e["nombre"]: e["nivel"] for e in datos["especies"]})
    titulo = "".join(t for t, _ in datos["titulo"])
    partes = {
        "metas": "\n".join(f'<meta name="mapasbio-{k}" content="{html.escape(v)}">' for k, v in metas.items()),
        "titulo": html.escape(f"PRIVADO · {titulo}" if privado else titulo),
        "franja": '<p class="franja">PRIVADO: contiene localidades exactas. No publicar.</p>' if privado else "",
        "leaflet_css": leer_plantilla("leaflet.css"),
        # la licencia BSD-2 pide que su texto acompañe a cada copia
        "leaflet_js": f"/*\n{leer_plantilla('LICENSE-leaflet.txt')}*/\n{leer_plantilla('leaflet.js')}",
        "datos": _json({**datos, "fecha": date.today().isoformat()})}
    plantilla = leer_plantilla("mapa_web.html")
    llenar = lambda texto: re.sub(r"\{\{(\w+)\}\}", lambda m: partes[m[1]], texto)
    codigos = [hashlib.sha256(llenar(c).encode("utf-8")).digest()
               for c in re.findall(r"<script>(.*?)</script>", plantilla, re.S)]
    # solo corren los dos scripts de la plantilla, por su resumen: un texto de un registro nunca se ejecuta
    partes["csp"] = ("default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
                     "script-src " + " ".join(f"'sha256-{base64.b64encode(c).decode('ascii')}'" for c in codigos))
    return llenar(plantilla)


def generar(ruta: Path, version: str, comercial: bool) -> Path:
    """Escribe 06_web/PRIVADO_mapa.html o 06_web/publico_mapa.html y devuelve su ruta.

    ValueError, con lo que hay que correr o aprobar, si hay correcciones pendientes, falta el fondo o está atrasado;
    en la pública, si falta el nivel de una especie o confirmar las capas; con `comercial`, si algo no lo permite."""
    datos, marca = _datos(ruta, version, comercial)
    contenido = _pagina(datos, marca, comercial).encode("utf-8")
    destino = escribir_atomico(Path(ruta) / "06_web" / ARCHIVOS[version], lambda t: t.write_bytes(contenido))
    if len(contenido) > MAX_BYTES:
        warnings.warn(f"{destino.name} pesa {len(contenido) / 1e6:.1f} MB; muchos correos no aceptan archivos de más de "
                      "10 MB.", UserWarning, stacklevel=2)
    return destino
