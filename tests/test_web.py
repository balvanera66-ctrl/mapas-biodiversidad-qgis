import base64
import hashlib
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from mapasbio import web
from mapasbio.correcciones import MANUALES, PENDIENTES
from mapasbio.depuracion import MOTIVOS_EXCLUIBLES
from mapasbio.mapa_opciones import guardar_opciones, huella_fondo
from mapasbio.proyecto import registrar
from mapasbio.web import (agrupar, generar, guardar_titulares, huella, linea_capas, linea_nivel, linea_permiso, proponer_niveles,
                          sin_permiso_comercial)

SE_QUITA = "mapa web: se quita lo que no permite uso comercial"
LIBRE = {"ruta": "03_capas/vector/estados.gpkg", "nombre": "Estados", "fuente": "Natural Earth",
         "licencia": "dominio público"}
PLANTILLA = Path(web.__file__).with_name("plantillas") / "mapa_web.html"
ANP = {"ruta": "03_capas/vector/anp.gpkg", "nombre": "ANP", "fuente": "CONANP", "licencia": "CC BY-NC 2.5 MX"}


def _escribir_fondo(ruta, capas):
    carpeta = ruta / "06_web" / "fondo"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "fondo.jpg").write_bytes(b"\xff\xd8imagen")
    vectores = []
    for i, c in enumerate(capas[1:]):
        (carpeta / f"capa{i}.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [{
            "type": "Feature", "properties": {}, "geometry": {
                "type": "Polygon", "coordinates": [[[-99, 19], [-98, 19], [-98, 20], [-99, 19]]]}}]}), encoding="utf-8")
        vectores.append({"archivo": f"capa{i}.geojson", "nombre": c["nombre"], "color": "#1b785a",
                         "relleno": "#1b9e77", "opacidad": 0.3})
    (carpeta / "fondo.json").write_text(json.dumps({
        "imagenes": [{"archivo": "fondo.jpg", "nombre": "Fondo", "limites": [[14, -118], [33, -86]], "apagable": False}],
        "vectores": vectores, "capas": capas, "omitidas": [{"nombre": "CAPA-OMITIDA", "motivo": "es de puntos"}],
        "zoom_max": 11, "huella": huella_fondo(ruta)}, ensure_ascii=False), encoding="utf-8")


def _proyecto(tmp_path, filas=None, niveles="0.1°", titulo="Mapa de <i>A b</i>", opciones=None, capas=(LIBRE, ANP),
              licencias=None, **registro):
    """Proyecto mínimo con el mapa y las capas ya aprobados. `niveles`: uno para todas las especies,
    {especie: nivel} o None."""
    ruta = tmp_path / "proyecto"
    for c in ("01_taxonomia", "02_depuracion", "05_mapas"):
        (ruta / c).mkdir(parents=True)
    base = {"id_registro": "1", "especie": "A b", "lat": 19.3, "lon": -99.2, "fecha": "2012-09-23", "fuente": "GBIF",
            "institucion": "", "coord_oculta": False, "motivos": "", "license": "cc-by", "titular": "alguien",
            "informationWithheld": ""}
    filas = [{**base, "id_registro": str(i + 1), **f} for i, f in enumerate(filas or [registro])]
    pd.DataFrame(filas).to_csv(ruta / "02_depuracion" / "limpio.csv", index=False, encoding="utf-8")
    if licencias is not None:
        pd.DataFrame(licencias, columns=["id_registro", "fuente", "license", "titular"]).to_csv(
            ruta / "02_depuracion" / "licencias.csv", index=False, encoding="utf-8")
    (ruta / "proyecto.yaml").write_text("autor: Autora Pérez\ninstitucion: ''\n", encoding="utf-8")
    (ruta / "bitacora.md").write_text("# Bitácora\n\n", encoding="utf-8")
    guardar_opciones(ruta, {"titulo": titulo, "capas": [{"ruta": c["ruta"], "nombre": c["nombre"]} for c in capas],
                            **(opciones or {})})
    (ruta / "05_mapas" / "mapa.qgz").write_bytes(b"qgz")
    _escribir_fondo(ruta, list(capas))
    if capas:
        registrar(ruta, linea_capas(ruta), aprobado=True)
    if isinstance(niveles, str):
        niveles = {e: niveles for e in {f["especie"] for f in filas}}
    for e, n in (niveles or {}).items():
        registrar(ruta, f"mapa web público: {e} a {n}", aprobado=True)
    return ruta


def _leer(ruta, version="publico", comercial=False) -> str:
    return generar(ruta, version, comercial).read_text(encoding="utf-8")


def _datos(html: str) -> dict:
    return json.loads(re.search(r'<script type="application/json" id="datos">(.*?)</script>', html, re.S)[1])


def _meta(html: str, nombre: str):
    m = re.search(rf'<meta name="mapasbio-{nombre}" content="([^"]*)">', html)
    return m and m[1]


