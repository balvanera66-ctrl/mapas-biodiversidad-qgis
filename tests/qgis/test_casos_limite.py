"""Casos límite de componer_mapa y la sincronización (revisión final de QGIS en vivo)."""
from __future__ import annotations

import shutil
import sys

import pytest

pytestmark = pytest.mark.qgis
pytest.importorskip("qgis.core")

from qgis.core import QgsLayoutItemLabel, QgsLayoutItemPicture, QgsProject, QgsVectorLayer  # noqa: E402

from mapasbio.mapa_opciones import leer_opciones  # noqa: E402
from mapasbio.qgis import estado, mapa  # noqa: E402
from test_mapa import _editar_opciones, _proyecto  # noqa: E402

OPC = {"titulo": "T", "puntos": "02_depuracion/limpio.csv"}
TIERRA = "03_capas/vector/tierra.geojson"


def _en_vivo(monkeypatch) -> QgsProject:
    import qgis.utils

    abierto = QgsProject()
    monkeypatch.setattr(qgis.utils, "iface", object(), raising=False)
    monkeypatch.setattr(QgsProject, "instance", staticmethod(lambda: abierto))
    return abierto


def _leer(qgz) -> QgsProject:
    p = QgsProject()
    assert p.read(str(qgz))
    return p


def _siluetas(layout) -> list:
    return [i for i in layout.items() if isinstance(i, QgsLayoutItemPicture) and i.id().startswith("silueta")]


def _imagen(raiz, nombre="rana.svg"):
    destino = raiz / "05_mapas" / "siluetas" / nombre
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(mapa._flecha_norte(), destino)
    return f"05_mapas/siluetas/{nombre}"


def _bitacora(raiz) -> str:
    archivo = raiz / "bitacora.md"
    return archivo.read_text(encoding="utf-8") if archivo.exists() else ""


# 1. Falla a medio componer en vivo: el proyecto abierto vuelve a mapa.qgz


def test_falla_a_medias_en_vivo_conserva_las_capas_del_mapa(tmp_path, monkeypatch):
    raiz = _proyecto(tmp_path / "proy")
    abierto = _en_vivo(monkeypatch)
    mapa.componer_mapa(raiz, {**OPC, "capas": [TIERRA]}, exportar=False)
    antes = sorted(c.name() for c in abierto.mapLayers().values())
    _editar_opciones(raiz, capas=[{"ruta": TIERRA, "nombre": "Tierra"}])  # cambian las capas
    original = mapa._escribir_registros

    def rompe(*a, **k):
        raise RuntimeError("gpkg bloqueado")

    monkeypatch.setattr(mapa, "_escribir_registros", rompe)
    with pytest.raises(RuntimeError, match="gpkg bloqueado"):
        mapa.componer_mapa(raiz, exportar=False)
    monkeypatch.setattr(mapa, "_escribir_registros", original)
    assert sorted(c.name() for c in abierto.mapLayers().values()) == antes
    assert abierto.layoutManager().layoutByName("Mapa") is not None
    assert abierto.write(str(raiz / "05_mapas" / "mapa.qgz"))  # save_project del protocolo
    assert estado.sincronizar_cambios(raiz, abierto) == []
    assert leer_opciones(raiz)["capas"] == [{"ruta": TIERRA, "nombre": "Tierra"}]


# 2. Siluetas


def test_silueta_sin_imagen_falla_antes_de_armar(tmp_path, monkeypatch):
    raiz = _proyecto(tmp_path / "proy")
    abierto = _en_vivo(monkeypatch)
    sil = [{"imagen": "05_mapas/siluetas/rana.svg", "credito": "Rana: autor, CC BY"}]
    with pytest.raises(ValueError, match="rana.svg"):
        mapa.componer_mapa(raiz, {**OPC, "siluetas": sil}, exportar=False)
    assert abierto.layoutManager().layoutByName("Mapa") is None
    assert not (raiz / "05_mapas" / "opciones_mapa.json").exists()
    assert not (raiz / estado.APLICADO).exists()
    _imagen(raiz)  # el usuario pone la imagen y vuelve a componer
    mapa.componer_mapa(raiz, {**OPC, "siluetas": sil}, exportar=False)
    assert len(_siluetas(abierto.layoutManager().layoutByName("Mapa"))) == 1


