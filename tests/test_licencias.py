import pandas as pd
import pytest
import requests

from mapasbio.licencias import completar_licencias, guardar_titulares, leer_licencias, permite_comercial


class Resp:
    def __init__(self, datos):
        self.datos = datos

    def raise_for_status(self):
        pass

    def json(self):
        return self.datos


@pytest.mark.parametrize("texto, esperado", [
    ("http://creativecommons.org/licenses/by-nc/4.0/legalcode", False), ("cc-by-nc-sa", False),
    ("CC BY-NC 2.5 MX", False), ("http://creativecommons.org/publicdomain/zero/1.0/legalcode", True),
    ("cc-by", True), ("CC BY 4.0", True), ("cc-by-sa", True), ("dominio público", True),
    ("sin restricciones", True), ("licencia Copernicus DEM", True), ("cc-by-nd", None), ("", None), (None, None),
    # formas reales: descarga oficial de GBIF, metadatos, pandas
    ("CC_BY_NC_4_0", False), ("CC0_1_0", True), ("CC_BY_4_0", True), ("cc0", True), ("cc-by-nc-nd", False),
    ("http://creativecommons.org/licenses/by/4.0/legalcode", True), ("Sin restricciones.", True),
    ("http://creativecommons.org/licenses/by-nd/4.0/legalcode", None), (float("nan"), None),
    ("Términos de Libre Uso de la Información del INEGI", None), ("cc-by con permiso solo académico", None),
    ("todos los derechos reservados", None), ("Uso no comercial", False)])
def test_permite_comercial(texto, esperado):
    assert permite_comercial(texto) is esperado


def proyecto(tmp_path, filas):
    carpeta = tmp_path / "02_depuracion"
    carpeta.mkdir()
    pd.DataFrame(filas).to_csv(carpeta / "limpio.csv", index=False, encoding="utf-8")
    return tmp_path


def servicio(gbif=(), inat=()):
    """obtener falso; anota (url, params) de cada petición."""
    llamadas = []

    def obtener(url, params=None, headers=None, timeout=None):
        llamadas.append((url, params))
        return Resp({"results": list(gbif if "gbif" in url else inat)})
    return obtener, llamadas


def fila(i, fuente, **mas):
    return {"id_registro": str(i), "fuente": fuente, **mas}


def test_mismo_id_en_dos_fuentes_no_se_confunde(tmp_path):
    ruta = proyecto(tmp_path, [fila(1, "GBIF"), fila(1, "iNaturalist"), fila(2, "GBIF"), fila(3, "iNaturalist"),
                               fila("campo-1", "campo"), fila("gbif-4", "GBIF")])
    obtener, llamadas = servicio(
        gbif=[{"gbifID": "1", "license": "CC0_1_0", "rightsHolder": "Museo", "recordedBy": "Ana"},
              {"key": 2, "recordedBy": "Beto"}],
        inat=[{"id": 1, "license_code": "cc-by-nc", "user": {"name": "", "login": "lupe"}},
              {"id": 3, "license_code": None, "user": {"name": "Carla Ruiz", "login": "cr"}}])
    destino = completar_licencias(ruta, obtener=obtener, dormir=lambda s: None)
    assert destino == ruta / "02_depuracion" / "licencias.csv"
    out = leer_licencias(ruta, pd.read_csv(ruta / "02_depuracion" / "limpio.csv", dtype=str))
    assert out[["license", "titular"]].values.tolist() == [
        ["CC0_1_0", "Museo"], ["cc-by-nc", "lupe"], ["", "Beto"], ["", "Carla Ruiz"], ["", ""], ["", ""]]
    assert len(llamadas) == 2  # campo y el id que no es de GBIF no se piden
    assert llamadas[0][1] == [("gbifId", "1"), ("gbifId", "2"), ("limit", 300)]
    assert llamadas[1][1] == {"id": "1,3", "per_page": 200}


def test_pide_en_bloques_y_pausa_en_inaturalist(tmp_path):
    ruta = proyecto(tmp_path, [fila(i, "GBIF") for i in range(101)] + [fila(i, "iNaturalist") for i in range(401)])
    obtener, llamadas = servicio()
    esperas = []
    completar_licencias(ruta, obtener=obtener, dormir=esperas.append)
    assert [len(p) - 1 for u, p in llamadas if "gbif" in u] == [100, 1]
    assert [len(p["id"].split(",")) for u, p in llamadas if "inaturalist" in u] == [200, 200, 1]
    assert esperas == [1, 1]


def test_completar_no_repite_lo_que_ya_esta(tmp_path):
    ruta = proyecto(tmp_path, [fila(1, "GBIF", license="CC0_1_0", titular="Museo"),
                               fila(2, "iNaturalist", license="", titular="lupe"),  # reservados: ya se sabe
                               fila(3, "GBIF", license="CC_BY_4_0", titular="")])  # falta el titular
    obtener, llamadas = servicio(gbif=[{"gbifID": "3", "license": "otra", "recordedBy": "Ana"}])
    completar_licencias(ruta, obtener=obtener)
    assert [p for _, p in llamadas] == [[("gbifId", "3"), ("limit", 300)]]
    completar_licencias(ruta, obtener=obtener)
    assert len(llamadas) == 1
    out = leer_licencias(ruta, pd.read_csv(ruta / "02_depuracion" / "limpio.csv", dtype=str))
    assert out["license"].tolist() == ["CC0_1_0", "", "CC_BY_4_0"]  # la columna de limpio manda
    assert out["titular"].tolist() == ["Museo", "lupe", "Ana"]


