import csv
import json

import pytest

from mapasbio import mapa_textos as mt


def test_elementos_obligatorios():
    assert mt.ELEMENTOS_OBLIGATORIOS == ("titulo", "mapa", "escala", "norte", "leyenda", "cuadricula",
                                         "mapa_ubicacion", "src", "fuentes", "autor")


def test_paleta_okabe_ito():
    assert mt.PALETA[:3] == ("#E69F00", "#56B4E9", "#009E73")
    assert len(mt.PALETA) == 8


def test_leer_capas_sin_archivo(tmp_path):
    assert mt.leer_capas(tmp_path) == []


def test_leer_capas(tmp_path):
    (tmp_path / "03_capas").mkdir()
    datos = [{"ruta": "03_capas/vector/área.gpkg", "crs": "EPSG:32616", "fuente": "INEGI",
              "licencia": "Libre uso MX", "fecha": "2026-12-20"}]
    (tmp_path / "03_capas" / "capas.json").write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    assert mt.leer_capas(tmp_path) == datos


def test_texto_fuentes_sin_repetir():
    capas = [{"fuente": "INEGI", "licencia": "Libre uso MX"},
             {"fuente": "INEGI", "licencia": "Libre uso MX"},
             {"fuente": "Natural Earth", "licencia": "Dominio público"}]
    texto = mt.texto_fuentes(capas, ["GBIF", "Naturalista"])
    assert texto == ("Fuentes: INEGI (Libre uso MX); Natural Earth (Dominio público)\n"
                     "Registros: GBIF, Naturalista")


def test_texto_fuentes_vacio():
    assert mt.texto_fuentes([], []) == "Fuentes: (sin capas registradas)\nRegistros: (sin fuentes)"


def test_texto_autor():
    assert mt.texto_autor("Ana Pérez", "UNAM", 2026) == "Ana Pérez – UNAM, 2026"


def test_texto_autor_sin_institucion():
    assert mt.texto_autor("Ana Pérez", "", 2026) == "Ana Pérez, 2026"
    assert mt.texto_autor("", "", 2026) == "2026"


def test_texto_src():
    assert mt.texto_src("EPSG:6372", "Mexico ITRF2008 / LCC") == "SRC: EPSG:6372 – Mexico ITRF2008 / LCC"


def test_guardar_resultado_rutas_relativas(tmp_path):
    (tmp_path / "05_mapas").mkdir()
    res = {"qgz": tmp_path / "05_mapas" / "mapa.qgz", "png": tmp_path / "05_mapas" / "mapa.png",
           "pdf": tmp_path / "05_mapas" / "mapa.pdf", "faltantes": ["escala"]}
    ruta = mt.guardar_resultado(tmp_path, res)
    assert ruta == tmp_path / "05_mapas" / "mapa.json"
    assert json.loads(ruta.read_text(encoding="utf-8")) == {
        "qgz": "05_mapas/mapa.qgz", "png": "05_mapas/mapa.png", "pdf": "05_mapas/mapa.pdf",
        "faltantes": ["escala"]}


def test_registrar_credito_crea_y_agrega(tmp_path):
    mt.registrar_credito(tmp_path, tmp_path / "siluetas" / "jaguar.svg", "PhyloPic – Ñandú CC0")
    mt.registrar_credito(tmp_path, "otra.png", "Autor B")
    with open(tmp_path / "05_mapas" / "creditos.csv", encoding="utf-8", newline="") as f:
        filas = list(csv.reader(f))
    assert filas == [["imagen", "credito"], ["siluetas/jaguar.svg", "PhyloPic – Ñandú CC0"],
                     ["otra.png", "Autor B"]]


def test_no_escribe_en_originales(tmp_path):
    with pytest.raises(ValueError, match="00_originales"):
        mt.proteger_originales(tmp_path / "00_originales" / "mapa.png")


def test_intervalo_grados():
    assert mt.intervalo_grados(0.03) == 0.01
    assert mt.intervalo_grados(1.0) == 0.25
    assert mt.intervalo_grados(18.5) == 5
    assert mt.intervalo_grados(500) == 30


def test_texto_fuentes_con_siluetas():
    texto = mt.texto_fuentes([{"fuente": "INEGI", "licencia": "Libre uso MX"}], ["GBIF"],
                             ["PhyloPic, CC0", "Ana Pérez, CC-BY 4.0"])
    assert texto.splitlines()[-1] == "Siluetas: PhyloPic, CC0; Ana Pérez, CC-BY 4.0"


def test_registrar_credito_no_repite_la_misma_silueta(tmp_path):
    # auditoría M8: rehacer la composición volvía a agregar la fila de la misma silueta
    for _ in range(3):
        mt.registrar_credito(tmp_path, tmp_path / "siluetas" / "jaguar.svg", "Autor A")
    mt.registrar_credito(tmp_path, "siluetas/jaguar.svg", "Autor B")  # otro crédito: otra fila
    with open(tmp_path / "05_mapas" / "creditos.csv", encoding="utf-8", newline="") as f:
        filas = list(csv.reader(f))
    assert filas == [["imagen", "credito"], ["siluetas/jaguar.svg", "Autor A"], ["siluetas/jaguar.svg", "Autor B"]]


def test_capas_por_omision_sin_originales():
    # los originales registrados (p. ej. el clima de CHELSA) se citan pero no se dibujan
    capas = [{"ruta": "00_originales/capas/chelsa/bio01_ab.tif"}, {"ruta": "03_capas/vector/estados.gpkg"}]
    assert mt.capas_por_omision(capas) == capas[1:]


def test_fuentes_de_los_registros_son_las_de_los_puntos_dibujados(tmp_path):
    # prueba del paso 6: el pie decía «GBIF, iNaturalist» y los 5 puntos eran de GBIF
    (tmp_path / "02_depuracion").mkdir()
    (tmp_path / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,lat,lon,fuente\n1,20.6,-89,GBIF\n2,20.7,-89,iNaturalist\n3,20.8,-89,GBIF\n4,,,campo\n",
        encoding="utf-8")
    (tmp_path / "02_depuracion" / "correcciones_manuales.csv").write_text(
        "id_registro,accion,lat_antes,lon_antes,lat,lon,especie,motivo,fecha\n2,borrar,20.7,-89,,,,x,2026-12-24\n",
        encoding="utf-8")
    plan = ["GBIF", "iNaturalist", "campo"]
    assert mt.fuentes_de_registros(tmp_path, "02_depuracion/limpio.csv", plan) == ["GBIF"]  # sin coordenadas no se dibuja
    (tmp_path / "02_depuracion" / "correcciones_manuales.csv").unlink()
    (tmp_path / "02_depuracion" / "sin_fuente.csv").write_text("lat,lon\n20.6,-89\n", encoding="utf-8")
    assert mt.fuentes_de_registros(tmp_path, "02_depuracion/sin_fuente.csv", plan) == plan
