import csv
import io
import json
import shutil
import sys
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
import requests

from mapasbio import casos, modelo
from mapasbio.correcciones import PENDIENTES
from mapasbio.proyecto import registrar

DATOS = Path(__file__).parent / "datos" / "zoonosis"
ANUARIO = DATOS / "Anuario_2023.zip"
DENGUE = DATOS / "datos_abiertos_dengue.zip"
AGUDA = "Tripanosomiasis americana aguda (Enfermedad de Chagas)"


def _csv(tmp_path, texto, nombre="tabla.csv", codificacion="utf-8"):
    archivo = tmp_path / nombre
    archivo.write_bytes(texto.encode(codificacion))
    return archivo


def _filas(df):
    return list(df[["clave", "anio", "casos"]].itertuples(index=False, name=None))


def test_tabla_valida(tmp_path):
    archivo = _csv(tmp_path, "Clave,Año,Casos,Sexo,Grupo de edad,fuente\n"
                             "06002,2023,1,H,0-4,x\n06001,2023,2,H,0-4,x\n06001,2023,3,M,0-4,x\n"
                             "06001,2023,4,H,5-9,x\n06001,2022,0,H,0-4,x\n,,,,,\n")
    df, avisos = casos.leer_tabla(archivo, "municipio")
    assert list(df.columns) == ["clave", "anio", "casos"]
    assert _filas(df) == [("06001", 2022, 0), ("06001", 2023, 9), ("06002", 2023, 1)]
    assert df.anio.dtype.kind == "i" and df.casos.dtype.kind == "i"
    assert avisos == []