def test_silueta_sin_credito_rechaza(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    with pytest.raises(ValueError, match="crédito"):
        mapa.componer_mapa(raiz, {**OPC, "siluetas": [{"imagen": _imagen(raiz)}]}, exportar=False)


def test_silueta_nueva_en_mapa_existente_se_dibuja(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    _editar_opciones(raiz, siluetas=[{"imagen": _imagen(raiz), "credito": "Rana: autor, CC BY"}])
    res = mapa.componer_mapa(raiz, exportar=False)
    p = _leer(res["qgz"])
    layout = p.layoutManager().layoutByName("Mapa")
    assert len(_siluetas(layout)) == 1 and "Rana: autor" in layout.itemById("fuentes").text()
    res = mapa.componer_mapa(raiz, exportar=False)  # sin cambios: no se repite
    p = _leer(res["qgz"])
    assert len(_siluetas(p.layoutManager().layoutByName("Mapa"))) == 1


# 3. Capa agregada a mano antes del primer mapa


def test_capa_a_mano_antes_del_primer_mapa(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p = QgsProject()
    assert p.write(str(qgz))
    assert estado.sincronizar_cambios(raiz, p) == []
    p.addMapLayer(QgsVectorLayer(str(raiz / TIERRA), "tierra", "ogr"))
    assert p.write(str(qgz))
    assert estado.sincronizar_cambios(raiz, p) == [f"(MANUAL) capa {TIERRA} agregada"]
    mapa.componer_mapa(raiz, {**OPC, "tamano_punto": 1.6}, exportar=False)
    opciones = leer_opciones(raiz)
    assert (opciones["titulo"], opciones["tamano_punto"]) == ("T", 1.6)
    assert [c["ruta"] if isinstance(c, dict) else c for c in opciones["capas"]] == [TIERRA]
    assert len(_leer(qgz).mapLayersByName("tierra")) == 1
    mapa.componer_mapa(raiz, exportar=False)  # el archivo ya manda


# 4. Proyecto de la v1 con un script que retoca la composición


def _script_v1(raiz):
    res = mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    p = _leer(res["qgz"])
    layout = p.layoutManager().layoutByName("Mapa")
    autor = layout.itemById("autor")
    autor.setText(autor.text() + " · NOTA")
    escala = QgsLayoutItemLabel(layout)
    escala.setId("escala_numerica")
    escala.setText("1:1")
    layout.addLayoutItem(escala)
    assert p.write(str(res["qgz"]))


def test_composicion_de_la_v1_se_rehace_con_copia(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    _script_v1(raiz)
    shutil.rmtree(raiz / "05_mapas" / "estado")  # la v1 no dejaba estado ni opciones
    (raiz / "05_mapas" / "opciones_mapa.json").unlink()
    _script_v1(raiz)  # el mismo script de la v1, ya con la v2
    p = _leer(raiz / "05_mapas" / "mapa.qgz")
    layout = p.layoutManager().layoutByName("Mapa")
    assert layout.itemById("autor").text().count("NOTA") == 1
    assert sum(1 for i in layout.items() if isinstance(i, QgsLayoutItemLabel)
               and i.id() == "escala_numerica") == 1
    copia = raiz / "05_mapas" / "estado" / "mapa_v1.qgz"
    p1 = _leer(copia)
    v1 = p1.layoutManager().layoutByName("Mapa")
    assert v1.itemById("escala_numerica") is not None
    assert _bitacora(raiz).count("composición de la v1 rehecha") == 1


# 5. Cambios de opciones en la bitácora


def test_opciones_cambiadas_van_a_la_bitacora(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, {**OPC, "tamano_punto": 2.4}, exportar=False)
    _editar_opciones(raiz, tamano_punto=1.6, capas=[{"ruta": TIERRA, "nombre": "Tierra"}])
    mapa.componer_mapa(raiz, exportar=False)
    assert "opciones del mapa cambiadas: capas, tamano_punto 2.4→1.6" in _bitacora(raiz)
    antes = _bitacora(raiz)
    mapa.componer_mapa(raiz, exportar=False)
    assert "opciones del mapa" not in _bitacora(raiz)[len(antes):]


# 6. Estilo: la columna nueva de un punto aprobado no es un cambio de estilo


def test_sin_estilo_falso_tras_restaurar_con_agregado(tmp_path):
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY

    from mapasbio import correcciones
    from test_estado import _con_ids

    raiz, qp = _con_ids(tmp_path)
    capa = qp.mapLayersByName("Registros")[0]
    assert capa.startEditing()
    f = QgsFeature(capa.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(capa.extent().center())))
    capa.addFeature(f)
    assert capa.commitChanges()
    estado.sincronizar_cambios(raiz, qp)
    correcciones.aprobar(raiz, ["manual-1"], "visto en campo")
    mapa.restaurar_registros(raiz, qp)
    assert not any("estilo" in linea for linea in estado.sincronizar_cambios(raiz, qp))


def test_capa_renombrada_a_mano_sobrevive_al_primer_mapa(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p = QgsProject()
    assert p.write(str(qgz))
    estado.sincronizar_cambios(raiz, p)
    capa = QgsVectorLayer(str(raiz / TIERRA), "tierra", "ogr")
    p.addMapLayer(capa)
    assert p.write(str(qgz))
    estado.sincronizar_cambios(raiz, p)
    capa.setName("Tierra firme")
    assert p.write(str(qgz))
    estado.sincronizar_cambios(raiz, p)
    mapa.componer_mapa(raiz, {**OPC, "capas": [TIERRA]}, exportar=False)
    capas = leer_opciones(raiz)["capas"]
    assert len(capas) == 1 and capas[0]["ruta"] == TIERRA and capas[0]["nombre"] == "Tierra firme"
    assert capas[0]["estilo"].endswith("tierra.qml")
    assert len(_leer(qgz).mapLayersByName("Tierra firme")) == 1


_RETOCA = ('r = componer_mapa(RUTA, opciones)\n'
           'layout = p.layoutManager().layoutByName("Mapa")\n'
           'layout.itemById("autor").setText("x")\n')


def _proyecto_v1(raiz, script: str, nombre: str = "25_mapa.py"):
    (raiz / "scripts").mkdir(parents=True, exist_ok=True)
    (raiz / "scripts" / nombre).write_text(script, encoding="utf-8")
    _script_v1(raiz)
    shutil.rmtree(raiz / "05_mapas" / "estado")
    (raiz / "05_mapas" / "opciones_mapa.json").unlink()


def test_script_v1_que_retoca_se_nombra_y_luego_se_detiene(tmp_path, monkeypatch):
    raiz = _proyecto(tmp_path / "proy")
    _proyecto_v1(raiz, _RETOCA)
    monkeypatch.setattr(sys, "argv", [str(raiz / "scripts" / "25_mapa.py")])  # el script que corre
    res = mapa.componer_mapa(raiz, dict(OPC), exportar=False)  # la primera con la v2: se rehace y avisa
    assert any("reescribe 25_mapa.py" in m for m in res["manuales"])
    assert "reescribe 25_mapa.py" in _bitacora(raiz)
    with pytest.raises(ValueError, match="25_mapa.py"):  # la siguiente apilaría los retoques
        mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    mapa.componer_mapa(raiz, exportar=False)  # con las opciones del archivo sí se puede


def test_script_que_no_retoca_no_cambia_nada(tmp_path, monkeypatch):
    raiz = _proyecto(tmp_path / "proy")
    _proyecto_v1(raiz, 'r = componer_mapa(RUTA, opciones)\nprint(r)\n')
    monkeypatch.setattr(sys, "argv", [str(raiz / "scripts" / "25_mapa.py")])
    res = mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    assert not any("reescribe" in m for m in res["manuales"])
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)


def test_script_viejo_que_retoca_no_bloquea_al_reescrito(tmp_path, monkeypatch):
    raiz = _proyecto(tmp_path / "proy")
    _proyecto_v1(raiz, _RETOCA, "17_mapa.py")  # historia: reemplazado por 29_mapa.py, ya no se corre
    (raiz / "scripts" / "29_mapa.py").write_text("r = componer_mapa(RUTA, opciones)\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [str(raiz / "scripts" / "29_mapa.py")])
    res = mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    assert not any("17_mapa.py" in m for m in res["manuales"])
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)  # no se bloquea
    assert "17_mapa.py" not in _bitacora(raiz)


# Ronda de estabilidad (2026-12-22)


def test_en_vivo_con_cambios_sin_guardar_no_compone_ni_restaura(tmp_path, monkeypatch):
    from qgis.core import QgsLayoutPoint, QgsUnitTypes

    raiz = _proyecto(tmp_path / "proy")
    abierto = _en_vivo(monkeypatch)
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    leyenda = abierto.layoutManager().layoutByName("Mapa").itemById("leyenda")
    leyenda.attemptMove(QgsLayoutPoint(12.0, 140.0, QgsUnitTypes.LayoutMillimeters))
    abierto.setDirty(True)  # el usuario movió la leyenda en QGIS y no guardó
    foto = (raiz / estado.ARCHIVO).read_text(encoding="utf-8")
    with pytest.raises(ValueError, match=r"cambios sin guardar: guárdalo \(save_project\) antes de rehacer el mapa"):
        mapa.componer_mapa(raiz, exportar=False)
    with pytest.raises(ValueError, match=r"cambios sin guardar: guárdalo \(save_project\) antes de rehacer la capa"):
        mapa.restaurar_registros(raiz, abierto)
    assert (raiz / estado.ARCHIVO).read_text(encoding="utf-8") == foto  # nada sincronizado
    assert "leyenda movida" not in _bitacora(raiz)
    pos = abierto.layoutManager().layoutByName("Mapa").itemById("leyenda").positionWithUnits()
    assert (pos.x(), pos.y()) == (12.0, 140.0)  # la edición sin guardar sigue ahí
    assert abierto.write(str(raiz / "05_mapas" / "mapa.qgz"))  # save_project del protocolo
    res = mapa.componer_mapa(raiz, exportar=False)
    assert "(MANUAL) leyenda movida a x=12.0, y=140.0" in res["manuales"]


def test_guardado_fallido_repone_el_qgz_anterior(tmp_path, monkeypatch):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    qgz = raiz / "05_mapas" / "mapa.qgz"
    bueno = qgz.read_bytes()
    _editar_opciones(raiz, titulo="Otro título")

    def trunca(self, *args):
        qgz.write_bytes(bueno[:50])  # se corta a medias
        return False

    monkeypatch.setattr(QgsProject, "write", trunca)
    with pytest.raises(RuntimeError, match="mapa.qgz"):
        mapa.componer_mapa(raiz, exportar=False)
    monkeypatch.undo()
    assert qgz.read_bytes() == bueno
    assert (raiz / "05_mapas" / "estado" / "mapa_anterior.qgz").read_bytes() == bueno
    assert _leer(qgz).layoutManager().layoutByName("Mapa").itemById("titulo").text() == "T"
    res = mapa.componer_mapa(raiz, exportar=False)  # con el guardado sano, sigue como si nada
    assert _leer(res["qgz"]).layoutManager().layoutByName("Mapa").itemById("titulo").text() == "Otro título"


@pytest.mark.parametrize("extra, clave", [
    ({"posiciones": {"leyenda": [30, 40]}}, "leyenda"),
    ({"posiciones": {"leyenda": [30, 40, 50, None]}}, "leyenda"),
    ({"posiciones": {"leyenda": ["30", 40, None, None]}}, "leyenda"),
    ({"posiciones": [[30, 40, None, None]]}, "posiciones"),
    ({"extension": [-90.0, 20.0, -88.0]}, "extension"),
    ({"extension": [-88.0, 20.0, -90.0, 22.0]}, "extension"),
    ({"extension": [-90.0, 22.0, -88.0, 22.0]}, "extension"),
    ({"extension": ["-90", 20.0, -88.0, 22.0]}, "extension"),
])
def test_posiciones_o_extension_mal_formadas_rechaza_sin_tocar_nada(tmp_path, extra, clave):
    raiz = _proyecto(tmp_path / "proy")
    with pytest.raises(ValueError, match=f"'{clave}'"):
        mapa.componer_mapa(raiz, {**OPC, **extra}, exportar=False)
    assert not (raiz / "05_mapas" / "opciones_mapa.json").exists()
    assert not (raiz / "05_mapas" / "mapa.qgz").exists()


def test_posiciones_fuera_de_la_hoja_y_sin_tamano_valen(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, {**OPC, "posiciones": {"leyenda": [-5.5, 40, None, None], "norte": [10, 10, 12, 16]}},
                       exportar=False)


@pytest.mark.parametrize("archivo, contenido", [
    (estado.ARCHIVO, "{ esto no es json"),
    (estado.ARCHIVO, '{"capas": {}}'),
    (estado.ARCHIVO, '{"capas": {}, "elementos": {"{x}": {"id": "leyenda"}}}'),
    (estado.APLICADO, "[1, 2"),
    (estado.APLICADO, '{"opciones": {}}'),
])
def test_foto_o_aplicado_danados_dan_error_claro(tmp_path, archivo, contenido):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    (raiz / archivo).write_text(contenido, encoding="utf-8")
    with pytest.raises(ValueError, match=f"{archivo}.*Bórralo"):
        mapa.componer_mapa(raiz, exportar=False)
    assert (raiz / archivo).read_text(encoding="utf-8") == contenido  # no se toma por ausente ni se pisa


def test_cambio_solo_de_posiciones_no_adopta_la_escala_como_propia(tmp_path):
    import json

    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    archivo = raiz / estado.APLICADO
    aplicado = json.loads(archivo.read_text(encoding="utf-8"))
    aplicado["escrito"]["opc_escala_fija"] = 123.0  # la última escala que escribió el código
    archivo.write_text(json.dumps(aplicado), encoding="utf-8")
    _editar_opciones(raiz, posiciones={"leyenda": [30, 40, None, None]})  # ni escala_fija ni "mapa"
    mapa.componer_mapa(raiz, exportar=False)
    assert json.loads(archivo.read_text(encoding="utf-8"))["escrito"]["opc_escala_fija"] == 123.0


def test_guardado_que_lanza_repone_el_qgz_anterior(tmp_path, monkeypatch):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    qgz = raiz / "05_mapas" / "mapa.qgz"
    bueno = qgz.read_bytes()
    _editar_opciones(raiz, titulo="Otro título")

    def trunca_y_lanza(self, *args):
        qgz.write_bytes(bueno[:50])
        raise OSError("disco lleno")

    monkeypatch.setattr(QgsProject, "write", trunca_y_lanza)
    with pytest.raises(OSError, match="disco lleno"):
        mapa.componer_mapa(raiz, exportar=False)
    monkeypatch.undo()
    assert qgz.read_bytes() == bueno


def test_aplicado_danado_detiene_antes_de_sincronizar(tmp_path):
    from qgis.core import QgsLayoutPoint, QgsUnitTypes

    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p = _leer(qgz)
    p.layoutManager().layoutByName("Mapa").itemById("leyenda").attemptMove(
        QgsLayoutPoint(12.0, 140.0, QgsUnitTypes.LayoutMillimeters))
    assert p.write(str(qgz))  # leyenda movida a mano y guardada
    (raiz / estado.APLICADO).write_text("{ dañado", encoding="utf-8")
    foto, opciones = ((raiz / a).read_text(encoding="utf-8") for a in (estado.ARCHIVO, "05_mapas/opciones_mapa.json"))
    with pytest.raises(ValueError, match="aplicado.json"):
        mapa.componer_mapa(raiz, exportar=False)
    assert (raiz / estado.ARCHIVO).read_text(encoding="utf-8") == foto  # la sincronización no corrió
    assert (raiz / "05_mapas" / "opciones_mapa.json").read_text(encoding="utf-8") == opciones
    assert "leyenda movida" not in _bitacora(raiz)


def test_foto_danada_detiene_restaurar_antes_de_reescribir_registros(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    (raiz / "02_depuracion" / "limpio.csv").write_text(
        "id_registro,especie,lat,lon\n1,Bufo marinus,21.0,-89.0\n2,Ateles geoffroyi,20.8,-88.7\n", encoding="utf-8")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    gpkg = raiz / "05_mapas" / "registros.gpkg"
    antes = gpkg.read_bytes()
    (raiz / estado.ARCHIVO).write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="foto.json"):
        mapa.restaurar_registros(raiz, _leer(raiz / "05_mapas" / "mapa.qgz"))
    assert gpkg.read_bytes() == antes
    assert not (raiz / "02_depuracion" / "correcciones_pendientes.csv").exists()


def test_rehacer_tras_borrar_aplicado_no_dice_v1(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    (raiz / estado.APLICADO).unlink()  # lo que dice el error de aplicado.json dañado
    res = mapa.componer_mapa(raiz, exportar=False)
    linea = next(m for m in res["manuales"] if "rehecha" in m)
    assert "sin estado anterior" in linea and "v1" not in linea.split(";")[0]
    assert "encima de 05_mapas/mapa.qgz" in linea


# Auditoría 2026-12-22, tanda A


def _src(raiz, codigo: str) -> None:
    import yaml

    cfg = yaml.safe_load((raiz / "proyecto.yaml").read_text(encoding="utf-8"))
    cfg["src"] = codigo
    (raiz / "proyecto.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")


def _en_grados(capa) -> list:
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform

    t = QgsCoordinateTransform(capa.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), capa.transformContext())
    return [t.transform(f.geometry().asPoint()) for f in capa.getFeatures()]


def test_cambio_de_src_con_mapa_hecho_da_error_claro_sin_tocar_nada(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    _src(raiz, "EPSG:32616")
    mapa.componer_mapa(raiz, dict(OPC))
    archivos = ("05_mapas/mapa.qgz", estado.APLICADO, "05_mapas/mapa.png", "05_mapas/mapa.pdf",
                "05_mapas/registros.gpkg", "05_mapas/mapa.json")
    antes = {a: (raiz / a).read_bytes() for a in archivos}
    _src(raiz, "EPSG:6372")
    with pytest.raises(ValueError, match=r"pide EPSG:6372.*EPSG:32616.*[Bb]orra la composición"):
        mapa.componer_mapa(raiz)
    assert {a: (raiz / a).read_bytes() for a in archivos} == antes


def test_tras_borrar_la_composicion_el_src_nuevo_deja_los_puntos_en_su_lugar(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    _src(raiz, "EPSG:32616")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    _src(raiz, "EPSG:6372")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p = _leer(qgz)
    p.layoutManager().removeLayout(p.layoutManager().layoutByName("Mapa"))  # lo que pide el error
    assert p.write(str(qgz))
    mapa.componer_mapa(raiz, exportar=False)
    p = _leer(qgz)
    layout = p.layoutManager().layoutByName("Mapa")
    assert layout.itemById("mapa").crs().authid() == "EPSG:6372"
    assert "EPSG:6372" in layout.itemById("src").text()
    registros = p.mapLayersByName("Registros")
    assert len(registros) == 1 and registros[0].crs().authid() == "EPSG:6372"
    assert any(abs(q.x() + 89.0) < 1e-6 and abs(q.y() - 21.0) < 1e-6 for q in _en_grados(registros[0]))


def test_registros_sin_coordenadas_quedan_fuera_del_mapa_y_del_n(tmp_path):
    from qgis.core import QgsFeature, QgsGeometry

    from mapasbio import correcciones

    raiz = _proyecto(tmp_path / "proy")
    limpio = raiz / "02_depuracion" / "limpio.csv"
    limpio.write_text("id_registro,especie,lat,lon\n1,Bufo marinus,21.0,-89.0\n2,Ateles geoffroyi,20.8,-88.7\n"
                      "3,Bufo marinus,,\n4,Bufo marinus,95.0,-89.0\n5,Ateles geoffroyi,NA,-88.0\n", encoding="utf-8")
    original = limpio.read_bytes()
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p = _leer(qgz)
    capa = p.mapLayersByName("Registros")[0]
    assert capa.featureCount() == 2
    assert [c.label() for c in capa.renderer().categories()] == [
        "<i>Ateles geoffroyi</i> (n = 1)", "<i>Bufo marinus</i> (n = 1)"]
    assert "3 registros de 02_depuracion/limpio.csv sin coordenadas válidas" in _bitacora(raiz)
    assert limpio.read_bytes() == original  # siguen en limpio.csv
    capa.startEditing()  # un punto agregado a mano ya no tumba la sincronización
    nuevo = QgsFeature(capa.fields())
    nuevo.setGeometry(QgsGeometry.fromPointXY(capa.extent().center()))
    capa.addFeature(nuevo)
    assert capa.commitChanges()
    assert p.write(str(qgz))
    estado.sincronizar_cambios(raiz, _leer(qgz))
    assert correcciones.leer(raiz, correcciones.PENDIENTES)["accion"].tolist() == ["agregar"]


def test_cambios_en_registros_salta_filas_y_puntos_sin_coordenadas():
    import pandas as pd
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY

    capa = QgsVectorLayer("Point?crs=EPSG:4326&field=id_registro:string&field=especie:string", "Registros", "memory")
    sin_geometria, con_geometria = QgsFeature(capa.fields()), QgsFeature(capa.fields())
    sin_geometria.setAttributes(["3", "Bufo marinus"])  # mapa de antes de la corrección: geometría nula
    con_geometria.setAttributes(["1", "Bufo marinus"])
    con_geometria.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(-89.0, 21.0)))
    capa.dataProvider().addFeatures([sin_geometria, con_geometria])
    esperado = pd.DataFrame({"id_registro": ["1", "3", "4"], "especie": ["Bufo marinus"] * 3,
                             "lat": ["21.0", "", "95"], "lon": ["-89.0", "", "-89"]})
    assert estado.cambios_en_registros(capa, esperado).empty


@pytest.mark.skipif(sys.platform != "win32", reason="bloqueo de archivo de Windows")
def test_pdf_bloqueado_detiene_antes_de_guardar_estado(tmp_path):
    import ctypes

    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC))
    archivos = ("05_mapas/mapa.qgz", estado.APLICADO, "05_mapas/mapa.png", "05_mapas/mapa.json")
    antes = {a: (raiz / a).read_bytes() for a in archivos}
    _editar_opciones(raiz, titulo="Otro título")
    k = ctypes.windll.kernel32
    k.CreateFileW.restype = ctypes.c_void_p
    # como un lector de PDF: abierto solo para leer y sin dejar escribir
    h = k.CreateFileW(str(raiz / "05_mapas" / "mapa.pdf"), 0x80000000, 1, None, 3, 0x80, None)
    try:
        with pytest.raises(ValueError, match=r"mapa\.pdf.*ciérralo"):
            mapa.componer_mapa(raiz)
    finally:
        k.CloseHandle(ctypes.c_void_p(h))
    assert {a: (raiz / a).read_bytes() for a in archivos} == antes
    mapa.componer_mapa(raiz)  # cerrado: sale


def test_exportacion_fallida_no_cambia_png_ni_mapa_json(tmp_path, monkeypatch):
    from qgis.core import QgsLayoutExporter

    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC))
    archivos = ("05_mapas/mapa.png", "05_mapas/mapa.pdf", "05_mapas/mapa.json")
    antes = {a: (raiz / a).read_bytes() for a in archivos}
    _editar_opciones(raiz, titulo="Otro título")
    monkeypatch.setattr(QgsLayoutExporter, "exportToPdf", lambda self, *a: QgsLayoutExporter.FileError)
    with pytest.raises(RuntimeError, match="PDF"):
        mapa.componer_mapa(raiz)
    assert {a: (raiz / a).read_bytes() for a in archivos} == antes
    assert sorted(x.name for x in (raiz / "05_mapas").glob("*tmp*")) == []


