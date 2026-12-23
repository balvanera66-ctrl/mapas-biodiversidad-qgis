import ast
import json
import re
from pathlib import Path

import pytest

from mapasbio import web

RAIZ = Path(__file__).resolve().parent.parent


def _json(ruta):
    return json.loads((RAIZ / ruta).read_text(encoding="utf-8"))


def test_plugin_json_valido():
    plugin = _json(".claude-plugin/plugin.json")
    assert plugin["name"] == "mapas-biodiversidad-qgis"
    assert plugin["license"] == "MIT"
    mercado = _json(".claude-plugin/marketplace.json")
    assert len(mercado["plugins"]) == 1
    assert mercado["plugins"][0]["name"] == plugin["name"]
    assert mercado["plugins"][0]["source"] == "./"


@pytest.mark.qgis
def test_marcador_qgis_se_omite_sin_qgis(qgis_disponible):
    assert qgis_disponible


def _skill():
    return (RAIZ / "skills" / "mapas-biodiversidad" / "SKILL.md").read_text(encoding="utf-8")


def _seccion(titulo):
    return re.search(rf"^## {titulo}.*?(?=^## |\Z)", _skill(), re.M | re.S)[0]


def test_aprobacion_7_registra_con_las_funciones_y_en_orden():
    ap7 = _seccion("Aprobación 7 — ")
    for linea in ("linea_permiso(ruta)", "SE_QUITA", "linea_capas(ruta)", 'linea_nivel("<especie>", "<nivel>")'):
        assert f"registrar(ruta, mapasbio.web.{linea}, aprobado=True)" in ap7
        assert hasattr(web, linea.split("(")[0])
    for nivel in web.NIVELES:
        assert f"`{nivel}`" in ap7
    pasos = ["completar_licencias(RUTA)", "sin_permiso_comercial(", "linea_permiso(", "linea_capas(ruta)", "proponer_niveles(",
             "linea_nivel(", "generar(RUTA", '"mapa web aprobado: <archivo>"']
    assert [ap7.find(p) for p in pasos] == sorted(ap7.find(p) for p in pasos) and all(p in ap7 for p in pasos)


def test_aprobacion_7_dice_los_limites():
    ap7 = " ".join(_seccion("Aprobación 7 — ").split())
    for texto in ("GBIF o iNaturalist", "`localidades: …`", "nunca la carpeta", "no es una opinión legal", *web.ARCHIVOS.values()):
        assert texto in ap7
    assert "Aprobación 7" in _seccion("Aprobación 6 — ") and "todavía no está disponible" not in _skill()
    fin = _seccion("Al terminar")
    assert "from mapasbio.web import guardar_titulares" in fin
    assert all(p in fin for p in ("coordenadas", "lugares", "teléfonos", "correos"))
    assert "guardar_titulares(" in fin and "leer_licencias" not in _skill()  # esa devuelve también las coordenadas
    assert "mapas web," not in fin and "DOI" in fin and "publico_mapa.html" in fin


def test_codigo_de_los_mapas_web_se_puede_correr():
    """El Python de los textos compila y solo importa nombres que existen (los de QGIS se corren aparte)."""
    cartografo = (RAIZ / "agents" / "cartografo.md").read_text(encoding="utf-8")
    ap7 = _seccion("Aprobación 7 — ")
    bloques = [re.sub(r"^ {3}", "", b, flags=re.M) for b in re.findall(r"```python\n(.*?)```", ap7 + _seccion("Al terminar"), re.S)]
    bloques += re.findall(r'python -X utf8 -c "(.*?)"\n', ap7)
    bloques += re.findall(r"```python\n(.*?)```", cartografo.split("## Fondo del mapa web")[1], re.S)
    epidemiologo = (RAIZ / "agents" / "epidemiologo.md").read_text(encoding="utf-8")
    bloques += re.findall(r"```python\n(.*?)```", epidemiologo.split("## Encargo 3")[1], re.S)
    assert len(bloques) == 7  # el último, el mapa de zoonosis
    for codigo in bloques:
        for n in ast.walk(ast.parse(codigo)):
            if isinstance(n, ast.ImportFrom) and n.module.startswith("mapasbio") and ".qgis" not in n.module:
                modulo = __import__(n.module, fromlist=["x"])
                assert all(hasattr(modulo, a.name) for a in n.names)


def test_python_c_que_imprime_lleva_utf8():
    """Sin -X utf8, en Git Bash los acentos salen rotos."""
    for archivo in [RAIZ / "skills" / "mapas-biodiversidad" / "SKILL.md", *(RAIZ / "agents").glob("*.md")]:
        for codigo in re.findall(r'python -c "(.*?)"', archivo.read_text(encoding="utf-8"), re.S):
            assert "print" not in codigo, archivo.name


def test_leaflet_en_fuentes():
    fuentes = (RAIZ / "skills" / "mapas-biodiversidad" / "referencias" / "fuentes.md").read_text(encoding="utf-8")
    assert "Leaflet 1.9.4" in fuentes and "BSD-2-Clause" in fuentes
