import hashlib
import json
import re
import shutil
import sys

import pandas as pd
import pytest
import test_casos as tc
import test_modelo as tm
import yaml
from test_modelo import mundo  # noqa: F401

from mapasbio import casos, modelo, web
from mapasbio.mapa_opciones import guardar_opciones, huella_fondo
from mapasbio.proyecto import crear_proyecto, registrar, huella_mapa_casos
from mapasbio.revision import FRASE_IA, FRASE_ALTERNA, escribir_informe, redactar_metodos, revisar_proyecto

IA = ("El procesamiento y la cartografía se apoyaron en Claude (Anthropic) mediante el plugin "
      "mapas-biodiversidad-qgis; todas las decisiones fueron revisadas y aprobadas por los autores.")


def _json(p, datos):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(datos), encoding="utf-8")


def _nom059(tmp_path, especie, c2010="", c2026="", coincidencia="", coincidencia_2026=None):
    pd.DataFrame([{"nombre_aceptado": especie, "categoria_2010": c2010, "categoria_2026": c2026,
                   "coincidencia_2010": coincidencia if c2010 else "",
                   "coincidencia_2026": (coincidencia_2026 or coincidencia) if c2026 else "", "detalle": "d"}]).to_csv(
        tmp_path / "01_taxonomia" / "nom059.csv", index=False)


def _limpio(tmp_path):
    """Proyecto completo y sin problemas."""
    crear_proyecto(tmp_path, {"especies": ["Bufo marinus"], "area": {"bbox": [-89.5, 20.5, -88.5, 21.3]},
                              "fuentes": ["gbif"], "autor": "A. Autor"})
    pd.DataFrame([{"nombre_original": "Bufo marinus", "nombre_aceptado": "Rhinella marina",
                   "autoridad": "x", "estado": "SINONIMO", "confianza": 99, "fuente": "GBIF Backbone",
                   "fecha_consulta": "2026-01-02"}]).to_csv(tmp_path / "01_taxonomia" / "nombres.csv", index=False)
    registrar(tmp_path, "nombre: Bufo marinus → Rhinella marina (GBIF Backbone Taxonomy)", aprobado=True)
    _nom059(tmp_path, "Rhinella marina")
    registrar(tmp_path, "exclusión: sin_coordenadas", aprobado=True)
    _json(tmp_path / "02_depuracion" / "exclusiones.json",
          {"motivos": ["sin_coordenadas"], "conteos": {"sin_coordenadas": 3}, "total": 10, "conservados": 7})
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


def test_original_en_otro_src_no_es_hallazgo(tmp_path):
    p = _limpio(tmp_path)
    _json(p / "03_capas" / "capas.json",
          [{"ruta": "00_originales/capas/chelsa/bio01_ab.tif", "crs": "EPSG:4326", "fuente": "CHELSA",
            "licencia": "CC0 1.0", "fecha": "x"}])
    assert _temas(p) == []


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
    crear_proyecto(tmp_path, {})  # sin taxonomía ni depuración no se afirma que todo se aprobó (auditoría M3)
    m = redactar_metodos(tmp_path)
    assert FRASE_ALT in m and IA not in m


def test_escribir_informe_sobrescribe(tmp_path):
    p = _limpio(tmp_path)
    (p / "informes").mkdir(exist_ok=True)
    (p / "informes" / "revision.md").write_text("viejo", encoding="utf-8")
    d = escribir_informe(p, revisar_proyecto(p), redactar_metodos(p))
    t = d.read_text(encoding="utf-8")
    assert d == p / "informes" / "revision.md" and "viejo" not in t and IA in t


def _temas_alta(p):
    return [x["tema"] for x in revisar_proyecto(p) if x["gravedad"] == "ALTA"]


def test_archivos_corruptos_son_problema_alta(tmp_path):
    for rel, texto, tema in [
        ("02_depuracion/exclusiones.json", "{no json", "Depuración"),
        ("03_capas/capas.json", "{}", "Capas"),
        ("03_capas/capas.json", "[1, 2]", "Capas"),
        ("05_mapas/mapa.json", "[1]", "Mapa"),
        ("01_taxonomia/nombres.csv", "a,b\n1,2\n", "Taxonomía"),
        ("05_mapas/creditos.csv", "x,y\n1,2\n", "Créditos"),
        ("proyecto.yaml", "a: [", "Configuración"),
    ]:
        p = _limpio(tmp_path / rel.replace("/", "_"))
        (p / rel).write_text(texto, encoding="utf-8")
        r = revisar_proyecto(p)
        assert any(x["gravedad"] == "ALTA" and x["tema"] == tema for x in r), rel
        redactar_metodos(p)  # tampoco falla


def test_exclusion_exacta(tmp_path):
    p = _limpio(tmp_path)
    registrar(p, "exclusión: en_mar_x", aprobado=True)
    _json(p / "02_depuracion" / "exclusiones.json", {"motivos": ["en_mar"], "conteos": {"en_mar": 1}})
    r = revisar_proyecto(p)
    assert len(r) == 1 and "en_mar" in r[0]["detalle"]


def test_taxonomia_incompleta(tmp_path):
    p = _limpio(tmp_path)
    (p / "proyecto.yaml").write_text(
        "especies: [Bufo marinus, Hyla nueva]\narea: {bbox: [-89.5, 20.5, -88.5, 21.3]}\n", encoding="utf-8")
    r = revisar_proyecto(p)
    assert [x["tema"] for x in r] == ["Taxonomía incompleta"] and "Hyla nueva" in r[0]["detalle"]
    (p / "01_taxonomia" / "nombres.csv").write_text("nombre_original,estado\n", encoding="utf-8")
    assert "Taxonomía incompleta" in _temas_alta(p)


def test_metodos_no_sobredeclara(tmp_path):
    p = _limpio(tmp_path)
    registrar(p, "nombre: A a → A z (GBIF)", aprobado=True)
    pd.DataFrame([{"nombre_original": "A a", "nombre_aceptado": "A z", "estado": "SINONIMO", "fuente": "GBIF"},
                  {"nombre_original": "B b", "estado": "REVISAR", "fuente": "GBIF"}]).to_csv(
        p / "01_taxonomia" / "nombres.csv", index=False)
    _json(p / "02_depuracion" / "exclusiones.json",
          {"motivos": ["sin_coordenadas", "en_mar"], "conteos": {"sin_coordenadas": 1, "en_mar": 2}})
    m = redactar_metodos(p)
    assert "se resolvió 1 nombre, 1 de ellos sinónimo actualizado" in m
    assert "1 quedó pendiente de revisión" in m
    assert "con aprobación de los autores, los registros con los criterios: sin_coordenadas (1 registro)" in m
    assert "sin aprobación registrada: en_mar (2 registros)" in m


FRASE_ALT = ("El procesamiento y la cartografía se apoyaron en Claude (Anthropic) mediante el plugin "
             "mapas-biodiversidad-qgis; las decisiones de los autores constan en la bitácora del proyecto.")


def test_bitacora_corrupta(tmp_path):
    p = _limpio(tmp_path)
    (p / "bitacora.md").write_bytes(b"\xff\xfe\x80\x81")
    r = revisar_proyecto(p)
    assert any(x["gravedad"] == "ALTA" and "bitacora.md" in x["detalle"] for x in r)
    assert any("sin_coordenadas" in x["detalle"] for x in r)  # motivo tratado como no aprobado
    assert "sin aprobación registrada: sin_coordenadas" in redactar_metodos(p)


def test_forma_incorrecta_dentro_de_archivos(tmp_path):
    casos = [
        ("02_depuracion/exclusiones.json", {"motivos": "en_mar"}),
        ("02_depuracion/exclusiones.json", {"motivos": [["x"]]}),
        ("05_mapas/mapa.json", {"qgz": "05_mapas/mapa.qgz", "png": "05_mapas/mapa.png",
                                "pdf": "05_mapas/mapa.pdf", "faltantes": 5}),
        ("05_mapas/mapa.json", {"qgz": "05_mapas/mapa.qgz", "png": "05_mapas/mapa.png",
                                "pdf": "05_mapas/mapa.pdf", "faltantes": [], "siluetas": [["x"]]}),
    ]
    for i, (rel, datos) in enumerate(casos):
        p = _limpio(tmp_path / str(i))
        _json(p / rel, datos)
        r = revisar_proyecto(p)
        assert any(x["gravedad"] == "ALTA" and "formato inesperado" in x["detalle"] for x in r), (i, r)
        redactar_metodos(p)
    p = _limpio(tmp_path / "esp")
    (p / "proyecto.yaml").write_text("especies: [[a], b]\n", encoding="utf-8")
    assert any(x["gravedad"] == "ALTA" and "formato inesperado" in x["detalle"] for x in revisar_proyecto(p))


