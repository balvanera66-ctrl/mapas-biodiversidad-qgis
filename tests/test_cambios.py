import copy

from mapasbio import cambios


def _foto():
    return {
        "capas": {"03_capas/vector/tierra.geojson": {
            "nombre": "tierra", "visible": True, "filtro": "", "estilo_hash": "a"}},
        "elementos": {
            "u1": {"id": "leyenda", "tipo": "leyenda", "pos": [10.0, 20.0, 50.0, 60.0]},
            "u2": {"id": "titulo", "tipo": "etiqueta", "pos": [5.0, 5.0, 100.0, 10.0], "texto": "Hola"},
            "u3": {"id": "escala", "tipo": "escala", "pos": [5.0, 190.0, 40.0, 8.0]},
        },
        "extension": [-90.0, 20.0, -88.0, 22.0],
        "puntos_hash": "p",
    }


def test_sin_cambios():
    f = _foto()
    assert cambios.diferencias(f, f) == []


def test_movimiento_bajo_tolerancia():
    a, b = _foto(), _foto()
    b["elementos"]["u1"]["pos"] = [10.05, 20.0, 50.0, 60.0]
    assert cambios.diferencias(a, b) == []


def test_leyenda_movida():
    a, b = _foto(), _foto()
    b["elementos"]["u1"]["pos"] = [12.0, 140.0, 50.0, 60.0]
    difs = cambios.diferencias(a, b)
    assert [(d["tipo"], d["clave"], d["id"]) for d in difs] == [("posicion", "u1", "leyenda")]
    nuevas, pendientes = cambios.aplicar_diferencias({}, difs)
    assert nuevas["posiciones"]["leyenda"] == [12.0, 140.0, 50.0, 60.0]
    assert pendientes == []


def test_titulo_editado():
    a, b = _foto(), _foto()
    b["elementos"]["u2"]["texto"] = "Otro título"
    difs = cambios.diferencias(a, b)
    assert difs[0]["tipo"] == "texto"
    nuevas, pendientes = cambios.aplicar_diferencias({"titulo": "Hola"}, difs)
    assert nuevas["titulo"] == "Otro título" and pendientes == []


def test_texto_de_etiqueta_desconocida_queda_pendiente():
    a, b = _foto(), _foto()
    a["elementos"]["u9"] = {"id": "", "tipo": "etiqueta", "pos": [0, 0, 1, 1], "texto": "x"}
    b["elementos"]["u9"] = {"id": "", "tipo": "etiqueta", "pos": [0, 0, 1, 1], "texto": "y"}
    _, pendientes = cambios.aplicar_diferencias({}, cambios.diferencias(a, b))
    assert [d["tipo"] for d in pendientes] == ["texto"]


def test_elemento_nuevo_no_descrito():
    a, b = _foto(), _foto()
    b["elementos"]["u9"] = {"id": "", "tipo": "etiqueta", "pos": [0, 0, 1, 1], "texto": "nota"}
    difs = cambios.diferencias(a, b)
    assert [d["tipo"] for d in difs] == ["elemento_nuevo"]
    nuevas, pendientes = cambios.aplicar_diferencias({}, difs)
    assert nuevas == {} and pendientes == difs


def test_escala_quitada():
    a, b = _foto(), _foto()
    del b["elementos"]["u3"]
    difs = cambios.diferencias(a, b)
    assert [(d["tipo"], d["id"]) for d in difs] == [("elemento_quitado", "escala")]
    nuevas, pendientes = cambios.aplicar_diferencias({}, difs)
    assert nuevas["quitados"] == ["escala"] and pendientes == []


def test_capa_nueva():
    a, b = _foto(), _foto()
    b["capas"]["03_capas/vector/rios.geojson"] = {
        "nombre": "rios", "visible": True, "filtro": "", "estilo_hash": "b"}
    difs = cambios.diferencias(a, b)
    assert [(d["tipo"], d["clave"]) for d in difs] == [("capa_nueva", "03_capas/vector/rios.geojson")]
    nuevas, pendientes = cambios.aplicar_diferencias({"capas": ["03_capas/vector/tierra.geojson"]}, difs)
    assert nuevas["capas"] == ["03_capas/vector/tierra.geojson", {"ruta": "03_capas/vector/rios.geojson"}]
    assert pendientes == []