# Revisión de la tanda A


def test_item_del_mapa_cambiado_a_mano_no_salta_el_error_de_src(tmp_path):
    from qgis.core import QgsCoordinateReferenceSystem

    raiz = _proyecto(tmp_path / "proy")
    _src(raiz, "EPSG:32616")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p = _leer(qgz)
    p.layoutManager().layoutByName("Mapa").itemById("mapa").setCrs(QgsCoordinateReferenceSystem("EPSG:6372"))
    p.mapLayersByName("Registros")[0].setName("Mis registros")  # renombrada: se busca por id
    assert p.write(str(qgz))
    _src(raiz, "EPSG:6372")
    antes = qgz.read_bytes()
    with pytest.raises(ValueError, match="la capa Registros está en EPSG:32616") as e:
        mapa.componer_mapa(raiz, exportar=False)
    assert "el mapa principal" not in str(e.value) and "O deja 'src'" not in str(e.value)  # mezcla: sin atajo
    assert qgz.read_bytes() == antes
    p = _leer(qgz)  # lo que pide el error: borrar la composición y volver a componer
    p.layoutManager().removeLayout(p.layoutManager().layoutByName("Mapa"))
    assert p.write(str(qgz))
    mapa.componer_mapa(raiz, exportar=False)
    p = _leer(qgz)
    puntos = [c for c in p.mapLayers().values() if c.type() == c.VectorLayer and "registros.gpkg" in c.source()]
    assert len(puntos) == 1 and puntos[0].crs().authid() == "EPSG:6372"  # la renombrada no se queda
    assert any(abs(q.x() + 89.0) < 1e-6 and abs(q.y() - 21.0) < 1e-6 for q in _en_grados(puntos[0]))