def test_tabla_xlsx_y_punto_y_coma(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    libro = openpyxl.Workbook()
    libro.active.append(["clave", "año", "casos"])
    libro.active.append([6001, 2023, 3])
    libro.save(tmp_path / "t.xlsx")
    assert _filas(casos.leer_tabla(tmp_path / "t.xlsx", "municipio")[0]) == [("06001", 2023, 3)]
    archivo = _csv(tmp_path, "cve;anio;total\n06;2023;3\n")
    assert _filas(casos.leer_tabla(archivo, "estado")[0]) == [("06", 2023, 3)]


def test_xlsx_sin_openpyxl(tmp_path, monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "openpyxl", None)
    with pytest.raises(ValueError, match="CSV"):
        casos.leer_tabla(tmp_path / "t.xlsx", "estado")


def test_ceros_perdidos(tmp_path):
    df, avisos = casos.leer_tabla(_csv(tmp_path, "clave,anio,casos\n1001,2023,1\n6001,2023,2\n"), "municipio")
    assert list(df.clave) == ["01001", "06001"]
    assert any("se completaron 2 claves con ceros" in a for a in avisos)
    df, avisos = casos.leer_tabla(_csv(tmp_path, "clave,anio,casos\n9,2023,1\n6,2023,2\n"), "estado")
    assert list(df.clave) == ["06", "09"]
    assert any("se completaron 2 claves con ceros" in a for a in avisos)


def test_aviso_en_singular(tmp_path):
    avisos = casos.leer_tabla(_csv(tmp_path, "clave,anio,casos\n6001,2023,2\n"), "municipio")[1]
    assert "se completó 1 clave con ceros a la izquierda" in avisos


def test_clave_sin_nombre_de_columna(tmp_path):
    df, avisos = casos.leer_tabla(_csv(tmp_path, "territorio,anio,casos\n06001,2023,1\n"), "municipio")
    assert "se usó la columna «territorio» como clave del INEGI" in avisos
    assert list(df.clave) == ["06001"]
    with pytest.raises(ValueError, match="columna de la clave"):
        casos.leer_tabla(_csv(tmp_path, "a,b,anio,casos\n06001,7,2023,1\n"), "municipio")
    with pytest.raises(ValueError, match="columna del año"):
        casos.leer_tabla(_csv(tmp_path, "clave,casos\n06001,1\n"), "municipio")


def test_nivel_mezclado(tmp_path):
    claves = ["01", "02", "03", "01001", "01002", "01003", "01004", "01005"]
    archivo = _csv(tmp_path, "clave,anio,casos\n" + "".join(f"{c},2023,1\n" for c in claves))
    with pytest.raises(ValueError, match="3 claves de estado y 5 de municipio"):
        casos.leer_tabla(archivo, "municipio")
    with pytest.raises(ValueError, match="nivel"):
        casos.leer_tabla(archivo, "pais")


@pytest.mark.parametrize("fila", ["06002,2023,-1", "06002,2023,1.5", "06002,2023,", "06002,23,1",
                                  "06002,2023.5,1", "06001,2023,1", "6001,2023,1", "abc,2023,1", "123,2023,1"])
def test_casos_malos(tmp_path, fila):
    archivo = _csv(tmp_path, f"clave,anio,casos\n06001,2023,1\n{fila}\n")
    with pytest.raises(ValueError, match="fila 3|1 claves"):
        casos.leer_tabla(archivo, "municipio")


def test_sin_columna_de_casos(tmp_path):
    with pytest.raises(ValueError, match="columna de casos"):
        casos.leer_tabla(_csv(tmp_path, "clave,anio,cantidad\n06001,2023,5\n06002,2023,8\n"), "municipio")


@pytest.mark.parametrize("texto, columna", [
    ("clave,anio,sexo,cantidad\n06001,2023,H,40\n06001,2023,M,35\n", "cantidad"),
    ("clave,anio,cantidad,fecha_corte\n06001,2023,40,2024-01-31\n", "cantidad"),
    ("folio,clave,anio,cantidad\n1,06001,2023,40\n", "cantidad"),
])
def test_agregada_no_es_de_pacientes(tmp_path, texto, columna):
    with pytest.raises(ValueError, match=f"«{columna}».*«casos»"):
        casos.leer_tabla(_csv(tmp_path, texto), "municipio")


@pytest.mark.parametrize("fecha", ["fecha_corte", "fecha_actualizacion_base"])
def test_fecha_de_la_tabla_no_es_de_paciente(tmp_path, fecha):
    with pytest.raises(ValueError, match="columna de casos"):
        casos.leer_tabla(_csv(tmp_path, f"clave,anio,{fecha}\n06001,2023,2024-01-31\n"), "municipio")


def test_coma_de_mas(tmp_path):
    with pytest.raises(ValueError, match="más campos que el encabezado"):
        casos.leer_tabla(_csv(tmp_path, "clave,anio,casos\n06001,2023,4,\n06002,2023,5,\n"), "municipio")
    archivo = _csv(tmp_path, "ENTIDAD_RES,MUNICIPIO_RES,FECHA_SIGN_SINTOMAS,ESTATUS_CASO\n06,001,2019-02-01,2,\n")
    with pytest.raises(ValueError, match="más campos que el encabezado"):
        casos.leer_dengue(archivo)


def test_no_especificado(tmp_path):
    df, avisos = casos.leer_tabla(_csv(tmp_path, "clave,anio,casos\n06001,2023,1\n06999,2023,4\n99999,2023,2\n"
                                                 "34334,2023,3\n"), "municipio")
    assert _filas(df) == [("06001", 2023, 1)]
    assert any("excluyeron 9 casos" in a for a in avisos)
    df, avisos = casos.leer_tabla(_csv(tmp_path, "clave,anio,casos\n06,2023,1\n97,2023,4\n"), "estado")
    assert list(df.clave) == ["06"] and any("excluyeron 4 casos" in a for a in avisos)


def test_una_fila_por_paciente(tmp_path):
    archivo = _csv(tmp_path, "folio,clave,fecha_sintomas,nombre\n"
                             "P-77,06001,2023-01-02,Ana Paciente\nP-78,06001,15/03/2023,Luis Paciente\n"
                             "P-79,06002,2022-05-05,Eva Paciente\n")
    df, avisos = casos.leer_tabla(archivo, "municipio", nombres={"06001": "Armería", "06002": "Colima"})
    assert _filas(df) == [("06001", 2023, 2), ("06002", 2022, 1)]
    assert any("una fila por paciente" in a for a in avisos)
    assert "Paciente" not in str(avisos) and "P-7" not in str(avisos)
    # claves repetidas sin columna de casos, ni folio ni fecha
    df, avisos = casos.leer_tabla(_csv(tmp_path, "clave,anio\n06001,2023\n06001,2023\n"), "municipio")
    assert _filas(df) == [("06001", 2023, 2)]
    assert any("una fila por paciente" in a for a in avisos)
    # el año no sale de la fecha de nacimiento
    with pytest.raises(ValueError, match="columna del año"):
        casos.leer_tabla(_csv(tmp_path, "folio,clave,fecha_nacimiento\n1,06001,1980-01-01\n"), "municipio")


def test_nombre_no_coincide(tmp_path):
    archivo = _csv(tmp_path, "clave,nombre,anio,casos\n06001,ARMERIA,2023,1\n06002,Tecomán,2023,2\n")
    df, avisos = casos.leer_tabla(archivo, "municipio", nombres={"06001": "Armería", "06002": "Colima"})
    assert list(df.clave) == ["06001", "06002"]
    assert len(avisos) == 1 and "06002" in avisos[0] and "Tecomán" in avisos[0] and "06001" not in avisos[0]


def test_latin1_y_bom(tmp_path):
    texto = "clave,año,casos\n06001,2023,1\n"
    esperado = _filas(casos.leer_tabla(_csv(tmp_path, texto), "municipio")[0])
    for codificacion in ("latin-1", "utf-8-sig"):
        archivo = _csv(tmp_path, texto, codificacion=codificacion)
        assert _filas(casos.leer_tabla(archivo, "municipio")[0]) == esperado


def test_anuario():
    df, avisos = casos.leer_anuario({2023: ANUARIO}, AGUDA.upper())
    assert _filas(df) == [("06", 2023, 3), ("14", 2023, 9), ("16", 2023, 1)]
    assert avisos == []
    assert all(len(c) == 2 for c in casos.leer_anuario({2023: ANUARIO}, "leptospirosis")[0].clave)


def test_anuario_varios_diagnosticos():
    df, avisos = casos.leer_anuario({2023: ANUARIO}, [AGUDA.upper(), "leptospirosis", "Leptospirosis"])
    assert _filas(df) == [("06", 2023, 3), ("14", 2023, 44), ("16", 2023, 7)]
    assert len(avisos) == 1 and AGUDA in avisos[0] and "Leptospirosis" in avisos[0]
    with pytest.raises(ValueError, match="«Rabia» no está.*2023"):
        casos.leer_anuario({2023: ANUARIO}, [AGUDA, "Rabia"])


def _anuario(tmp_path, anio, cambiar):
    """Copia de la muestra con las filas cambiadas por cambiar(dict)."""
    with zipfile.ZipFile(ANUARIO) as z:
        filas = list(csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode("latin-1"))))
    filas = [cambiar(dict(f)) for f in filas]
    salida = io.StringIO()
    escritor = csv.DictWriter(salida, filas[0])
    escritor.writeheader()
    escritor.writerows(filas)
    archivo = tmp_path / f"Anuario_{anio}.zip"
    with zipfile.ZipFile(archivo, "w") as z:
        z.writestr(f"t{anio}.csv", salida.getvalue().encode("latin-1"))
    return archivo