def test_capa_quitada_filtro_y_nombre():
    a, b = _foto(), _foto()
    ruta = "03_capas/vector/tierra.geojson"
    b["capas"][ruta].update(nombre="Tierra", filtro="n = 1")
    difs = cambios.diferencias(a, b)
    assert {d["tipo"] for d in difs} == {"filtro", "nombre_capa"}
    nuevas, _ = cambios.aplicar_diferencias({"capas": [ruta]}, difs)
    assert nuevas["capas"] == [{"ruta": ruta, "nombre": "Tierra", "filtro": "n = 1"}]
    quitada, _ = cambios.aplicar_diferencias({"capas": [ruta]}, cambios.diferencias(a, {**b, "capas": {}}))
    assert quitada["capas"] == []


def test_extension_estilo_y_puntos():
    a, b = _foto(), _foto()
    b["extension"] = [-91.0, 20.0, -88.0, 22.0]
    b["puntos_hash"] = "q"
    b["capas"]["03_capas/vector/tierra.geojson"]["estilo_hash"] = "z"
    difs = cambios.diferencias(a, b)
    assert {d["tipo"] for d in difs} == {"extension", "puntos", "estilo"}
    nuevas, pendientes = cambios.aplicar_diferencias({}, difs)
    assert nuevas["extension"] == [-91.0, 20.0, -88.0, 22.0]
    assert {d["tipo"] for d in pendientes} == {"puntos", "estilo"}


def test_no_muta_entrada():
    a, b = _foto(), _foto()
    b["elementos"]["u1"]["pos"] = [12.0, 140.0, 50.0, 60.0]
    del b["elementos"]["u3"]
    opciones = {"posiciones": {"leyenda": [1, 2, 3, 4]}, "quitados": [], "capas": ["x"]}
    copia = copy.deepcopy(opciones)
    cambios.aplicar_diferencias(opciones, cambios.diferencias(a, b))
    assert opciones == copia


def test_linea_bitacora_manual():
    a, b = _foto(), _foto()
    b["elementos"]["u1"]["pos"] = [12.0, 140.0, 50.0, 60.0]
    linea = cambios.linea_bitacora(cambios.diferencias(a, b)[0])
    assert linea == "(MANUAL) leyenda movida a x=12.0, y=140.0"


def test_mapa_quitado_no_escribe_extension_vacia():
    a, b = _foto(), _foto()
    b["extension"] = None
    difs = cambios.diferencias(a, b)
    assert [d["tipo"] for d in difs] == ["extension"]
    nuevas, pendientes = cambios.aplicar_diferencias({"extension": [1, 2, 3, 4]}, difs)
    assert nuevas["extension"] == [1, 2, 3, 4] and pendientes == difs


def test_capa_con_layername_coincide_con_ruta_sin_sufijo():
    a, b = _foto(), _foto()
    clave = "05_mapas/datos.gpkg|layername=rios"
    b["capas"][clave] = {"nombre": "rios", "visible": True, "filtro": "", "estilo_hash": "b"}
    a["capas"][clave] = {**b["capas"][clave], "filtro": "x"}
    nuevas, pendientes = cambios.aplicar_diferencias(
        {"capas": ["05_mapas/datos.gpkg"]}, cambios.diferencias(a, b))
    assert nuevas["capas"] == [{"ruta": "05_mapas/datos.gpkg", "filtro": ""}] and pendientes == []


def test_huellas_de_leyenda_ubicacion_y_cuadricula():
    a, b = _foto(), _foto()
    a.update(leyenda="h1", ubicacion=[0.0, 0.0, 1.0, 1.0], cuadricula=0.5)
    b.update(leyenda="h2", ubicacion=[0.0, 0.0, 2.0, 2.0], cuadricula=0.25)
    difs = cambios.diferencias(a, b)
    assert [d["tipo"] for d in difs] == ["leyenda", "ubicacion", "cuadricula"]
    nuevas, pendientes = cambios.aplicar_diferencias({"titulo": "T"}, difs)
    assert nuevas == {"titulo": "T"} and pendientes == difs
    assert [cambios.linea_bitacora(d) for d in difs] == [
        "(MANUAL) leyenda editada a mano", "(MANUAL) extensión del mapa de ubicación cambiada",
        "(MANUAL) intervalo de la cuadrícula cambiado"]


def test_foto_vieja_sin_huellas_no_da_cambios():
    b = _foto()
    b.update(leyenda="h", ubicacion=[0.0, 0.0, 1.0, 1.0], cuadricula=0.5)
    assert cambios.diferencias(_foto(), b) == []


