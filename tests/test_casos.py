import csv
import io
import zipfile
from datetime import date
from pathlib import Path

import pytest
import requests

from mapasbio import casos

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


def test_clave_sin_nombre_de_columna(tmp_path):
    df, _ = casos.leer_tabla(_csv(tmp_path, "territorio,anio,casos\n06001,2023,1\n"), "municipio")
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