def test_anuario_nombre_cambia(tmp_path):
    def renombrar(f):
        f["PERIODO"] = "2022"
        f["DES_DIAGNO"] = f["DES_DIAGNO"].replace("Leptospirosis", "Leptospirosis humana")
        return f
    archivos = {2022: _anuario(tmp_path, 2022, renombrar), 2023: ANUARIO}
    with pytest.raises(ValueError) as e:
        casos.leer_anuario(archivos, "Leptospirosis")
    assert "2022: Leptospirosis humana" in str(e.value) and "2023: Leptospirosis" in str(e.value)


def test_anuario_falta_columna(tmp_path):
    def quitar(f):
        del f["ACUMULADO"]
        return f
    with pytest.raises(ValueError, match="ACUMULADO.*2022"):
        casos.leer_anuario({2022: _anuario(tmp_path, 2022, quitar)}, "Leptospirosis")


def test_anuario_de_otro_anio():
    with pytest.raises(ValueError, match="2022.*2023"):
        casos.leer_anuario({2022: ANUARIO}, "Leptospirosis")


def test_dengue_confirmados():
    with zipfile.ZipFile(DENGUE) as z:
        filas = list(csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8"))))
    def esperado(estatus):
        return sum(f["ESTATUS_CASO"] in estatus and f["ENTIDAD_RES"] <= "32" and f["MUNICIPIO_RES"] != "999"
                   for f in filas)
    df, _ = casos.leer_dengue(DENGUE)
    mas, _ = casos.leer_dengue(DENGUE, "confirmados_y_probables")
    assert df.casos.sum() == esperado("2") > 0
    assert mas.casos.sum() == esperado("12") > df.casos.sum()
    assert set(df.anio) == {2026} and all(len(c) == 5 for c in df.clave)
    with pytest.raises(ValueError, match="estatus"):
        casos.leer_dengue(DENGUE, "todos")


def test_dengue_no_especificado_y_sin_fecha(tmp_path):
    archivo = _csv(tmp_path, "ENTIDAD_RES,MUNICIPIO_RES,FECHA_SIGN_SINTOMAS,ESTATUS_CASO\n"
                             "06,001,2019-02-01,2\n06,999,2019-02-01,2\n99,999,2019-02-01,2\n34,334,2019-02-01,2\n"
                             "06,001,9999-99-99,2\n06,001,2019-02-01,3\n")
    df, avisos = casos.leer_dengue(archivo)
    assert _filas(df) == [("06001", 2019, 1)]
    assert any("excluyeron 3 casos" in a for a in avisos) and any("1 casos sin fecha" in a for a in avisos)
    with pytest.raises(ValueError, match="ESTATUS_CASO"):
        casos.leer_dengue(_csv(tmp_path, "ENTIDAD_RES,MUNICIPIO_RES,FECHA_SIGN_SINTOMAS\n06,001,2019-02-01\n"))


class Resp:
    def __init__(self, contenido, codigo=200):
        self.content, self.status_code, self.headers = contenido, codigo, {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code), response=self)