def test_linea_de_sin_coordenadas_solo_cuando_cambia(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    limpio = raiz / "02_depuracion" / "limpio.csv"
    limpio.write_text("especie,lat,lon\nBufo marinus,21.0,-89.0\nBufo marinus,,\n", encoding="utf-8")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    _editar_opciones(raiz, tamano_punto=3.0)
    mapa.componer_mapa(raiz, exportar=False)
    assert _bitacora(raiz).count("sin coordenadas válidas") == 1
    limpio.write_text(limpio.read_text(encoding="utf-8") + "Bufo marinus,NA,-89\n", encoding="utf-8")
    mapa.componer_mapa(raiz, exportar=False)
    assert "2 registros de 02_depuracion/limpio.csv sin coordenadas válidas" in _bitacora(raiz)


def test_todas_las_filas_sin_coordenadas_lo_dice(tmp_path):
    raiz = _proyecto(tmp_path / "proy")
    (raiz / "02_depuracion" / "limpio.csv").write_text("especie,lat,lon\nBufo marinus,,\nBufo marinus,95,0\n",
                                                       encoding="utf-8")
    with pytest.raises(ValueError, match="las 2 filas .* no tienen coordenadas válidas"):
        mapa.componer_mapa(raiz, dict(OPC), exportar=False)


def test_png_de_solo_lectura_lo_dice(tmp_path):
    import os
    import stat

    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC))
    png = raiz / "05_mapas" / "mapa.png"
    os.chmod(png, stat.S_IREAD)
    try:
        with pytest.raises(ValueError, match="solo lectura"):
            mapa.componer_mapa(raiz)
    finally:
        os.chmod(png, stat.S_IREAD | stat.S_IWRITE)


