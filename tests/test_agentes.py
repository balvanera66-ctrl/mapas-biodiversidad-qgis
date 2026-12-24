import ast
import re
import textwrap
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent
AGENTES = ("taxonomo", "depurador", "capas", "percepcion-remota", "cartografo", "revisor", "modelador", "epidemiologo")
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
    assert [int(n) for n in re.findall(r"^## Aprobación (\d) — ", texto, re.M)] == [1, 2, 3, 4, 5, 6, 7, 8, 9]


def test_fuentes_existe():
    texto = (RAIZ / "skills" / "mapas-biodiversidad" / "referencias" / "fuentes.md").read_text(encoding="utf-8")
    for fuente in ("GBIF", "iNaturalist", "SNIB", "UNAM", "INEGI", "Natural Earth", "WorldClim",
                   "WDPA", "PhyloPic", "Planetary Computer", "World Spider Catalog",
                   "Reptile Database", "Amphibian Species of the World", "World Flora Online"):
        assert fuente in texto, f"fuentes.md no menciona {fuente}"


def _textos():
    return {p.name: p.read_text(encoding="utf-8") for p in [SKILL, *(RAIZ / "agents").glob("*.md")]}


_LANZADOR = '"<QGIS>/bin/python-qgis-ltr.bat" "<RAIZ_PLUGIN>/correr_en_qgis.py"'


def test_comando_qgis_en_bash():
    # Comprobado con QGIS 3.44.16: el .bat borra PYTHONPATH y falla si <QGIS> lleva espacios.
    textos = _textos()
    textos["correr.py"] = (RAIZ / "mapasbio" / "qgis" / "correr.py").read_text(encoding="utf-8")
    for doc in ("README.md", "CONTRIBUTING.md"):
        textos[doc] = (RAIZ / doc).read_text(encoding="utf-8")
    for nombre, texto in textos.items():
        assert "set PYTHONPATH" not in texto, f"{nombre}: sintaxis de cmd.exe"
        assert 'PYTHONPATH="' not in texto, f"{nombre}: el .bat de QGIS borra PYTHONPATH"
        assert "--user" not in texto or "ni siquiera" in texto, f"{nombre}: apunta a pip en QGIS"
        assert "Program Files/QGIS 3.34" not in texto, f"{nombre}: ruta de QGIS con espacios"
        # cada script corrido con el Python de QGIS pasa por el lanzador
        for linea in texto.splitlines():
            if 'python-qgis-ltr.bat" "<' in linea:
                assert '/correr_en_qgis.py" ' in linea, f"{nombre}: {linea}"
    skill = textos["SKILL.md"]
    assert "${CLAUDE_PLUGIN_ROOT}" in skill
    assert _LANZADOR in skill
    for nombre in ("SKILL.md", "correr.py", "README.md", "CONTRIBUTING.md"):
        assert "cygpath -m -s" in textos[nombre], f"{nombre}: falta la ruta corta de QGIS"
    assert (RAIZ / "correr_en_qgis.py").is_file()


def test_aprobaciones_de_nombres_y_src():
    skill = SKILL.read_text(encoding="utf-8")
    ap2 = skill.split("## Aprobación 2 — ")[1].split("## Aprobación 3 — ")[0]
    assert 'registrar(ruta, "nombre: <original> → <aceptado> (Catalogue of Life eXtended Release)", aprobado=True)' in ap2
    ap4 = skill.split("## Aprobación 4 — ")[1].split("## Aprobación 5 — ")[0]
    assert "Vuelve a lanzar `capas`" in ap4
    assert "en paralelo" not in skill.replace("(no en paralelo)", "")
    revisor = (RAIZ / "agents" / "revisor.md").read_text(encoding="utf-8")
    assert "'<versión de QGIS o None>'" not in revisor


def test_skill_modo_en_vivo():
    skill = SKILL.read_text(encoding="utf-8")
    assert "\n## Modo en vivo\n" in skill
    vivo = skill.split("\n## Modo en vivo\n")[1].split("\n## ")[0]
    for texto in ("linea_correr", "sincronizar_cambios", "correcciones_pendientes",
                  "QGIS_MCP_TOKEN", "referencias/qgis-en-vivo.md"):
        assert texto in vivo, f"SKILL.md (Modo en vivo) no menciona {texto}"
    copiar = vivo.split("**Copiar lo hecho a mano:**")[1]
    # guardar sin mirar escribiría en el archivo de otro proyecto del usuario
    assert -1 < copiar.find("get_project_info") < copiar.find("save_project")
    for agente, funcion in (("depurador", "cargar_marcados"), ("capas", "cargar_en_grupo"),
                            ("percepcion-remota", "cargar_en_grupo"), ("cartografo", "componer_mapa")):
        texto = (RAIZ / "agents" / f"{agente}.md").read_text(encoding="utf-8")
        assert "\n## En vivo\n" in texto, f"{agente}: falta la sección En vivo"
        assert funcion in texto.split("\n## En vivo\n")[1].split("\n## ")[0], f"{agente}: {funcion}"