def test_bajar_no_sobrescribe(tmp_path):
    respuesta = [ANUARIO.read_bytes()]

    def obtener(url, **_):
        return Resp(respuesta[0])

    hoy = date.today().isoformat()
    primero = casos.bajar_anuario(tmp_path, [2023], obtener)[2023]
    assert primero == tmp_path / "00_originales" / "casos" / f"Anuario_2023_{hoy}.zip"
    fecha = primero.stat().st_mtime_ns
    assert casos.bajar_anuario(tmp_path, [2023], obtener)[2023] == primero
    assert primero.stat().st_mtime_ns == fecha and len(list(primero.parent.iterdir())) == 1

    respuesta[0] = DENGUE.read_bytes()  # otro contenido el mismo día: archivo nuevo
    segundo = casos.bajar_anuario(tmp_path, [2023], obtener)[2023]
    assert segundo != primero and primero.read_bytes() == ANUARIO.read_bytes()

    dengue = casos.bajar_dengue(tmp_path, obtener)
    assert dengue.name == f"datos_abiertos_dengue_{hoy}.zip"

    with pytest.raises(ValueError, match="Anuario_2030.zip"):
        casos.bajar_anuario(tmp_path, [2030], lambda url, **_: Resp(b"", 404))
    with pytest.raises(ValueError, match="datos_abiertos_dengue.zip"):
        casos.bajar_dengue(tmp_path, lambda url, **_: Resp(b"<html>mantenimiento</html>"))


# --- propuesta, tasas, clases y resultados ---

MARCO = "00_originales/capas/marco.gpkg"
POBLACION = "00_originales/poblacion.xlsx"
TABLA = "00_originales/casos/tabla.csv"
# en la muestra: 06001 (-104.12..-103.90), 06002 (-103.83..-103.49), 06007 (hasta -104.03); Jalisco, al norte de 19.09
BBOX = [-115, 18.3, -103.4, 20.2]  # las 6
ESPECIE = "Rara ficticia"
AREA_CHICA = [-103.8, 18.9, -103.6, 19.0]  # solo 06002


def _proyecto(tmp_path, tabla="06001,2023,3\n06002,2023,10\n", bbox=BBOX, poligono="", registros=()):
    ruta = tmp_path / "p"
    for c in ("00_originales/capas", "00_originales/casos", "02_depuracion"):
        (ruta / c).mkdir(parents=True)
    shutil.copy(DATOS / "marco.gpkg", ruta / MARCO)
    shutil.copy(DATOS / "3_Indicadores_Dem_00_RM.xlsx", ruta / POBLACION)
    (ruta / TABLA).write_text("clave,anio,casos\n" + tabla, encoding="utf-8")
    (ruta / "proyecto.yaml").write_text(json.dumps({"area": {"bbox": bbox, "poligono": poligono}}), encoding="utf-8")
    (ruta / "bitacora.md").write_text("# Bitácora\n\n", encoding="utf-8")
    filas = [{"id_registro": str(i), "especie": ESPECIE, "lat": "19.1", "lon": "-103.7", "fecha": "2023-05-01",
              "fuente": "campo", "license": "cc-by", "titular": "alguien", **r} for i, r in enumerate(registros)]
    if filas:
        pd.DataFrame(filas).to_csv(ruta / "02_depuracion" / "limpio.csv", index=False, encoding="utf-8")
    return ruta