def _df(puntos, **mas):
    return pd.DataFrame([{"especie": "A b", "lat": a, "lon": o, **mas} for a, o in puntos])


# --- cuadrícula ---

def test_cuadros_negativos_y_bordes():
    c, _ = agrupar(_df([(19.3, -99.2), (19.35, -99.15), (19.3, -99.1)]), {"A b": "0.1°"})
    assert [(x["i"], x["j"], x["n"]) for x in c] == [(193, -992, 2), (193, -991, 1)]


def test_cuadros_no_dependen_del_orden_del_archivo():
    df = pd.concat([_df([(19.3, -99.2), (15.01, -90), (-3.2, 0.05)]), _df([(1, 1)]).assign(especie="A a")])
    niveles = {"A b": "0.01°", "A a": "1°"}
    c, _ = agrupar(df, niveles)
    assert c == agrupar(df.iloc[::-1], niveles)[0]
    assert [(x["e"], x["i"], x["j"], x["p"]) for x in c] == [
        ("A a", 1, 1, 1.0), ("A b", -320, 5, 0.01), ("A b", 1501, -9000, 0.01), ("A b", 1930, -9920, 0.01)]


def test_anios_y_fuentes_del_cuadro():
    df = pd.DataFrame([{"especie": "A b", "lat": 1, "lon": 1, "fecha": f, "fuente": s} for f, s in [
        ("2012-09-23", "gbif"), ("1994-11", "iNaturalist/NaturaLista"), ("", "SNIB"), ("2001/2020", "snib-conabio"),
        ("ayer", "UNAM"), ("2005", "Libreta de Juan Pérez"), ("2005", "manual")]])
    c, _ = agrupar(df, {"A b": "1°"})
    assert c[0]["a"] == [1994, 2020] and c[0]["n"] == 7
    assert c[0]["f"] == ["Datos abiertos UNAM", "GBIF", "SNIB-CONABIO", "datos propios", "iNaturalist"]
    assert agrupar(df[df.fecha == ""], {"A b": "1°"})[0][0]["a"] == []


@pytest.mark.parametrize("fecha, esperado", [
    ("2012-09-23T10:11:12.1523", [2012, 2012]), ("2012-09-23 10:11:12.1523", [2012, 2012]), ("20120923", [2012, 2012]),
    ("2012-09-23T10:11/2014-01-02T11:12", [2012, 2014]), ("23/09/2012", [2012, 2012]), ("23 09 2012", [2012, 2012]),
    ("2090-01-01", []), ("20129999", []), ("9876543", []), ("1998-2003", [1998, 2003])])
def test_anios_de_fechas_escritas_de_varias_formas(fecha, esperado):
    assert web._anios([fecha]) == esperado


# --- privacidad de la pública ---

def test_publico_no_contiene_nada_exacto(tmp_path):
    html = _leer(_proyecto(tmp_path, lat=19.294132, lon=-99.193325, id_registro="987654321", fecha="2012-09-23",
                           institucion="COLECCION-X", titular="Persona Y", fuente="Libreta de Juan"))
    for secreto in ("19.294", "99.193", "987654321", "2012-09-23", "COLECCION-X", "Persona Y", "Libreta",
                    "inaturalist.org/observations", "gbif.org/occurrence", "03_capas", "CAPA-OMITIDA", "PRIVADO"):
        assert secreto not in html
    assert _datos(html)["cuadros"] == [
        {"e": 0, "i": 192, "j": -992, "p": 0.1, "n": 1, "a": [2012, 2012], "f": ["datos propios"]}]


def test_publico_igual_si_la_correccion_no_cambia_de_cuadro(tmp_path):
    ruta = _proyecto(tmp_path, lat=19.31, lon=-99.21)
    antes, privada = huella(ruta, "publico", False), huella(ruta, "privado", False)
    pd.DataFrame([{"id_registro": "1", "accion": "mover", "lat": "19.32", "lon": "-99.22"}]).to_csv(
        ruta / MANUALES, index=False)
    assert huella(ruta, "publico", False) == antes and huella(ruta, "privado", False) != privada


def test_ocultos_no_se_dibujan_y_se_cuentan(tmp_path):
    ruta = _proyecto(tmp_path, [{}, {"lat": 25.0, "coord_oculta": "True"}, {"lat": 26.0, "marca_coord_oculta": "True"}])
    d = _datos(_leer(ruta))
    assert [c["n"] for c in d["cuadros"]] == [1] and d["ocultos"] == [2] and d["licencias"] == [["CC BY", 1]]
    privada = _datos(_leer(ruta, "privado"))
    assert [r.get("o", 0) for r in privada["registros"]] == [0, 1, 1]