def test_frase_ia_segun_pendientes(tmp_path):
    p = _limpio(tmp_path)
    assert IA in redactar_metodos(p) and FRASE_ALT not in redactar_metodos(p)
    pd.DataFrame([{"nombre_original": "B b", "estado": "REVISAR"}]).to_csv(
        p / "01_taxonomia" / "nombres.csv", index=False)
    m = redactar_metodos(p)
    assert FRASE_ALT in m and IA not in m
    q = _limpio(tmp_path / "otro")
    _json(q / "02_depuracion" / "exclusiones.json", {"motivos": ["en_mar"], "conteos": {}})
    m = redactar_metodos(q)
    assert FRASE_ALT in m and IA not in m


def test_sinonimo_sin_aprobacion(tmp_path):
    p = _limpio(tmp_path)
    pd.DataFrame([{"nombre_original": "Bufo marinus", "nombre_aceptado": "Rhinella marina", "estado": "SINONIMO",
                   "fuente": "GBIF"},
                  {"nombre_original": "Hyla x", "nombre_aceptado": "Dryophytes x", "estado": "SINONIMO",
                   "fuente": "GBIF"}]).to_csv(p / "01_taxonomia" / "nombres.csv", index=False)
    (p / "proyecto.yaml").write_text("especies: [Bufo marinus, Hyla x]\narea: {bbox: [-89.5, 20.5, -88.5, 21.3]}\n"
                                     "fuentes: [gbif]\n", encoding="utf-8")
    pd.DataFrame([{"nombre_aceptado": e, "categoria_2010": "", "categoria_2026": "", "coincidencia_2010": "",
                   "coincidencia_2026": ""}
                  for e in ("Rhinella marina", "Dryophytes x")]).to_csv(p / "01_taxonomia" / "nom059.csv", index=False)
    r = revisar_proyecto(p)
    assert len(r) == 1 and r[0]["gravedad"] == "ALTA" and r[0]["tema"] == "Taxonomía"
    assert "Hyla x" in r[0]["detalle"] and "Bufo" not in r[0]["detalle"]
    m = redactar_metodos(p)
    assert "se resolvió 1 nombre, 1 de ellos sinónimo actualizado" in m
    assert "1 quedó pendiente de revisión" in m
    assert FRASE_ALT in m and IA not in m


def test_entrada_ilegible_usa_frase_alterna(tmp_path):
    for rel, texto in [("01_taxonomia/nombres.csv", "a,b\n1,2\n"),
                       ("02_depuracion/exclusiones.json", "{no json"),
                       ("02_depuracion/exclusiones.json", '{"motivos": "en_mar"}'),
                       ("proyecto.yaml", "a: [")]:
        p = _limpio(tmp_path / rel.replace("/", "_").replace('"', ""))
        assert IA in redactar_metodos(p)
        (p / rel).write_text(texto, encoding="utf-8")
        m = redactar_metodos(p)
        assert FRASE_ALT in m and IA not in m, rel


def test_metodos_da_n_final(tmp_path):
    p = _limpio(tmp_path)
    assert "se conservaron 7 de 10 registros" in redactar_metodos(p)
    _json(p / "02_depuracion" / "exclusiones.json", {"motivos": ["sin_coordenadas"], "conteos": {"sin_coordenadas": 3}})
    m = redactar_metodos(p)  # archivo de versión anterior: sin N final, sin error
    assert "se conservaron" not in m and IA in m


def test_metodos_cita_capas_fechas_unicas_y_marcas_conservadas(tmp_path):
    # primera corrida real: no citaba las capas, repetía la fecha y callaba lo conservado a propósito
    p = _limpio(tmp_path)
    (p / "00_originales" / "gbif_2026-01-03_2.csv").write_text("x\n", encoding="utf-8")
    (p / "02_depuracion" / "limpio.csv").write_text(
        "lat,lon,marca_atipico_geografico,marca_en_mar\n20.6,-89,True,False\n20.7,-89,True,True\n",
        encoding="utf-8")
    m = redactar_metodos(p)
    assert "gbif (descargado el 2026-01-03)" in m
    assert "Capas geográficas: INEGI (CC-BY)." in m
    assert "atipico_geografico (2 registros)" in m and "en_mar (1 registro)" in m
    assert "se conservaron por decisión de los autores" in m


def test_metodos_cita_originales_solo_si_se_pidieron(tmp_path):
    p = _limpio(tmp_path)
    clima = "00_originales/capas/chelsa/bio01_ab.tif"
    _json(p / "03_capas" / "capas.json",
          [{"ruta": "03_capas/vector/e.gpkg", "crs": "EPSG:32616", "fuente": "INEGI", "licencia": "CC-BY"},
           {"ruta": clima, "crs": "EPSG:4326", "fuente": "CHELSA", "licencia": "CC0 1.0"}])
    assert "Capas geográficas: INEGI (CC-BY)." in redactar_metodos(p)
    for pedida in (clima, {"ruta": str(p / clima), "nombre": "Temperatura"}):
        _json(p / "05_mapas" / "opciones_mapa.json", {"capas": ["03_capas/vector/e.gpkg", pedida]})
        assert "Capas geográficas: INEGI (CC-BY); CHELSA (CC0 1.0)." in redactar_metodos(p)


def test_metodos_correccion_de_escritura_y_composicion_por_fuente(tmp_path):
    # segunda corrida real: "Paraphiddipus" -> "Paraphidippus" se describía como "sinónimo actualizado"
    p = _limpio(tmp_path)
    pd.DataFrame([{"nombre_original": "Bufo marinus", "nombre_aceptado": "Rhinella marina", "autoridad": "x",
                   "estado": "SINONIMO", "confianza": 0, "fuente": "Amphibian Species of the World",
                   "fecha_consulta": "2026-01-02", "nota": "corrección de escritura"}]).to_csv(
        p / "01_taxonomia" / "nombres.csv", index=False)
    (p / "02_depuracion" / "limpio.csv").write_text(
        "lat,lon,fuente\n20.6,-89,iNaturalist\n20.7,-89,iNaturalist\n20.8,-89,GBIF\n", encoding="utf-8")
    m = redactar_metodos(p)
    assert "1 corrección de escritura" in m and "sinónimo" not in m
    assert "por fuente: iNaturalist (2), GBIF (1)" in m


def test_revision_pendientes_es_alta(tmp_path):
    raiz = _limpio(tmp_path)
    (raiz / "02_depuracion" / "correcciones_pendientes.csv").write_text(
        "id_registro,accion,lat_antes,lon_antes,lat,lon,especie,motivo,fecha\n"
        "1,mover,20.6,-89,20.7,-89,,,\n2,borrar,20.6,-89,,,,,\n", encoding="utf-8")
    assert {"gravedad": "ALTA", "tema": "Registros", "detalle": "2 cambios manuales sin aprobar "
            "(02_depuracion/correcciones_pendientes.csv)."} in revisar_proyecto(raiz)


def test_metodos_menciona_correcciones(tmp_path):
    raiz = _limpio(tmp_path)
    (raiz / "02_depuracion" / "correcciones_manuales.csv").write_text(
        "id_registro,accion,lat_antes,lon_antes,lat,lon,especie,motivo,fecha\n"
        "1,mover,20.6,-89,20.7,-89,,ejemplar revisado,2026-12-21\n2,borrar,20.6,-89,,,,duplicado,2026-12-21\n"
        "3,borrar,20.6,-89,,,,duplicado,2026-12-21\n", encoding="utf-8")
    texto = redactar_metodos(raiz)
    assert ("Después de la depuración se corrigieron a mano, con aprobación y motivo de los autores: "
            "1 registro movido, 2 registros borrados (detalle en 02_depuracion/correcciones_manuales.csv).") in texto
    assert IA in texto


def test_metodos_con_correcciones_da_el_total_del_mapa_final(tmp_path):
    raiz = _limpio(tmp_path)
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,especie,lat,lon\n1,A,20.6,-89\n2,A,20.7,-89\n3,A,20.8,-89\n4,A,20.9,-89\n", encoding="utf-8")
    (raiz / "02_depuracion" / "correcciones_manuales.csv").write_text(
        "id_registro,accion,lat_antes,lon_antes,lat,lon,especie,motivo,fecha\n"
        "1,mover,20.6,-89,20.65,-89,A,ejemplar revisado,2026-12-21\n2,borrar,20.7,-89,,,A,duplicado,2026-12-21\n"
        "3,borrar,20.8,-89,,,A,duplicado,2026-12-21\nmanual-1,agregar,,,21.0,-89,A,visto en campo,2026-12-21\n",
        encoding="utf-8")
    assert "Quedaron 3 registros en el mapa final." in redactar_metodos(raiz)