def _proponer(ruta, anios=(2023,), nivel="municipio", **kw):
    pytest.importorskip("openpyxl")
    kw = {"tabla": TABLA if kw.get("fuente", "tabla") == "tabla" else None, "limites": MARCO, "poblacion": POBLACION,
          "fuente": "tabla", **kw}
    fuente = kw.pop("fuente")
    return casos.proponer(ruta, kw.pop("enfermedad", "Chagas"), fuente, nivel, list(anios), **kw)


def _generar(ruta, anios=(2023,)):
    c = casos.carpeta(ruta, "Chagas", list(anios))
    registrar(ruta, casos.linea_zoonosis(ruta, c), aprobado=True)
    resumen = casos.generar(ruta, c)
    tabla = pd.read_csv(c / "casos.csv", dtype=str, keep_default_na=False, encoding="utf-8").set_index("clave")
    return c, resumen, tabla


def _poblacion(ruta, filas):
    pytest.importorskip("openpyxl")
    pd.DataFrame(filas, columns=["CLAVE", "AÑO", "POB_MIT_MUN"]).to_excel(ruta / POBLACION, index=False)


def test_tasa(tmp_path):
    ruta = _proyecto(tmp_path, "06001,2022,4\n06001,2023,6\n")
    _poblacion(ruta, [[6001, 2022, 50000], [6001, 2023, 50000]])
    _proponer(ruta, (2022, 2023))
    _, _, t = _generar(ruta, (2022, 2023))
    assert list(t.columns) == ["nombre", "casos", "poblacion", "tasa", "clase", "aviso"]
    assert t.loc["06001", ["casos", "poblacion", "clase"]].tolist() == ["10", "100000", "1"]
    assert float(t.loc["06001", "tasa"]) == 10.0


def test_tasa_estatal_suma_municipios(tmp_path):
    ruta = _proyecto(tmp_path, "06,2023,99\n")
    _proponer(ruta, nivel="estado")
    _, _, t = _generar(ruta)
    assert t.loc["06", "poblacion"] == "396000" and float(t.loc["06", "tasa"]) == 25.0
    assert t.loc["14", "casos"] == "0" and t.loc["14", "clase"] == "0"


def test_poblacion_cero(tmp_path):
    ruta = _proyecto(tmp_path)
    _poblacion(ruta, [[6001, 2023, 0], [6002, 2023, 1000]])
    p = _proponer(ruta)
    _, _, t = _generar(ruta)
    for clave in ("06001", "06007"):  # población cero y municipio que CONAPO no trae
        assert t.loc[clave, "tasa"] == "" and t.loc[clave, "clase"] == "sin dato"
        assert "sin población" in t.loc[clave, "aviso"]
    assert any("sin población" in a for a in p["avisos"])


def test_anio_sin_poblacion(tmp_path):
    ruta = _proyecto(tmp_path, "06001,2019,3\n06001,2020,0\n06001,2021,3\n")
    p = _proponer(ruta, (2019, 2020, 2021))
    _, _, t = _generar(ruta, (2019, 2020, 2021))
    assert t.loc["06001", "poblacion"] == "90000"
    assert any("2019, 2020" in a and "más cercano" in a for a in p["avisos"])


def test_sin_poblacion_municipal(tmp_path, monkeypatch):
    ruta = _proyecto(tmp_path)
    with pytest.raises(ValueError, match="«casos»"):
        _proponer(ruta, poblacion="")
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    casos._leer_conapo.cache_clear()
    args = (ruta, "Chagas", "tabla", "municipio", [2023])
    kw = {"tabla": TABLA, "limites": MARCO, "poblacion": POBLACION}
    with pytest.raises(ValueError, match=r'pip install "mapasbio\[zoonosis\]"'):
        casos.proponer(*args, **kw)
    casos.proponer(*args, medida="casos", **kw)
    _, _, t = _generar(ruta)
    assert t.loc["06002", ["casos", "poblacion", "tasa"]].tolist() == ["10", "", ""]


def test_jenks():
    assert casos.cortes_jenks([60, 1, 2, 3, 10, 11, 12, 30, 31, 32], 4) == [3, 12, 32, 60]
    assert casos.cortes_jenks([2, 2, 7, 7, 7], 5) == [2, 7]
    assert casos.cortes_jenks([], 5) == []