def test_registro_que_ya_no_existe_queda_vacio(tmp_path):
    ruta = proyecto(tmp_path, [fila(7, "GBIF")])
    obtener, llamadas = servicio()
    destino = completar_licencias(ruta, obtener=obtener)
    assert destino.read_text(encoding="utf-8").splitlines() == ["id_registro,fuente,license,titular", "7,GBIF,,"]
    completar_licencias(ruta, obtener=obtener)
    assert len(llamadas) == 1


def test_completar_no_toca_limpio(tmp_path):
    ruta = proyecto(tmp_path, [fila(1, "GBIF")])
    antes = (ruta / "02_depuracion" / "limpio.csv").read_bytes()
    completar_licencias(ruta, obtener=servicio()[0])
    assert (ruta / "02_depuracion" / "limpio.csv").read_bytes() == antes


def test_leer_licencias_sin_archivo_ni_columnas(tmp_path):
    df = pd.DataFrame({"id_registro": [1], "fuente": ["GBIF"]})
    out = leer_licencias(tmp_path, df)
    assert out[["license", "titular"]].values.tolist() == [["", ""]]
    assert list(df.columns) == ["id_registro", "fuente"]  # no muta


@pytest.mark.parametrize("respuesta", [{}, {"results": None}, {"error": "mantenimiento"}, [], None])
@pytest.mark.parametrize("fuente", ["GBIF", "iNaturalist"])
def test_respuesta_sin_resultados_falla_y_no_escribe(tmp_path, fuente, respuesta):
    ruta = proyecto(tmp_path, [fila(1, fuente)])
    with pytest.raises(RuntimeError, match=f"{fuente}.*no se guardó nada"):
        completar_licencias(ruta, obtener=lambda *a, **k: Resp(respuesta), dormir=lambda s: None)
    assert not (ruta / "02_depuracion" / "licencias.csv").exists()


def test_fallo_de_red_no_escribe_ni_cambia_licencias(tmp_path):
    ruta = proyecto(tmp_path, [fila(1, "GBIF"), fila(2, "iNaturalist")])
    archivo = ruta / "02_depuracion" / "licencias.csv"

    def obtener(url, params=None, headers=None, timeout=None):  # GBIF responde; iNaturalist no
        if "gbif" in url:
            return Resp({"results": [{"gbifID": "1", "license": "CC0_1_0"}]})
        raise requests.ConnectionError("sin red")
    with pytest.raises(RuntimeError, match="iNaturalist"):
        completar_licencias(ruta, obtener=obtener, dormir=lambda s: None)
    assert not archivo.exists()
    archivo.write_text("id_registro,fuente,license,titular\n9,GBIF,CC0_1_0,Museo\n", encoding="utf-8")
    antes = archivo.read_bytes()
    with pytest.raises(RuntimeError, match="iNaturalist"):
        completar_licencias(ruta, obtener=obtener, dormir=lambda s: None)
    assert archivo.read_bytes() == antes
    assert [a.name for a in archivo.parent.iterdir() if a.suffix == ".tmp"] == []


def test_titulares_solo_lleva_fuente_licencia_y_titular(tmp_path):
    secreto = {"especie": "Especiea secreta", "lat": "19.123456", "lon": "-99.654321", "fecha": "2012-09-23",
               "url_origen": "https://ejemplo.org/obs/777", "institucion": "INSTITUCION-X", "localidad": "CUEVA-Y"}
    ruta = proyecto(tmp_path, [
        fila(98765, "iNaturalist", **secreto, license="cc-by", titular=" Zoe "),
        fila(98766, "GBIF", **secreto), fila(98767, "GBIF", **secreto, license="CC0_1_0", titular="Beto"),
        fila(98768, "GBIF", **secreto, license="CC0_1_0", titular="Beto"),
        fila(98769, "GBIF", **secreto, license="CC0_1_0", titular="  "), fila(98770, "campo", **secreto)])
    (ruta / "02_depuracion" / "licencias.csv").write_text(
        "id_registro,fuente,license,titular\n98766,GBIF,CC0_1_0,Ana\n", encoding="utf-8")
    destino = guardar_titulares(ruta)
    assert destino == ruta / "06_web" / "titulares.csv"
    texto = destino.read_text(encoding="utf-8")
    assert texto.splitlines() == ["fuente,license,titular", "GBIF,CC0_1_0,Ana", "GBIF,CC0_1_0,Beto",
                                  "iNaturalist,cc-by,Zoe"]
    assert not any(v in texto for v in [*secreto.values(), "9876", "19.12", "99.65"])