def test_en_mar_tras_remarcar_y_bbox_siempre():
    depurador = (RAIZ / "agents" / "depurador.md").read_text(encoding="utf-8")
    paso2 = depurador.split("## Paso 2")[1].split("## Paso 3")[0]
    assert "vuelve a correr `NN_en_mar`" in paso2  # NN_marcado parte de los crudos y pierde marca_en_mar
    skill = SKILL.read_text(encoding="utf-8")
    assert "nunca dejes `area.bbox` vacío" in skill


def test_fragmentos_del_depurador_sin_keyerror_ni_concat_vacio():
    # auditoría M11: f["fin"] con solo "inicio" en proyecto.yaml; pd.concat([]) con todos los nombres omitidos
    depurador = (RAIZ / "agents" / "depurador.md").read_text(encoding="utf-8")
    assert 'f["fin"]' not in depurador and 'f["inicio"]' not in depurador
    paso1 = depurador.split("## Paso 1")[1].split("## Paso 2")[0]
    assert paso1.index("if not usar:") < paso1.index("pd.concat(gbif")


def test_depurador_lee_campo_con_su_fuente():
    paso2 = (RAIZ / "agents" / "depurador.md").read_text(encoding="utf-8").split("## Paso 2")[1].split("## Paso 3")[0]
    assert "leer_csv_campo(ORIG / archivo, fuente=fuente)" in paso2


def _definiciones(modulo: str) -> dict:
    """{función: nombres de sus argumentos} del archivo de un módulo; así también sirve para los de QGIS."""
    archivo = RAIZ / (modulo.replace(".", "/") + ".py")
    arbol = ast.parse(archivo.read_text(encoding="utf-8"))
    d = {n.name: {a.arg for a in n.args.args + n.args.kwonlyargs} for n in arbol.body if isinstance(n, ast.FunctionDef)}
    for n in arbol.body:  # lo que el módulo importa también se puede importar de él
        if isinstance(n, ast.ImportFrom):
            d.update({a.asname or a.name: None for a in n.names})
        elif isinstance(n, ast.Assign):  # constantes
            d.update({t.id: None for t in n.targets if isinstance(t, ast.Name)})
    return d


def test_codigo_de_la_skill_y_del_modelador_usa_nombres_que_existen():
    for archivo in (SKILL, RAIZ / "agents" / "modelador.md", RAIZ / "agents" / "epidemiologo.md"):
        texto = archivo.read_text(encoding="utf-8")
        bloques = [textwrap.dedent(b) for b in re.findall(r"```python\n(.*?)```", texto, re.S)]
        bloques += re.findall(r'python -X utf8 -c "(.*?)"\n', texto, re.S)
        assert len(bloques) >= 4
        for codigo in bloques:
            arbol, importados = ast.parse(codigo), {}
            for n in ast.walk(arbol):
                if isinstance(n, ast.ImportFrom) and n.module.startswith("mapasbio"):
                    existen = _definiciones(n.module)
                    for a in n.names:
                        assert a.name in existen, f"{archivo.name}: {n.module}.{a.name}"
                        importados[a.name] = existen[a.name]
            for n in ast.walk(arbol):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and importados.get(n.func.id) is not None:
                    assert {k.arg for k in n.keywords} <= importados[n.func.id], f"{archivo.name}: {n.func.id}"
        for nombre in re.findall(r"mapasbio((?:\.\w+)+)\(", texto):  # citados en el texto
            *modulo, funcion = nombre[1:].split(".")
            assert funcion in _definiciones(".".join(["mapasbio", *modulo])), f"{archivo.name}: {nombre}"


def test_aprobacion_8_en_orden():
    skill = SKILL.read_text(encoding="utf-8")
    ap8 = " ".join(skill.split("## Aprobación 8 — ")[1].split("\n## ")[0].split())
    pasos = ["3.11", "[modelos]", "**Especie.**", "¿hay alguno sin publicar", "¿La especie pudo llegar a toda esta área?", "¿Vive también fuera de ella?",
             "¿El uso es comercial?", "| Decisión |", "mapasbio.modelo.linea_modelo(ruta,", "¿Se colecta o se vende?",
             "modelo: el mapa de <especie> se publica (NOM-059)", "mapasbio.modelo.linea_final("]
    assert all(p in ap8 for p in pasos), [p for p in pasos if p not in ap8]
    assert [ap8.index(p) for p in pasos] == sorted(ap8.index(p) for p in pasos)
    assert "modelos de distribución, zoonosis" not in " ".join(skill.split())  # ya no es un pendiente