def test_clases(tmp_path):
    tabla = "06001,2023,1\n06002,2023,2\n06007,2023,3\n14039,2023,10\n14098,2023,11\n"
    ruta = _proyecto(tmp_path, tabla)
    p = _proponer(ruta, medida="casos")
    _, _, t = _generar(ruta)
    assert t.clase.to_dict() == {"06001": "1", "06002": "2", "06007": "3", "14039": "4", "14098": "5", "14120": "0"}
    assert p["cortes"] == [1, 2, 3, 10, 11]
    assert _proponer(ruta, medida="casos", cortes=[2, 11])["cortes"] == [2, 11]
    _, _, t = _generar(ruta)
    assert t.loc[["06001", "06002", "06007"], "clase"].tolist() == ["1", "1", "2"]
    assert len(_proponer(ruta, medida="casos", cortes="cuantiles")["cortes"]) == 5
    for malos in ([3], [3, 2, 11], [0, 11], [1, 2, 3, 4, 5, 11], "otros"):
        with pytest.raises(ValueError, match="cortes"):
            _proponer(ruta, medida="casos", cortes=malos)


def test_inestables(tmp_path):
    ruta = _proyecto(tmp_path, "06001,2023,1\n06002,2023,4\n06007,2023,5\n")
    p = _proponer(ruta)
    _, _, t = _generar(ruta)
    assert t.casos[["06001", "06002", "06007"]].tolist() == ["1", "4", "5"]
    assert "inestable" in t.loc["06001", "aviso"] and "inestable" in t.loc["06002", "aviso"]
    assert t.loc["06007", "aviso"] == ""
    assert p["inestables"] == ["06001", "06002"] and t.loc["14039", "aviso"] == ""  # con 0 casos no se avisa
    assert _proponer(ruta, medida="casos")["inestables"] == []


def test_unidades_del_area(tmp_path):
    ruta = _proyecto(tmp_path, bbox=AREA_CHICA)
    _proponer(ruta)
    assert _generar(ruta)[2].index.tolist() == ["06002"]
    gpkg = __import__("test_modelo")
    gpkg.gpkg(ruta / "00_originales/capas/area.gpkg", [[gpkg.rectangulo(-104.1, 18.95, -104.05, 19.0)]])
    (ruta / "proyecto.yaml").write_text(json.dumps({"area": {"bbox": AREA_CHICA,
                                                             "poligono": "00_originales/capas/area.gpkg"}}), "utf-8")
    _proponer(ruta)
    assert _generar(ruta)[2].index.tolist() == ["06001", "06007"]


def test_claves_sin_unir(tmp_path):
    ruta = _proyecto(tmp_path, "06001,2022,1\n06050,2022,2\n06050,2023,3\n")
    p = _proponer(ruta, (2022, 2023))
    assert p["sin_unir"] == [{"clave": "06050", "anio": 2022, "casos": 2}, {"clave": "06050", "anio": 2023, "casos": 3}]
    _, resumen, t = _generar(ruta, (2022, 2023))
    assert "06050" not in t.index and t.casos.astype(int).sum() == 1
    assert resumen["unidades"]["sin_unir"] == 1


def test_estados_fuera_de_los_limites(tmp_path):
    ruta = _proyecto(tmp_path, "06001,2023,1\n06050,2023,2\n09002,2023,7\n09003,2023,4\n")
    p = _proponer(ruta)
    assert p["sin_unir"] == [{"clave": "06050", "anio": 2023, "casos": 2}] and p["unidades"]["sin_unir"] == 1
    assert "11 casos de estados fuera de los límites" in p["avisos"]
    assert "0900" not in json.dumps(p["avisos"])


