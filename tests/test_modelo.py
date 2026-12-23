"""Modelo de distribución: propuesta aprobada, corrida y resultados. Las corridas piden elapid y si no está se omiten."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
from functools import partial
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform as proyectar
from test_esfuerzo import Resp, mosaico

from mapasbio import clima, maxent, modelo
from mapasbio.correcciones import MANUALES, PENDIENTES
from mapasbio.proyecto import registrar

ESPECIE = "Rara ficticia"
PASO = 1 / 120
OESTE, NORTE, LADO = -100.0, 20.0, 200  # el mundo virtual
BBOX = [-99.9, 18.5, -98.4, 19.95]  # más ancho que alto y lejos de los bordes del mundo
TIERRA = "03_capas/vector/tierra.gpkg"
MAR = -99.75  # al oeste de aquí no hay tierra
CLASES = [("CLASS", "CCQKT", "Arachnida"), ("FAMILY", "CVNXY", "Salticidae"), ("SPECIES", "4D82R", ESPECIE)]
MAPAS = {"idoneidad.tif", "confianza.tif", "zonas_muestreo.tif", "zonas_muestreo.csv", "variables.csv", "respuestas.png"}
ENTRADAS = {"propuesta.json", "esfuerzo.tif"}
ZONAS = [{"zona": 0, "presencias": 90, "fondo": 900, "evaluada": True}, {"zona": 1, "presencias": 6, "fondo": 9, "evaluada": False}]


# --- mundo virtual: cálido hacia el este, lluvioso hacia el norte; la especie vive en la esquina noreste ---

def _uv(lon, lat):
    return (np.asarray(lon) - OESTE) / (LADO * PASO), (NORTE - np.asarray(lat)) / (LADO * PASO)


def verdad(lon, lat):
    u, v = _uv(lon, lat)
    return np.exp(-((u - 0.85) ** 2 + (v - 0.15) ** 2) / 0.03)


def _centros():
    fila, columna = np.divmod(np.arange(LADO ** 2), LADO)
    return OESTE + (columna + 0.5) * PASO, NORTE - (fila + 0.5) * PASO


@pytest.fixture(scope="session")
def mundo(tmp_path_factory):
    """Una capa por variable, guardada en enteros con escala como las de CHELSA; las demás repiten a bio01 o a bio12."""
    raiz = tmp_path_factory.mktemp("mundo")
    u, v = (a.reshape(LADO, LADO) for a in _uv(*_centros()))
    rng = np.random.default_rng(5)
    for i, nombre in enumerate(clima.VARIABLES):
        a = 10 + 15 * u if nombre == "bio01" else 500 + 1500 * (1 - v) if nombre == "bio12" else None
        if a is None:
            a = 100 * (u if i % 2 else v) + rng.normal(0, 3, u.shape)
        datos = np.round((a + 273.15) * 10).astype("uint16")
        origen = from_origin(OESTE + i * 1.5e-14, NORTE - i * 4e-15, PASO + i * 1e-17, PASO)  # como los de CHELSA
        with rasterio.open(raiz / f"{nombre}.tif", "w", driver="GTiff", height=LADO, width=LADO, count=1, dtype="uint16",
                           crs="EPSG:4326", transform=origen, nodata=65535) as d:
            d.write(datos, 1)
            d.scales, d.offsets = (0.1,), (-273.15,)
    return raiz


def clima_virtual(monkeypatch, mundo):
    abrir = lambda url: rasterio.open(mundo / f"{re.search(r'/(bio..)/', url)[1]}.tif")  # noqa: E731
    monkeypatch.setattr(modelo, "bajar_clima", partial(clima.bajar_clima, abrir=abrir))


@pytest.fixture(autouse=True)
def sin_red(monkeypatch, mundo):
    clima_virtual(monkeypatch, mundo)


def celdas_del_grupo(n=4000):
    lon, lat = _centros()
    c = np.random.default_rng(2).choice(LADO ** 2, n, replace=False)
    return np.column_stack([lon[c], lat[c]])


def gbif(grupo=None, cuentas=None, pedidos=None):
    """GBIF falso: nombres, conteos y mosaicos con los puntos (lon, lat) de `grupo`."""
    grupo = celdas_del_grupo() if grupo is None else grupo
    cuentas = cuentas or {"4D82R": 50, "CVNXY": 600, "CCQKT": 5000}
    x, y = (grupo[:, 0] + 180) / 2.8125, (90 - grupo[:, 1]) / 2.8125

    def obtener(url, params=None, **kw):
        if pedidos is not None:
            pedidos.append((url, params))
        if "species/match" in url:
            return Resp({"diagnostics": {"matchType": "EXACT"},
                         "classification": [{"rank": r, "key": k, "name": n} for r, k, n in CLASES]})
        if not url.endswith(".mvt"):
            return Resp({"count": cuentas[params["taxonKey"]]})
        tx, ty = map(int, url.removesuffix(".mvt").split("/")[-2:])
        aqui = (np.floor(x) == tx) & (np.floor(y) == ty)
        puntos = list(zip(((x[aqui] - tx) * 512).astype(int).tolist(), ((y[aqui] - ty) * 512).astype(int).tolist()))
        return Resp(content=mosaico(puntos)) if puntos else Resp(status=204)
    return obtener


# --- proyecto virtual ---

def gpkg(archivo: Path, anillos, epsg=4326, capa="capa", tipo=3):
    """GeoPackage mínimo, un polígono por rasgo; `anillos` es una lista de polígonos, cada uno lista de anillos."""
    archivo.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(archivo)
    con.executescript(f"""
        create table if not exists gpkg_spatial_ref_sys (srs_name, srs_id integer primary key, organization,
            organization_coordsys_id integer, definition, description);
        create table if not exists gpkg_geometry_columns (table_name, column_name, geometry_type_name, srs_id, z, m);
        insert or ignore into gpkg_spatial_ref_sys values ('x', {epsg}, 'EPSG', {epsg}, '', '');
        insert into gpkg_geometry_columns values ('{capa}', 'geom', 'POLYGON', {epsg}, 0, 0);
        create table "{capa}" (fid integer primary key, geom blob);""")
    for poligono in anillos:
        wkb = struct.pack("<BII", 1, tipo, len(poligono))
        for a in poligono:
            wkb += struct.pack("<I", len(a)) + np.asarray(a, "<f8").tobytes()
        con.execute(f'insert into "{capa}" (geom) values (?)', (struct.pack("<2sBBi", b"GP", 0, 1, epsg) + wkb,))
    con.commit()
    con.close()


def rectangulo(oeste, sur, este, norte):
    return [(oeste, sur), (este, sur), (este, norte), (oeste, norte), (oeste, sur)]


def presencias(n=150, semilla=1):
    lon, lat = _centros()
    p = verdad(lon, lat) * (lon > BBOX[0]) * (lon < BBOX[2]) * (lat > BBOX[1]) * (lat < BBOX[3])
    rng = np.random.default_rng(semilla)
    c = rng.choice(LADO ** 2, n, replace=False, p=p / p.sum())
    mueve = rng.uniform(-0.4, 0.4, (2, n)) * PASO
    return [{"lat": round(a, 6), "lon": round(o, 6)} for a, o in zip(lat[c] + mueve[0], lon[c] + mueve[1])]


def proyecto(tmp_path, filas=None, bbox=BBOX, poligono="", **mas):
    ruta = tmp_path / "proyecto"
    (ruta / "02_depuracion").mkdir(parents=True)
    base = {"especie": ESPECIE, "fecha": "2012-09-23", "fuente": "campo", "coord_oculta": False, "incertidumbre_m": "30",
            "license": "cc-by", "titular": "alguien", **mas}
    filas = [{**base, "id_registro": str(731_000_000 + i), **f} for i, f in enumerate(presencias() if filas is None else filas)]
    pd.DataFrame(filas).to_csv(ruta / "02_depuracion" / "limpio.csv", index=False, encoding="utf-8")
    (ruta / "proyecto.yaml").write_text(json.dumps({"area": {"bbox": bbox, "poligono": poligono}}), encoding="utf-8")
    (ruta / "bitacora.md").write_text("# Bitácora\n\n", encoding="utf-8")
    gpkg(ruta / TIERRA, [[rectangulo(MAR, 18, -98, 21)]])
    return ruta


def proponer(ruta, obtener=None, **kw):
    return modelo.proponer(ruta, ESPECIE, TIERRA, obtener=obtener or gbif(), **kw)


def aprobar(ruta):
    registrar(ruta, modelo.linea_modelo(ruta, ESPECIE), aprobado=True)


def archivos(ruta):
    return {a.name for a in modelo.carpeta(ruta, ESPECIE).iterdir()}


def cambiar_limpio(ruta, f):
    limpio = ruta / "02_depuracion" / "limpio.csv"
    f(pd.read_csv(limpio, dtype=str, keep_default_na=False)).to_csv(limpio, index=False, encoding="utf-8")


def test_importar_no_carga_lo_de_los_modelos():
    codigo = "import sys, mapasbio.modelo; print({'elapid', 'sklearn', 'scipy', 'matplotlib', 'geopandas'} & set(sys.modules))"
    assert subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, check=True).stdout.strip() == "set()"


# --- registros que entran ---

def test_registros_usados(tmp_path):
    a, b, c = {"lat": 19.503, "lon": -98.997}, {"lat": 19.6, "lon": -99.0}, {"lat": 19.7, "lon": -99.0}
    ruta = proyecto(tmp_path, [
        {**a, "incertidumbre_m": "1000"}, {"lat": 19.501, "lon": -98.999, "incertidumbre_m": ""},  # mismo cuadro
        {**b, "incertidumbre_m": ""}, {**c, "incertidumbre_m": "1001"}, {**c, "coord_oculta": True},
        {**c, "marca_coord_oculta": "True"}, {**c, "lon": -99.85}, {**c, "lat": 25.0}, {**c, "especie": "Otra cosa"}])
    r = proponer(ruta)["registros"]
    assert r["total"] == 8
    assert r["quitados"] == {"coordenada_oculta": 2, "incertidumbre_mayor_de_1_km": 1, "fuera_del_area_o_de_tierra": 2,
                             "sin_clima": 0}
    assert (r["usados"], r["cuadros"], r["repetidos_en_su_cuadro"], r["sin_incertidumbre"]) == (3, 2, 1, 2)


def test_dos_en_un_cuadro_cuentan_uno(tmp_path):
    lon, lat = OESTE + 120.5 * PASO, NORTE - 60.5 * PASO
    ruta = proyecto(tmp_path, [{"lat": lat, "lon": lon}, {"lat": lat + 0.4 * PASO, "lon": lon - 0.4 * PASO},
                               {"lat": lat, "lon": lon + 0.6 * PASO}])
    r = proponer(ruta)["registros"]
    assert (r["usados"], r["cuadros"], r["repetidos_en_su_cuadro"]) == (3, 2, 1)


def test_sin_clima(tmp_path, monkeypatch):
    lon, lat = OESTE + 120.5 * PASO, NORTE - 60.5 * PASO
    ruta = proyecto(tmp_path, [{"lat": lat, "lon": lon}, {"lat": 19, "lon": -99}])
    leer = clima.leer_pila

    def con_hueco(archivos):
        pila, t = leer(archivos)
        pila[0, int((t.f - lat) / PASO), int((lon - t.c) / PASO)] = np.nan
        return pila, t

    monkeypatch.setattr(modelo, "leer_pila", con_hueco)
    r = proponer(ruta)["registros"]
    assert r["quitados"]["sin_clima"] == 1 and r["cuadros"] == 1


def test_correcciones_aprobadas_entran(tmp_path):
    ruta = proyecto(tmp_path, [{"lat": 19, "lon": -99}, {"lat": 19.2, "lon": -99}])
    columnas = ["id_registro", "accion", "lat", "lon", "especie"]
    pd.DataFrame([["731000000", "borrar", "", "", ""], ["manual-1", "agregar", "19.3", "-99", ESPECIE],
                  ["manual-2", "agregar", "19.4", "-99", ESPECIE]], columns=columnas).to_csv(ruta / MANUALES, index=False)
    assert proponer(ruta)["registros"]["cuadros"] == 3
    pd.DataFrame([["manual-2", "borrar", "", "", ""]], columns=columnas).to_csv(ruta / PENDIENTES, index=False)
    with pytest.raises(ValueError, match="pendientes"):
        proponer(ruta)


def test_especie_sin_registros(tmp_path):
    with pytest.raises(ValueError, match="No hay registros de «Otra cosa».*Rara ficticia"):
        modelo.proponer(proyecto(tmp_path), "Otra cosa", TIERRA, obtener=gbif())


# --- propuesta y línea ---

def test_linea(tmp_path):
    ruta = proyecto(tmp_path)
    p = proponer(ruta)
    linea = modelo.linea_modelo(ruta, ESPECIE)
    assert re.fullmatch(r"modelo de Rara ficticia: área -99\.9, 18\.5, -98\.4, 19\.95; variables bio01, bio12; comparado con "
                        r"Arachnida \(datos [0-9a-f]{8}\)", linea)
    assert p["linea"] == linea
    assert "APROBADO" not in (ruta / "bitacora.md").read_text(encoding="utf-8")


def test_propuesta_completa(tmp_path):
    ruta = proyecto(tmp_path)
    p = proponer(ruta)
    assert p == json.loads((modelo.carpeta(ruta, ESPECIE) / "propuesta.json").read_text(encoding="utf-8"))
    assert archivos(ruta) == ENTRADAS
    assert list(p["variables"]) == ["bio01", "bio12"] and len(p["variables_quitadas"]) == 13
    q = {x["variable"]: x["se_parece_a"] for x in p["variables_quitadas"]}
    assert q["bio15"] == "bio01" and q["bio04"] == "bio12"  # i impar repite a bio01; par, a bio12
    assert all(abs(x["correlacion"]) > 0.7 for x in p["variables_quitadas"])
    assert (p["grupo"]["nombre"], p["grupo"]["cumple"]) == ("Arachnida", True) and len(p["grupo"]["opciones"]) == 2
    assert p["comparacion"]["celdas"] == p["comparacion"]["usadas"] > 1000
    assert p["area"]["tipo"] == "bbox" and p["area"]["km2"] == pytest.approx(1.35 * 1.45 * 12_310 * 0.945, rel=0.03)
    assert p["tierra"] == TIERRA and p["nom059"] is None and p["comercial"] is False and p["avisos"] == []
    assert str(tmp_path) not in json.dumps(p) and tmp_path.name not in json.dumps(p)


def test_prioridad(tmp_path):
    ruta = proyecto(tmp_path)
    p = proponer(ruta, prioridad=["bio04"])
    assert list(p["variables"]) == ["bio04", "bio01"] and p["prioridad"] == ["bio04"]
    with pytest.raises(ValueError, match="bio19"):
        proponer(ruta, prioridad=["bio19"])


def test_grupo_elegido(tmp_path):
    ruta = proyecto(tmp_path)
    por_nombre, por_clave = proponer(ruta, grupo="Salticidae"), proponer(ruta, grupo="CVNXY")
    assert por_nombre["grupo"]["clave"] == por_clave["grupo"]["clave"] == "CVNXY"
    assert "comparado con Salticidae" in por_nombre["linea"]
    aviso = " ".join(por_nombre["avisos"])
    assert "Salticidae" in aviso and "Arachnida" in aviso and "5 %" in aviso
    with pytest.raises(ValueError, match="Salticidae.*Arachnida"):
        proponer(ruta, grupo="Aves")


def test_pocas_celdas_de_comparacion(tmp_path):
    p = proponer(proyecto(tmp_path), gbif(celdas_del_grupo(600)))
    assert any("comparación" in a and "1 000" in a for a in p["avisos"])


def test_nom059(tmp_path, monkeypatch):
    monkeypatch.setattr(modelo, "consultar", lambda nombres: {"categoria_2010": "", "categoria_2026": "A"})
    p = proponer(proyecto(tmp_path))
    assert p["nom059"] == "A" and any("NOM-059" in a for a in p["avisos"])


def test_poligono(tmp_path):
    ruta = proyecto(tmp_path / "a")
    assert proponer(ruta)["area"]["poligono"] is None
    lados = (-99.5, 18.7, -98.6, 19.6)
    x, y = proyectar("EPSG:4326", "EPSG:6372", *zip(*rectangulo(*lados)))
    for i, (epsg, anillo) in enumerate([(4326, rectangulo(*lados)), (6372, list(zip(x, y)))]):
        ruta = proyecto(tmp_path / str(i), poligono="03_capas/vector/area.gpkg")
        gpkg(ruta / "03_capas/vector/area.gpkg", [[anillo]], epsg)
        area = proponer(ruta)["area"]
        assert area["poligono"] == "03_capas/vector/area.gpkg" and area["tipo"] == "polígono"
        assert area["bbox"] == pytest.approx(lados, abs=0.003)
        assert area["km2"] == pytest.approx(0.9 * 0.9 * 12_310 * 0.945, rel=0.05)
        assert "área 03_capas/vector/area.gpkg;" in modelo.linea_modelo(ruta, ESPECIE)
    ruta = proyecto(tmp_path / "c", poligono="03_capas/vector/no_esta.gpkg")
    with pytest.raises(ValueError, match="no_esta.gpkg"):
        proponer(ruta)
    with pytest.raises(ValueError, match="tampoco.gpkg"):
        modelo.proponer(proyecto(tmp_path / "d"), ESPECIE, "tampoco.gpkg", obtener=gbif())
    with pytest.raises(ValueError, match="area.bbox"):
        proponer(proyecto(tmp_path / "e", bbox=[]))


def test_poligono_recorta_y_respeta_huecos(tmp_path):
    ruta = proyecto(tmp_path, [{"lat": 19.0, "lon": -99.0}, {"lat": 19.4, "lon": -99.0}, {"lat": 19.4, "lon": -98.5}],
                    poligono="03_capas/vector/area.gpkg")
    gpkg(ruta / "03_capas/vector/area.gpkg", [[rectangulo(-99.5, 18.7, -98.6, 19.6), rectangulo(-99.2, 18.9, -98.9, 19.1)]])
    r = proponer(ruta)["registros"]
    assert r["quitados"]["fuera_del_area_o_de_tierra"] == 2 and r["cuadros"] == 1


def test_lados_largos_se_curvan(tmp_path):
    """Un lado recto en EPSG:6372 es una curva en grados: mover solo las esquinas desplazaría el área."""
    ruta = tmp_path / "p"
    x0, y0, x1, y1 = 1_500_000, 600_000, 3_500_000, 2_000_000
    gpkg(ruta / "a.gpkg", [[rectangulo(x0, y0, x1, y1)]], 6372)
    _, (p,) = modelo._poligonos(ruta, "a.gpkg", "área")
    lon, lat = np.array(p["coordinates"][0]).T
    x, y = (np.array(v) for v in proyectar("EPSG:4326", "EPSG:6372", lon, lat))
    fuera = np.minimum(np.minimum(abs(x - x0), abs(x - x1)), np.minimum(abs(y - y0), abs(y - y1)))
    medios = [(np.array(v[1:]) + np.array(v[:-1])) / 2 for v in (lon, lat)]
    x, y = (np.array(v) for v in proyectar("EPSG:4326", "EPSG:6372", *medios))
    assert fuera.max() < 1
    assert np.minimum(np.minimum(abs(x - x0), abs(x - x1)), np.minimum(abs(y - y0), abs(y - y1))).max() < 50


def test_vectores_que_no_sirven(tmp_path):
    ruta = tmp_path / "p"
    gpkg(ruta / "dos.gpkg", [[rectangulo(0, 0, 1, 1)]], capa="una")
    gpkg(ruta / "dos.gpkg", [[rectangulo(2, 2, 3, 3)]], capa="otra")
    with pytest.raises(ValueError, match="otra, una.*layername"):
        modelo._poligonos(ruta, "dos.gpkg", "tierra")
    relativa, (p,) = modelo._poligonos(ruta, "dos.gpkg|layername=otra", "tierra")
    assert relativa == "dos.gpkg|layername=otra" and p["coordinates"][0][0] == [2, 2]
    (ruta / "x.shp").write_bytes(b"nada")
    with pytest.raises(ValueError, match="GeoPackage"):
        modelo._poligonos(ruta, "x.shp", "tierra")
    (ruta / "roto.gpkg").write_bytes(b"nada")
    with pytest.raises(ValueError, match="roto.gpkg"):
        modelo._poligonos(ruta, "roto.gpkg", "tierra")
    gpkg(ruta / "lineas.gpkg", [[rectangulo(0, 0, 1, 1)]], tipo=5)
    with pytest.raises(ValueError, match="polígonos"):
        modelo._poligonos(ruta, "lineas.gpkg", "tierra")
    gpkg(ruta / "vacia.gpkg", [])
    with pytest.raises(ValueError, match="polígonos"):
        modelo._poligonos(ruta, "vacia.gpkg", "tierra")
    gpkg(tmp_path / "ajena.gpkg", [[rectangulo(0, 0, 1, 1)]])
    with pytest.raises(ValueError, match="dentro del proyecto"):
        modelo._poligonos(ruta, "../ajena.gpkg", "tierra")


def test_lee_lo_mismo_que_geopandas(tmp_path):
    geopandas = pytest.importorskip("geopandas")
    from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, shape
    a = Polygon(rectangulo(0, 0, 4, 4), [rectangulo(1, 1, 2, 2)])
    b = Polygon([(x, y, 7) for x, y in rectangulo(5, 5, 6, 7)])
    capa = geopandas.GeoDataFrame(geometry=[a, MultiPolygon([a, b]), GeometryCollection([b]), None, Polygon()], crs=4326)
    capa.to_file(tmp_path / "a.gpkg", driver="GPKG")
    _, leidos = modelo._poligonos(tmp_path, "a.gpkg", "tierra")
    esperados = [a, Polygon(rectangulo(0, 0, 4, 4), [rectangulo(1, 1, 2, 2)]), b, b]
    assert len(leidos) == 4 and all(shape(p).equals(e) for p, e in zip(leidos, esperados))


@pytest.mark.parametrize("prioridad", [(), ["bio04"]])
def test_la_linea_no_cambia_por_el_redondeo_de_las_rejillas(tmp_path, prioridad):
    """Las capas de CHELSA difieren entre sí en el decimal 14: ni eso ni guardar esfuerzo.tif cambian los datos."""
    ruta = proyecto(tmp_path)
    p = proponer(ruta, prioridad=prioridad)
    rejillas = set()
    for a in (ruta / "00_originales/capas/chelsa").glob("*.tif"):
        with rasterio.open(a) as r:
            rejillas.add(tuple(r.transform))
    assert len(rejillas) > 3
    assert modelo.linea_modelo(ruta, ESPECIE) == p["linea"]


def test_secreto(tmp_path):
    """Sin el secreto, quien conoce casi todos los registros encontraría el que falta probando celda por celda."""
    a, b = proyecto(tmp_path / "a"), proyecto(tmp_path / "b")
    linea = proponer(a)["linea"]
    archivo = a / "02_depuracion" / "secreto_modelos.txt"
    secreto = archivo.read_text(encoding="utf-8")
    assert re.fullmatch(r"[0-9a-f]{32}", secreto)
    assert proponer(b)["linea"] != linea == proponer(a)["linea"] == modelo.linea_modelo(a, ESPECIE)
    assert archivo.read_text(encoding="utf-8") == secreto  # nunca se cambia
    assert not [x.name for x in modelo.carpeta(a, ESPECIE).iterdir() if secreto.encode() in x.read_bytes()]
    archivo.unlink()
    with pytest.raises(ValueError, match="secreto_modelos.txt.*proponer"):
        modelo.linea_modelo(a, ESPECIE)
    assert not archivo.exists()
    archivo.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="secreto_modelos.txt"):
        proponer(a)


def test_esfuerzo_nuevo_borra_sus_estadisticas(tmp_path):
    ruta = proyecto(tmp_path)
    proponer(ruta)
    (modelo.carpeta(ruta, ESPECIE) / "esfuerzo.tif.aux.xml").write_text("viejo", encoding="utf-8")
    proponer(ruta)
    assert archivos(ruta) == ENTRADAS


def test_cambia_un_registro(tmp_path):
    ruta = proyecto(tmp_path)
    antes = proponer(ruta)["linea"]
    cambiar_limpio(ruta, lambda df: df.iloc[::-1])
    assert modelo.linea_modelo(ruta, ESPECIE) == antes  # el orden no cuenta
    cambiar_limpio(ruta, lambda df: df.iloc[1:])
    assert modelo.linea_modelo(ruta, ESPECIE) != antes


def test_la_linea_depende_de_todo(tmp_path):
    ruta = proyecto(tmp_path)
    lineas = {proponer(ruta)["linea"], proponer(ruta, comercial=True)["linea"], proponer(ruta, grupo="CVNXY")["linea"],
              proponer(ruta, prioridad=["bio12"])["linea"], proponer(ruta, gbif(celdas_del_grupo(3999)))["linea"]}
    (ruta / TIERRA).unlink()
    gpkg(ruta / TIERRA, [[rectangulo(MAR + 0.1, 18, -98, 21)]])
    assert len(lineas | {modelo.linea_modelo(ruta, ESPECIE)}) == 6


def test_cambia_el_area(tmp_path):
    ruta = proyecto(tmp_path)
    proponer(ruta)
    (ruta / "proyecto.yaml").write_text(json.dumps({"area": {"bbox": [-99.9, 18.5, -98.4, 19.9]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="proponer"):
        modelo.linea_modelo(ruta, ESPECIE)


def test_sin_propuesta(tmp_path):
    with pytest.raises(ValueError, match="proponer"):
        modelo.linea_modelo(proyecto(tmp_path), ESPECIE)


def test_linea_sin_red(tmp_path, monkeypatch):
    ruta = proyecto(tmp_path)
    p = proponer(ruta)
    monkeypatch.setattr(modelo, "bajar_clima", None)
    monkeypatch.setattr("requests.sessions.Session.request", None)
    assert modelo.linea_modelo(ruta, ESPECIE) == p["linea"]


def test_a_gbif_no_van_coordenadas_de_registros(tmp_path):
    pedidos = []
    proponer(proyecto(tmp_path), gbif(pedidos=pedidos))
    texto = json.dumps(pedidos)
    assert pedidos and not any(str(abs(r[k])) in texto for r in presencias() for k in ("lat", "lon"))


def test_comercial(tmp_path):
    ruta = proyecto(tmp_path)
    cambiar_limpio(ruta, lambda df: df.assign(license=["cc-by-nc"] * 5 + ["cc-by"] * (len(df) - 5)))
    assert proponer(ruta)["registros"]["cuadros"] > 0  # sin uso comercial no se pregunta
    registrar(ruta, "mapa web: se quita lo que no permite uso comercial", aprobado=True)
    with pytest.raises(ValueError, match="5 registros: CC BY-NC") as e:
        proponer(ruta, comercial=True)
    permiso, quitar = str(e.value).splitlines()[-2:]
    assert permiso.startswith("modelo de Rara ficticia: con permiso para uso comercial de todo lo listado (lista ")
    registrar(ruta, permiso.replace("modelo de Rara ficticia", "mapa web"), aprobado=True)
    with pytest.raises(ValueError, match="Falta aprobar"):
        proponer(ruta, comercial=True)
    registrar(ruta, permiso, aprobado=True)
    assert proponer(ruta, comercial=True)["registros"]["quitados"]["sin_permiso_comercial"] == 0
    registrar(ruta, quitar, aprobado=True)
    r = proponer(ruta, comercial=True)["registros"]
    assert r["quitados"]["sin_permiso_comercial"] == 5 and r["usados"] == 145


def _modelo_minimo(ruta, **cambios):
    """modelo.json aprobado y al día, sin ajustar nada: para lo que solo usa la especie y la línea."""
    c = modelo.carpeta(ruta, ESPECIE)
    m = json.loads((c / "propuesta.json").read_text(encoding="utf-8"))
    (c / "modelo.json").write_text(json.dumps({**m, **cambios}), encoding="utf-8")
    return c


def test_proponer_con_un_modelo_al_dia_pide_rehacer(tmp_path, monkeypatch):
    ruta = proyecto(tmp_path)
    proponer(ruta)
    _modelo_minimo(ruta)
    todo = lambda: {a: (a.read_bytes(), a.stat().st_mtime_ns) for a in ruta.rglob("*") if a.is_file()}  # noqa: E731
    antes, pedidos = todo(), []
    with monkeypatch.context() as m:
        m.setattr(modelo, "bajar_clima", None)
        with pytest.raises(ValueError, match="aprobado y al día.*rehacer=True"):
            proponer(ruta, gbif(celdas_del_grupo(3999), pedidos=pedidos))
    assert todo() == antes and not pedidos
    assert proponer(ruta, gbif(celdas_del_grupo(3999)), rehacer=True)["linea"]
    assert modelo.atrasado(ruta, modelo.carpeta(ruta, ESPECIE)) is True
    proponer(ruta)  # con el modelo atrasado no hace falta


def test_proponer_con_modelo_json_danado(tmp_path):
    ruta = proyecto(tmp_path)
    proponer(ruta)
    for malo in ("{", "[]", "{}"):
        (modelo.carpeta(ruta, ESPECIE) / "modelo.json").write_text(malo, encoding="utf-8")
        proponer(ruta)


def test_linea_final(tmp_path):
    ruta = proyecto(tmp_path)
    codigo = re.search(r"\(datos ([0-9a-f]{8})\)$", proponer(ruta)["linea"])[1]
    c = _modelo_minimo(ruta)
    assert modelo.linea_final(c) == f"modelo aprobado: Rara ficticia (datos {codigo})"
    _modelo_minimo(ruta, linea="de una versión sin código")
    assert modelo.linea_final(c).startswith("modelo aprobado: Rara ficticia (datos ")


def test_sin_elapid_ajustar_lo_dice(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "elapid", None)
    ruta = proyecto(tmp_path)
    proponer(ruta)
    with pytest.raises(RuntimeError, match=r"mapasbio\[modelos\]"):
        modelo.ajustar(ruta, ESPECIE)
    assert archivos(ruta) == ENTRADAS


@pytest.mark.parametrize("especie", ["../fuera", "a/b\\c", "Rara ficticia", "Ñandú  (Sub) b"])
def test_carpeta_no_se_sale(tmp_path, especie):
    c = modelo.carpeta(tmp_path, especie)
    assert c.parent == tmp_path / "07_modelos" and re.fullmatch(r"[A-Za-z0-9_-]+", c.name)


# --- corrida (con elapid) ---

@pytest.fixture(scope="module")
def base(tmp_path_factory, mundo):
    """Proyecto aprobado y corrido una vez; cada prueba trabaja sobre su copia."""
    pytest.importorskip("elapid")
    with pytest.MonkeyPatch.context() as m:
        clima_virtual(m, mundo)
        ruta = proyecto(tmp_path_factory.mktemp("base"))
        proponer(ruta)
        aprobar(ruta)
        return ruta, modelo.ajustar(ruta, ESPECIE)


@pytest.fixture
def corrido(base, tmp_path):
    ruta = tmp_path / "copia"
    shutil.copytree(base[0], ruta)
    return ruta, base[1]


def leer(ruta, nombre):
    with rasterio.open(modelo.carpeta(ruta, ESPECIE) / nombre) as r:
        return r.read(1), r.transform, r.crs, r.nodata


def test_sin_aprobar_no_corre(tmp_path):
    pytest.importorskip("elapid")
    ruta = proyecto(tmp_path)
    p = proponer(ruta)
    registrar(ruta, p["linea"])  # anotada, pero no aprobada
    with pytest.raises(ValueError, match=re.escape(p["linea"])):
        modelo.ajustar(ruta, ESPECIE)
    assert archivos(ruta) == ENTRADAS
    aprobar(ruta)
    cambiar_limpio(ruta, lambda df: df.iloc[1:])
    with pytest.raises(ValueError, match="proponer"):
        modelo.ajustar(ruta, ESPECIE)
    registrar(ruta, modelo.linea_modelo(ruta, ESPECIE), aprobado=True)  # la propuesta que vio ya no es la de estos datos
    with pytest.raises(ValueError, match="proponer"):
        modelo.ajustar(ruta, ESPECIE)
    assert archivos(ruta) == ENTRADAS


def test_la_especie_queda_en_su_esquina(corrido):
    """Ejes invertidos, celdas corridas o variables cambiadas de orden pondrían la idoneidad en otro lado."""
    ruta, _ = corrido
    esquinas = {"NE": (-98.6, 19.75), "NO": (-99.7, 19.75), "SE": (-98.6, 18.6), "SO": (-99.7, 18.6)}
    with rasterio.open(modelo.carpeta(ruta, ESPECIE) / "idoneidad.tif") as r:
        valor = {k: float(v[0]) for (k, _), v in zip(esquinas.items(), r.sample(esquinas.values()))}
        a, t = r.read(1), r.transform
    assert valor["NE"] > 0.5 and max(v for k, v in valor.items() if k != "NE") < 0.1, valor
    fila, columna = np.nonzero(np.isfinite(a))
    lon, lat = t.c + (columna + 0.5) * t.a, t.f + (fila + 0.5) * t.e
    assert maxent._spearman(a[fila, columna], verdad(lon, lat)) > 0.9
    with rasterio.open(next((ruta / "00_originales/capas/chelsa").glob("bio01_*.tif"))) as r:
        assert r.transform.almost_equals(t, precision=1e-9) and r.shape == a.shape


def test_presencias_en_su_celda(tmp_path, monkeypatch):
    """El clima con el que se entrena es, fila por fila, el del lugar de cada registro."""
    pytest.importorskip("elapid")
    ruta = proyecto(tmp_path)
    proponer(ruta)
    aprobar(ruta)
    visto = {}

    def espia(X, y, zona):
        visto.update(X=X, y=y)
        raise RuntimeError("basta")

    monkeypatch.setattr(maxent, "validar", espia)
    with pytest.raises(RuntimeError, match="basta"):
        modelo.ajustar(ruta, ESPECIE)
    X = visto["X"][visto["y"] == 1]
    lugares = {(int((NORTE - r["lat"]) / PASO), int((r["lon"] - OESTE) / PASO)) for r in presencias()}
    esperado = [(10 + 15 * (c + 0.5) / LADO, 500 + 1500 * (1 - (f + 0.5) / LADO)) for f, c in sorted(lugares)]
    assert np.abs(X[["bio01", "bio12"]].to_numpy() - esperado).max() < 0.06


def test_archivos_y_rangos(corrido):
    ruta, m = corrido
    assert archivos(ruta) == MAPAS | ENTRADAS | {"modelo.json", "metodos.md"}
    assert m["veredicto"] in ("útil", "débil"), m["motivos"]
    a, t, crs, nodata = leer(ruta, "idoneidad.tif")
    dentro = np.isfinite(a)
    assert a.dtype == np.float32 and np.isnan(nodata) and crs.to_epsg() == 4326
    assert 0 <= a[dentro].min() and a[dentro].max() <= 1
    columna_mar = int((MAR - t.c) / t.a)
    assert not dentro[:, :columna_mar].any() and dentro[:, columna_mar + 1:].all()
    c, t2, _, _ = leer(ruta, "confianza.tif")
    assert t2 == t and set(np.unique(c[dentro])) <= {1, 2, 3} and (c[~dentro] == 0).all()
    tabla = pd.read_csv(modelo.carpeta(ruta, ESPECIE) / "zonas_muestreo.csv")
    assert list(tabla.columns) == ["lat_centro", "lon_centro", "km2", "idoneidad_media", "nota"] and len(tabla) > 3
    assert tabla["nota"].str.contains("caminos, permisos, propiedad ni seguridad").all()
    v = pd.read_csv(modelo.carpeta(ruta, ESPECIE) / "variables.csv")
    assert set(v["variable"]) == {"bio01", "bio12"} and (v["importancia"] > 0).all()
    assert (modelo.carpeta(ruta, ESPECIE) / "respuestas.png").read_bytes()[:4] == b"\x89PNG"


def test_zonas_de_muestreo(corrido):
    ruta, m = corrido
    a, t, *_ = leer(ruta, "idoneidad.tif")
    c, e, z = (leer(ruta, n)[0] for n in ("confianza.tif", "esfuerzo.tif", "zonas_muestreo.tif"))
    cerca = np.zeros(e.shape, bool)
    for f, k in zip(*np.nonzero(e)):
        cerca[max(f - 1, 0):f + 2, max(k - 1, 0):k + 2] = True
    esperado = (a >= np.float32(m["corte"])) & (c == 1) & ~cerca
    assert ((z == 1) == esperado).all() and (z[np.isnan(a)] == 255).all() and set(np.unique(z)) == {0, 1, 255}
    tabla = pd.read_csv(modelo.carpeta(ruta, ESPECIE) / "zonas_muestreo.csv")
    orden = tabla["km2"] * tabla["idoneidad_media"]
    assert (orden.diff().dropna() <= 0.2).all()  # lo que mueve el redondeo
    fila, columna = np.nonzero(esperado)
    lon, lat = t.c + (columna + 0.5) * t.a, t.f + (fila + 0.5) * t.e
    una = tabla.iloc[0]
    aqui = (abs(lat - una["lat_centro"]) < 0.05) & (abs(lon - una["lon_centro"]) < 0.05)
    assert una["km2"] == pytest.approx(aqui.sum() * 0.85842 * np.cos(np.radians(una["lat_centro"])), rel=0.01)
    assert una["idoneidad_media"] == pytest.approx(a[fila, columna][aqui].mean(), abs=0.001)


class Fijo:
    def __init__(self, f):
        self.predict = f


def test_cada_prediccion_en_su_celda(monkeypatch):
    """Rejilla más ancha que alta, con huecos y bloques que no coinciden con las filas; columnas en su orden."""
    pila = np.arange(24, dtype="float32").reshape(2, 3, 4)
    dominio = np.ones((3, 4), bool)
    dominio[1, 2] = dominio[0, 0] = False
    monkeypatch.setattr(modelo, "_BLOQUE", 3)
    modelo_ = Fijo(lambda x: (x["b"] - 2 * x["a"]).to_numpy())
    idoneidad, _ = modelo._predecir(modelo_, [modelo_], pila, dominio, pd.DataFrame({"a": [0.0], "b": [0.0]}))
    assert (idoneidad[dominio] == (pila[1] - 2 * pila[0])[dominio]).all() and np.isnan(idoneidad[~dominio]).all()


def test_cerca_del_grupo():
    """El cuadro y sus 8 vecinos, sin dar la vuelta en los bordes de la rejilla."""
    pytest.importorskip("scipy")
    visto = np.zeros((6, 7), bool)
    visto[0, 0] = visto[3, 4] = True
    esperado = np.zeros((6, 7), bool)
    esperado[:2, :2] = esperado[2:5, 3:6] = True
    assert (modelo._cerca_del_grupo(visto) == esperado).all()


def test_confianza(monkeypatch):
    """3 gana a 2 y 2 a 1: fuera de lo observado, modelos que no coinciden y lo demás."""
    pila = np.array([[[0, 1, 2, 9]]], "float32")
    monkeypatch.setattr(modelo, "_BLOQUE", 3)
    idoneidad, confianza = modelo._predecir(
        Fijo(lambda x: x["a"].to_numpy() / 10), [Fijo(lambda x: x["a"].to_numpy() / 4), Fijo(lambda x: 0 * x["a"].to_numpy())],
        pila, np.array([[False, True, True, True]]), pd.DataFrame({"a": [0.0, 2.0]}))
    assert np.isnan(idoneidad[0, 0]) and idoneidad[0, 1:] == pytest.approx([0.1, 0.2, 0.9])
    assert confianza.tolist() == [[0, 1, 2, 3]]


def test_sin_datos_de_registros(corrido):
    ruta, _ = corrido
    df = pd.read_csv(ruta / "02_depuracion" / "limpio.csv", dtype=str)
    secretos = {*df["id_registro"], *df["lat"], *df["lon"], "alguien", str(ruta.parent), ruta.parent.name}
    for archivo in modelo.carpeta(ruta, ESPECIE).iterdir():
        contenido = archivo.read_bytes()
        assert not [s for s in secretos if s.encode() in contenido], archivo.name


def test_el_corte_no_senala_un_registro(corrido):
    """Con todos sus decimales sería la predicción de una sola celda: la de una presencia."""
    ruta, m = corrido
    a, *_ = leer(ruta, "idoneidad.tif")
    decimales = len(str(m["corte"]).partition(".")[2])
    assert (np.round(a.astype(float), decimales) == m["corte"]).sum() > 20


def test_cuadros_propios_en_zonas(corrido):
    ruta, m = corrido
    z, t, *_ = leer(ruta, "zonas_muestreo.tif")
    propios = {(int((t.f - r["lat"]) / PASO), int((r["lon"] - t.c) / PASO)) for r in presencias()}
    dentro = sum(int(z[c] == 1) for c in propios)
    assert m["cuadros_propios_en_zonas"] == dentro > 0
    texto = (modelo.carpeta(ruta, ESPECIE) / "metodos.md").read_text(encoding="utf-8")
    assert f"{dentro} cuadros donde el proyecto tiene registros de la especie" in texto
    assert "ni en sus 8 vecinos" in texto and "redondeado a 2 decimales (mínimo 0.01)" in texto


def test_modelo_json(corrido):
    ruta, m = corrido
    p = json.loads((modelo.carpeta(ruta, ESPECIE) / "propuesta.json").read_text(encoding="utf-8"))
    assert m == json.loads((modelo.carpeta(ruta, ESPECIE) / "modelo.json").read_text(encoding="utf-8"))
    assert m["linea"] == p["linea"] and "huella" not in m and m["prioridad"] == p["prioridad"] == []
    assert len(m["ajustes"]) == 9 and m["elegido"]["funciones"] and {"auc", "boyce", "omision"} <= set(m)
    assert "zonas" not in m  # los conteos por zona nadie los usa y ayudan a deducir registros
    medidas = [x for d in (m, *m["ajustes"]) for k in ("auc", "boyce", "omision") for x in d[k].values()]
    assert len(medidas) == 100 and all(x == round(x, 3) for x in medidas)
    metodos = (modelo.carpeta(ruta, ESPECIE) / "metodos.md").read_bytes()
    assert m["metodos_sha256"] == hashlib.sha256(metodos).hexdigest()
    assert m["versiones"]["elapid"] and m["nom059"] is None and m["registros"] == p["registros"]


def test_repetible(corrido):
    ruta, m = corrido
    antes = {n: (modelo.carpeta(ruta, ESPECIE) / n).read_bytes() for n in MAPAS}
    np.random.seed(99)
    otra = modelo.ajustar(ruta, ESPECIE)
    assert otra == m and archivos(ruta) == MAPAS | ENTRADAS | {"modelo.json", "metodos.md"}
    assert {n: (modelo.carpeta(ruta, ESPECIE) / n).read_bytes() for n in MAPAS} == antes


def test_atrasado(corrido, monkeypatch):
    ruta, _ = corrido
    carpeta = modelo.carpeta(ruta, ESPECIE)
    monkeypatch.setitem(sys.modules, "elapid", None)
    assert modelo.atrasado(ruta, carpeta) is False
    vacia = carpeta.with_name("Otra")
    vacia.mkdir()
    assert modelo.atrasado(ruta, vacia) is True
    cambiar_limpio(ruta, lambda df: df.iloc[1:])
    assert modelo.atrasado(ruta, carpeta) is True
    (carpeta / "esfuerzo.tif").unlink()
    assert modelo.atrasado(ruta, carpeta) is True


def test_atrasado_con_archivos_rotos(tmp_path):
    """Sin elapid: modelo.json solo necesita la especie y la línea."""
    ruta = proyecto(tmp_path)
    p = proponer(ruta)
    carpeta = modelo.carpeta(ruta, ESPECIE)
    (carpeta / "modelo.json").write_text(json.dumps(p), encoding="utf-8")
    assert modelo.atrasado(ruta, carpeta) is False
    sin_rejilla = {k: v for k, v in p.items() if k != "rejilla"}  # así eran las de antes
    for malo in (sin_rejilla, {}, [], None, {**p, "clima": []}, {**p, "rejilla": 3}, {**p, "grupo": "x"}, {**p, "area": "x"}):
        (carpeta / "propuesta.json").write_text(json.dumps(malo), encoding="utf-8")
        assert modelo.atrasado(ruta, carpeta) is True, malo
    for malo in ("{", "[" * 200_000):
        (carpeta / "propuesta.json").write_text(malo, encoding="utf-8")
        assert modelo.atrasado(ruta, carpeta) is True
    for malo in (b"a: [", b"\xff", b"- uno"):
        (ruta / "proyecto.yaml").write_bytes(malo)
        for f in (lambda: modelo.atrasado(ruta, carpeta), lambda: proponer(ruta)):
            with pytest.raises(ValueError, match="proyecto.yaml no se puede leer"):
                f()
    (ruta / "proyecto.yaml").write_text("area: península", encoding="utf-8")
    with pytest.raises(ValueError, match="Falta el área"):
        proponer(ruta)


def _veredicto(monkeypatch, cual):
    monkeypatch.setattr(maxent, "veredicto", lambda cuadros, medidas: (cual, ["AUC de 0.500, menor de 0.600"]))


def test_no_usar_sin_mapas(corrido, monkeypatch):
    ruta, _ = corrido
    mapa = modelo.carpeta(ruta, ESPECIE) / "mapa_idoneidad"
    mapa.mkdir()
    (mapa / "a.txt").write_text("a mano", encoding="utf-8")
    (modelo.carpeta(ruta, ESPECIE) / "idoneidad.tif.aux.xml").write_text("viejo", encoding="utf-8")
    _veredicto(monkeypatch, "no usar")
    m = modelo.ajustar(ruta, ESPECIE)
    assert m["veredicto"] == "no usar" and m["ajustes"]
    assert archivos(ruta) == ENTRADAS | {"modelo.json", "metodos.md", "mapa_idoneidad"}
    assert (mapa / "a.txt").exists()
    texto = (modelo.carpeta(ruta, ESPECIE) / "metodos.md").read_text(encoding="utf-8")
    assert "casi todos los climas" in texto and "no hay mapas" in texto.lower()
    assert "Se evaluó un modelo" in texto and "Se estimó" not in texto


def no_se_estimo(ruta, motivo):
    texto = (modelo.carpeta(ruta, ESPECIE) / "metodos.md").read_text(encoding="utf-8")
    assert "No se estimó la idoneidad" in texto and motivo in texto.split("## Párrafo")[1].split("##")[0]
    for falso in ("Se estimó", "se comparó", "Se evaluó", "solo vale dentro", "se usaron", "registros usados", "optimista", "None"):
        assert falso not in texto.replace("No se estimó", ""), falso
    assert "Arachnida" in texto and "bio01" in texto


def test_19_cuadros(tmp_path, monkeypatch):
    ruta = proyecto(tmp_path, presencias(19))
    p = proponer(ruta)
    assert p["registros"]["cuadros"] == 19 and any("19 cuadros" in a and "20" in a for a in p["avisos"])
    pytest.importorskip("elapid")
    aprobar(ruta)
    monkeypatch.setattr(maxent, "validar", None)
    m = modelo.ajustar(ruta, ESPECIE)
    assert m["veredicto"] == "no se modela" and "19" in m["motivos"][0] and m["ajustes"] is None
    no_se_estimo(ruta, "19 cuadros")
    assert archivos(ruta) == ENTRADAS | {"modelo.json", "metodos.md"}


def test_sin_zonas_no_truena(tmp_path):
    """Todo en un solo rincón o casi sin comparación: no se puede validar, y se dice."""
    pytest.importorskip("elapid")
    ruta = proyecto(tmp_path)
    proponer(ruta, gbif(celdas_del_grupo(60)))
    aprobar(ruta)
    m = modelo.ajustar(ruta, ESPECIE)
    assert m["veredicto"] == "no se modela" and "validar por zonas" in m["motivos"][0]
    no_se_estimo(ruta, "validar por zonas")
    assert archivos(ruta) == ENTRADAS | {"modelo.json", "metodos.md"}


def test_metodos_odmap(corrido):
    ruta, m = corrido
    texto = (modelo.carpeta(ruta, ESPECIE) / "metodos.md").read_text(encoding="utf-8")
    for esperado in ("Visión general", "Datos", "Modelo", "Evaluación", "Predicción", "por completar", "1981-2010",
                     "optimista", "sin incertidumbre", "solo vale dentro", "https://doi.org/10.1111/ecog.04960",
                     "https://doi.org/10.16904/envidat.332", "https://doi.org/10.5194/essd-14-5573-2022", "Hirzel",
                     "https://doi.org/10.1111/ecog.02881", "https://doi.org/10.1016/j.ecolmodel.2006.05.017", "Zurell",
                     "se cuenta en el rectángulo", "100 000 celdas del área al azar", f"elapid {m['versiones']['elapid']}", "GBIF", "Arachnida", "101 ventanas", m["veredicto"],
                     "Idoneidad climática relativa"):
        assert esperado in texto, esperado
    assert "ecospat" not in texto and "None" not in texto and "nan" not in texto.split()
    assert not re.search(r"probabilidad de presencia", texto.replace("no es probabilidad de presencia", ""))


@pytest.mark.parametrize("menor, se_dice", [(0.0099, True), (0.01, False)])
def test_variable_que_casi_no_pesa(corrido, menor, se_dice):
    importancia = pd.DataFrame({"variable": ["bio01", "bio12"], "nombre": ["a", "b"], "importancia": [0.2, menor]})
    assert ("no significa que ese clima no importe" in modelo._metodos(corrido[1], importancia, ZONAS)) is se_dice


def test_metodos_al_azar_prioridad_y_barras(corrido):
    ruta, m = corrido
    assert "al azar" not in m["linea"] and "elegidas al azar entre" not in modelo._metodos(m, None, ZONAS)
    m = {**m, "comparacion": {"celdas": 59947, "usadas": 10000}, "prioridad": ["bio04"],
         "area": {**m["area"], "poligono": "03_capas/a.gpkg|layername=b"}}
    texto = modelo._metodos(m, None, ZONAS)
    assert "10000 celdas elegidas al azar entre las 59947" in texto and "prioridad a bio04" in texto
    tabla = [f for f in texto.splitlines() if f.startswith("| ")]
    assert len(tabla) > 15 and {len(re.findall(r"(?<!\\)\|", f)) for f in tabla} == {4}


def test_metodos_bastan_para_repetir(corrido):
    ruta, m = corrido
    texto = (modelo.carpeta(ruta, ESPECIE) / "metodos.md").read_text(encoding="utf-8")
    assert "en una copia" in texto.split("## ")[0]
    for esperado in ("k-means", "hasta 5 grupos", "menos de 5 cuadros", "al menos 30 de comparación",
                     "lineales; lineales y cuadráticas; lineales, cuadráticas y de bisagra (18 por variable)", "suavizado 1, 2 y 4",
                     "clamp", "no detecta combinaciones nuevas", "km² aproximados", "deducir el cuadro de ~1 km",
                     "No se ha medido"):
        assert esperado in texto, esperado
    final = maxent.nuevo(["linear", "quadratic", "hinge"], 1.0)
    X = pd.DataFrame({"a": np.linspace(-5, 9, 60), "b": np.tile([1.0, 2, 3], 20)})
    final.fit(X, np.tile([1, 0, 0], 20))
    assert final.transformer.feature_names_.count("hinge") == 2 * 18
    lejos = final.transformer.transform(pd.DataFrame({"a": [-99.0, 99], "b": [-99.0, 99]}))
    assert lejos.min() >= 0 and lejos.max() <= 1  # cada función se queda en su límite


@pytest.mark.parametrize("proporcion, se_dice", [(0.123, "La especie es 12.3 % de los registros de Arachnida en GBIF, más de 5 %"),
                                                 (0.0, "GBIF no tiene en el área ningún registro de la especie")])
def test_grupo_que_no_cumple_dice_por_que(corrido, proporcion, se_dice):
    m = {**corrido[1], "grupo": {**corrido[1]["grupo"], "cumple": False, "proporcion": proporcion}}
    limites = modelo._metodos(m, None, ZONAS).split("## Límites")[1].split("\n## ")[0]
    assert se_dice in limites and "o no tiene ninguno" not in limites


def test_ajustar_aparta_lo_escrito_en_metodos(corrido):
    ruta, m = corrido
    c = modelo.carpeta(ruta, ESPECIE)
    metodos, limpio = c / "metodos.md", (c / "metodos.md").read_bytes()
    assert m["avisos"] == []
    metodos.write_bytes(limpio + b"\ncompletado por el autor\n")
    otra = modelo.ajustar(ruta, ESPECIE)
    assert [a for a in otra["avisos"] if "metodos_anterior.md" in a]
    assert (c / "metodos_anterior.md").read_bytes().endswith(b"autor\n") and metodos.read_bytes() == limpio
    assert json.loads((c / "modelo.json").read_text(encoding="utf-8")) == m  # el aviso es de la corrida, no del modelo
    guardado = json.loads((c / "modelo.json").read_text(encoding="utf-8"))
    guardado.pop("metodos_sha256")  # de una versión anterior: no se sabe si se editó
    (c / "modelo.json").write_text(json.dumps(guardado), encoding="utf-8")
    assert "metodos_anterior_2.md" in modelo.ajustar(ruta, ESPECIE)["avisos"][-1]
    assert (c / "metodos_anterior.md").read_bytes().endswith(b"autor\n")
    (c / "modelo.json").unlink()
    assert "metodos_anterior_3.md" in modelo.ajustar(ruta, ESPECIE)["avisos"][-1]
    assert modelo.ajustar(ruta, ESPECIE) == m


def test_zona_sin_evaluar_se_informa(corrido, monkeypatch):
    ruta, _ = corrido
    validar = maxent.validar

    def con_hueco(X, y, zona):
        r = validar(X, y, zona)
        r["zonas"][1]["evaluada"] = False
        return r

    monkeypatch.setattr(maxent, "validar", con_hueco)
    modelo.ajustar(ruta, ESPECIE)
    assert "zona 2" in (modelo.carpeta(ruta, ESPECIE) / "metodos.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("donde", ["escribir", "conservar", "apartar", "reemplazar"])
def test_reanuda(corrido, monkeypatch, donde):
    """Si falla a la mitad queda la corrida anterior completa, sin archivos a medias ni mezclados."""
    ruta, _ = corrido
    c = modelo.carpeta(ruta, ESPECIE)
    with open(c / "metodos.md", "a", encoding="utf-8") as f:
        f.write("completado por el autor")
    antes = {a.name: a.read_bytes() for a in c.iterdir()}
    real = modelo.os.replace

    def fallar(origen, destino):
        cual = {"apartar": "zonas_muestreo.csv.viejo", "reemplazar": "zonas_muestreo.csv"}[donde]
        if Path(destino).name == cual and not str(origen).endswith(".viejo"):
            raise PermissionError("abierto en Excel")
        real(origen, destino)

    if donde in ("escribir", "conservar"):
        monkeypatch.setattr(modelo, {"escribir": "_metodos", "conservar": "_apartar_metodos"}[donde], lambda *a: 1 / 0)
    else:
        monkeypatch.setattr("os.replace", fallar)
    with pytest.raises((ZeroDivisionError, PermissionError)):
        modelo.ajustar(ruta, ESPECIE)
    monkeypatch.undo()
    assert {a.name: a.read_bytes() for a in c.iterdir()} == antes


def test_proponer_a_medias(tmp_path):
    ruta = proyecto(tmp_path)
    bueno = gbif()

    def cae(url, **kw):
        return Resp({}, status=404) if url.endswith(".mvt") else bueno(url, **kw)

    with pytest.raises(RuntimeError):
        proponer(ruta, cae)
    assert not modelo.carpeta(ruta, ESPECIE).exists() or not archivos(ruta)
