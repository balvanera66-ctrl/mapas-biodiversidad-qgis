import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
AGENTES = ("taxonomo", "depurador", "capas", "percepcion-remota", "cartografo", "revisor")
SKILL = RAIZ / "skills" / "mapas-biodiversidad" / "SKILL.md"


def _frontmatter(ruta: Path) -> dict:
    texto = ruta.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", texto, re.S)
    assert m, f"{ruta.name} no tiene frontmatter"
    return yaml.safe_load(m.group(1))


def test_frontmatter_agentes():
    archivos = sorted((RAIZ / "agents").glob("*.md"))
    assert {a.stem for a in archivos} == set(AGENTES)
    for a in archivos:
        fm = _frontmatter(a)
        for campo in ("name", "description", "tools"):
            assert fm.get(campo), f"{a.name}: falta {campo}"
        assert fm["name"] == a.stem
    assert "Write" not in _frontmatter(RAIZ / "agents" / "revisor.md")["tools"]

    fm = _frontmatter(SKILL)
    assert fm["name"] == "mapas-biodiversidad"
    assert len(fm["description"]) <= 1024
    texto = SKILL.read_text(encoding="utf-8")
    for agente in AGENTES:
        assert agente in texto, f"SKILL.md no menciona {agente}"
    assert [int(n) for n in re.findall(r"^## Aprobación (\d) — ", texto, re.M)] == [1, 2, 3, 4, 5, 6]


def test_fuentes_existe():
    texto = (RAIZ / "skills" / "mapas-biodiversidad" / "referencias" / "fuentes.md").read_text(encoding="utf-8")
    for fuente in ("GBIF", "iNaturalist", "SNIB", "UNAM", "INEGI", "Natural Earth", "WorldClim",
                   "WDPA", "PhyloPic", "Planetary Computer", "World Spider Catalog",
                   "Reptile Database", "Amphibian Species of the World", "World Flora Online"):
        assert fuente in texto, f"fuentes.md no menciona {fuente}"