def test_especies(tmp_path, monkeypatch):
    ruta = _proyecto(tmp_path, registros=[{}, {"especie": "Otra"}])
    with pytest.raises(ValueError, match="5 especies"):
        _proponer(ruta, especies=list("abcdef"))
    with pytest.raises(ValueError, match="una sola"):
        _proponer(ruta, especies=[ESPECIE, "Otra"], encima="modelo")
    with pytest.raises(ValueError, match="modelo"):
        _proponer(ruta, especies=[ESPECIE], encima="modelo")  # sin modelo
    with pytest.raises(ValueError, match="No hay registros"):
        _proponer(ruta, especies=["Nada"])
    c = modelo.carpeta(ruta, ESPECIE)
    c.mkdir(parents=True)
    (c / "idoneidad.tif").write_bytes(b"x")
    (c / "modelo.json").write_text(json.dumps({"especie": ESPECIE, "linea": "l (datos 12345678)"}), "utf-8")
    monkeypatch.setattr(modelo, "atrasado", lambda *a: False)
    with pytest.raises(ValueError, match="aprobado"):
        _proponer(ruta, especies=[ESPECIE], encima="modelo")
    registrar(ruta, modelo.linea_final(c), aprobado=True)
    _proponer(ruta, especies=[ESPECIE], encima="modelo")
    monkeypatch.setattr(modelo, "atrasado", lambda *a: True)
    with pytest.raises(ValueError, match="modelo"):
        casos.linea_zoonosis(ruta, casos.carpeta(ruta, "Chagas", [2023]))


def test_rango_de_anios(tmp_path):
    ruta = _proyecto(tmp_path, registros=[{"fecha": "1999-01-01"}, {}, {"fecha": ""}])
    p = _proponer(ruta, especies=[ESPECIE])
    assert p["anios_registros"] == [1999, 2023] and p["anios_casos"] == [2023, 2023]
    assert p["especies_registros"] == {ESPECIE: 3}
    p = _proponer(ruta, especies=[ESPECIE], solo_periodo=True)
    assert p["anios_registros"] == [2023, 2023] and p["especies_registros"] == {ESPECIE: 1}
    with pytest.raises(ValueError, match="todos los años"):
        _proponer(ruta, (2015, 2023))


def _anuario_falso(url, **_):
    return Resp(ANUARIO.read_bytes())


def test_linea(tmp_path):
    ruta = _proyecto(tmp_path, registros=[{}])
    p = _proponer(ruta, nivel="estado", fuente="anuario", diagnosticos=[AGUDA], especies=[ESPECIE],
                  obtener=_anuario_falso)
    c = casos.carpeta(ruta, "Chagas", [2023])
    assert c == ruta / "08_zoonosis" / "Chagas_2023-2023"
    assert casos.carpeta(ruta, "Enfermedad de Chagas (aguda)", [2016, 2015]).name == "Enfermedad_de_Chagas_aguda_2015-2016"
    linea = casos.linea_zoonosis(ruta, c)
    assert linea == p["linea"]
    assert linea.startswith("zoonosis: Chagas 2023-2023; fuente anuario; nivel estado; medida tasa; especies "
                            "Rara ficticia (registros); datos ")
    assert len(linea.rsplit(" ", 1)[1]) == 8
    with pytest.raises(ValueError, match="estado"):
        _proponer(ruta, fuente="anuario", obtener=_anuario_falso)


def test_sin_aprobar_no_genera(tmp_path):
    ruta = _proyecto(tmp_path)
    p = _proponer(ruta)
    c = casos.carpeta(ruta, "Chagas", [2023])
    with pytest.raises(ValueError) as e:
        casos.generar(ruta, c)
    assert p["linea"] in str(e.value) and not (c / "casos.csv").exists()
    assert casos.atrasado(ruta, c)


def test_cambian_los_datos(tmp_path):
    ruta = _proyecto(tmp_path, registros=[{}, {}])
    p = _proponer(ruta, especies=[ESPECIE])
    c, _, _ = _generar(ruta)
    assert not casos.atrasado(ruta, c)
    original = (ruta / TABLA).read_text(encoding="utf-8")
    (ruta / TABLA).write_text(original.replace(",10", ",11"), encoding="utf-8")
    assert casos.atrasado(ruta, c) and casos.linea_zoonosis(ruta, c) != p["linea"]
    with pytest.raises(ValueError, match="cambiaron"):
        casos.generar(ruta, c)
    (ruta / TABLA).write_text(original, encoding="utf-8")
    assert not casos.atrasado(ruta, c)
    limpio = ruta / "02_depuracion" / "limpio.csv"
    limpio.write_text(limpio.read_text(encoding="utf-8").replace("19.1", "19.2", 1), encoding="utf-8")
    assert casos.atrasado(ruta, c)
    (ruta / PENDIENTES).write_text("id_registro\n1\n", encoding="utf-8")
    assert casos.atrasado(ruta, c)