def test_no_mostrar_deja_la_especie_fuera(tmp_path):
    ruta = _proyecto(tmp_path, [{}, {"especie": "Rara ficticia", "fuente": "iNaturalist", "license": "cc0"}],
                     niveles={"A b": "0.1°", "Rara ficticia": "no mostrar"}, titulo="<i>A b</i> y <i>R. ficticia</i>")
    html = _leer(ruta)
    assert "ficticia" not in html.lower() and "CC0" not in html
    d = _datos(html)
    assert d["titulo"] == [["Registros de ", 0], ["A b", 1]] and d["licencias"] == [["CC BY", 1]]
    assert _meta(html, "niveles") == "{&quot;A b&quot;:&quot;0.1°&quot;}"
    assert "Rara ficticia" in _leer(ruta, "privado")


def test_capa_que_nombra_una_especie_oculta_no_genera(tmp_path):
    ruta = _proyecto(tmp_path, [{}, {"especie": "Rara ficticia"}], niveles={"A b": "1°", "Rara ficticia": "no mostrar"},
                     capas=(LIBRE, {**LIBRE, "nombre": "Zonas de Rara ficticia"}))
    with pytest.raises(ValueError, match="Zonas de Rara ficticia"):
        generar(ruta, "publico", False)


@pytest.mark.parametrize("texto", [
    "rara_ficticia_anp", "R_ficticia", "Raraficticia", "Rara  ficticia", "Rara\u00a0ficticia", "Rara-ficticia", "R.ficticia",
    "R ficticia", "Rficticia", "Rara (Sub) ficticia", "RARA FICTÍCIA", "zona_raraficticia_2020", "Otra denominacion"])
@pytest.mark.parametrize("campo", ["nombre", "fuente"])
def test_la_especie_oculta_se_reconoce_escrita_de_otra_forma(tmp_path, texto, campo):
    """Aunque no tenga ningún registro en el mapa: basta con que su "no mostrar" esté aprobado."""
    ruta = _proyecto(tmp_path, titulo=f"Zonas de {texto} y <i>A b</i>")
    (ruta / "01_taxonomia" / "nombres.csv").write_text(
        "nombre_original,nombre_aceptado\nOtra denominacion,Rara ficticia\n", encoding="utf-8")
    assert _datos(_leer(ruta))["titulo"][0][0].startswith("Zonas de")
    registrar(ruta, linea_nivel("Rara ficticia", "no mostrar"), aprobado=True)
    assert _datos(_leer(ruta))["titulo"] == [["Registros de ", 0], ["A b", 1]]
    _escribir_fondo(ruta, [LIBRE, {**LIBRE, campo: f"Zonas de {texto}"}])
    registrar(ruta, linea_capas(ruta), aprobado=True)
    with pytest.raises(ValueError, match="no mostrar"):
        generar(ruta, "publico", False)


def test_oculta_con_autor_se_reconoce_sin_el():
    for texto in ("Zona de Rara ficticia", "R. ficticia", "rara_ficticia_anp"):
        assert web._nombra(texto, ["Rara ficticia Pérez, 1900"], ["A b"]), texto
    assert not web._nombra("Zona de A b", ["A b c"], ["A b"])


@pytest.mark.parametrize("oculta", ["Rara cf. ficticia", "Rara aff. ficticia", "Rara sp. aff. ficticia", "Rara (Sub) ficticia",
                                    "cf. Rara ficticia", "Rara cf ficticia (Pérez, 1900)"])
def test_oculta_con_cf_aff_o_subgenero_se_reconoce_sin_ellos(oculta):
    for texto in ("Zona de Rara ficticia", "R. ficticia", "rara_ficticia_anp", f"Zona de {oculta}"):
        assert web._nombra(texto, [oculta], ["A b"]), texto
    assert not web._nombra("Zona de Rara horribilis", [oculta], ["A b"])
    assert not web._nombra("Zona de Rara ficticia", [oculta], ["Rara ficticia"])  # esa sí se muestra


@pytest.mark.parametrize("texto, oculto", [("Zona de A b c", True), ("Zona de A b", False), ("Zona de Rara ficticiana", False)])
def test_ocultas_y_visibles_que_se_contienen(tmp_path, texto, oculto):
    ruta = _proyecto(tmp_path, [{}, {"especie": "Rara ficticiana"}], titulo=texto)
    for e in ("A b c", "Rara ficticia"):
        registrar(ruta, linea_nivel(e, "no mostrar"), aprobado=True)
    assert (_datos(_leer(ruta))["titulo"] != [[texto, 0]]) is oculto


def test_todo_sin_mostrar_no_genera(tmp_path):
    with pytest.raises(ValueError, match="ningún registro"):
        generar(_proyecto(tmp_path, niveles="no mostrar"), "publico", False)


# --- niveles y capas aprobados ---

def test_sin_nivel_aprobado_no_genera_y_da_la_linea(tmp_path):
    ruta = _proyecto(tmp_path, niveles=None)
    antes = (ruta / "bitacora.md").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="mapa web público: A b a 0.01°"):
        generar(ruta, "publico", False)
    generar(ruta, "privado", False)  # la privada no lo necesita
    assert (ruta / "bitacora.md").read_text(encoding="utf-8") == antes


