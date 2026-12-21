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


def _textos():
    return {p.name: p.read_text(encoding="utf-8") for p in [SKILL, *(RAIZ / "agents").glob("*.md")]}


def test_comando_qgis_en_bash():
    for nombre, texto in _textos().items():
        assert "set PYTHONPATH" not in texto, f"{nombre}: sintaxis de cmd.exe"
        assert "--user" not in texto or "ni siquiera" in texto, f"{nombre}: apunta a pip en QGIS"
    skill = SKILL.read_text(encoding="utf-8")
    assert "${CLAUDE_PLUGIN_ROOT}" in skill
    assert 'PYTHONPATH="<RAIZ_PLUGIN>"' in skill


def test_aprobaciones_de_nombres_y_src():
    skill = SKILL.read_text(encoding="utf-8")
    ap2 = skill.split("## Aprobación 2 — ")[1].split("## Aprobación 3 — ")[0]
    assert 'registrar(ruta, "nombre: <original> → <aceptado> (GBIF Backbone Taxonomy)", aprobado=True)' in ap2
    ap4 = skill.split("## Aprobación 4 — ")[1].split("## Aprobación 5 — ")[0]
    assert "Vuelve a lanzar `capas`" in ap4
    assert "en paralelo" not in skill.replace("(no en paralelo)", "")
    revisor = (RAIZ / "agents" / "revisor.md").read_text(encoding="utf-8")
    assert "'<versión de QGIS o None>'" not in revisor
