"""Genera mapasbio/datos/nom059_<2010|2026>.csv desde el texto del Diario Oficial de la Federación (DOF).

Uso:  python herramientas/generar_nom059.py 2010 <fuente> [destino.csv]
      python herramientas/generar_nom059.py 2026 <fuente> [destino.csv]

<fuente> es un JSON con el campo `markdown` (la página del DOF convertida a Markdown) o el Markdown mismo:

- 2026: NOM-059-SEMARNAT-2026, DOF 2026-12-21, código 5808289
  https://dof.gob.mx/nota_detalle.php?codigo=5808289&fecha=21/12/2026
- 2010: Anexo Normativo III completo de la modificación del DOF 2019-11-14, código 5578808
  https://dof.gob.mx/nota_detalle_popup.php?codigo=5578808
  más la fe de erratas del DOF 2020-03-04 (https://sidof.segob.gob.mx/notas/getDoc/5588344), en ERRATAS.

El texto oficial de una norma no tiene derechos de autor (art. 14, fr. VIII de la Ley Federal del Derecho de Autor).
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

COLUMNAS = ["grupo", "familia", "nombre", "autor", "sinonimos", "distribucion", "categoria"]
CATEGORIAS = {"E", "P", "A", "Pr"}
# Fe de erratas del 2020-03-04: tres filas salieron sin categoría el 2019-11-14
ERRATAS = {"Cupressus guadalupensis": "P", "Geonoma interrupta subsp. magnifica": "A", "Conocarpus erectus": "A"}


def _celdas(linea: str) -> list[str]:
    celdas = re.split(r"(?<!\\)\|", linea.strip())[1:-1]
    return [" ".join(c.replace("<br>", " ").replace("*", "").split()) for c in celdas]


def leer_tabla(markdown: str) -> list[dict]:
    """Las filas de la «Lista de especies en riesgo»; falla si alguna fila no se entiende."""
    m = re.search(r"^\|[ *]*HONGOS[ *]*\|", markdown, re.M)  # primer encabezado de grupo de la lista
    if not m:
        raise ValueError("no se encontró la tabla (encabezado HONGOS)")
    crudas, grupo = [], ""
    for linea in markdown[m.start():].split("\n"):
        if linea.strip() and not linea.startswith("|"):
            break  # fin de la tabla
        c = _celdas(linea)
        if not any(c) or all(set(x) <= {"-"} for x in c) or c[0] == "Familia":
            continue
        if not any(c[1:]):
            grupo = c[0].capitalize()
        elif len(c) == 10 and c[1] and c[2]:
            crudas.append([grupo, *c])
        elif len(c) == 10 and crudas and not any(c[:3]):  # fila partida por un salto de página: sigue la anterior
            crudas[-1][1:] = [" ".join(x for x in par if x) for par in zip(crudas[-1][1:], c)]
        else:
            raise ValueError(f"fila que no se entiende: {linea[:200]}")
    filas = []
    for grupo, familia, genero, especie, rango, infra, autor, sinonimos, _comunes, distribucion, categoria in crudas:
        filas.append({"grupo": grupo, "familia": familia,
                      "nombre": " ".join(x for x in (genero, especie, rango, infra) if x not in ("", ".")), "autor": autor,
                      "sinonimos": "; ".join(s.strip() for s in re.split(r"[,;]", sinonimos) if s.strip()),
                      "distribucion": distribucion, "categoria": categoria})
    return filas


def aplicar_erratas(filas: list[dict]) -> list[dict]:
    corregidas = []
    for f in filas:
        if not f["categoria"] and f["nombre"] in ERRATAS:
            f["categoria"] = ERRATAS[f["nombre"]]
            corregidas.append(f["nombre"])
    if sorted(corregidas) != sorted(ERRATAS):
        raise ValueError(f"la fe de erratas no cuadra con la fuente; filas corregidas: {corregidas}")
    return filas


def main(cual: str, fuente: str, destino: str | None = None) -> None:
    if cual not in ("2010", "2026"):
        raise SystemExit("la lista debe ser 2010 o 2026")
    texto = Path(fuente).read_text(encoding="utf-8")
    if fuente.endswith(".json"):
        texto = json.loads(texto)["markdown"]
    filas = leer_tabla(texto)
    if cual == "2010":
        aplicar_erratas(filas)
    malas = [f["nombre"] for f in filas if f["categoria"] not in CATEGORIAS]
    if malas:
        raise ValueError(f"filas sin categoría válida: {malas}")
    ruta = Path(destino) if destino else Path(__file__).resolve().parents[1] / "mapasbio" / "datos" / f"nom059_{cual}.csv"
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS, lineterminator="\n")
        w.writeheader()
        w.writerows(filas)
    print(ruta.name, len(filas), dict(Counter(f["categoria"] for f in filas)))


if __name__ == "__main__":
    if not 3 <= len(sys.argv) <= 4:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