def test_metodos_sin_correcciones_no_da_el_total(tmp_path):
    assert "mapa final" not in redactar_metodos(_limpio(tmp_path))


def test_metodos_no_cuenta_en_el_mapa_final_los_registros_sin_coordenadas(tmp_path):
    raiz = _limpio(tmp_path)
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,especie,lat,lon\n1,A,20.6,-89\n2,A,20.7,-89\n3,A,,\n4,A,95,-89\n", encoding="utf-8")
    (raiz / "02_depuracion" / "correcciones_manuales.csv").write_text(
        "id_registro,accion,lat_antes,lon_antes,lat,lon,especie,motivo,fecha\n"
        "2,borrar,20.7,-89,,,A,duplicado,2026-12-21\n", encoding="utf-8")
    assert ("Quedó 1 registro en el mapa final (2 registros de limpio.csv sin coordenadas válidas no se "
            "dibujaron).") in redactar_metodos(raiz)


def test_metodos_sin_correcciones_dice_cuantos_no_se_dibujaron(tmp_path):
    raiz = _limpio(tmp_path)
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,especie,lat,lon\n1,A,20.6,-89\n2,A,NA,-89\n", encoding="utf-8")
    texto = redactar_metodos(raiz)
    assert "1 registro de limpio.csv sin coordenadas válidas no se dibujó en el mapa." in texto
    assert "mapa final" not in texto


def test_revision_marca_especies_de_limpio_sin_nombre_aprobado(tmp_path):
    # auditoría C2: un nombre que no pasó por la Aprobación 2 saldría como especie aparte en la leyenda
    p = _limpio(tmp_path)
    (p / "02_depuracion" / "limpio.csv").write_text(
        "lat,lon,especie\n20.6,-89,Rhinella marina\n20.7,-89,Bufo marinus\n20.8,-89,Rhinella marina marina\n",
        encoding="utf-8")
    r = revisar_proyecto(p)
    assert [(x["gravedad"], x["tema"]) for x in r] == [("ALTA", "Taxonomía")]
    assert "Bufo marinus (1 registro)" in r[0]["detalle"] and "Rhinella marina marina (1 registro)" in r[0]["detalle"]
    assert "Rhinella marina (" not in r[0]["detalle"]


def test_metodos_reporta_umbrales_de_cada_criterio(tmp_path):
    # auditoría I10
    p = _limpio(tmp_path)
    motivos = ["incertidumbre_alta", "duplicado", "atipico_geografico", "en_mar", "fuera_del_area",
               "fuera_de_fechas", "coord_cero"]
    for m in motivos:
        registrar(p, f"exclusión: {m}", aprobado=True)
    _json(p / "02_depuracion" / "exclusiones.json",
          {"motivos": motivos, "conteos": {m: 1 for m in motivos}, "total": 10, "conservados": 3,
           "parametros": {"umbral_incertidumbre_m": 10000, "decimales_duplicado": 3, "umbral_atipico_km": 100,
                          "margen_en_mar_m": 2000, "margen_fuera_del_area_m": 0,
                          "fechas": ["2000-01-01", "2020-12-31"]}})
    m = redactar_metodos(p)
    assert "incertidumbre_alta (incertidumbre declarada de 10 km o más; 1 registro)" in m
    assert "duplicado (misma especie y fecha a menos de ~111 m; 1 registro)" in m
    assert ("atipico_geografico (a más de 100 km del registro más cercano de la misma especie, "
            "en especies con al menos 10 registros; 1 registro)") in m
    assert "en_mar (a más de 2 km de tierra; 1 registro)" in m
    assert "fuera_del_area (fuera del polígono del área de estudio; 1 registro)" in m
    assert "fuera_de_fechas (fuera del periodo del 2000-01-01 al 2020-12-31; 1 registro)" in m
    assert "coord_cero (1 registro)" in m


def test_metodos_reporta_umbrales_de_coordenadas_sospechosas(tmp_path):
    p = _limpio(tmp_path)
    motivos = ["cerca_de_capital", "cerca_de_centroide", "cerca_de_institucion"]
    for m in motivos:
        registrar(p, f"exclusión: {m}", aprobado=True)
    _json(p / "02_depuracion" / "exclusiones.json",
          {"motivos": motivos, "conteos": {m: 1 for m in motivos},
           "parametros": {"umbral_capital_m": 1000, "umbral_centroide_m": 1000, "umbral_institucion_m": 100}})
    m = redactar_metodos(p)
    assert "cerca_de_capital (a 1 km o menos de una capital" in m
    assert "cerca_de_centroide (a 1 km o menos del centroide de un estado o país" in m
    assert "cerca_de_institucion (a 100 m o menos de una institución" in m
    assert "observaciones de iNaturalist" in m


def test_metodos_sin_parametros_omite_umbrales(tmp_path):
    p = _limpio(tmp_path)
    registrar(p, "exclusión: incertidumbre_alta", aprobado=True)
    _json(p / "02_depuracion" / "exclusiones.json",
          {"motivos": ["incertidumbre_alta"], "conteos": {"incertidumbre_alta": 4}, "parametros": "x"})
    m = redactar_metodos(p)
    assert "incertidumbre_alta (4 registros)" in m and IA in m


def test_revision_avisa_cadena_de_nombres_aprobados(tmp_path):
    p = _limpio(tmp_path)
    pd.DataFrame([{"nombre_original": "Bufo marinus", "nombre_aceptado": "Rhinella marina", "estado": "SINONIMO"},
                  {"nombre_original": "Rhinella marina", "nombre_aceptado": "Rhinella horribilis",
                   "estado": "SINONIMO"}]).to_csv(p / "01_taxonomia" / "nombres.csv", index=False)
    registrar(p, "nombre: Rhinella marina → Rhinella horribilis (ASW)", aprobado=True)
    r = [x for x in revisar_proyecto(p) if x["gravedad"] == "MEDIA"]
    assert len(r) == 1 and "Bufo marinus → Rhinella marina" in r[0]["detalle"]


def test_metodos_describe_base_no_silvestre(tmp_path):
    # auditoría 2026-12-22, tanda B2 (I6): el criterio se explica aunque exclusiones.json no traiga parametros
    p = _limpio(tmp_path)
    registrar(p, "exclusión: base_no_silvestre", aprobado=True)
    _json(p / "02_depuracion" / "exclusiones.json",
          {"motivos": ["base_no_silvestre"], "conteos": {"base_no_silvestre": 2}})
    m = redactar_metodos(p)
    assert ("base_no_silvestre (fósiles o ejemplares vivos en colecciones, como zoológicos o jardines botánicos, "
            "según el basisOfRecord de GBIF: FOSSIL_SPECIMEN o LIVING_SPECIMEN; 2 registros)") in m


def test_metodos_fuentes_sin_repetir_y_solo_crudos_usados(tmp_path):
    # auditoría M2: "iNaturalist/NaturaLista" de la configuración y el prefijo "iNaturalist" del archivo son
    # la misma fuente; las fechas son las de los crudos que usó la depuración (exclusiones.json["crudos"])
    p = _limpio(tmp_path)
    (p / "proyecto.yaml").write_text("especies: [Bufo marinus]\narea: {bbox: [-89.5, 20.5, -88.5, 21.3]}\n"
                                     "fuentes: [GBIF, iNaturalist/NaturaLista]\n", encoding="utf-8")
    for n in ("GBIF_2026-12-20.csv", "GBIF_2026-12-21.csv", "iNaturalist_2026-12-21.csv"):
        (p / "00_originales" / n).write_text("x\n", encoding="utf-8")
    m = redactar_metodos(p)  # sin la lista de crudos (proyectos de antes): todas las fechas
    assert "GBIF (descargado el 2026-01-03, 2026-12-20, 2026-12-21); iNaturalist/NaturaLista (descargado el " \
           "2026-12-21)." in m
    assert m.count("iNaturalist") == 1 and m.count("GBIF (") == 1
    _json(p / "02_depuracion" / "exclusiones.json",
          {"motivos": ["sin_coordenadas"], "conteos": {"sin_coordenadas": 3}, "total": 10, "conservados": 7,
           "crudos": ["iNaturalist_2026-12-21.csv", "GBIF_2026-12-21.csv", "campo.csv"]})
    m = redactar_metodos(p)
    assert "GBIF (descargado el 2026-12-21); iNaturalist/NaturaLista (descargado el 2026-12-21)." in m


