import json

import pandas as pd

from mapasbio.proyecto import crear_proyecto, registrar
from mapasbio.revision import escribir_informe, redactar_metodos, revisar_proyecto

IA = ("El procesamiento y la cartografía se apoyaron en Claude (Anthropic) mediante el plugin "
      "mapas-biodiversidad-qgis; todas las decisiones fueron revisadas y aprobadas por los autores.")


def _json(p, datos):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(datos), encoding="utf-8")


def _limpio(tmp_path):
    """Proyecto completo y sin problemas."""
    crear_proyecto(tmp_path, {"especies": ["Bufo marinus"], "area": {"bbox": [-89.5, 20.5, -88.5, 21.3]},
                              "fuentes": ["gbif"], "autor": "A. Autor"})
    pd.DataFrame([{"nombre_original": "Bufo marinus", "nombre_aceptado": "Rhinella marina",
                   "autoridad": "x", "estado": "SINONIMO", "confianza": 99, "fuente": "GBIF Backbone",
                   "fecha_consulta": "2026-01-02"}]).to_csv(tmp_path / "01_taxonomia" / "nombres.csv", index=False)
    registrar(tmp_path, "exclusión: sin_coordenadas", aprobado=True)
    _json(tmp_path / "02_depuracion" / "exclusiones.json",
          {"motivos": ["sin_coordenadas"], "conteos": {"sin_coordenadas": 3}})
    (tmp_path / "02_depuracion" / "limpio.csv").write_text("lat,lon\n20.6,-89\n", encoding="utf-8")
    (tmp_path / "00_originales" / "gbif_2026-01-03.csv").write_text("x\n", encoding="utf-8")
    _json(tmp_path / "03_capas" / "capas.json",
          [{"ruta": "a.shp", "crs": "EPSG:32616", "fuente": "INEGI", "licencia": "CC-BY", "fecha": "2026-01-01"}])
    for e in ("qgz", "png", "pdf"):
        (tmp_path / "05_mapas" / f"mapa.{e}").write_bytes(b"x")
    _json(tmp_path / "05_mapas" / "mapa.json",
          {"qgz": "05_mapas/mapa.qgz", "png": "05_mapas/mapa.png", "pdf": "05_mapas/mapa.pdf", "faltantes": []})
    (tmp_path / "scripts" / "mapa.py").write_text("print(1)\n", encoding="utf-8")
    return tmp_path


def _temas(p):
    return [(x["gravedad"], x["tema"]) for x in revisar_proyecto(p)]


def test_proyecto_limpio_sin_problemas(tmp_path):
    assert revisar_proyecto(_limpio(tmp_path)) == []


def test_detecta_nombre_sin_resolver(tmp_path):
    p = _limpio(tmp_path)
    pd.DataFrame([{"nombre_original": "Foo bar", "estado": "NO_ENCONTRADO"}]).to_csv(
        p / "01_taxonomia" / "nombres.csv", index=False)
    r = revisar_proyecto(p)
    assert r[0]["gravedad"] == "ALTA" and "Foo bar" in r[0]["detalle"]


def test_detecta_exclusion_sin_aprobar(tmp_path):
    p = _limpio(tmp_path)
    _json(p / "02_depuracion" / "exclusiones.json",
          {"motivos": ["sin_coordenadas", "en_mar"], "conteos": {"sin_coordenadas": 3, "en_mar": 2}})
    r = revisar_proyecto(p)
    assert len(r) == 1 and r[0]["gravedad"] == "ALTA" and "en_mar" in r[0]["detalle"]


def test_detecta_src_distinto(tmp_path):
    p = _limpio(tmp_path)
    _json(p / "03_capas" / "capas.json",
          [{"ruta": "a.shp", "crs": "EPSG:4326", "fuente": "INEGI", "licencia": "CC-BY", "fecha": "x"}])
    assert _temas(p) == [("MEDIA", "SRC")]


def test_detecta_capa_sin_fuente_o_licencia(tmp_path):
    p = _limpio(tmp_path)
    _json(p / "03_capas" / "capas.json",
          [{"ruta": "a.shp", "crs": "EPSG:32616", "fuente": "", "licencia": "", "fecha": "x"}])
    assert _temas(p) == [("MEDIA", "Capas sin fuente o licencia")]


def test_detecta_exportaciones_faltantes(tmp_path):
    p = _limpio(tmp_path)
    (p / "05_mapas" / "mapa.pdf").unlink()
    _json(p / "05_mapas" / "mapa.json",
          {"qgz": "05_mapas/mapa.qgz", "png": "05_mapas/mapa.png", "pdf": "05_mapas/mapa.pdf",
           "faltantes": ["leyenda"]})
    r = revisar_proyecto(p)
    assert [x["gravedad"] for x in r] == ["ALTA", "ALTA"]
    assert any("leyenda" in x["detalle"] for x in r) and any("pdf" in x["detalle"] for x in r)


def test_detecta_imagen_sin_credito(tmp_path):
    p = _limpio(tmp_path)
    (p / "05_mapas" / "creditos.csv").write_text("imagen,credito\nsil.png,\n", encoding="utf-8")
    assert _temas(p) == [("MEDIA", "Imágenes sin crédito")]


def test_detecta_scripts_ausentes(tmp_path):
    p = _limpio(tmp_path)
    (p / "scripts" / "mapa.py").unlink()
    assert _temas(p) == [("BAJA", "Scripts")]


def test_entradas_faltantes_son_problemas_y_orden(tmp_path):
    crear_proyecto(tmp_path, {})
    r = revisar_proyecto(tmp_path)
    temas = {x["tema"] for x in r}
    assert {"Taxonomía", "Mapa"} <= temas
    assert [x["gravedad"] for x in r] == sorted((x["gravedad"] for x in r), key=["ALTA", "MEDIA", "BAJA"].index)


def test_metodos_incluye_ia_y_fuentes(tmp_path):
    m = redactar_metodos(_limpio(tmp_path), "3.34")
    assert IA in m and "\n" not in m
    for s in ("gbif", "2026-01-03", "GBIF Backbone", "sin_coordenadas", "3", "EPSG:32616", "QGIS 3.34"):
        assert s in m
    assert "QGIS (versión LTR)" in redactar_metodos(tmp_path)


def test_metodos_con_proyecto_vacio(tmp_path):
    crear_proyecto(tmp_path, {})
    assert IA in redactar_metodos(tmp_path)


def test_escribir_informe_sobrescribe(tmp_path):
    p = _limpio(tmp_path)
    (p / "informes").mkdir(exist_ok=True)
    (p / "informes" / "revision.md").write_text("viejo", encoding="utf-8")
    d = escribir_informe(p, revisar_proyecto(p), redactar_metodos(p))
    t = d.read_text(encoding="utf-8")
    assert d == p / "informes" / "revision.md" and "viejo" not in t and IA in t