def test_nivel_exacto_no_se_acepta(tmp_path):
    with pytest.raises(ValueError, match="exacto"):
        generar(_proyecto(tmp_path, niveles="exacto"), "publico", False)
    with pytest.raises(ValueError, match="exacto"):
        linea_nivel("A b", "exacto")


def test_vale_el_ultimo_nivel_aprobado(tmp_path):
    ruta = _proyecto(tmp_path, niveles="0.01°")
    registrar(ruta, linea_nivel("A b", "1°"), aprobado=True)
    registrar(ruta, linea_nivel("A b", "0.01°"))  # sin aprobar: no cuenta
    assert _datos(_leer(ruta))["cuadros"][0]["p"] == 1


def test_proponer_niveles(tmp_path):
    ruta = _proyecto(tmp_path, [{"especie": "Ambystoma mexicanum"}, {"especie": "Rhinella horribilis"}, {"especie": "X y"}])
    (ruta / "01_taxonomia" / "nombres.csv").write_text(
        "nombre_original,nombre_aceptado\nAmbystoma mexicanum,X y\n", encoding="utf-8")  # por su otro nombre
    assert proponer_niveles(ruta) == {"Ambystoma mexicanum": "0.1°", "Rhinella horribilis": "0.01°", "X y": "0.1°"}


def test_publico_pide_confirmar_que_las_capas_no_salen_de_los_registros(tmp_path):
    ruta = _proyecto(tmp_path)
    carpeta = ruta / "06_web" / "fondo"
    marca = hashlib.sha256((carpeta / "fondo.jpg").read_bytes() + (carpeta / "capa0.geojson").read_bytes()).hexdigest()[:8]
    assert linea_capas(ruta) == ("mapa web público: ninguna de estas capas se hizo con los registros: ANP; Estados "
                                 f"(fondo {marca})")
    generar(ruta, "publico", False)
    # una capa agregada después de aprobar: se vuelve a pedir
    densidad = {"ruta": "d.tif", "nombre": "Densidad   de puntos", "fuente": "", "licencia": ""}
    _escribir_fondo(ruta, [LIBRE, ANP, densidad, ANP])
    with pytest.raises(ValueError) as e:
        generar(ruta, "publico", False)
    assert "los registros: ANP; ANP; Densidad de puntos; Estados (fondo " in str(e.value)
    assert linea_capas(ruta) in str(e.value)
    assert "no tienen fuente: Densidad de puntos" in str(e.value)
    for ejemplo in ("círculos o zonas", "recortados", "envuelven", "presencia o riqueza", "densidad", "modelos de distribución"):
        assert ejemplo in str(e.value)
    generar(ruta, "privado", False)
    registrar(ruta, linea_capas(ruta), aprobado=True)
    generar(ruta, "publico", False)