def test_metodos_sin_taxonomia_o_depuracion_no_afirma_todo_aprobado(tmp_path):
    # auditoría M3: sin nombres.csv o sin exclusiones.json no hay decisiones que respalden la frase
    for rel in ("01_taxonomia/nombres.csv", "02_depuracion/exclusiones.json"):
        p = _limpio(tmp_path / rel.replace("/", "_"))
        assert IA in redactar_metodos(p)
        (p / rel).unlink()
        m = redactar_metodos(p)
        assert FRASE_ALT in m and IA not in m, rel


def test_metodos_fuente_configurada_sin_crudo_usado(tmp_path):
    # revisión de la tanda C: con la lista de crudos, una fuente de proyecto.yaml sin archivo usado se dice
    p = _limpio(tmp_path)
    (p / "proyecto.yaml").write_text("especies: [Bufo marinus]\narea: {bbox: [-89.5, 20.5, -88.5, 21.3]}\n"
                                     "fuentes: [GBIF, iNaturalist/NaturaLista]\n", encoding="utf-8")
    (p / "00_originales" / "GBIF_2026-12-21.csv").write_text("x\n", encoding="utf-8")
    assert "iNaturalist/NaturaLista." in redactar_metodos(p)  # sin la lista: como antes
    _json(p / "02_depuracion" / "exclusiones.json",
          {"motivos": ["sin_coordenadas"], "conteos": {"sin_coordenadas": 3}, "total": 10, "conservados": 7,
           "crudos": ["GBIF_2026-12-21.csv"]})
    assert "GBIF (descargado el 2026-12-21); iNaturalist/NaturaLista (sin registros)." in redactar_metodos(p)


def test_metodos_periodo_con_un_solo_extremo(tmp_path):
    # revisión de la tanda C: fechas con solo inicio o solo fin
    p = _limpio(tmp_path)
    registrar(p, "exclusión: fuera_de_fechas", aprobado=True)
    for fechas, texto in ((["2000-01-01", None], "fuera del periodo desde el 2000-01-01"),
                          ([None, "2020-12-31"], "fuera del periodo hasta el 2020-12-31")):
        _json(p / "02_depuracion" / "exclusiones.json",
              {"motivos": ["fuera_de_fechas"], "conteos": {"fuera_de_fechas": 2}, "total": 10, "conservados": 8,
               "parametros": {"fechas": fechas}})
        assert texto in redactar_metodos(p)


def test_metodos_menciona_aoo_y_eoo_solo_si_estan_calculadas(tmp_path):
    p = _limpio(tmp_path)
    antes = redactar_metodos(p)
    assert "AOO" not in antes
    areas = p / "informes" / "areas_uicn.csv"
    areas.write_bytes(b"\xff\xfe\x00")  # ilegible: ni se menciona ni rompe
    assert redactar_metodos(p) == antes
    areas.write_text("especie,registros,coordenadas_distintas,ocultos,aoo_km2,eoo_km2,eoo_igualada\n"
                     "Rhinella marina,1,1,0,4,4.0,True\n", encoding="utf-8")
    m = redactar_metodos(p)
    assert "AOO" in m and "EOO" in m and "fuera del área de estudio" in m and "umbrales de la UICN" in m
    assert "con los registros conservados" in m and "ocultas" not in m
    areas.write_text("especie,registros,coordenadas_distintas,ocultos,aoo_km2,eoo_km2,eoo_igualada\n"
                     "Rhinella marina,2,2,1,4,4.0,True\n", encoding="utf-8")
    assert "coordenadas ocultas no se usaron para la AOO y sí para la EOO" in redactar_metodos(p)


def _nom(tmp_path):
    return [p for p in revisar_proyecto(tmp_path) if p["tema"].startswith("NOM-059")]


@pytest.mark.parametrize("c2010, c2026, coincidencia, linea", [
    ("P", "P", "nombre", "P"),
    ("", "A", "sinónimo por confirmar", "A"),
    ("E", "", "solo subespecie", "E"),
    ("Pr", "A", "nombre", "A"),  # si difieren, la línea lleva la de mayor riesgo (E > P > A > Pr)
    ("P", "Pr", "nombre", "P"),
])
def test_nom059_listada_pide_la_linea_de_localidades(tmp_path, c2010, c2026, coincidencia, linea):
    _limpio(tmp_path)
    _nom059(tmp_path, "Rhinella marina", c2010, c2026, coincidencia)
    exacta = f"localidades: Rhinella marina se publican (NOM-059: {linea})"
    (p,) = _nom(tmp_path)
    assert p["gravedad"] == "MEDIA" and p["tema"] == "NOM-059"
    assert f"«{exacta}»" in p["detalle"] and coincidencia in p["detalle"] and "solo aplica en México" in p["detalle"]
    for lista, cat in (("2010", c2010), ("2026", c2026)):
        assert (f"{lista}: {cat} ({coincidencia})" if cat else f"{lista}: no listada") in p["detalle"]
    registrar(tmp_path, exacta)  # una ACCIÓN no cuenta como aprobación
    assert _nom(tmp_path)
    registrar(tmp_path, exacta, aprobado=True)
    assert _nom(tmp_path) == []


@pytest.mark.parametrize("bbox, sale", [([-89.5, 20.5, -88.5, 21.3], True), ([-90, 30, -80, 40], True),
                                        ([2.0, 41.0, 3.0, 42.0], False)])
def test_nom059_no_consultada_solo_si_el_area_toca_mexico(tmp_path, bbox, sale):
    _limpio(tmp_path)
    (tmp_path / "proyecto.yaml").write_text(f"especies: [Bufo marinus]\narea: {{bbox: {bbox}}}\n", encoding="utf-8")
    (tmp_path / "01_taxonomia" / "nom059.csv").unlink()
    assert [(p["gravedad"], p["tema"]) for p in _nom(tmp_path)] == ([("BAJA", "NOM-059 no consultada")] if sale else [])


def test_nom059_desactualizada_cuenta_como_no_consultada(tmp_path):
    _limpio(tmp_path)
    _nom059(tmp_path, "Otra especie")
    (p,) = _nom(tmp_path)
    assert p["tema"] == "NOM-059 no consultada" and "Rhinella marina" in p["detalle"]