def test_mapa_de_ubicacion_en_otro_src_a_mano_se_respeta(tmp_path):
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY

    raiz = _proyecto(tmp_path / "proy")
    _src(raiz, "EPSG:32616")
    mapa.componer_mapa(raiz, {**OPC, "capas": [TIERRA]}, exportar=False)
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p = _leer(qgz)
    p.layoutManager().layoutByName("Mapa").itemById("mapa_ubicacion").setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    assert p.write(str(qgz))
    _editar_opciones(raiz, extension=[180000.0, 2280000.0, 260000.0, 2340000.0])  # cambio de extensión (UTM 16N)
    mapa.componer_mapa(raiz, exportar=False)
    p = _leer(qgz)
    u = p.layoutManager().layoutByName("Mapa").itemById("mapa_ubicacion")
    assert u.crs().authid() == "EPSG:4326"
    a_grados = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:32616"),
                                      QgsCoordinateReferenceSystem("EPSG:4326"), p)
    centro = a_grados.transform(QgsPointXY(220000.0, 2310000.0))
    ext = u.extent()  # en grados: cubre la tierra (-90..-88, 20..22) y la extensión del mapa
    assert ext.contains(centro) and ext.xMinimum() <= -90.0 + 1e-6 and ext.xMaximum() >= -88.0 - 1e-6
    assert ext.yMinimum() <= 20.0 + 1e-6 and ext.yMaximum() >= 22.0 - 1e-6 and ext.width() < 10
    _editar_opciones(raiz, capas=[{"ruta": TIERRA, "nombre": "Tierra"}])  # cambio de capas
    mapa.componer_mapa(raiz, exportar=False)
    p = _leer(qgz)
    assert p.layoutManager().layoutByName("Mapa").itemById("mapa_ubicacion").crs().authid() == "EPSG:4326"


def test_registros_gpkg_de_otro_proyecto_no_se_quita(tmp_path):
    from qgis.core import QgsVectorLayer

    raiz = _proyecto(tmp_path / "proy")
    mapa.componer_mapa(raiz, dict(OPC), exportar=False)
    otro = tmp_path / "otro" / "05_mapas"
    otro.mkdir(parents=True)
    shutil.copy(raiz / "05_mapas" / "registros.gpkg", otro / "registros.gpkg")
    qgz = raiz / "05_mapas" / "mapa.qgz"
    p = _leer(qgz)
    p.addMapLayer(QgsVectorLayer(str(otro / "registros.gpkg"), "De otro proyecto", "ogr"))
    p.layoutManager().removeLayout(p.layoutManager().layoutByName("Mapa"))
    assert p.write(str(qgz))
    mapa.componer_mapa(raiz, exportar=False)
    assert _leer(qgz).mapLayersByName("De otro proyecto")
