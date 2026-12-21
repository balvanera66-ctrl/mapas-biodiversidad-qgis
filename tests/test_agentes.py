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


_PYTHONPATH_QGIS = 'PYTHONPATH="<RAIZ_PLUGIN>;<RAIZ_PLUGIN>/.venv-qgis/Lib/site-packages"'


def test_comando_qgis_en_bash():
    textos = _textos()
    textos["correr.py"] = (RAIZ / "mapasbio" / "qgis" / "correr.py").read_text(encoding="utf-8")
    for nombre, texto in textos.items():
        assert "set PYTHONPATH" not in texto, f"{nombre}: sintaxis de cmd.exe"
        assert "--user" not in texto or "ni siquiera" in texto, f"{nombre}: apunta a pip en QGIS"
        # cada comando con el Python de QGIS lleva también el site-packages de .venv-qgis (pandas, PyYAML)
        for linea in texto.splitlines():
            if "python-qgis-ltr.bat\" \"<" in linea and "PYTHONPATH=" in linea:
                assert _PYTHONPATH_QGIS in linea, f"{nombre}: {linea}"
    skill = SKILL.read_text(encoding="utf-8")
    assert "${CLAUDE_PLUGIN_ROOT}" in skill
    assert _PYTHONPATH_QGIS in skill
    assert "sin verificar con un QGIS real" in skill
    # Git Bash no traduce /c/... dentro de un PYTHONPATH con ';': la raíz debe ir en forma C:/...
    for nombre in ("SKILL.md", "correr.py"):
        assert "cygpath -m" in textos[nombre], f"{nombre}: falta exigir ruta en forma Windows"
    for doc in ("README.md", "CONTRIBUTING.md"):
        assert "cygpath -m" in (RAIZ / doc).read_text(encoding="utf-8"), doc


def test_aprobaciones_de_nombres_y_src():
    skill = SKILL.read_text(encoding="utf-8")
    ap2 = skill.split("## Aprobación 2 — ")[1].split("## Aprobación 3 — ")[0]
    assert 'registrar(ruta, "nombre: <original> → <aceptado> (GBIF Backbone Taxonomy)", aprobado=True)' in ap2
    ap4 = skill.split("## Aprobación 4 — ")[1].split("## Aprobación 5 — ")[0]
    assert "Vuelve a lanzar `capas`" in ap4
    assert "en paralelo" not in skill.replace("(no en paralelo)", "")
    revisor = (RAIZ / "agents" / "revisor.md").read_text(encoding="utf-8")
    assert "'<versión de QGIS o None>'" not in revisor


def test_en_mar_tras_remarcar_y_bbox_siempre():
    depurador = (RAIZ / "agents" / "depurador.md").read_text(encoding="utf-8")
    paso2 = depurador.split("## Paso 2")[1].split("## Paso 3")[0]
    assert "vuelve a correr `NN_en_mar`" in paso2  # NN_marcado parte de los crudos y pierde marca_en_mar
    skill = SKILL.read_text(encoding="utf-8")
    assert "nunca dejes `area.bbox` vacío" in skill
