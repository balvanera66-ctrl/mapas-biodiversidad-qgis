import json

import numpy as np
import pandas as pd
import pytest

from mapasbio.descarga import COLUMNAS
from mapasbio.depuracion import (
    MOTIVOS, MOTIVOS_EXCLUIBLES, aplicar_exclusiones, guardar_depuracion, leer_csv_campo, marcar_registros, resumen,
)
from mapasbio.proyecto import crear_proyecto


def _df(filas):
    base = {"id_registro": "x", "especie": "A b", "fecha": "2020-05-01", "fuente": "campo",
            "institucion": "", "incertidumbre_m": ""}
    return pd.DataFrame([{**base, "id_registro": f"r{i}", **f} for i, f in enumerate(filas)], columns=COLUMNAS)


def _motivos(df, **kw):
    return list(marcar_registros(df, **kw)["motivos"])


def test_leer_csv_campo_coma_decimal(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("especie;lat;lon;fecha\nBufo marinus;19,4326;-99,1332;2021-03-04\n", encoding="utf-8-sig")
    df = leer_csv_campo(p)
    assert list(df.columns) == COLUMNAS
    assert df.loc[0, "lat"] == 19.4326 and df.loc[0, "lon"] == -99.1332
    assert df.loc[0, "fuente"] == "campo" and df.loc[0, "id_registro"] == "campo-1"


def test_leer_csv_campo_encabezados_espanol(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("Nombre_Cientifico,Latitud ,LONGITUD,eventDate\nBufo marinus,19.43,-99.13,2021-03-04\n", encoding="utf-8")
    df = leer_csv_campo(p)
    assert df.loc[0, "especie"] == "Bufo marinus" and df.loc[0, "lat"] == 19.43
    assert df.loc[0, "fecha"] == "2021-03-04"


def test_leer_csv_campo_dms_rechaza(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("especie,lat,lon\nA b,19°25'57\"N,99°07'59\"W\n", encoding="utf-8")
    with pytest.raises(ValueError, match="grados, minutos y segundos"):
        leer_csv_campo(p)


def test_leer_csv_campo_sin_coordenadas_error(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("especie,x\nA b,1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        leer_csv_campo(p)


def test_marca_coord_vacia():
    assert _motivos(_df([{"lat": np.nan, "lon": 1.2345}])) == ["coord_vacia"]


def test_marca_coord_oculta():
    df = _df([{"lat": 19.4326, "lon": -99.1332}, {"lat": 20.4326, "lon": -98.1332},
              {"lat": 21.4326, "lon": -97.1332}, {"lat": 22.4326, "lon": -96.1332}])
    df["coord_oculta"] = [True, False, "True", np.nan]  # tras leer el CSV y unir con campo
    out = marcar_registros(df)
    assert list(out["motivos"]) == ["coord_oculta", "", "coord_oculta", ""]
    assert resumen(out)["coord_oculta"] == 2
    assert len(aplicar_exclusiones(out, ["coord_oculta"])) == 2


def test_sin_columna_coord_oculta_nadie_marcado():
    assert _motivos(_df([{"lat": 19.4326, "lon": -99.1332}])) == [""]


def test_copia_de_registro_oculto_tambien_oculta():
    # primera corrida real: la copia de GBIF de una observación obscurecida de iNaturalist
    # quedaba como "duplicado" del original oculto y sobrevivía con la coordenada desplazada
    df = _df([{"lat": 19.4326, "lon": -99.1332, "fuente": "iNaturalist"},
              {"lat": 19.4326, "lon": -99.1332, "fuente": "GBIF"}])
    df["coord_oculta"] = [True, False]
    out = marcar_registros(df)
    assert list(out["marca_coord_oculta"]) == [True, True]
    assert aplicar_exclusiones(out, ["duplicado", "coord_oculta"]).empty


def test_marca_incertidumbre_alta():
    df = _df([{"lat": 19.4326, "lon": -99.1332, "incertidumbre_m": 30000},
              {"lat": 20.4326, "lon": -98.1332, "incertidumbre_m": 9999},
              {"lat": 21.4326, "lon": -97.1332, "incertidumbre_m": ""}])
    assert list(marcar_registros(df)["marca_incertidumbre_alta"]) == [True, False, False]
    assert list(marcar_registros(df, umbral_incertidumbre_m=5000)["marca_incertidumbre_alta"]) == [True, True, False]


def test_duplicado_con_menos_decimales():
    df = _df([{"lat": 19.43261, "lon": -99.13321}, {"lat": 19.43289, "lon": -99.13348}])  # ~40 m
    assert list(marcar_registros(df)["marca_duplicado"]) == [False, False]
    assert list(marcar_registros(df, decimales_duplicado=3)["marca_duplicado"]) == [False, True]


def test_marca_fuera_de_rango():
    assert "fuera_de_rango" in _motivos(_df([{"lat": 91.1234, "lon": 10.1234}]))[0]
    assert "fuera_de_rango" in _motivos(_df([{"lat": 10.1234, "lon": -181.1234}]))[0]


def test_marca_coord_cero():
    assert "coord_cero" in _motivos(_df([{"lat": 0.0, "lon": 0.0}]))[0]


def test_marca_precision_baja():
    m = _motivos(_df([{"lat": 19.43, "lon": -99.1}, {"lat": 19.4326, "lon": -99.1}, {"lat": np.nan, "lon": np.nan}]))
    assert "precision_baja" in m[0] and m[1] == "" and "precision_baja" not in m[2]


def test_marca_duplicado_conserva_primero():
    m = _motivos(_df([{"lat": 19.43261, "lon": -99.13321}, {"lat": 19.43264, "lon": -99.13324}]))
    assert m == ["", "duplicado"]


def test_marca_atipico_geografico():
    filas = [{"lat": 19.1 + i * 0.01, "lon": -99.1 + (i % 3) * 0.013, "fecha": f"2020-01-{i + 1:02d}"} for i in range(10)]
    filas.append({"lat": 25.1234, "lon": -90.1234})
    m = _motivos(_df(filas))
    assert m[-1] == "atipico_geografico" and all("atipico" not in x for x in m[:-1])


def test_atipico_no_marca_un_grupo_lejano_con_vecinos():
    # primera corrida real: el criterio de distancia al centro marcó 187 registros del suroeste de
    # Yucatán, todos dentro de la distribución nativa y con vecinos a pocos km
    centro = [{"lat": 21.0 + i * 0.02, "lon": -89.6 + (i % 4) * 0.02} for i in range(30)]
    lejos = [{"lat": 18.2 + i * 0.05, "lon": -92.3 + (i % 3) * 0.05} for i in range(10)]  # ~400 km
    assert not any("atipico" in x for x in _motivos(_df(centro + lejos)))


def test_atipico_aislado_aunque_tenga_copia():
    filas = [{"lat": 21.0 + i * 0.02, "lon": -89.6 + (i % 4) * 0.02} for i in range(12)]
    filas += [{"lat": 25.1234, "lon": -80.1234, "fuente": "GBIF"}, {"lat": 25.1234, "lon": -80.1234, "fuente": "iNaturalist"}]
    m = _motivos(_df(filas))
    assert "atipico_geografico" in m[-1] and "atipico_geografico" in m[-2]
    assert not any("atipico" in x for x in m[:-2])


def test_atipico_umbral_configurable():
    filas = [{"lat": 21.0 + i * 0.02, "lon": -89.6 + (i % 4) * 0.02} for i in range(12)]
    filas.append({"lat": 21.6, "lon": -89.6})  # ~42 km del registro más cercano
    df = _df(filas)
    assert "atipico" not in list(marcar_registros(df)["motivos"])[-1]
    assert "atipico" in list(marcar_registros(df, umbral_atipico_km=30)["motivos"])[-1]


def test_atipico_no_marca_con_pocos_registros():
    filas = [{"lat": 19.1234 + i * 0.01, "lon": -99.1234, "fecha": f"2020-01-{i + 1:02d}"} for i in range(5)]
    filas.append({"lat": 25.1234, "lon": -90.1234})
    assert not any("atipico" in x for x in _motivos(_df(filas)))


def test_marca_fuera_de_fechas():
    df = _df([{"lat": 1.2345, "lon": 1.2345, "fecha": "2019-12-31"},
              {"lat": 1.2345, "lon": 2.2345, "fecha": "2020-01-01"},
              {"lat": 1.2345, "lon": 3.2345, "fecha": ""}])
    assert _motivos(df, fechas=("2020-01-01", "2021-01-01")) == ["fuera_de_fechas", "", "fecha_desconocida"]
    assert _motivos(df) == ["", "", ""]  # sin filtro de fechas no se marca nada


def test_marcar_no_quita_filas():
    df = _df([{"lat": 0.0, "lon": 0.0}, {"lat": 1.2345, "lon": 1.2345}])
    out = marcar_registros(df)
    assert len(out) == 2 and all(f"marca_{m}" in out.columns for m in MOTIVOS)


def test_aplicar_solo_aprobados():
    df = _df([{"lat": 1.2345, "lon": 1.2345}, {"lat": 1.2345, "lon": 1.2345}, {"lat": 0.0, "lon": 0.0}])
    marcado = marcar_registros(df)
    assert len(aplicar_exclusiones(marcado, ["coord_cero"])) == 2
    assert len(aplicar_exclusiones(marcado, [])) == 3
    with pytest.raises(ValueError):
        aplicar_exclusiones(marcado, ["inventado"])


def test_resumen():
    marcado = marcar_registros(_df([{"lat": 0.0, "lon": 0.0}]))
    r = resumen(marcado)
    assert r["coord_cero"] == 1 and r["duplicado"] == 0 and set(r) == set(MOTIVOS_EXCLUIBLES)


def test_guardar_depuracion(tmp_path):
    crear_proyecto(tmp_path, {})
    marcado = marcar_registros(_df([{"lat": 0.0, "lon": 0.0}, {"lat": 1.2345, "lon": 1.2345}]))
    limpio = aplicar_exclusiones(marcado, ["coord_cero"])
    ruta = guardar_depuracion(marcado, limpio, ["coord_cero"], tmp_path)
    assert ruta == tmp_path / "02_depuracion" / "limpio.csv"
    assert len(pd.read_csv(ruta)) == 1
    assert len(pd.read_csv(tmp_path / "02_depuracion" / "registros_marcados.csv")) == 2
    j = json.loads((tmp_path / "02_depuracion" / "exclusiones.json").read_text(encoding="utf-8"))
    assert j == {"motivos": ["coord_cero"], "conteos": {"coord_cero": 1}, "total": 2, "conservados": 1}
    assert not list((tmp_path / "00_originales").iterdir())


def test_fechas_no_iso_son_desconocidas_y_limite_superior_inclusivo():
    df = _df([{"lat": 1.2345, "lon": 1.2345, "fecha": "05/01/2020"},
              {"lat": 1.2345, "lon": 2.2345, "fecha": "2020-01-31"},
              {"lat": 1.2345, "lon": 3.2345, "fecha": "2020-01-31T10:30:00Z"},
              {"lat": 1.2345, "lon": 4.2345, "fecha": "2020-02-01"}])
    assert _motivos(df, fechas=("2020-01-01", "2020-01-31")) == ["fecha_desconocida", "", "", "fuera_de_fechas"]


def _con_mar(df, en_mar):
    out = marcar_registros(df)
    out["marca_en_mar"] = en_mar
    out["motivos"] = ["; ".join(x for x in (m, "en_mar") if x) if e else m
                      for m, e in zip(out["motivos"], en_mar)]
    return out


def test_excluir_en_mar_tras_marcar(tmp_path):
    crear_proyecto(tmp_path, {})
    marcado = _con_mar(_df([{"lat": 1.2345, "lon": 1.2345}, {"lat": 2.3456, "lon": 2.3456}]), [True, False])
    limpio = aplicar_exclusiones(marcado, ["en_mar"])
    assert list(limpio["id_registro"]) == ["r1"]
    guardar_depuracion(marcado, limpio, ["en_mar"], tmp_path)
    j = json.loads((tmp_path / "02_depuracion" / "exclusiones.json").read_text(encoding="utf-8"))
    assert j == {"motivos": ["en_mar"], "conteos": {"en_mar": 1}, "total": 2, "conservados": 1}


def test_remarcar_conserva_en_mar():
    marcado = _con_mar(_df([{"lat": 0.0, "lon": 0.0}, {"lat": 2.3456, "lon": 2.3456}]), [True, True])
    otra_vez = marcar_registros(marcado)
    assert list(otra_vez["motivos"]) == ["coord_cero; precision_baja; en_mar", "en_mar"]
    assert list(otra_vez["marca_en_mar"]) == [True, True]


def test_resumen_cuenta_en_mar():
    marcado = _con_mar(_df([{"lat": 1.2345, "lon": 1.2345}, {"lat": 2.3456, "lon": 2.3456}]), [True, False])
    assert resumen(marcado)["en_mar"] == 1
    assert resumen(marcar_registros(_df([{"lat": 1.2345, "lon": 1.2345}])))["en_mar"] == 0


def test_excluir_en_mar_sin_columna_no_quita_nada():
    marcado = marcar_registros(_df([{"lat": 1.2345, "lon": 1.2345}]))
    assert len(aplicar_exclusiones(marcado, ["en_mar"])) == 1
    with pytest.raises(ValueError):
        aplicar_exclusiones(marcado, ["inventado"])


def test_fuera_del_area_es_excluible_y_se_conserva():
    from mapasbio.depuracion import MOTIVOS_EXCLUIBLES
    assert "fuera_del_area" in MOTIVOS_EXCLUIBLES
    df = _df([{"lat": 19.4326, "lon": -99.1332}, {"lat": 20.4326, "lon": -98.1332}])
    df["marca_fuera_del_area"] = [True, False]  # la pone el Python de QGIS
    out = marcar_registros(df)
    assert list(out["motivos"]) == ["fuera_del_area", ""]
    assert len(aplicar_exclusiones(out, ["fuera_del_area"])) == 1


def test_copia_por_enlace_a_la_observacion_original():
    # segunda corrida real: SNIB integra observaciones de NaturaLista con su enlace (url_origen);
    # 6 copias tenían la coordenada ligeramente distinta y no las detectaba la clave de coordenadas
    df = _df([{"lat": 19.4326, "lon": -99.1332, "fuente": "iNaturalist", "id_registro": "5390231"},
              {"lat": 19.4500, "lon": -99.1500, "fuente": "SNIB-CONABIO", "id_registro": "b1e2"}])
    df["url_origen"] = ["", "https://www.inaturalist.org/observations/5390231"]
    assert list(marcar_registros(df)["marca_duplicado"]) == [False, True]


def test_duplicado_en_el_borde_del_redondeo():
    # segunda corrida real: 19.3695 y 19.3694998772 caían en celdas distintas al redondear a 3 decimales
    df = _df([{"lat": 19.3694998772, "lon": -99.1845650389, "fuente": "iNaturalist"},
              {"lat": 19.3695, "lon": -99.184565, "fuente": "GBIF"}])
    assert list(marcar_registros(df, decimales_duplicado=3)["marca_duplicado"]) == [False, True]
    assert list(marcar_registros(df)["marca_duplicado"]) == [False, True]


def test_duplicado_por_distancia_respeta_el_umbral():
    df = _df([{"lat": 19.4326, "lon": -99.1332}, {"lat": 19.4346, "lon": -99.1332}])  # ~220 m
    assert list(marcar_registros(df, decimales_duplicado=3)["marca_duplicado"]) == [False, False]


def test_copia_por_enlace_a_gbif():
    # SNIB guarda en url_origen el registro de GBIF del que copió un ejemplar de museo
    df = _df([{"lat": 23.68754, "lon": -109.82303, "fuente": "GBIF", "id_registro": "477921609", "fecha": ""},
              {"lat": 23.687543, "lon": -109.823026, "fuente": "SNIB-CONABIO", "id_registro": "x", "fecha": "1850-01-01"}])
    df["url_origen"] = ["", "https://www.gbif.org/occurrence/477921609"]
    assert list(marcar_registros(df)["marca_duplicado"]) == [False, True]


APROBADOS = {"Bufo marinus": "Rhinella horribilis", "Rhinella marina": "Rhinella horribilis",
             "Incilius valliceps": "Incilius valliceps"}


def test_armonizar_sinonimo_de_campo_une_especie_y_detecta_duplicado_entre_fuentes(tmp_path):
    # auditoría C2: el CSV de campo con "Bufo marinus" quedaba como otra especie en la leyenda y su copia
    # en GBIF (misma coordenada y fecha) no se detectaba como duplicado
    from mapasbio.depuracion import armonizar_especies
    p = tmp_path / "campo.csv"
    p.write_text("especie,lat,lon,fecha\n\"Bufo marinus (Linnaeus, 1758)\",20.1234,-89.5678,2021-03-04\n"
                 "Bufo marinus,20.5,-89.1,2021-03-05\n", encoding="utf-8")
    gbif = _df([{"especie": "Rhinella horribilis", "lat": 20.1234, "lon": -89.5678, "fecha": "2021-03-04",
                 "fuente": "GBIF"}])
    todos = pd.concat([leer_csv_campo(p), gbif], ignore_index=True)  # campo primero, como en NN_marcado
    sin = marcar_registros(todos)
    assert sin["marca_duplicado"].sum() == 0 and sin["especie"].nunique() == 3  # el fallo de antes
    armonizado, cambios, sin_aprobar = armonizar_especies(todos, APROBADOS)
    assert list(armonizado["especie"]) == ["Rhinella horribilis"] * 3
    assert list(armonizado["especie_publicada"]) == ["Bufo marinus (Linnaeus, 1758)", "Bufo marinus",
                                                     "Rhinella horribilis"]
    assert cambios == ["Bufo marinus (Linnaeus, 1758) -> Rhinella horribilis (1 registro)",
                       "Bufo marinus -> Rhinella horribilis (1 registro)"]
    assert sin_aprobar == []
    marcado = marcar_registros(armonizado)
    assert list(marcado["marca_duplicado"]) == [False, False, True]  # se conserva el de campo, no la copia
    assert marcado["especie"].unique().tolist() == ["Rhinella horribilis"]  # una sola categoría en la leyenda


def test_armonizar_subespecie_de_inaturalist_solo_si_la_especie_esta_aprobada():
    from mapasbio.depuracion import armonizar_especies
    df = _df([{"especie": "Incilius valliceps valliceps", "lat": 20.1, "lon": -89.1, "fuente": "iNaturalist"},
              {"especie": "Rhinella marina marina", "lat": 20.2, "lon": -89.2, "fuente": "iNaturalist"},
              {"especie": "Incilius nebulifer nebulifer", "lat": 20.3, "lon": -89.3, "fuente": "iNaturalist"}])
    out, cambios, sin_aprobar = armonizar_especies(df, APROBADOS)
    assert list(out["especie"]) == ["Incilius valliceps", "Rhinella horribilis", "Incilius nebulifer nebulifer"]
    assert cambios == ["Incilius valliceps valliceps -> Incilius valliceps (1 registro; llevado a rango de especie)",
                       "Rhinella marina marina -> Rhinella horribilis (1 registro; llevado a rango de especie)"]
    assert sin_aprobar == ["Incilius nebulifer nebulifer (1 registro)"]


def test_armonizar_no_toca_nombres_sin_aprobar_y_es_repetible():
    from mapasbio.depuracion import armonizar_especies
    df = _df([{"especie": "Bufo marinus", "lat": 20.1, "lon": -89.1},
              {"especie": "Hyla sp.", "lat": 20.2, "lon": -89.2},
              {"especie": "", "lat": 20.3, "lon": -89.3}])
    out, _, sin_aprobar = armonizar_especies(df, {})
    assert list(out["especie"]) == ["Bufo marinus", "Hyla sp.", ""]
    assert sin_aprobar == ["Bufo marinus (1 registro)", "Hyla sp. (1 registro)", "(sin nombre) (1 registro)"]
    una, _, _ = armonizar_especies(df, APROBADOS)
    dos, cambios, _ = armonizar_especies(una, APROBADOS)  # otra corrida sobre lo ya armonizado
    assert list(dos["especie_publicada"]) == ["Bufo marinus", "Hyla sp.", ""]
    assert list(dos["especie"]) == ["Rhinella horribilis", "Hyla sp.", ""]
    assert cambios == ["Bufo marinus -> Rhinella horribilis (1 registro)"]


def test_guardar_depuracion_guarda_parametros(tmp_path):
    # auditoría I10: los umbrales no se guardaban y el párrafo de métodos no los podía reportar
    crear_proyecto(tmp_path, {})
    marcado = marcar_registros(_df([{"lat": 0.0, "lon": 0.0}, {"lat": 1.2345, "lon": 1.2345}]))
    limpio = aplicar_exclusiones(marcado, ["coord_cero"])
    p = {"umbral_incertidumbre_m": 5000, "decimales_duplicado": 3, "umbral_atipico_km": 100,
         "margen_en_mar_m": 2000, "margen_fuera_del_area_m": 0, "fechas": ["2000-01-01", "2020-12-31"]}
    guardar_depuracion(marcado, limpio, ["coord_cero"], tmp_path, parametros=p)
    j = json.loads((tmp_path / "02_depuracion" / "exclusiones.json").read_text(encoding="utf-8"))
    assert j["parametros"] == p
    with pytest.raises(ValueError, match="umbral_km"):
        guardar_depuracion(marcado, limpio, ["coord_cero"], tmp_path, parametros={"umbral_km": 5})


def test_armonizar_no_adivina_hibridos_dudas_ni_trinomios_fuera_de_inaturalist():
    # revisión de la tanda B1: con "Rhinella marina" aprobado, todo esto se volvía "Rhinella marina"
    from mapasbio.depuracion import armonizar_especies
    raros = ["Rhinella marina × Rhinella horribilis", "Rhinella marina x horribilis", "Rhinella marina ?",
             "Rhinella marina sensu lato", "Rhinella cf. marina", "Rhinella marina Linnaeus"]
    filas = [{"especie": n, "lat": 20.1, "lon": -89.1, "fuente": "iNaturalist"} for n in raros]
    filas += [{"especie": "Rhinella marina horribilis", "lat": 20.2, "lon": -89.2, "fuente": "campo"},
              {"especie": "Rhinella marina horribilis", "lat": 20.3, "lon": -89.3, "fuente": "SNIB-CONABIO"},
              {"especie": "Rhinella marina horribilis", "lat": 20.4, "lon": -89.4, "fuente": "iNaturalist"}]
    out, cambios, sin_aprobar = armonizar_especies(_df(filas), {"Rhinella marina": "Rhinella marina"})
    assert list(out["especie"]) == raros + ["Rhinella marina horribilis"] * 2 + ["Rhinella marina"]
    assert cambios == ["Rhinella marina horribilis -> Rhinella marina (1 registro; llevado a rango de especie)"]
    assert sin_aprobar == [f"{n} (1 registro)" for n in raros] + ["Rhinella marina horribilis (2 registros)"]


def test_guardar_depuracion_valida_tipos_de_parametros(tmp_path):
    crear_proyecto(tmp_path, {})
    marcado = marcar_registros(_df([{"lat": 1.2345, "lon": 1.2345}]))
    for malo in ({"decimales_duplicado": "4"}, {"umbral_atipico_km": True}, {"fechas": "2000-01-01"},
                 {"fechas": ["2000", "2020"]}):
        with pytest.raises(ValueError):
            guardar_depuracion(marcado, marcado, [], tmp_path, parametros=malo)
    guardar_depuracion(marcado, marcado, [], tmp_path, parametros={"fechas": None, "margen_en_mar_m": 0})


def test_una_misma_observacion_conserva_exactamente_un_registro_en_cualquier_orden():
    # revisión de la tanda B1 (ronda 2): con SNIB antes que iNaturalist, la copia de SNIB conservaba el
    # lugar, la original de iNaturalist quedaba como duplicado y la copia también (por url_origen):
    # la observación desaparecía de limpio.csv
    from itertools import permutations
    base = {"especie": "Rhinella horribilis", "lat": 20.1234, "lon": -89.5678, "fecha": "2021-03-04",
            "institucion": "", "incertidumbre_m": "", "url_origen": ""}
    filas = [{**base, "id_registro": "campo-1", "fuente": "campo"},
             {**base, "id_registro": "777", "fuente": "GBIF"},
             {**base, "id_registro": "555", "fuente": "iNaturalist"},
             {**base, "id_registro": "S1", "fuente": "SNIB-CONABIO",
              "url_origen": "https://www.inaturalist.org/observations/555"}]
    for n in (2, 4):
        for orden in permutations(filas[-n:] if n == 2 else filas):
            m = marcar_registros(pd.DataFrame(list(orden)))
            vivos = m.loc[~m["marca_duplicado"], "fuente"].tolist()
            assert len(vivos) == 1 and vivos != ["SNIB-CONABIO"], [f["fuente"] for f in orden]


def test_armonizar_no_lleva_complejos_ni_rangos_de_inaturalist_a_la_especie():
    from mapasbio.depuracion import armonizar_especies
    df = _df([{"especie": n, "lat": 20.1, "lon": -89.1, "fuente": "iNaturalist"}
              for n in ("Rhinella marina complex", "Rhinella marina var", "Rhinella marina group")])
    out, cambios, _ = armonizar_especies(df, {"Rhinella marina": "Rhinella marina"})
    assert cambios == [] and list(out["especie"]) == list(out["especie_publicada"])


def test_leer_csv_de_fuente_manual_conserva_fuente_id_y_url_origen(tmp_path):
    # revisión de la tanda B1 (ronda 3): SNIB leído como "campo" (fuente e id campo-N que chocan con los del usuario)
    p = tmp_path / "snib.csv"
    p.write_text("especie,latitud,longitud,fecha,urlorigen\nP a,19.1,-99.1,2020-01-01,"
                 "https://www.inaturalist.org/observations/5\nP a,19.2,-99.2,2020-01-02,\n", encoding="utf-8")
    d = leer_csv_campo(p, fuente="SNIB-CONABIO")
    assert list(d.columns) == COLUMNAS + ["url_origen"]
    assert set(d["fuente"]) == {"SNIB-CONABIO"} and list(d["id_registro"]) == ["snib-conabio-1", "snib-conabio-2"]
    assert d.loc[0, "url_origen"] == "https://www.inaturalist.org/observations/5"
    assert leer_csv_campo(p, fuente="Datos abiertos UNAM").loc[0, "id_registro"] == "datos-abiertos-unam-1"


def test_copia_no_es_duplicado_si_el_original_no_tiene_coordenada_utilizable():
    # revisión de la tanda B1 (ronda 3): sin esto, excluir coord_vacia/coord_cero y duplicado perdía la observación
    base = {"especie": "P a", "fecha": "2021-03-04", "institucion": "", "incertidumbre_m": "", "url_origen": ""}
    copia = {**base, "id_registro": "S1", "fuente": "SNIB-CONABIO", "lat": 20.1234, "lon": -89.5678,
             "url_origen": "https://www.inaturalist.org/observations/555"}
    for lat, lon, motivo in ((None, None, "marca_coord_vacia"), (0.0, 0.0, "marca_coord_cero"),
                             (95.0, -89.5678, "marca_fuera_de_rango"), (20.1234, -89.5678, None)):
        orig = {**base, "id_registro": "555", "fuente": "iNaturalist", "lat": lat, "lon": lon}
        m = marcar_registros(pd.DataFrame([orig, copia]))
        if motivo:
            assert m.loc[0, motivo] and not m.loc[1, "marca_duplicado"], motivo
        else:
            assert list(m["marca_duplicado"]) == [False, True]  # con coordenada utilizable se marca la copia


# --- Auditoría 2026-12-22, tanda B2 ---

def test_leer_csv_campo_excel_ansi_se_lee_como_cp1252_y_avisa(tmp_path):
    # I2: Excel en español guarda "CSV (delimitado por comas)" en ANSI; antes daba UnicodeDecodeError crudo
    p = tmp_path / "ansi.csv"
    p.write_bytes("especie;latitud;longitud;institucion\nBufo marinus;20,5;-89,1;Museo de Mérida\n".encode("cp1252"))
    with pytest.warns(UserWarning, match="cp1252"):
        df = leer_csv_campo(p)
    assert df.loc[0, "institucion"] == "Museo de Mérida" and df.loc[0, "lat"] == 20.5
    assert df.attrs["codificacion"] == "cp1252"
    utf = tmp_path / "utf.csv"
    utf.write_text("especie,lat,lon\nBufo marinus,20.5,-89.1\n", encoding="utf-8-sig")
    assert leer_csv_campo(utf).attrs["codificacion"] == "utf-8"


def test_leer_csv_campo_ni_utf8_ni_cp1252_error_claro(tmp_path):
    p = tmp_path / "raro.csv"
    p.write_bytes(b"especie,lat,lon\nA \x81b,20.5,-89.1\n")  # 0x81 no existe en cp1252: no se adivina otra
    with pytest.raises(ValueError, match="UTF-8"):
        leer_csv_campo(p)


def test_leer_csv_campo_na_nan_null_son_vacios(tmp_path):
    # I3: write.csv de R escribe NA y pandas NaN; antes se rechazaban como grados, minutos y segundos
    p = tmp_path / "na.csv"
    p.write_text("especie,lat,lon\nA b,20.5,-89.1\nA b,NA,NA\nA b,NaN,nan\nA b,null,NULL\n"
                 "A b,N/A,#N/A\nA b,None,-\n", encoding="utf-8")
    df = leer_csv_campo(p)
    assert df["lat"].isna().tolist() == [False, True, True, True, True, True]
    assert df["lon"].isna().tolist() == [False, True, True, True, True, True]


def test_leer_csv_campo_notacion_cientifica(tmp_path):
    p = tmp_path / "sci.csv"
    p.write_text("especie,lat,lon\nA b,1e-3,-8.91E+01\n", encoding="utf-8")
    df = leer_csv_campo(p)
    assert df.loc[0, "lat"] == 0.001 and df.loc[0, "lon"] == -89.1


@pytest.mark.parametrize("valor", ["20.5N", "20.5 N", "N20.5", "89.1 W", "19º25.9"])
def test_leer_csv_campo_hemisferio_pegado_a_numero_es_gms(tmp_path, valor):
    p = tmp_path / "c.csv"
    p.write_text(f"especie,lat,lon\nA b,{valor},-89.1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="grados, minutos y segundos"):
        leer_csv_campo(p)


def test_leer_csv_campo_descarga_oficial_de_gbif_tsv(tmp_path):
    # I4: la descarga "simple" de GBIF es TSV sin comillas y con nombres Darwin Core
    p = tmp_path / "0001234-261222.csv"
    cab = ["gbifID", "datasetKey", "species", "scientificName", "locality", "decimalLatitude", "decimalLongitude",
           "coordinateUncertaintyInMeters", "eventDate", "basisOfRecord", "institutionCode", "license"]
    filas = [["123", "50c9509d", "Rhinella marina", "Rhinella marina (Linnaeus, 1758)", '5 km N de "El Cielo',
              "20.5", "-89.1", "30", "2020-01-01T00:00", "HUMAN_OBSERVATION", "iNaturalist", "CC_BY_NC_4_0"],
             ["124", "8a9b", "Rhinella marina", "Rhinella marina", "Mérida", "20.6", "-89.2", "", "2021-02-02",
              "PRESERVED_SPECIMEN", "UNAM", "CC0_1_0"]]
    p.write_text("\n".join("\t".join(f) for f in [cab] + filas) + "\n", encoding="utf-8")
    df = leer_csv_campo(p, fuente="GBIF")
    assert len(df) == 2
    assert list(df["id_registro"]) == ["123", "124"] and set(df["fuente"]) == {"GBIF"}
    assert list(df["especie"]) == ["Rhinella marina", "Rhinella marina"]
    assert list(df["incertidumbre_m"]) == ["30", ""] and list(df["institucion"]) == ["iNaturalist", "UNAM"]
    assert list(df["datasetKey"]) == ["50c9509d", "8a9b"]
    assert list(df["basisOfRecord"]) == ["HUMAN_OBSERVATION", "PRESERVED_SPECIMEN"]
    assert list(df["license"]) == ["CC_BY_NC_4_0", "CC0_1_0"]


def test_leer_csv_campo_del_usuario_no_conserva_url_origen(tmp_path):
    # revisión de la tanda B1: el registro de campo del usuario no debe volverse copia de una observación de iNat
    p = tmp_path / "campo.csv"
    p.write_text("especie,lat,lon,url_origen\nA b,20.5,-89.1,https://www.inaturalist.org/observations/5\n",
                 encoding="utf-8")
    assert list(leer_csv_campo(p).columns) == COLUMNAS
    assert "url_origen" in leer_csv_campo(p, fuente="SNIB-CONABIO")


def test_leer_csv_campo_sin_columna_de_especie_error(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("taxon,lat,lon\nA b,20.5,-89.1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="especie"):
        leer_csv_campo(p)


def test_marca_base_no_silvestre_sin_excluir():
    # I6: fósiles y ejemplares vivos (zoológicos, jardines botánicos) de GBIF; es una marca, no una exclusión
    df = _df([{"lat": 20.1234 + i, "lon": -89.1234} for i in range(5)])
    df["basisOfRecord"] = ["FOSSIL_SPECIMEN", "LIVING_SPECIMEN", "PRESERVED_SPECIMEN", np.nan, " living_specimen "]
    out = marcar_registros(df)
    assert len(out) == 5
    assert list(out["marca_base_no_silvestre"]) == [True, True, False, False, True]
    assert list(out["motivos"]) == ["base_no_silvestre", "base_no_silvestre", "", "", "base_no_silvestre"]
    assert resumen(out)["base_no_silvestre"] == 3
    assert len(aplicar_exclusiones(out, ["base_no_silvestre"])) == 2


def test_sin_columna_basis_of_record_nadie_marcado():
    out = marcar_registros(_df([{"lat": 20.1234, "lon": -89.1234}]))
    assert list(out["marca_base_no_silvestre"]) == [False]


def test_leer_csv_campo_utf8_con_un_byte_danado_no_se_lee_como_cp1252(tmp_path):
    # revisión B2 ronda 1: todo el archivo como cp1252 daba "Museo de MÃ©rida" sin avisar
    p = tmp_path / "mezcla.csv"
    p.write_bytes("especie,lat,lon,institucion\nA b,20.5,-89.1,Museo de Mérida\n".encode("utf-8") + b"A b,20.6,-89.2,\xe9\n")
    with pytest.raises(ValueError, match="mezcla codificaciones.*byte"):
        leer_csv_campo(p)


def test_leer_csv_campo_gbif_sin_species_usa_scientific_name_y_avisa_ausencias(tmp_path):
    p = tmp_path / "gbif.csv"
    p.write_text("gbifID\tspecies\tscientificName\tdecimalLatitude\tdecimalLongitude\toccurrenceStatus\n"
                 "1\t\tRhinella Fitzinger, 1826\t20.5\t-89.1\tPRESENT\n"
                 "2\tRhinella marina\tRhinella marina (Linnaeus, 1758)\t20.6\t-89.2\tABSENT\n", encoding="utf-8")
    with pytest.warns(UserWarning, match="1 registros con occurrenceStatus ABSENT"):
        df = leer_csv_campo(p, fuente="GBIF")
    assert list(df["especie"]) == ["Rhinella Fitzinger, 1826", "Rhinella marina"]


def test_leer_csv_campo_inf_no_es_numero(tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("especie,lat,lon\nA b,inf,-89.1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no numéricos"):
        leer_csv_campo(p)


@pytest.mark.parametrize("nota", ["no está…", "dijo “allí”", "Peña – orilla"])
def test_leer_csv_campo_cp1252_con_puntuacion_de_excel_no_es_mezcla(tmp_path, nota):
    # revisión B2 ronda 2: una letra acentuada antes de "…", comillas curvas o raya parecía UTF-8
    p = tmp_path / "ansi.csv"
    p.write_bytes(f"especie;latitud;longitud;institucion\nA b;20,5;-89,1;{nota}\n".encode("cp1252"))
    with pytest.warns(UserWarning, match="cp1252"):
        df = leer_csv_campo(p)
    assert df.loc[0, "institucion"] == nota and df.attrs["codificacion"] == "cp1252"


def test_id_registro_repetido_entre_fuentes_se_detecta_al_unir():
    # auditoría M4: un gbifID igual a un id de iNaturalist haría que una corrección a mano afecte a los
    # dos; no se cambian los id (rompería las correcciones de proyectos existentes): se avisa al unir
    df = _df([{"lat": 20.1, "lon": -89.1, "fuente": "GBIF", "id_registro": "123"},
              {"lat": 20.5, "lon": -89.5, "fuente": "iNaturalist", "id_registro": "123"},
              {"lat": 20.7, "lon": -89.7, "fuente": "campo", "id_registro": ""},
              {"lat": 20.8, "lon": -89.8, "fuente": "campo", "id_registro": ""}])
    with pytest.raises(ValueError, match=r"123 \(GBIF, iNaturalist\)"):
        marcar_registros(df)
    df.loc[1, "id_registro"] = "124"
    assert len(marcar_registros(df)) == 4  # los vacíos no cuentan como repetidos


def test_guardar_depuracion_anota_los_crudos_usados(tmp_path):
    # auditoría M2: el párrafo de métodos solo da las fechas de los crudos que se usaron
    crear_proyecto(tmp_path, {})
    marcado = marcar_registros(_df([{"lat": 1.2345, "lon": 1.2345}]))
    guardar_depuracion(marcado, marcado, [], tmp_path, crudos=["GBIF_2026-12-21.csv", "campo.csv"])
    j = json.loads((tmp_path / "02_depuracion" / "exclusiones.json").read_text(encoding="utf-8"))
    assert j["crudos"] == ["GBIF_2026-12-21.csv", "campo.csv"]
    assert not list((tmp_path / "02_depuracion").glob("*.tmp"))
    with pytest.raises(ValueError, match="crudos"):
        guardar_depuracion(marcado, marcado, [], tmp_path, crudos="GBIF_2026-12-21.csv")


def test_fechas_con_un_solo_extremo():
    # auditoría M11: proyecto.yaml con solo "inicio" daba KeyError en el fragmento de agents/depurador.md
    df = _df([{"lat": 1.2345, "lon": 1.2345, "fecha": "1990-01-01"},
              {"lat": 1.2345, "lon": 2.2345, "fecha": "2020-01-01"}])
    assert _motivos(df, fechas=("2000-01-01", None)) == ["fuera_de_fechas", ""]
    assert _motivos(df, fechas=(None, "2000-01-01")) == ["", "fuera_de_fechas"]


def test_guardar_depuracion_acepta_fechas_con_un_solo_extremo(tmp_path):
    crear_proyecto(tmp_path, {})
    marcado = marcar_registros(_df([{"lat": 1.2345, "lon": 1.2345}]))
    for f in (["2000-01-01", None], [None, "2020-12-31"]):
        guardar_depuracion(marcado, marcado, [], tmp_path, parametros={"fechas": f})
        j = json.loads((tmp_path / "02_depuracion" / "exclusiones.json").read_text(encoding="utf-8"))
        assert j["parametros"]["fechas"] == f
    with pytest.raises(ValueError):
        guardar_depuracion(marcado, marcado, [], tmp_path, parametros={"fechas": [None, None]})


def test_id_repetido_sugiere_una_fuente_por_archivo():
    df = _df([{"lat": 20.1, "lon": -89.1, "fuente": "campo", "id_registro": "campo-1"},
              {"lat": 20.5, "lon": -89.5, "fuente": "campo", "id_registro": "campo-1"}])
    with pytest.raises(ValueError, match="una fuente distinta por archivo"):
        marcar_registros(df)


def test_leer_csv_campo_de_gbif_marca_ocultas_por_information_withheld(tmp_path):
    p = tmp_path / "g.csv"
    p.write_text("species,decimalLatitude,decimalLongitude,informationWithheld\n"
                 "X y,20,-90,Coordinate uncertainty increased to 30615m to protect threatened taxon\n"
                 "X y,21,-89,\n", encoding="utf-8")
    d = leer_csv_campo(p, fuente="GBIF")
    assert d["coord_oculta"].tolist() == [True, False] and "informationWithheld" in d


def test_fechas_incompletas_se_juzgan_por_todo_su_periodo():
    # prueba del paso 6: con «desde 2000» pasaban al mapa 1984-05, 1938 y los registros sin fecha
    filas = ["1984-05", "1938", "2005-03", "2000", "1999-12-15/2000-01-10", "1999-12-01/1999-12-31", "", "s/f"]
    df = _df([{"lat": 1.2345, "lon": i + 1.2345, "fecha": f} for i, f in enumerate(filas)])
    assert _motivos(df, fechas=("2000-01-01", None)) == [
        "fuera_de_fechas", "fuera_de_fechas", "", "", "fecha_desconocida", "fuera_de_fechas",
        "fecha_desconocida", "fecha_desconocida"]
    assert _motivos(df, fechas=("2000-06-01", None))[3] == "fecha_desconocida"  # 2000 cruza el límite
