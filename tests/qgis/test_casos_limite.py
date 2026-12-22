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