def test_capa_nueva_ya_listada_no_se_duplica():
    a, b = _foto(), _foto()
    b["capas"]["03_capas/vector/rios.geojson"] = {
        "nombre": "rios", "visible": True, "filtro": "", "estilo_hash": "b"}
    opciones = {"capas": ["03_capas/vector/tierra.geojson", {"ruta": "03_capas/vector/rios.geojson"}]}
    nuevas, pendientes = cambios.aplicar_diferencias(opciones, cambios.diferencias(a, b))
    assert nuevas == opciones and pendientes == []


def test_linea_bitacora_de_elemento_sin_nombre_dice_tipo_y_posicion():
    base = {"id": "", "pos": [12.0, 140.0, 20.0, 10.0]}
    for extra, nombre in (({"tipo": "QgsLayoutItemShape", "forma": "rectángulo"}, "rectángulo"),
                          ({"tipo": "QgsLayoutItemShape"}, "forma"),  # foto vieja, sin "forma"
                          ({"tipo": "QgsLayoutItemPolyline"}, "flecha"),
                          ({"tipo": "QgsLayoutItemLabel"}, "etiqueta"),
                          ({"tipo": "QgsLayoutItemRaro"}, "elemento")):
        a, b = _foto(), _foto()
        b["elementos"]["{2c09}"] = {**base, **extra}
        assert cambios.linea_bitacora(cambios.diferencias(a, b)[0]) == \
            f"(MANUAL) elemento nuevo: {nombre} en x=12.0, y=140.0"
        assert cambios.linea_bitacora(cambios.diferencias(b, a)[0]) == \
            f"(MANUAL) elemento quitado: {nombre} en x=12.0, y=140.0"


def test_linea_bitacora_de_elemento_sin_nombre_movido_o_editado_dice_el_tipo():
    for extra, movido in (({"tipo": "QgsLayoutItemShape", "forma": "rectángulo"}, "rectángulo movido"),
                          ({"tipo": "QgsLayoutItemLabel"}, "etiqueta movida")):
        a, b = _foto(), _foto()
        a["elementos"]["{2c09}"] = {"id": "", "pos": [1.0, 2.0, 3.0, 4.0], "texto": "x", **extra}
        b["elementos"]["{2c09}"] = {"id": "", "pos": [12.0, 140.0, 3.0, 4.0], "texto": "y", **extra}
        assert [cambios.linea_bitacora(d) for d in cambios.diferencias(a, b)] == [
            f"(MANUAL) {movido} a x=12.0, y=140.0",
            f"(MANUAL) texto de {movido.split()[0]} en x=12.0, y=140.0 cambiado a «y»"]


def test_linea_bitacora_de_elemento_con_nombre():
    a, b = _foto(), _foto()
    del b["elementos"]["u3"]
    assert cambios.linea_bitacora(cambios.diferencias(a, b)[0]) == "(MANUAL) elemento quitado: escala"


def _con_tipos_reales():
    f = _foto()
    f["elementos"]["u1"]["tipo"] = "QgsLayoutItemLegend"
    f["elementos"]["u3"]["tipo"] = "QgsLayoutItemScaleBar"
    return f


def test_escala_y_leyenda_que_solo_cambian_de_tamano_no_son_cambios_a_mano():
    # QGIS mide el texto distinto con ventana y sin ella: las dos se dimensionan solas
    a, b = _con_tipos_reales(), _con_tipos_reales()
    b["elementos"]["u3"]["pos"] = [5.0, 190.0, 39.56, 8.0]
    b["elementos"]["u1"]["pos"] = [10.0, 20.0, 50.0, 61.3]
    assert cambios.diferencias(a, b) == []


def test_escala_movida_guarda_solo_el_lugar():
    a, b = _con_tipos_reales(), _con_tipos_reales()
    b["elementos"]["u3"]["pos"] = [20.0, 177.0, 39.56, 8.0]
    difs = cambios.diferencias(a, b)
    assert [(d["tipo"], d["id"]) for d in difs] == [("posicion", "escala")]
    nuevas, _ = cambios.aplicar_diferencias({}, difs)
    assert nuevas["posiciones"]["escala"] == [20.0, 177.0, None, None]
    assert cambios.linea_bitacora(difs[0]) == "(MANUAL) escala movida a x=20.0, y=177.0"