def test_no_se_promete_que_la_carpeta_del_modelo_es_segura():
    ap8 = " ".join(SKILL.read_text(encoding="utf-8").split("## Aprobación 8 — ")[1].split("\n## ")[0].split())
    modelador, readme = (" ".join((RAIZ / a).read_text(encoding="utf-8").split()) for a in ("agents/modelador.md", "README.md"))
    for texto in (ap8, modelador, readme):
        assert "deducir el cuadro de ~1 km" in texto and "no se ha medido" in texto.lower()
        assert "se puede entregar: no lleva coordenadas" not in texto
    assert "registros reservados en el modelo de <especie>:" in ap8
    assert "rehacer=True" in ap8 and "rehacer=" in modelador


def test_modelador_dice_los_limites():
    texto = " ".join((RAIZ / "agents" / "modelador.md").read_text(encoding="utf-8").split())
    for frase in ("no es probabilidad de presencia", "atrasado(", "secreto_modelos.txt", "Nunca cambies las variables, el grupo o el área",
                  "caminos, permisos, propiedad ni seguridad", "opciones_mapa.json", "15 capas", "`cumple`"):
        assert frase in texto, frase


def test_mapas_del_modelo_solo_los_hace_el_modelador():
    cartografo, modelador = ((RAIZ / "agents" / f"{a}.md").read_text(encoding="utf-8") for a in ("cartografo", "modelador"))
    assert "mapas_modelo" not in cartografo and "07_modelos" not in cartografo
    assert "mapas_modelo(RUTA" in modelador and "capas.json" in modelador


def test_aprobacion_8_casos_que_detienen():
    ap8 = " ".join(SKILL.read_text(encoding="utf-8").split("## Aprobación 8 — ")[1].split("\n## ")[0].split())
    for frase in ("copia del proyecto", "`reproyectar`", "se apartan o se borran", "También en modo en vivo",
                  "no permite uso comercial", '"no sé"'):
        assert frase in ap8, frase
    assert "Los registros y los mapas ya aprobados no cambian" not in ap8


def test_aprobacion_9_en_orden():
    skill = SKILL.read_text(encoding="utf-8")
    ap9 = " ".join(skill.split("## Aprobación 9 — ")[1].split("\n## ")[0].split())
    pasos = ["**Enfermedad.**", "**Fuente de casos**", "**Nivel:**", "**Periodo:**", "**Medida:**", "**Especies encima:**",
             "publicable: <sí|no|no sé>", "**Propuesta.**", "mapasbio.casos.linea_zoonosis(ruta,", "encargo 3",
             "mapa de zoonosis aprobado: "]
    assert all(p in ap9 for p in pasos), [p for p in pasos if p not in ap9]
    assert [ap9.index(p) for p in pasos] == sorted(ap9.index(p) for p in pasos)
    epi = " ".join((RAIZ / "agents" / "epidemiologo.md").read_text(encoding="utf-8").split())
    for texto in (ap9, epi):
        for frase in ("[zoonosis]", "no mide relación", "solo trae el año en curso", "3.1 GB", "53 MB", "ponzoñosos"):
            assert frase in texto, frase
    assert "atrasado(" in epi and "mapa_zoonosis" not in (RAIZ / "agents" / "cartografo.md").read_text(encoding="utf-8")


def test_lista_del_doi_cuenta_los_registros_del_mapa_final():
    # prueba del paso 6: sin las correcciones a mano la lista citaba 31 registros y el mapa tenía 5
    texto = (RAIZ / "agents" / "depurador.md").read_text(encoding="utf-8")
    bloque = next(b for b in re.findall(r"```python\n(.*?)```", texto, re.S) if "conteo_derived_dataset" in b)
    assert "aplicar_correcciones" in bloque and "MANUALES" in bloque
    revisor = (RAIZ / "agents" / "revisor.md").read_text(encoding="utf-8")
    assert "correcciones_manuales.csv" in revisor[revisor.index("gbif_derived_dataset.csv"):][:600]


def test_skill_comprueba_que_mapasbio_es_el_del_plugin():
    # prueba del paso 6: el Python normal usaba otra copia de mapasbio que la del plugin, sin aviso
    texto = SKILL.read_text(encoding="utf-8")
    assert "mapasbio.__file__" in texto and "otra copia" in texto


def test_instrucciones_tras_la_prueba_del_paso_6():
    # el revisor buscó fuentes.md dentro del proyecto; el cartógrafo no escribió su informe en vivo;
    # recortar un solo lado de la extensión no quitaba las cuñas grises (se ensancha desde el centro)
    revisor = (RAIZ / "agents" / "revisor.md").read_text(encoding="utf-8")
    assert "<RAIZ_PLUGIN>/skills/mapas-biodiversidad/referencias/fuentes.md" in revisor
    cartografo = (RAIZ / "agents" / "cartografo.md").read_text(encoding="utf-8")
    assert "también en modo en vivo" in cartografo and "desde el centro" in cartografo
