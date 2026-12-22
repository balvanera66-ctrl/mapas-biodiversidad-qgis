"""NOM-059-SEMARNAT: en qué categoría está una especie en la lista de 2010 y en la de 2026 (solo aplica en México).

No estar en una lista significa solo eso: no dice que la especie no esté en riesgo.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

from mapasbio.depuracion import _EPITETO, _NO_EPITETO
from mapasbio.proyecto import escribir_atomico
from mapasbio.taxonomia import _limpiar

LISTAS = ("2010", "2026")
# NOM-059-SEMARNAT-2026, DOF 2026-12-21 (código 5808289), transitorio PRIMERO: entra en vigor a los 180 días
# naturales de publicada; 2026-12-21 + 180 = 2027-06-19. Hasta la víspera rige la de 2010 (modificada en 2019).
VIGOR_2026 = date(2027, 6, 19)
RIESGO = ["E", "P", "A", "Pr"]  # de mayor a menor
_NIVELES = ["", "solo subespecie", "sinónimo por confirmar", "nombre"]  # de más débil a más fuerte
COLUMNAS = ["nombre_aceptado", "nombres_buscados", "categoria_2010", "categoria_2026", "categoria_hoy",
            "coincidencia_2010", "coincidencia_2026", "coincidencia", "detalle", "fecha_consulta"]


def lista_vigente(hoy: date) -> str:
    return "2026" if hoy >= VIGOR_2026 else "2010"


def leer_lista(cual: str) -> pd.DataFrame:
    if cual not in LISTAS:
        raise ValueError(f"lista NOM-059 desconocida: {cual} (hay {', '.join(LISTAS)})")
    return pd.read_csv(Path(__file__).with_name("datos") / f"nom059_{cual}.csv", encoding="utf-8", dtype=str).fillna("")


def mayor_riesgo(categorias) -> str:
    """La categoría de mayor riesgo entre las dadas ("" si no hay ninguna)."""
    return min((c for c in categorias if c in RIESGO), key=RIESGO.index, default="")


def _partes(nombre) -> tuple[str, str]:
    """(binomio, subespecie o variedad) en minúsculas y sin acentos; ("", "") si no llega a especie.

    Es solo la clave de búsqueda: los CSV guardan el texto del DOF tal cual.
    """
    texto = re.sub("[´'’]", "", _limpiar(nombre if isinstance(nombre, str) else ""))  # "m´calli"
    texto = unicodedata.normalize("NFKD", texto)
    p = "".join(c for c in texto if not unicodedata.combining(c)).replace(",", " ").split()
    if len(p) > 2 and p[0] == p[1]:  # errata del DOF "Lepus Lepus altamirae"; "Caretta caretta" difiere en mayúscula
        del p[1]
    p[:2] = [x.rstrip(".") for x in p[:2]]  # "Echinocereus. freudenbergeri"
    if len(p) > 2 and p[1] == "de":
        p[1:3] = [p[1] + p[2]]  # "Laemanctus de borrei"
    if len(p) < 2 or p[1].lower() in ("sp.", "sp", "spp.", "spp"):
        return "", ""
    resto, infra = p[2:], ""
    if resto and resto[0].lower().rstrip(".") in ("subsp", "ssp", "var"):
        infra = resto[1].lower() if len(resto) > 1 else ""
    elif resto and _EPITETO.match(resto[0]) and resto[0] not in _NO_EPITETO | {"poblaciones"}:
        infra = resto[0]  # los autores empiezan con mayúscula y no entran aquí
    return f"{p[0]} {p[1]}".lower(), infra


def _separar(sinonimos: str) -> list[str]:
    return [s for s in re.split(r"; | y (?=[A-Z])", sinonimos) if s]  # el DOF une dos con "y"


@lru_cache(maxsize=None)
def _sinonimos_de(cual: str) -> dict[str, list[str]]:
    """Nombre en la lista -> sus sinónimos."""
    salida: dict[str, list[str]] = {}
    for f in leer_lista(cual).itertuples():
        salida.setdefault(f.nombre, []).extend(_separar(f.sinonimos))
    return salida


@lru_cache(maxsize=None)
def _indice(cual: str):
    """(por binomio de la lista, por sinónimo): listas de (subespecie, nombre en la lista, categoría)."""
    nombres, sinonimos = {}, {}
    for f in leer_lista(cual).itertuples():
        binomio, infra = _partes(f.nombre)
        nombres.setdefault(binomio, []).append((infra, f.nombre, f.categoria))
        for s in _separar(f.sinonimos):
            clave = _partes(s)
            if clave[0]:
                sinonimos.setdefault(clave, []).append((clave[1], f.nombre, f.categoria))
    return nombres, sinonimos


def _buscar(nombre: str, cual: str) -> tuple[int, list[str], list[str], list[str]]:
    """(nivel en _NIVELES, textos, categorías y nombres en la lista de lo que coincidió) de un nombre."""
    nombres, sinonimos = _indice(cual)
    binomio, infra = _partes(nombre)
    if not binomio:
        return 0, [], [], []
    filas = nombres.get(binomio, [])
    exactas = [f for f in filas if f[0] == infra] or [f for f in filas if not f[0]]
    if exactas:
        return 3, [f"{n} ({c})" for _, n, c in exactas], [c for _, _, c in exactas], [n for _, n, _ in exactas]
    sin = sinonimos.get((binomio, infra)) or sinonimos.get((binomio, ""), [])
    if sin:
        textos = [f"«{nombre}» es sinónimo en la lista de {n} ({c})" for _, n, c in sin]
        return 2, textos, [c for _, _, c in sin], [n for _, n, _ in sin]
    if filas:
        return 1, [f"{n} ({c})" for _, n, c in filas], [c for _, _, c in filas], [n for _, n, _ in filas]
    return 0, [], [], []


def _mejores(hallado: list) -> tuple[int, list]:
    """(nivel más alto entre los resultados de _buscar, los que lo tienen)."""
    nivel = max((h[0] for h in hallado), default=0)
    return nivel, [h for h in hallado if h[0] == nivel] if nivel else []


def _por_la_otra_lista(halla: list, cual: str, otra: str) -> list:
    """Busca en `cual` con el nombre y los sinónimos de las filas halladas en `otra`. Un solo salto.

    Cuentan todos los resultados, no solo el mejor: el nivel de uno no dice nada de los demás. La certeza es
    siempre "sinónimo por confirmar" (la especie pudo haberse separado).
    """
    salida = {}  # filas y categorías halladas -> primer alias que las halló, para no repetirlas en `detalle`
    for alias in dict.fromkeys(a for h in halla for n in h[3] for a in [n, *_sinonimos_de(otra)[n]]):
        nivel, textos, categorias, nombres = _buscar(alias, cual)
        # una subespecie solo vale si es esa: que la lista tenga otra subespecie no dice nada de este alias
        if nivel >= 2 or (nivel == 1 and not _partes(alias)[1]):
            salida.setdefault((*nombres, *categorias), (
                nivel, [f"por «{alias}», de la lista de {otra}: {', '.join(textos)}"], categorias, nombres))
    return list(salida.values())


def consultar(nombres: list[str], hoy: date | None = None) -> dict:
    """Estatus de una especie, buscada con todos sus nombres (aceptado y originales), en las dos listas.

    En cada lista el nombre exacto gana al sinónimo y este a "solo subespecie", y `coincidencia_<lista>` dice
    cuál fue; `coincidencia` es la más débil de las que no están vacías, para no dar por confirmada una
    categoría que no lo está. Si solo una lista tiene algo, la otra se busca además con el nombre y los
    sinónimos de lo hallado. `detalle` dice qué coincidió en cada lista.
    """
    hoy = hoy or date.today()
    salida, niveles, textos = {}, [], []
    directo = {cual: _mejores([_buscar(n, cual) for n in nombres]) for cual in LISTAS}
    for cual, otra in zip(LISTAS, LISTAS[::-1]):
        nivel, halla = directo[cual]
        if not nivel and directo[otra][0]:  # parte de lo directo, así que no se encadena
            halla = _por_la_otra_lista(directo[otra][1], cual, otra)
            nivel = _NIVELES.index("sinónimo por confirmar") if halla else 0
        salida[f"categoria_{cual}"] = mayor_riesgo(c for h in halla for c in h[2])
        salida[f"coincidencia_{cual}"] = _NIVELES[nivel]
        que = ", ".join(dict.fromkeys(t for h in halla for t in h[1]))
        textos.append(f"{cual}: {_NIVELES[nivel]}: {que}" if nivel else
                      f"{cual}: no está en la lista con los nombres buscados")
        if nivel:
            niveles.append(nivel)
    detalle = "; ".join(textos) if niveles else (
        "no está en la lista de 2010 ni en la de 2026 con los nombres buscados; eso no significa que no esté en riesgo")
    return {**salida, "categoria_hoy": salida[f"categoria_{lista_vigente(hoy)}"],
            "coincidencia": _NIVELES[min(niveles, default=0)], "detalle": detalle}


def nombres_por_especie(filas) -> dict[str, list[str]]:
    """De las filas de nombres.csv: nombre aceptado (o el original si aún no hay) -> todos sus nombres."""
    grupos: dict[str, list[str]] = {}
    for f in filas:
        original, aceptado = ((f.get(k) or "").strip() for k in ("nombre_original", "nombre_aceptado"))
        clave = aceptado or original
        if clave:
            grupos.setdefault(clave, [clave])
            if original and original not in grupos[clave]:
                grupos[clave].append(original)
    return grupos


def guardar_estatus(ruta: Path, hoy: date | None = None) -> Path:
    """Escribe 01_taxonomia/nom059.csv desde nombres.csv, una fila por nombre aceptado."""
    hoy = hoy or date.today()
    carpeta = Path(ruta) / "01_taxonomia"
    with open(carpeta / "nombres.csv", encoding="utf-8-sig", newline="") as f:
        grupos = nombres_por_especie(csv.DictReader(f))
    filas = [{"nombre_aceptado": especie, "nombres_buscados": "; ".join(ns), **consultar(ns, hoy),
              "fecha_consulta": hoy.isoformat()} for especie, ns in grupos.items()]

    def escribir(destino):
        with open(destino, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNAS)
            w.writeheader()
            w.writerows(filas)

    return escribir_atomico(carpeta / "nom059.csv", escribir)