def test_sin_filas_de_pacientes(tmp_path):
    ruta = _proyecto(tmp_path)
    _proponer(ruta, (2026,), fuente="dengue", enfermedad="Chagas", obtener=lambda url, **_: Resp(DENGUE.read_bytes()))
    c, _, t = _generar(ruta, (2026,))
    assert t.casos.astype(int).sum() > 0
    with zipfile.ZipFile(DENGUE) as z:
        filas = list(csv.DictReader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8"))))
    escrito = "".join(a.read_text(encoding="utf-8") for a in c.iterdir())
    for f in filas:
        assert f["ID_REGISTRO"] not in escrito and f["FECHA_SIGN_SINTOMAS"] not in escrito
    with pytest.raises(ValueError, match="2025"):
        _proponer(ruta, (2025, 2026), fuente="dengue", obtener=lambda url, **_: Resp(DENGUE.read_bytes()))


def test_dengue_base_historica_sin_bajar(tmp_path):
    ruta = _proyecto(tmp_path)
    (ruta / "00_originales/casos/dengue_2019.csv").write_text(
        "ENTIDAD_RES,MUNICIPIO_RES,FECHA_SIGN_SINTOMAS,ESTATUS_CASO\n06,001,2019-02-01,2\n", encoding="utf-8")

    def sin_red(*a, **k):
        raise AssertionError("no debía bajar nada")

    p = _proponer(ruta, (2019,), fuente="dengue", tabla="00_originales/casos/dengue_2019.csv", obtener=sin_red)
    assert p["decisiones"]["archivos"] == ["00_originales/casos/dengue_2019.csv"]
    assert p["anios_casos"] == [2019, 2019]


@pytest.mark.parametrize("fuente", ["tabla", "dengue"])
def test_base_de_casos_fuera_de_su_carpeta(tmp_path, fuente):
    ruta = _proyecto(tmp_path)
    shutil.copy(ruta / TABLA, ruta / "00_originales/pacientes.csv")
    for donde in ("00_originales/pacientes.csv", "00_originales/casos/../pacientes.csv"):
        with pytest.raises(ValueError, match="copia 00_originales/pacientes.csv a 00_originales/casos/"):
            _proponer(ruta, fuente=fuente, tabla=donde)


def test_dengue_por_estado_cuenta_municipio_sin_especificar(tmp_path):
    archivo = _csv(tmp_path, "ENTIDAD_RES,MUNICIPIO_RES,FECHA_SIGN_SINTOMAS,ESTATUS_CASO\n"
                             "06,999,2019-02-01,2\n06,001,2019-02-01,2\n")
    assert _filas(casos.leer_dengue(archivo, nivel="estado")[0]) == [("06", 2019, 2)]


def test_metodos(tmp_path):
    ruta = _proyecto(tmp_path, "06001,2023,1\n06002,2023,9\n06050,2023,1\n", registros=[{}])
    _proponer(ruta, especies=[ESPECIE])
    c, resumen, _ = _generar(ruta)
    texto = (c / "metodos.md").read_text(encoding="utf-8")
    for esperado in ("tabla.csv", "poblacion.xlsx", "marco.gpkg", "100 000", "Jenks",
                     "06050", "06001", "INEGI", "CONAPO", "no mide", ESPECIE, casos.linea_zoonosis(ruta, c)):
        assert esperado in texto
    assert resumen["avisos"] and resumen["archivos"] == ["casos.csv", "metodos.md"]
    assert resumen["especies"] == {ESPECIE: 1}


def test_reanuda(tmp_path, monkeypatch):
    ruta = _proyecto(tmp_path)
    _proponer(ruta)
    c = casos.carpeta(ruta, "Chagas", [2023])
    registrar(ruta, casos.linea_zoonosis(ruta, c), aprobado=True)

    def falla(self, *a, **k):
        Path(self).write_bytes(b"a medias")
        raise OSError("disco lleno")

    with monkeypatch.context() as m:
        m.setattr(Path, "write_text", falla)
        with pytest.raises(OSError):
            casos.generar(ruta, c)
    assert [a.name for a in c.iterdir()] == ["propuesta.json"] and casos.atrasado(ruta, c)
    casos.generar(ruta, c)
    (c / "metodos.md").write_text((c / "metodos.md").read_text(encoding="utf-8") + "nota mía\n", encoding="utf-8")
    casos.generar(ruta, c)
    assert "nota mía" in (c / "metodos_anterior.md").read_text(encoding="utf-8")