def test_nom059_ilegible_es_alta(tmp_path):
    _limpio(tmp_path)
    (tmp_path / "01_taxonomia" / "nom059.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    assert [p["gravedad"] for p in _nom(tmp_path)] == ["ALTA"]


def test_nom059_dice_la_certeza_de_cada_categoria(tmp_path):
    _limpio(tmp_path)
    _nom059(tmp_path, "Rhinella marina", "A", "P", "nombre", "sinónimo por confirmar")
    (p,) = _nom(tmp_path)
    assert "2010: A (nombre); 2026: P (sinónimo por confirmar)" in p["detalle"]


_AREAS = ("especie,registros,coordenadas_distintas,ocultos,aoo_km2,eoo_km2,eoo_igualada\n"
          "Rhinella marina,1,1,0,4,4.0,True\n")


@pytest.mark.parametrize("cabecera_cruda, columnas_limpio, sale", [
    ("lat,lon", "lat,lon,fuente", True),  # crudo de GBIF de antes: sin informationWithheld
    ("lat,lon", "lat,lon,fuente,informationWithheld", True),  # mezcla de un crudo viejo y uno nuevo
    ("lat,lon,informationWithheld", "lat,lon,fuente,informationWithheld", False),
    ("lat,lon,informationWithheld", "lat,lon,fuente", True),
])
def test_metodos_dice_si_los_ocultos_de_gbif_no_se_pudieron_evaluar(tmp_path, cabecera_cruda, columnas_limpio, sale):
    p = _limpio(tmp_path)
    (p / "informes" / "areas_uicn.csv").write_text(_AREAS, encoding="utf-8")
    (p / "00_originales" / "gbif_2026-01-03.csv").write_text(cabecera_cruda + "\n", encoding="utf-8")
    fila = "20.6,-89,GBIF" + "," * (columnas_limpio.count(",") - 2)
    (p / "02_depuracion" / "limpio.csv").write_text(f"{columnas_limpio}\n{fila}\n", encoding="utf-8")
    assert ("no se pudo evaluar" in redactar_metodos(p)) is sale


def test_metodos_con_aviso_nom059_sin_responder_no_afirma_todo_aprobado(tmp_path):
    p = _limpio(tmp_path)
    _nom059(p, "Rhinella marina", "A", "A", "nombre")
    assert FRASE_ALTERNA in redactar_metodos(p)
    registrar(p, "localidades: Rhinella marina se publican (NOM-059: A)", aprobado=True)
    assert FRASE_IA in redactar_metodos(p)


@pytest.mark.parametrize("especie, con_archivo", [("Panthera onca", False), ("Panthera onca", True)])
def test_especie_listada_sin_nom059_csv_da_el_aviso(tmp_path, especie, con_archivo):
    _limpio(tmp_path)
    pd.DataFrame([{"nombre_original": especie, "nombre_aceptado": especie, "estado": "ACEPTADO"}]).to_csv(
        tmp_path / "01_taxonomia" / "nombres.csv", index=False)
    if not con_archivo:  # con archivo: existe pero no incluye la especie
        (tmp_path / "01_taxonomia" / "nom059.csv").unlink()
    ps = _nom(tmp_path)
    assert [p["gravedad"] for p in ps] == ["MEDIA", "BAJA"]
    assert "localidades: Panthera onca se publican (NOM-059: P)" in ps[0]["detalle"]
    assert FRASE_ALTERNA in redactar_metodos(tmp_path)


def test_especie_no_listada_sin_nom059_csv_solo_da_baja(tmp_path):
    _limpio(tmp_path)
    (tmp_path / "01_taxonomia" / "nom059.csv").unlink()
    assert [p["gravedad"] for p in _nom(tmp_path)] == ["BAJA"]
    assert FRASE_IA in redactar_metodos(tmp_path)


def test_fuera_de_mexico_sin_nom059_csv_no_hay_aviso(tmp_path):
    _limpio(tmp_path)
    (tmp_path / "proyecto.yaml").write_text("especies: []\narea: {bbox: [2.0, 41.0, 3.0, 42.0]}\n", encoding="utf-8")
    pd.DataFrame([{"nombre_original": "Panthera onca", "nombre_aceptado": "Panthera onca",
                   "estado": "ACEPTADO"}]).to_csv(tmp_path / "01_taxonomia" / "nombres.csv", index=False)
    (tmp_path / "01_taxonomia" / "nom059.csv").unlink()
    assert _nom(tmp_path) == []


# --- mapas web ---

_CORREGIDO = "id_registro,accion,lat,lon,motivo\n1,mover,20.95,-89.05,x\n"


def _con_web(tmp_path, versiones=("privado", "publico"), comercial=False):
    """Proyecto sin problemas con las páginas de 06_web/ recién generadas."""
    p = _limpio(tmp_path)
    (p / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,especie,lat,lon,fecha,fuente,license,titular\n"
        "1,Rhinella marina,20.61,-89.01,2012-09-23,snib,cc-by,alguien\n", encoding="utf-8")
    guardar_opciones(p, {"titulo": "Mapa"})
    _fondo_web(p, ["Estados"])
    registrar(p, web.linea_capas(p), aprobado=True)
    registrar(p, web.linea_nivel("Rhinella marina", "0.1°"), aprobado=True)
    for v in versiones:
        web.generar(p, v, comercial)
    assert revisar_proyecto(p) == []
    return p


def _fondo_web(p, capas):
    (p / "06_web" / "fondo").mkdir(exist_ok=True)
    (p / "06_web" / "fondo" / "fondo.jpg").write_bytes(b"x")
    _json(p / "06_web" / "fondo" / "fondo.json",
          {"imagenes": [{"archivo": "fondo.jpg", "nombre": "Fondo", "limites": [[14, -118], [33, -86]], "apagable": False}],
           "vectores": [], "capas": [{"ruta": c, "nombre": c, "fuente": "x", "licencia": "CC0"} for c in capas],
           "omitidas": [], "zoom_max": 11, "huella": huella_fondo(p)})


def _quitar_de_la_bitacora(p, texto):
    b = p / "bitacora.md"
    b.write_text("".join(li for li in b.read_text(encoding="utf-8").splitlines(True) if texto not in li), encoding="utf-8")


def _problemas_web(p):
    return [(x["gravedad"], x["detalle"]) for x in revisar_proyecto(p) if x["tema"] == "Mapa web"]


@pytest.mark.parametrize("comercial", [False, True])
def test_web_al_dia_no_da_problemas(tmp_path, comercial):
    _con_web(tmp_path, comercial=comercial)


def test_web_atrasado_por_un_registro_corregido_es_media(tmp_path):
    p = _con_web(tmp_path)
    (p / "02_depuracion" / "correcciones_manuales.csv").write_text(_CORREGIDO, encoding="utf-8")
    (g1, privado), (g2, publico) = _problemas_web(p)
    assert (g1, g2) == ("MEDIA", "MEDIA")
    assert "PRIVADO_mapa.html" in privado and 'generar(RUTA, "privado", False)' in privado
    assert "publico_mapa.html" in publico and 'generar(RUTA, "publico", False)' in publico


def test_web_atrasado_conserva_el_uso_comercial_con_que_se_hizo(tmp_path):
    p = _con_web(tmp_path, ["privado"], comercial=True)
    (p / "02_depuracion" / "correcciones_manuales.csv").write_text(_CORREGIDO, encoding="utf-8")
    [(_, detalle)] = _problemas_web(p)
    assert 'generar(RUTA, "privado", True)' in detalle


def test_web_privado_con_permiso_comercial_vencido_es_media(tmp_path):
    p = _con_web(tmp_path, [])
    limpio = p / "02_depuracion" / "limpio.csv"
    fila = ",Rhinella marina,20.61,-89.01,2012-09-23,snib,cc-by-nc,alguien\n"
    with open(limpio, "a", encoding="utf-8") as f:
        f.write("2" + fila)
    registrar(p, web.linea_permiso(p), aprobado=True)
    web.generar(p, "privado", True)
    assert _problemas_web(p) == []
    with open(limpio, "a", encoding="utf-8") as f:
        f.write("3" + fila)
    [(gravedad, detalle)] = _problemas_web(p)
    assert gravedad == "MEDIA" and web.linea_permiso(p) in detalle


@pytest.mark.parametrize("nivel", ["1°", "no mostrar", "5°"])
def test_web_publico_con_nivel_distinto_al_aprobado_es_una_sola_alta(tmp_path, nivel):
    p = _con_web(tmp_path)
    registrar(p, f"mapa web público: Rhinella marina a {nivel}", aprobado=True)
    [(gravedad, detalle)] = _problemas_web(p)
    assert gravedad == "ALTA" and "publico_mapa.html" in detalle
    assert "Rhinella marina" in detalle and "0.1°" in detalle and nivel in detalle


def test_web_publico_vale_la_ultima_aprobacion(tmp_path):
    p = _con_web(tmp_path)
    registrar(p, web.linea_nivel("Rhinella marina", "1°"), aprobado=True)
    registrar(p, web.linea_nivel("Rhinella marina", "0.1°"), aprobado=True)
    assert _problemas_web(p) == []


def test_web_publico_sin_nivel_aprobado_es_una_sola_alta(tmp_path):
    p = _con_web(tmp_path)
    _quitar_de_la_bitacora(p, "Rhinella marina a ")
    [(gravedad, detalle)] = _problemas_web(p)
    assert gravedad == "ALTA" and "Rhinella marina" in detalle


def test_web_publico_sin_bitacora_solo_da_altas(tmp_path):
    p = _con_web(tmp_path)
    (p / "bitacora.md").unlink()
    assert {g for g, _ in _problemas_web(p)} == {"ALTA"}


def test_web_con_bitacora_ilegible_no_repite_la_causa(tmp_path):
    p = _con_web(tmp_path)
    (p / "bitacora.md").write_bytes(b"\xff\xfe\x00")
    assert _problemas_web(p) == [] and ("ALTA", "Bitácora") in _temas(p)


def test_web_publico_con_capas_sin_confirmar_es_una_sola_alta(tmp_path):
    p = _con_web(tmp_path)
    _fondo_web(p, ["Estados", "Densidad"])
    altas = [x for x in _problemas_web(p) if "publico_mapa.html" in x[1]]
    assert [g for g, _ in altas] == ["ALTA"] and web.linea_capas(p) in altas[0][1]
    assert [g for g, d in _problemas_web(p) if "PRIVADO_mapa.html" in d] == ["MEDIA"]


def test_web_fondo_sin_capas_no_pide_confirmarlas(tmp_path):
    p = _con_web(tmp_path)
    _fondo_web(p, [])
    assert {g for g, _ in _problemas_web(p)} == {"MEDIA"}


def test_web_publico_con_especie_nueva_sin_nivel_es_media(tmp_path):
    p = _con_web(tmp_path, ["publico"])  # la página no la muestra: está atrasada, no mal aprobada
    with open(p / "02_depuracion" / "limpio.csv", "a", encoding="utf-8") as f:
        f.write("2,Hyla nueva,20.7,-89.1,2012,snib,cc-by,alguien\n")
    [(gravedad, detalle)] = _problemas_web(p)
    assert gravedad == "MEDIA" and "mapa web público: Hyla nueva a 0.01°" in detalle


def test_web_que_no_se_puede_comprobar_dice_por_que(tmp_path):
    p = _con_web(tmp_path)
    (p / "02_depuracion" / "correcciones_pendientes.csv").write_text(_CORREGIDO, encoding="utf-8")
    assert [g for g, _ in _problemas_web(p)] == ["MEDIA", "MEDIA"]
    assert all("pendientes (1)" in d for _, d in _problemas_web(p))
    registrar(p, web.linea_nivel("Rhinella marina", "1°"), aprobado=True)  # otra causa: salen las dos
    assert sorted(g for g, d in _problemas_web(p) if "publico_mapa.html" in d) == ["ALTA", "MEDIA"]


@pytest.mark.parametrize("romper", [
    lambda p: (p / "05_mapas" / "mapa.qgz").write_bytes(b"otro"),
    lambda p: (p / "06_web" / "fondo" / "fondo.json").unlink(),
    lambda p: (p / "06_web" / "fondo" / "fondo.json").write_text("{}", encoding="utf-8"),
    lambda p: (p / "06_web" / "fondo" / "fondo.json").write_text("[", encoding="utf-8"),
    lambda p: (p / "02_depuracion" / "limpio.csv").unlink(),
    lambda p: (p / "proyecto.yaml").write_text("a: [", encoding="utf-8")])
def test_web_con_datos_faltantes_o_rotos_es_media_y_no_excepcion(tmp_path, romper):
    p = _con_web(tmp_path)
    romper(p)
    assert [g for g, _ in _problemas_web(p)] == ["MEDIA", "MEDIA"]


@pytest.mark.parametrize("contenido", [
    b"", b"<![x[", b"<![ a", b"<html><head></head></html>", b"\xff\xfe\x00", b'<meta name="mapasbio-huella" content="x">',
    b'<meta name="mapasbio-huella" content="x"><meta name="mapasbio-comercial" content="no">'
    b'<meta name="mapasbio-niveles" content="[1">',
    b'<meta name="mapasbio-huella" content="x"><meta name="mapasbio-comercial" content="no">'
    b'<meta name="mapasbio-niveles" content="{&quot;A b&quot;: 1}">'])
def test_web_sin_marcas_o_ilegible_es_una_media(tmp_path, contenido):
    p = _con_web(tmp_path, ["publico"])
    (p / "06_web" / "publico_mapa.html").write_bytes(contenido)
    [(gravedad, detalle)] = _problemas_web(p)
    assert gravedad == "MEDIA" and "publico_mapa.html" in detalle and "No lo compartas" in detalle


@pytest.mark.parametrize("cambiar", [
    lambda h: h,
    lambda h: re.sub(r'<meta name="mapasbio-[^>]*>', "", h),  # sin marcas: quedan los datos
    lambda h: h.replace('"version":"privado"', '"version":""')])  # sin los datos: quedan las marcas, sin niveles
def test_web_privado_guardado_con_el_nombre_del_publico_es_alta(tmp_path, cambiar):
    p = _con_web(tmp_path)
    html = (p / "06_web" / "PRIVADO_mapa.html").read_text(encoding="utf-8")
    (p / "06_web" / "publico_mapa.html").write_text(cambiar(html), encoding="utf-8")
    [(gravedad, detalle)] = _problemas_web(p)
    assert gravedad == "ALTA" and "publico_mapa.html" in detalle and "privada" in detalle and "No lo compartas" in detalle
    (p / "bitacora.md").write_bytes(b"\xff")  # aunque la bitácora no se pueda leer
    assert [g for g, _ in _problemas_web(p)] == ["ALTA"]


def test_web_privado_sin_marcas_no_pide_no_compartirlo_por_publico(tmp_path):
    p = _con_web(tmp_path, ["privado"])
    (p / "06_web" / "PRIVADO_mapa.html").write_text("<html>", encoding="utf-8")
    [(gravedad, detalle)] = _problemas_web(p)
    assert gravedad == "MEDIA" and "compartas" not in detalle


def test_web_lee_las_marcas_aunque_cambie_la_escritura(tmp_path):
    p = _con_web(tmp_path, ["privado"])
    h = web.huella(p, "privado", False)
    (p / "06_web" / "PRIVADO_mapa.html").write_text(
        f"<META CONTENT='{h}'\n NAME='mapasbio-huella' /><meta content=no name=mapasbio-comercial>", encoding="utf-8")
    assert _problemas_web(p) == []


def test_sin_paginas_web_no_se_carga_web(tmp_path, monkeypatch):
    p = _limpio(tmp_path)
    monkeypatch.setitem(sys.modules, "mapasbio.web", None)  # importarlo fallaría
    monkeypatch.delattr("mapasbio.web", raising=False)
    assert revisar_proyecto(p) == []
    (p / "06_web").rmdir()
    assert revisar_proyecto(p) == []


def test_web_cabe_en_la_tabla_del_informe(tmp_path):
    p = _con_web(tmp_path, ["publico"])
    with open(p / "02_depuracion" / "limpio.csv", "a", encoding="utf-8") as f:
        f.write("2,Hyla nueva,20.7,-89.1,2012,snib,cc-by,alguien\n")
    assert all("\n" not in x["detalle"] for x in revisar_proyecto(p))


# --- modelos de distribución (sin elapid: modelo.json sale de la propuesta) ---

_PARRAFO = "Se estimó la idoneidad de *Rara ficticia* con CHELSA-bioclim 2.1.\n\nSe validó por zonas."
_PUBLICAR = "modelo: el mapa de Rara ficticia se publica (NOM-059)"


@pytest.fixture(scope="module")
def _modelo_base(tmp_path_factory, mundo):  # noqa: F811
    with pytest.MonkeyPatch.context() as m:
        tm.clima_virtual(m, mundo)
        ruta = tm.proyecto(tmp_path_factory.mktemp("modelo"))
        p = tm.proponer(ruta)
    tm.aprobar(ruta)
    destino = modelo.carpeta(ruta, tm.ESPECIE)
    _json(destino / "modelo.json", {**p, "fecha_grupo": p["fecha"], "veredicto": "útil", "motivos": []})
    registrar(ruta, modelo.linea_final(destino), aprobado=True)
    (destino / "metodos.md").write_text(f"# Métodos\n\nVeredicto: **útil**.\n\n## Párrafo\n\n{_PARRAFO}\n\n## Límites\n\n- uno\n",
                                        encoding="utf-8")
    return ruta


@pytest.fixture
def con_modelo(_modelo_base, tmp_path, monkeypatch):
    """(proyecto, carpeta del modelo), aprobado y al día."""
    for paquete in ("elapid", "sklearn", "scipy", "matplotlib", "geopandas"):
        monkeypatch.setitem(sys.modules, paquete, None)
    ruta = tmp_path / "copia"
    shutil.copytree(_modelo_base, ruta)
    return ruta, modelo.carpeta(ruta, tm.ESPECIE)


def _cambiar_modelo(carpeta, **cambios):
    archivo = carpeta / "modelo.json"
    _json(archivo, {**json.loads(archivo.read_text(encoding="utf-8")), **cambios})


def _mapas(carpeta, cuales=("idoneidad", "muestreo")):
    for cual in cuales:
        (carpeta / f"mapa_{cual}").mkdir(exist_ok=True)
        (carpeta / f"mapa_{cual}" / "modelo.sha256").write_text(
            hashlib.sha256((carpeta / "modelo.json").read_bytes()).hexdigest(), encoding="utf-8")


def _problemas_modelo(ruta):
    ps = [(x["gravedad"], x["detalle"]) for x in revisar_proyecto(ruta) if x["tema"] == "Modelo"]
    assert all("\n" not in d for _, d in ps)
    return ps


def test_modelo_al_dia_no_avisa(con_modelo):
    ruta, carpeta = con_modelo
    assert _problemas_modelo(ruta) == []
    _mapas(carpeta)
    # los mapas son proyectos de QGIS aparte: lo que llevan dentro no se revisa
    _json(carpeta / "mapa_idoneidad" / "03_capas" / "capas.json", "roto")
    _json(carpeta / "mapa_idoneidad" / "modelo.json", {})
    assert _problemas_modelo(ruta) == []


def test_modelo_atrasado(con_modelo):
    ruta, _ = con_modelo
    tm.cambiar_limpio(ruta, lambda df: df.iloc[1:])
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "MEDIA" and tm.ESPECIE in detalle and "atrasado" in detalle
    assert detalle.index("proponer") < detalle.index("aprobar") < detalle.index("ajustar")


@pytest.mark.parametrize("romper", [
    lambda d: _json(d / "propuesta.json", {"especie": tm.ESPECIE}),  # de una versión anterior
    lambda d: (d / "propuesta.json").unlink(),
    lambda d: (d / "esfuerzo.tif").write_bytes(b"x"),
    lambda d: (d.parents[1] / "proyecto.yaml").write_text("a: [", encoding="utf-8")])
def test_modelo_que_no_se_puede_comprobar_es_media_y_no_excepcion(con_modelo, romper):
    ruta, carpeta = con_modelo
    romper(carpeta)
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "MEDIA" and tm.ESPECIE in detalle


@pytest.mark.parametrize("area", ["peninsula de Yucatan", ["x"], 3])
def test_area_que_no_es_un_bloque_es_alta_y_no_excepcion(tmp_path, area):
    p = _limpio(tmp_path)
    c = yaml.safe_load((p / "proyecto.yaml").read_text(encoding="utf-8"))
    (p / "proyecto.yaml").write_text(yaml.safe_dump({**c, "area": area}), encoding="utf-8")
    assert [(x["gravedad"], x["tema"]) for x in revisar_proyecto(p) if "'area'" in x["detalle"]] == [("ALTA", "Configuración")]
    assert "sistema de referencia" not in redactar_metodos(p)


def test_anidado_sin_fin_no_truena(con_modelo):
    ruta, carpeta = con_modelo
    (carpeta / "modelo.json").write_text("[" * 200_000, encoding="utf-8")
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "ALTA" and "RecursionError" in detalle
    (ruta / "proyecto.yaml").write_text("[" * 5_000, encoding="utf-8")
    assert ("ALTA", "Configuración") in _temas(ruta)
    redactar_metodos(ruta)


def test_modelo_sin_su_parrafo_de_metodos(con_modelo):
    ruta, carpeta = con_modelo
    for romper in (lambda a: a.write_text("# Métodos\n", encoding="utf-8"), lambda a: a.write_bytes(b"\xff"), lambda a: a.unlink()):
        romper(carpeta / "metodos.md")
        [(gravedad, detalle)] = _problemas_modelo(ruta)
        assert gravedad == "MEDIA" and tm.ESPECIE in detalle and "metodos.md" in detalle


def test_modelo_sin_aprobar(con_modelo):
    ruta, carpeta = con_modelo
    linea = json.loads((carpeta / "modelo.json").read_text(encoding="utf-8"))["linea"]
    _quitar_de_la_bitacora(ruta, linea)
    registrar(ruta, linea)  # anotada, no aprobada
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "ALTA" and tm.ESPECIE in detalle and linea in detalle
    assert redactar_metodos(ruta).endswith(FRASE_ALTERNA)


@pytest.mark.parametrize("veredicto, avisa", [("útil", True), ("débil", True), ("no usar", False), ("no se modela", False)])
def test_modelo_sin_aprobacion_final(con_modelo, veredicto, avisa):
    ruta, carpeta = con_modelo
    _cambiar_modelo(carpeta, veredicto=veredicto)
    linea = modelo.linea_final(carpeta)
    _quitar_de_la_bitacora(ruta, linea)
    registrar(ruta, f"modelo aprobado: {tm.ESPECIE} ({veredicto})", aprobado=True)  # sin el código no dice cuál modelo
    faltan = [(g, d) for g, d in _problemas_modelo(ruta) if linea in d]
    assert [g for g, _ in faltan] == ["MEDIA"] * avisa
    registrar(ruta, linea, aprobado=True)
    assert not [d for _, d in _problemas_modelo(ruta) if linea in d]


def test_sin_aprobacion_final_los_metodos_no_dicen_que_todo_se_aprobo(con_modelo, tmp_path):
    _, carpeta = con_modelo
    p = _limpio(tmp_path / "completo")
    shutil.copytree(carpeta, p / "07_modelos" / carpeta.name)
    registrar(p, json.loads((carpeta / "modelo.json").read_text(encoding="utf-8"))["linea"], aprobado=True)
    assert redactar_metodos(p).endswith(FRASE_ALTERNA)
    registrar(p, modelo.linea_final(carpeta), aprobado=True)
    assert redactar_metodos(p).endswith(FRASE_IA)


def test_modelo_con_bitacora_ilegible_no_repite_la_causa(con_modelo):
    ruta, carpeta = con_modelo
    (ruta / "bitacora.md").write_bytes(b"\xff")
    _cambiar_modelo(carpeta, nom059="A")
    _mapas(carpeta)
    assert _problemas_modelo(ruta) == []
    assert ("ALTA", "Bitácora") in _temas(ruta)
    _cambiar_modelo(carpeta, comercial=True)  # sin bitácora no se sabe qué registros entraban: no se afirma que esté atrasado
    p = json.loads((carpeta / "propuesta.json").read_text(encoding="utf-8"))
    _json(carpeta / "propuesta.json", {**p, "comercial": True})
    tm.cambiar_limpio(ruta, lambda df: df.assign(license="cc-by-nc"))
    _mapas(carpeta)
    assert _problemas_modelo(ruta) == []


@pytest.mark.parametrize("contenido", [
    b"{", b"\xff\xfe", b"[]", b"{}", {"linea": None}, {"veredicto": "bueno"}, {"veredicto": ["útil"]}, {"especie": 3},
    {"especie": ""}, {"especie": " "}, {"especie": "Rara\nficticia"}, {"especie": "Rara \ud800"}, {"linea": "a\nb"},
    {"comercial": "no"}, {"nom059": False}, {"grupo": "Arachnida"}])
def test_modelo_json_danado(con_modelo, contenido):
    ruta, carpeta = con_modelo
    if isinstance(contenido, dict):
        _cambiar_modelo(carpeta, **contenido)
    else:
        (carpeta / "modelo.json").write_bytes(contenido)
    _mapas(carpeta)
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "ALTA" and "Rara_ficticia" in detalle and "modelo.json" in detalle
    assert redactar_metodos(ruta).endswith(FRASE_ALTERNA)
    escribir_informe(ruta, revisar_proyecto(ruta), redactar_metodos(ruta))


@pytest.mark.parametrize("romper", [
    lambda d: (d / "mapa_muestreo" / "modelo.sha256").unlink(),
    lambda d: (d / "mapa_muestreo" / "modelo.sha256").write_bytes(b"\xff"),
    lambda d: (d / "modelo.json").write_bytes((d / "modelo.json").read_bytes() + b"\n")])
def test_mapa_que_no_es_del_modelo(con_modelo, romper):
    ruta, carpeta = con_modelo
    _mapas(carpeta)
    romper(carpeta)
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "ALTA" and tm.ESPECIE in detalle and "mapa_muestreo" in detalle and "mapas_modelo" in detalle
    assert "se apartan o se borran" in detalle and "no entregues" in detalle


@pytest.mark.parametrize("veredicto", ["no usar", "no se modela"])
def test_mapas_de_un_modelo_que_no_sirve(con_modelo, veredicto):
    ruta, carpeta = con_modelo
    _mapas(carpeta, ["idoneidad"])  # quedaron de una corrida anterior
    _cambiar_modelo(carpeta, veredicto=veredicto, nom059="A")
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "ALTA" and tm.ESPECIE in detalle and f"«{veredicto}»" in detalle and "mapa_idoneidad" in detalle
    assert "se apartan o se borran" in detalle and "no entregues" in detalle
    shutil.rmtree(carpeta / "mapa_idoneidad")
    assert _problemas_modelo(ruta) == []


def test_modelo_debil(con_modelo):
    ruta, carpeta = con_modelo
    _cambiar_modelo(carpeta, veredicto="débil")
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "MEDIA" and tm.ESPECIE in detalle and "débil" in detalle


def test_mapa_del_modelo_de_una_especie_en_la_nom059(con_modelo):
    ruta, carpeta = con_modelo
    _cambiar_modelo(carpeta, nom059="A")
    assert _problemas_modelo(ruta) == []  # sin mapas no hay qué publicar
    _mapas(carpeta)
    [(gravedad, detalle)] = _problemas_modelo(ruta)
    assert gravedad == "ALTA" and tm.ESPECIE in detalle and f"«{_PUBLICAR}»" in detalle
    registrar(ruta, _PUBLICAR, aprobado=True)
    assert _problemas_modelo(ruta) == []


def test_sin_modelos_no_avisa(tmp_path, monkeypatch):
    p = _limpio(tmp_path)
    antes = redactar_metodos(p)
    monkeypatch.setitem(sys.modules, "mapasbio.modelo", None)  # importarlo fallaría
    monkeypatch.delattr("mapasbio.modelo", raising=False)
    _json(p / "07_modelos" / "Rara_ficticia" / "propuesta.json", {})  # solo la propuesta
    assert revisar_proyecto(p) == [] and redactar_metodos(p) == antes
    shutil.rmtree(p / "07_modelos")
    assert revisar_proyecto(p) == [] and redactar_metodos(p) == antes


def test_metodos_suman_modelo(con_modelo):
    ruta, carpeta = con_modelo
    m = redactar_metodos(ruta)
    assert m.count(_PARRAFO) == 1 and "## " not in m and "- uno" not in m
    assert m.count("CHELSA") == 1  # el clima bajado no se cita otra vez como capa del mapa
    assert m.index(_PARRAFO) < m.index("Los mapas se elaboraron")  # la declaración de IA sigue al final
    assert "referencias completas de este modelo están en 07_modelos/Rara_ficticia/metodos.md" in m
    (carpeta / "metodos.md").rename(carpeta / "metodos_anterior.md")
    m = redactar_metodos(ruta)
    assert _PARRAFO not in m and "referencias completas" not in m  # lo apartado no se toma
    assert "Falta el párrafo del modelo de *Rara ficticia*" in m


# --- zoonosis ---

_PUBLICABLE = "zoonosis: tabla de Chagas publicable: "


def _con_casos(tmp_path):
    """(proyecto, carpeta de casos) con tabla propia publicable, aprobada, generada y al día."""
    ruta = tc._proyecto(tmp_path)
    tc._proponer(ruta)
    carpeta = tc._generar(ruta)[0]
    registrar(ruta, _PUBLICABLE + "sí", aprobado=True)
    return ruta, carpeta


def _problemas_zoonosis(ruta):
    ps = [(x["gravedad"], x["detalle"]) for x in revisar_proyecto(ruta) if x["tema"] == "Zoonosis"]
    assert all("\n" not in d for _, d in ps)
    return ps


def test_zoonosis_al_dia_no_avisa(tmp_path):
    ruta, _ = _con_casos(tmp_path)
    assert _problemas_zoonosis(ruta) == []


def test_zoonosis_atrasada(tmp_path):
    ruta, _ = _con_casos(tmp_path)
    (ruta / tc.TABLA).write_text("clave,anio,casos\n06001,2023,4\n", encoding="utf-8")
    [(gravedad, detalle)] = _problemas_zoonosis(ruta)
    assert gravedad == "MEDIA" and "Chagas 2023-2023" in detalle and "atrasados" in detalle
    (ruta / tc.TABLA).unlink()
    [(gravedad, detalle)] = _problemas_zoonosis(ruta)
    assert gravedad == "MEDIA" and "No se puede comprobar" in detalle and "tabla" in detalle


def test_zoonosis_sin_aprobar(tmp_path):
    ruta, carpeta = _con_casos(tmp_path)
    linea = casos.linea_zoonosis(ruta, carpeta)
    _quitar_de_la_bitacora(ruta, linea)
    registrar(ruta, linea)  # anotada, no aprobada
    [(gravedad, detalle)] = _problemas_zoonosis(ruta)
    assert gravedad == "ALTA" and "Chagas 2023-2023" in detalle and linea in detalle
    assert redactar_metodos(ruta).endswith(FRASE_ALTERNA)
    (carpeta / "propuesta.json").write_text("{}", encoding="utf-8")
    [(gravedad, detalle)] = _problemas_zoonosis(ruta)
    assert gravedad == "ALTA" and "propuesta.json" in detalle


@pytest.mark.parametrize("respuesta", [None, "no", "no sé"])
def test_tabla_sin_publicable(tmp_path, respuesta):
    ruta, _ = _con_casos(tmp_path)
    if respuesta is None:
        _quitar_de_la_bitacora(ruta, _PUBLICABLE + "sí")
    else:
        registrar(ruta, _PUBLICABLE + respuesta, aprobado=True)  # manda la última
    [(gravedad, detalle)] = _problemas_zoonosis(ruta)
    assert gravedad == "MEDIA" and "publica" in detalle and "Chagas" in detalle


def test_mapa_de_zoonosis(tmp_path):
    ruta, carpeta = _con_casos(tmp_path)
    (carpeta / "mapa" / "05_mapas").mkdir(parents=True)
    (carpeta / "mapa" / "05_mapas" / "mapa.png").write_bytes(b"x")
    ps = _problemas_zoonosis(ruta)
    assert [g for g, _ in ps] == ["ALTA", "MEDIA"]
    linea = casos.linea_zoonosis(ruta, carpeta)
    huella = hashlib.sha256((carpeta / "casos.csv").read_bytes() + linea.encode("utf-8")).hexdigest()
    (carpeta / "mapa" / "casos.sha256").write_text(huella, encoding="utf-8")
    registrar(ruta, f"mapa de zoonosis aprobado: {casos.linea_zoonosis(ruta, carpeta)}", aprobado=True)
    assert _problemas_zoonosis(ruta) == []


def test_mapa_de_zoonosis_con_otras_especies(tmp_path):
    ruta, carpeta = _con_casos(tmp_path)
    (carpeta / "mapa" / "05_mapas").mkdir(parents=True)
    (carpeta / "mapa" / "05_mapas" / "mapa.png").write_bytes(b"x")
    linea = casos.linea_zoonosis(ruta, carpeta)
    (carpeta / "mapa" / "casos.sha256").write_text(huella_mapa_casos(carpeta, linea), encoding="utf-8")
    registrar(ruta, f"mapa de zoonosis aprobado: {linea}", aprobado=True)
    assert _problemas_zoonosis(ruta) == []
    antes = (carpeta / "casos.csv").read_bytes()
    (ruta / "02_depuracion").mkdir(exist_ok=True)
    (ruta / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,especie,lat,lon,fecha\n1,Rara ficticia,19.1,-103.7,2023-05-01\n", encoding="utf-8")
    tc._proponer(ruta, especies=[tc.ESPECIE])
    carpeta = tc._generar(ruta)[0]
    assert (carpeta / "casos.csv").read_bytes() == antes  # la tabla no cambia; el mapa sí
    assert any(g == "ALTA" and "no corresponde" in d for g, d in _problemas_zoonosis(ruta))


def test_sin_zoonosis_no_avisa(tmp_path, monkeypatch):
    p = _limpio(tmp_path)
    antes = redactar_metodos(p)
    monkeypatch.setitem(sys.modules, "mapasbio.casos", None)  # importarlo fallaría
    monkeypatch.delattr("mapasbio.casos", raising=False)
    _json(p / "08_zoonosis" / "Chagas_2023-2023" / "propuesta.json", {})  # solo la propuesta
    assert revisar_proyecto(p) == [] and redactar_metodos(p) == antes
    shutil.rmtree(p / "08_zoonosis")
    assert revisar_proyecto(p) == [] and redactar_metodos(p) == antes


def test_metodos_suman_zoonosis(tmp_path):
    ruta, carpeta = _con_casos(tmp_path)
    m = redactar_metodos(ruta)
    intro = (carpeta / "metodos.md").read_text(encoding="utf-8").split("\n\n")[1]
    assert intro in m and "Chagas, 2023-2023" in m and "100 000" in m and "Jenks" in m and "## " not in m
    assert "08_zoonosis/Chagas_2023-2023/metodos.md" in m
    assert m.index(intro) < m.index("Los mapas se elaboraron")


def test_metodos_cuenta_marcas_conservadas_despues_de_las_correcciones(tmp_path):
    # prueba del paso 6: con 26 borrados a mano decía "13 precision_baja" cuando en el mapa quedaba 1
    p = _limpio(tmp_path)
    (p / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,lat,lon,marca_precision_baja\n1,20.6,-89,True\n2,20.7,-89,True\n3,20.8,-89,False\n",
        encoding="utf-8")
    (p / "02_depuracion" / "correcciones_manuales.csv").write_text(
        "id_registro,accion,lat_antes,lon_antes,lat,lon,especie,motivo,fecha\n"
        "2,borrar,20.7,-89,,,,sin fecha,2026-12-24\n", encoding="utf-8")
    m = redactar_metodos(p)
    assert "precision_baja (1 registro)" in m