@pytest.mark.parametrize("archivo", ["fondo.jpg", "capa0.geojson"])
def test_archivo_del_fondo_sustituido_se_vuelve_a_confirmar(tmp_path, archivo):
    ruta = _proyecto(tmp_path)
    f = ruta / "06_web" / "fondo" / archivo
    f.write_bytes(f.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Falta aprobar que ninguna capa"):
        generar(ruta, "publico", False)


def test_sin_capas_no_se_pide_confirmarlas(tmp_path):
    ruta = _proyecto(tmp_path, capas=())
    assert _datos(_leer(ruta))["en_imagen"] == []


def test_la_linea_de_capas_no_se_toma_por_un_nivel(tmp_path):
    """Una especie que se llamara como el resto de la línea recibiría un nivel que nadie aprobó."""
    capa = {**LIBRE, "nombre": "Altitud a 1°"}
    especie = "ninguna de estas capas se hizo con los registros: Altitud"
    ruta = _proyecto(tmp_path, especie=especie, niveles=None, capas=(capa,))
    with pytest.raises(ValueError, match="Falta aprobar"):
        generar(ruta, "publico", False)
    (tmp_path / "b").mkdir()
    assert _leer(_proyecto(tmp_path / "b", capas=(capa,)))


# --- cuándo no se genera ---

def test_licencia_de_una_capa_cambiada_despues_de_exportar_no_genera(tmp_path):
    ruta = _proyecto(tmp_path)
    (ruta / "03_capas").mkdir()
    (ruta / "03_capas" / "capas.json").write_text(json.dumps([{**LIBRE, "licencia": "CC BY-NC 4.0"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="exportar_fondo"):
        generar(ruta, "publico", True)


def test_pendientes_o_fondo_atrasado_no_genera(tmp_path):
    ruta = _proyecto(tmp_path)
    pd.DataFrame([{"id_registro": "1", "accion": "borrar"}]).to_csv(ruta / PENDIENTES, index=False)
    with pytest.raises(ValueError, match="pendiente"):
        generar(ruta, "privado", False)
    (ruta / PENDIENTES).unlink()
    (ruta / "05_mapas" / "mapa.qgz").write_bytes(b"otro")
    with pytest.raises(ValueError, match="exportar_fondo"):
        generar(ruta, "privado", False)
    (ruta / "06_web" / "fondo" / "fondo.json").unlink()
    with pytest.raises(ValueError, match="exportar_fondo"):
        generar(ruta, "publico", False)
    assert not list((ruta / "06_web").glob("*.html*"))


def test_version_desconocida(tmp_path):
    with pytest.raises(ValueError, match="publico"):
        generar(tmp_path, "pública", False)


def test_sin_coordenadas_se_ignora_y_las_correcciones_cuentan(tmp_path):
    ruta = _proyecto(tmp_path, [{}, {"lat": ""}, {"lat": 95}, {"lat": 20.05}])
    pd.DataFrame([{"id_registro": "1", "accion": "borrar"},
                  {"id_registro": "manual-1", "accion": "agregar", "lat": "21.5", "lon": "-99", "especie": "A b"}]
                 ).to_csv(ruta / MANUALES, index=False)
    d = _datos(_leer(ruta))
    assert [(c["i"], c["f"]) for c in d["cuadros"]] == [(200, ["GBIF"]), (215, ["datos propios"])]


# --- uso comercial ---

def test_comercial_nombra_capas_y_registros(tmp_path):
    ruta = _proyecto(tmp_path, [{}, {"license": "cc-by-nc", "lat": 25}, {"license": "", "fuente": "iNaturalist"}])
    falta = sin_permiso_comercial(ruta)
    assert falta == {"capas": [{"nombre": "ANP", "licencia": "CC BY-NC 2.5 MX"}],
                     "registros": {"CC BY-NC": 1, "sin licencia declarada (derechos reservados)": 1}}
    with pytest.raises(ValueError) as e:
        generar(ruta, "publico", True)
    for texto in ("ANP", "CC BY-NC 2.5 MX", "sin licencia declarada", linea_permiso(ruta), SE_QUITA):
        assert texto in str(e.value)

    registrar(ruta, SE_QUITA, aprobado=True)
    with pytest.raises(ValueError, match=r'exportar_fondo\(.*sin_capas=\["ANP"\]\)'):
        generar(ruta, "publico", True)
    _escribir_fondo(ruta, [LIBRE])
    registrar(ruta, linea_capas(ruta), aprobado=True)
    html = _leer(ruta, comercial=True)
    assert sum(c["n"] for c in _datos(html)["cuadros"]) == 1 and _datos(html)["quitados"] is True
    assert _meta(html, "comercial") == "si"
    assert len(_datos(_leer(ruta, "privado", True))["registros"]) == 1
    assert sum(c["n"] for c in _datos(_leer(ruta))["cuadros"]) == 3  # sin uso comercial, todos

    registrar(ruta, linea_permiso(ruta), aprobado=True)  # vale la última
    assert sum(c["n"] for c in _datos(_leer(ruta, comercial=True))["cuadros"]) == 3


def test_el_permiso_vale_solo_para_lo_listado(tmp_path):
    nc = {"license": "cc-by-nc"}
    ruta = _proyecto(tmp_path, [{}, nc])
    linea = linea_permiso(ruta)
    assert re.fullmatch(r"mapa web: con permiso para uso comercial de todo lo listado \(lista [0-9a-f]{8}\)", linea)
    registrar(ruta, SE_QUITA, aprobado=True)
    registrar(ruta, linea, aprobado=True)
    generar(ruta, "publico", True)
    # otro registro no permitido, con el mismo conteo por licencia
    limpio = ruta / "02_depuracion" / "limpio.csv"
    df = pd.read_csv(limpio, dtype=str, keep_default_na=False)
    df.iloc[::-1].to_csv(limpio, index=False)
    assert linea_permiso(ruta) == linea  # el orden del archivo no cuenta
    df.loc[1, "id_registro"] = "77"
    df.to_csv(limpio, index=False)
    assert linea_permiso(ruta) != linea
    with pytest.raises(ValueError) as e:  # y la decisión anterior (quitar) tampoco revive
        generar(ruta, "publico", True)
    assert linea_permiso(ruta) in str(e.value) and "1 registros: CC BY-NC" in str(e.value)
    registrar(ruta, "mapa web: con permiso para uso comercial de todo lo listado", aprobado=True)  # sin lista: no vale
    with pytest.raises(ValueError, match="Falta aprobar"):
        generar(ruta, "publico", True)


def test_la_llamada_conserva_las_capas_ya_quitadas(tmp_path):
    """exportar_fondo rehace todo: si la llamada no nombrara la que ya se quitó, volvería a salir."""
    ruta = _proyecto(tmp_path, capas=(LIBRE, ANP, {**ANP, "ruta": "b.gpkg", "nombre": "Uso de suelo"}))
    _escribir_fondo(ruta, [LIBRE, ANP])
    registrar(ruta, SE_QUITA, aprobado=True)
    with pytest.raises(ValueError, match=r'sin_capas=\["ANP", "Uso de suelo"\]'):
        generar(ruta, "publico", True)


def test_la_decision_comercial_de_un_uso_no_vale_para_otro(tmp_path):
    ruta = _proyecto(tmp_path, capas=(), license="cc-by-nc")
    df, sin_capas = web._registros(ruta), {"capas": []}
    registrar(ruta, SE_QUITA, aprobado=True)
    assert web._para_uso_comercial(ruta, df, sin_capas).empty
    with pytest.raises(ValueError) as e:
        web._para_uso_comercial(ruta, df, sin_capas, "modelo de A b")
    assert str(e.value).splitlines()[-1] == "modelo de A b: se quita lo que no permite uso comercial"
    registrar(ruta, web._linea_permiso(df, sin_capas, "modelo de A b"), aprobado=True)
    assert len(web._para_uso_comercial(ruta, df, sin_capas, "modelo de A b")) == 1
    assert web._para_uso_comercial(ruta, df, sin_capas).empty


def test_comercial_sin_nada_que_lo_impida(tmp_path):
    ruta = _proyecto(tmp_path, capas=(LIBRE,))
    assert sin_permiso_comercial(ruta) == {"capas": [], "registros": {}}
    assert _datos(_leer(ruta, comercial=True))["quitados"] is False


def test_licencias_en_el_pie(tmp_path):
    filas = [{"license": "", "titular": "", "fuente": f} for f in ("iNaturalist", "GBIF", "campo")]
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    sin_consultar = _datos(_leer(_proyecto(tmp_path / "a", filas)))["licencias"]
    assert sin_consultar == [["licencia sin consultar", 2], ["licencia desconocida", 1]]
    consultadas = _datos(_leer(_proyecto(tmp_path / "b", filas, licencias=[
        ["1", "iNaturalist", "", "lupe"],
        ["2", "GBIF", "http://creativecommons.org/licenses/by-nc/4.0/legalcode", "Museo"]])))["licencias"]
    assert sorted(consultadas) == [["CC BY-NC 4.0", 1], ["licencia desconocida", 1],
                                   ["sin licencia declarada (derechos reservados)", 1]]


def test_publico_no_copia_licencias_desconocidas(tmp_path):
    libre = "© Juana López 2012-09-23, id 987654321, 19.294132"
    ruta = _proyecto(tmp_path, [{"license": libre}, {"license": "CC BY 4.0, Juana López"}, {"license": "CC_BY_4_0"},
                                {"license": "Public Domain"}, {"license": "dominio publico"}])
    html = _leer(ruta)
    assert "Juana" not in html and "19.294" not in html
    assert _datos(html)["licencias"] == [["dominio público", 2], ["otra licencia", 2], ["CC BY 4.0", 1]]
    assert [libre, 1] in _datos(_leer(ruta, "privado"))["licencias"]
    assert libre in sin_permiso_comercial(ruta)["registros"]


@pytest.mark.parametrize("texto, esperado", [
    ("cc-by-nc-nd", "CC BY-NC-ND"), ("CC_BY_4_0", "CC BY 4.0"), ("cc0", "CC0"),
    ("http://creativecommons.org/publicdomain/zero/1.0/legalcode", "CC0 1.0"),
    ("cc-by con permiso solo académico", "cc-by con permiso solo académico"), ("CC BY 2.5 MX", "CC BY 2.5 MX")])
def test_nombre_de_licencia(texto, esperado):
    assert web._nombre_licencia(texto) == esperado


# --- titulares para depositar junto a la pública ---

def test_titulares_solo_lleva_fuente_licencia_y_titular(tmp_path):
    secreto = {"lat": "19.123456", "lon": "-99.654321", "fecha": "2012-09-23", "institucion": "INSTITUCION-X",
               "url_origen": "https://ejemplo.org/obs/777", "localidad": "CUEVA-Y"}
    ruta = _proyecto(tmp_path, [{**secreto, "id_registro": str(98765 + i), "titular": "", **f} for i, f in enumerate([
        {"fuente": "iNaturalist", "titular": " Zoe "}, {"license": ""}, {"license": "CC0_1_0", "titular": "Beto"},
        {"license": "CC0_1_0", "titular": "Beto"}, {"titular": "  "}, {"fuente": "campo", "license": ""}])],
        licencias=[["98766", "GBIF", "CC0_1_0", "Ana"]])
    destino = guardar_titulares(ruta)
    assert destino == ruta / "06_web" / "titulares.csv"
    texto = destino.read_text(encoding="utf-8")
    assert texto.splitlines() == ["fuente,license,titular", "GBIF,CC0 1.0,Ana", "GBIF,CC0 1.0,Beto", "iNaturalist,CC BY,Zoe"]
    assert not any(v in texto for v in [*secreto.values(), "9876", "19.12", "99.65", "A b"])
    assert [a.name for a in destino.parent.iterdir() if a.suffix == ".tmp"] == []


def test_titulares_con_los_filtros_de_la_pagina_publica(tmp_path):
    ruta = _proyecto(tmp_path, [
        {"license": "rancho X 19.29,-99.19", "fuente": "Libreta Juan", "titular": "Ana"},
        {"license": "http://creativecommons.org/licenses/by-nc/4.0/legalcode", "fuente": "iNaturalist/NaturaLista",
         "titular": "Beto"},
        {"license": "", "fuente": "iNaturalist", "titular": "Carla"},
        {"especie": "Rara ficticia", "titular": "Dora"}], niveles={"A b": "0.1°", "Rara ficticia": "no mostrar"})
    assert guardar_titulares(ruta).read_text(encoding="utf-8").splitlines() == [
        "fuente,license,titular", "datos propios,otra licencia,Ana", "iNaturalist,CC BY-NC 4.0,Beto",
        "iNaturalist,sin licencia declarada (derechos reservados),Carla"]
    registrar(ruta, linea_nivel("Rara ficticia", "1°"), aprobado=True)  # vale el último nivel
    assert "Dora" in guardar_titulares(ruta).read_text(encoding="utf-8")


def test_titulares_sin_nivel_aprobado_o_con_pendientes_no_se_escriben(tmp_path):
    ruta = _proyecto(tmp_path, niveles=None)
    with pytest.raises(ValueError, match="mapa web público: A b a 0.01°"):  # podría ser una que no se muestra
        guardar_titulares(ruta)
    registrar(ruta, linea_nivel("A b", "1°"), aprobado=True)
    pd.DataFrame([{"id_registro": "1", "accion": "borrar"}]).to_csv(ruta / PENDIENTES, index=False)
    with pytest.raises(ValueError, match="pendiente"):
        guardar_titulares(ruta)
    assert not (ruta / "06_web" / "titulares.csv").exists()


# --- la página ---

def test_el_pie_nombra_las_fuentes_de_los_registros(tmp_path):
    ruta = _proyecto(tmp_path, [
        {}, {"fuente": "gbif "}, {"fuente": "GBIF"}, {"fuente": "iNaturalist/NaturaLista"}, {"fuente": "Libreta de Juan"},
        {"fuente": "SNIB", "coord_oculta": True}, {"fuente": "UNAM", "especie": "Rara ficticia"}],
        niveles={"A b": "0.1°", "Rara ficticia": "no mostrar"})
    assert _datos(_leer(ruta))["fuentes"] == [["GBIF", 3], ["datos propios", 1], ["iNaturalist", 1]]
    assert ["Libreta de Juan", 1] in _datos(_leer(ruta, "privado"))["fuentes"]
    assert "D.fuentes" in PLANTILLA.read_text(encoding="utf-8")


def test_el_estado_solo_se_escribe_si_cambia():
    """Es una región viva: reescribir lo mismo al mover el mapa hace que el lector de pantalla lo repita."""
    codigo = re.search(r"function contarVisibles\(\) \{.*?\n\}", PLANTILLA.read_text(encoding="utf-8"), re.S)[0]
    assert re.search(r"if \(\$\('estado'\)\.textContent !== (\w+)\) \$\('estado'\)\.textContent = \1;", codigo)


def test_textos_con_codigo_quedan_inertes(tmp_path):
    malo = "</script><img src=x onerror=alert(1)>"
    ruta = _proyecto(tmp_path, especie=f"A {malo}", titulo=f"<i>A</i> {malo}", institucion=malo, titular=malo)
    for version in ("publico", "privado"):
        html = _leer(ruta, version)
        assert "<img" not in html and html.count("</script>") == 3
        assert _datos(html)["titulo"] == [["A", 1], [f" {malo}", 0]]
        assert _datos(html)["especies"][0]["nombre"] == f"A {malo}"


def test_no_carga_nada_de_internet(tmp_path):
    ruta = _proyecto(tmp_path)
    for version in ("publico", "privado"):
        html = _leer(ruta, version)
        assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//|url\(\s*["']?(?!data:)|@import""",
                             re.sub(r"<script>.*?</script>", "", html, flags=re.S))
        assert "sourceMappingURL" not in html
        csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]*)"', html)[1]
        assert "default-src 'none'" in csp and "img-src data:" in csp and "http" not in csp
        assert "script-src 'unsafe-inline'" not in csp
        for codigo in re.findall(r"<script>(.*?)</script>", html, re.S):
            assert base64.b64encode(hashlib.sha256(codigo.encode("utf-8")).digest()).decode() in csp
        assert '<meta name="referrer" content="no-referrer">' in html and '<html lang="es"' in html


def test_plantilla_solo_pone_texto():
    carpeta = Path(web.__file__).with_name("plantillas")
    pagina = (carpeta / "mapa_web.html").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(", pagina)
    assert "</script" not in (carpeta / "leaflet.js").read_text(encoding="utf-8")
    assert "Volodymyr Agafonkin" in (carpeta / "LICENSE-leaflet.txt").read_text(encoding="utf-8")


def test_privado_lleva_la_franja_y_los_datos(tmp_path):
    ruta = _proyecto(tmp_path, [
        {"lat": 19.294132, "id_registro": "987", "institucion": "COL-X", "titular": "Persona Y", "incertidumbre_m": "251.0",
         "motivos": "precision_baja; en_mar"},
        {"id_registro": "55", "fuente": "iNaturalist", "fecha": ""},
        {"id_registro": "snib-1", "fuente": "SNIB-CONABIO", "url_origen": "https://ejemplo.org/1"},
        {"id_registro": "malo", "fuente": "SNIB-CONABIO", "url_origen": "javascript:alert(1)"}])
    destino = generar(ruta, "privado", False)
    assert destino == ruta / "06_web" / "PRIVADO_mapa.html"
    html = destino.read_text(encoding="utf-8")
    assert "PRIVADO: contiene localidades exactas. No publicar." in html
    assert "PRIVADO" in re.search(r"<title>(.*)</title>", html)[1]
    r = _datos(html)["registros"]
    assert r[0] == {"e": 0, "y": 19.294132, "x": -99.2, "id": "987", "d": "2012-09-23", "a": [2012, 2012], "f": "GBIF",
                    "s": "COL-X", "u": "251 m", "m": ["coordenadas con pocos decimales", "en el mar"], "l": "CC BY",
                    "t": "Persona Y", "h": "https://www.gbif.org/occurrence/987"}
    assert [x.get("h") for x in r[1:]] == ["https://www.inaturalist.org/observations/55", "https://ejemplo.org/1", None]
    assert "a" not in r[1]
    assert "javascript:alert" not in html and _meta(html, "niveles") is None
    assert _datos(html)["omitidas"] == [{"nombre": "CAPA-OMITIDA", "motivo": "es de puntos"}]


def test_marcas_tienen_texto():
    assert set(web.MARCAS) == set(MOTIVOS_EXCLUIBLES)


def test_colores(tmp_path):
    dos = [{}, {"especie": "C d"}]
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    assert [e["color"] for e in _datos(_leer(_proyecto(tmp_path / "a", dos)))["especies"]] == ["#E69F00", "#56B4E9"]
    b = _proyecto(tmp_path / "b", dos, opciones={"color_puntos": "#c05cd6"})
    assert {e["color"] for e in _datos(_leer(b))["especies"]} == {"#c05cd6"}


def test_capas_de_la_imagen_y_fuentes(tmp_path):
    d = _datos(_leer(_proyecto(tmp_path)))
    assert d["en_imagen"] == ["Estados"]
    assert d["capas"][1] == {"nombre": "ANP", "fuente": "CONANP", "licencia": "CC BY-NC 2.5 MX"}
    assert d["imagenes"][0]["datos"] == "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8imagen").decode()
    assert d["vectores"][0]["geojson"]["features"] and "archivo" not in d["vectores"][0]
    assert d["autor"] == "Autora Pérez" and d["gbif_sin_evaluar"] is False


def test_nota_de_gbif_sin_evaluar(tmp_path):
    ruta = _proyecto(tmp_path)
    limpio = ruta / "02_depuracion" / "limpio.csv"
    pd.read_csv(limpio, dtype=str).drop(columns="informationWithheld").to_csv(limpio, index=False)
    assert _datos(_leer(ruta))["gbif_sin_evaluar"] is True


def test_huella_en_la_pagina_y_sin_fecha(tmp_path, monkeypatch):
    ruta = _proyecto(tmp_path)
    html = _leer(ruta)
    assert _meta(html, "huella") == huella(ruta, "publico", False) and _meta(html, "comercial") == "no"

    class Manana(web.date):
        @classmethod
        def today(cls):
            return cls(2099, 1, 2)
    monkeypatch.setattr(web, "date", Manana)
    otra = _leer(ruta)
    assert _datos(otra)["fecha"] == "2099-01-02" and _meta(otra, "huella") == _meta(html, "huella")
    registrar(ruta, linea_nivel("A b", "1°"), aprobado=True)
    assert huella(ruta, "publico", False) != _meta(html, "huella")


def test_avisa_si_pesa_mucho(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "MAX_BYTES", 1000)
    with pytest.warns(UserWarning, match="MB"):
        assert generar(_proyecto(tmp_path), "publico", False).exists()


def test_no_toca_datos_ni_mapa(tmp_path):
    ruta = _proyecto(tmp_path)
    antes = {p: p.read_bytes() for p in ruta.rglob("*") if p.is_file()}
    generar(ruta, "publico", False), generar(ruta, "privado", False)
    assert all(p.read_bytes() == b for p, b in antes.items())
    assert {p.name for p in ruta.rglob("*") if p.is_file() and p not in antes} == {"publico_mapa.html", "PRIVADO_mapa.html"}


def test_el_paquete_incluye_las_plantillas():
    assert "plantillas/*" in (Path(web.__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
