import pandas as pd
import pytest

from mapasbio import correcciones as cor
from mapasbio.proyecto import aprobaciones, crear_proyecto


def _limpio():
    return pd.DataFrame({"id_registro": ["1", "2", "3"], "especie": ["Bufo marinus"] * 3,
                         "lat": [21.0, 20.8, 21.2], "lon": [-89.0, -88.7, -89.3], "fuente": ["gbif"] * 3})


def _fila(**k):
    return {**dict.fromkeys(cor.COLUMNAS, ""), **k}


def test_mover():
    limpio = _limpio()
    res = cor.aplicar_correcciones(limpio, pd.DataFrame([_fila(id_registro="2", accion="mover", lat="20.9",
                                                               lon="-88.6")]))
    assert res.loc[res["id_registro"] == "2", ["lat", "lon"]].values.tolist() == [[20.9, -88.6]]
    assert limpio.loc[1, "lat"] == 20.8  # no muta


def test_borrar():
    res = cor.aplicar_correcciones(_limpio(), pd.DataFrame([_fila(id_registro="3", accion="borrar")]))
    assert res["id_registro"].tolist() == ["1", "2"]


def test_agregar_id_manual(tmp_path):
    crear_proyecto(tmp_path, {"especies": ["Bufo marinus"]})
    cor._guardar(tmp_path, cor.MANUALES, pd.DataFrame([_fila(id_registro="manual-4", accion="agregar",
                                                             lat="21", lon="-89", motivo="m", fecha="x")]))
    n = cor.guardar_pendientes(tmp_path, pd.DataFrame([_fila(accion="agregar", lat=21.1, lon=-89.1,
                                                             especie="Bufo marinus")]))
    pend = cor.leer(tmp_path, cor.PENDIENTES)
    assert n == 1 and pend["id_registro"].tolist() == ["manual-5"]
    res = cor.aplicar_correcciones(_limpio(), pend)
    nueva = res.iloc[-1]
    assert (nueva["id_registro"], nueva["fuente"], nueva["lat"], nueva["lon"]) == ("manual-5", "manual", 21.1, -89.1)


def test_id_inexistente_rechaza():
    with pytest.raises(ValueError, match="99"):
        cor.aplicar_correcciones(_limpio(), pd.DataFrame([_fila(id_registro="99", accion="mover", lat="1", lon="1")]))


def _con_pendiente(tmp_path):
    crear_proyecto(tmp_path, {"especies": ["Bufo marinus"]})
    cor.guardar_pendientes(tmp_path, pd.DataFrame([
        _fila(id_registro="2", accion="mover", lat_antes="20.8", lon_antes="-88.7", lat=20.9, lon=-88.6),
        _fila(id_registro="3", accion="borrar", lat_antes="21.2", lon_antes="-89.3")]))
    return tmp_path


def test_aprobar_sin_motivo_rechaza(tmp_path):
    raiz = _con_pendiente(tmp_path)
    with pytest.raises(ValueError, match="motivo"):
        cor.aprobar(raiz, ["2"], "  ")
    assert len(cor.leer(raiz, cor.PENDIENTES)) == 2


def test_aprobar_mueve_y_registra(tmp_path):
    raiz = _con_pendiente(tmp_path)
    assert cor.aprobar(raiz, ["2"], "coordenadas del ejemplar revisadas") == 1
    man = cor.leer(raiz, cor.MANUALES)
    assert man[["id_registro", "accion", "motivo"]].values.tolist() == [
        ["2", "mover", "coordenadas del ejemplar revisadas"]]
    assert man["fecha"].iloc[0]
    assert cor.leer(raiz, cor.PENDIENTES)["id_registro"].tolist() == ["3"]
    assert any(a.startswith("(MANUAL) corrección de registros") for a in aprobaciones(raiz))
    with pytest.raises(ValueError, match="7"):
        cor.aprobar(raiz, ["7"], "x")


def test_rechazar_no_deja_rastro_en_manuales(tmp_path):
    raiz = _con_pendiente(tmp_path)
    assert cor.rechazar(raiz, ["2", "3"]) == 2
    assert cor.leer(raiz, cor.MANUALES).empty and cor.leer(raiz, cor.PENDIENTES).empty
    assert "rechazada" in (raiz / "bitacora.md").read_text(encoding="utf-8")


def test_aprobar_actualiza_lo_esperado_sin_duplicar(tmp_path):
    raiz = _con_pendiente(tmp_path)
    (raiz / "05_mapas" / "estado").mkdir(parents=True)
    _limpio().to_csv(raiz / cor.PUNTOS, index=False)
    cor.aprobar(raiz, ["3"], "duplicado")
    assert cor._leer_csv(raiz / cor.PUNTOS)["id_registro"].tolist() == ["1", "2"]
    cor.guardar_pendientes(raiz, pd.DataFrame([_fila(id_registro="3", accion="borrar")]))  # mismo cambio otra vez
    cor.aprobar(raiz, ["3"], "duplicado")
    assert cor.leer(raiz, cor.MANUALES)["id_registro"].tolist() == ["3"]


def test_rechazada_no_se_vuelve_a_pedir(tmp_path):
    raiz = _con_pendiente(tmp_path)
    cor.rechazar(raiz, ["2"])
    filas = pd.DataFrame([_fila(id_registro="2", accion="mover", lat="20.9", lon="-88.6"),
                          _fila(id_registro="1", accion="mover", lat="21.5", lon="-89.0")])
    assert cor.guardar_pendientes(raiz, filas) == 1
    assert cor.leer(raiz, cor.PENDIENTES)["id_registro"].tolist() == ["1"]


def test_agregado_pendiente_conserva_su_id(tmp_path):
    crear_proyecto(tmp_path, {"especies": ["Bufo marinus"]})
    agregado = _fila(accion="agregar", lat=21.1, lon=-89.1)
    cor.guardar_pendientes(tmp_path, pd.DataFrame([agregado]))
    cor.guardar_pendientes(tmp_path, pd.DataFrame([agregado, _fila(accion="agregar", lat=21.3, lon=-89.0)]))
    assert cor.leer(tmp_path, cor.PENDIENTES)["id_registro"].tolist() == ["manual-1", "manual-2"]
    assert cor.aprobar(tmp_path, ["manual-1"], "visto en campo") == 1


def test_puntos_corregidos_deja_fuera_las_filas_sin_coordenadas_validas(tmp_path):
    (tmp_path / "limpio.csv").write_text("id_registro,especie,lat,lon\n1,A,21.0,-89.0\n2,A,,\n3,A,95,-89\n"
                                         "4,A,NA,-88\n5,A,20.5,-181\n6,A,-90,180\n", encoding="utf-8")
    destino, fuera = cor.puntos_corregidos(tmp_path, "limpio.csv")
    assert fuera == 4
    assert cor._leer_csv(destino)["id_registro"].tolist() == ["1", "6"]
    assert len(cor._leer_csv(tmp_path / "limpio.csv")) == 6  # no se toca


@pytest.mark.parametrize("lat, lon, valida", [
    ("21", "-89", True), ("-90", "180", True), ("", "", False), ("NA", "-88", False), (None, "1", False),
    ("90.1", "0", False), ("0", "-180.5", False), ("nan", "0", False), ("21,5", "-89", False)])
def test_coordenada_valida(lat, lon, valida):
    assert cor.coordenada_valida(lat, lon) is valida


def test_id_repetido_no_corrige_dos_registros():
    # auditoría M4: un id de GBIF igual a uno de iNaturalist; mover o borrar afectaría a los dos
    limpio = pd.concat([_limpio(), pd.DataFrame({"id_registro": ["2"], "especie": ["Bufo marinus"], "lat": [19.0],
                                                 "lon": [-90.0], "fuente": ["iNaturalist"]})], ignore_index=True)
    for accion in ("mover", "borrar"):
        with pytest.raises(ValueError, match="repetido.*2"):
            cor.aplicar_correcciones(limpio, pd.DataFrame([_fila(id_registro="2", accion=accion, lat="1", lon="1")]))
    res = cor.aplicar_correcciones(limpio, pd.DataFrame([_fila(id_registro="3", accion="borrar")]))
    assert len(res) == 3  # los demás registros se corrigen igual


def test_aprobar_escribe_todo_o_nada_y_la_bitacora_primero(tmp_path, monkeypatch):
    # auditoría M5: si un archivo no se puede reemplazar (p. ej. abierto en Excel), no queda una corrección
    # en manuales sin su línea (APROBADO) en la bitácora
    import os
    raiz = _con_pendiente(tmp_path)
    reemplazar = os.replace

    def falla_pendientes(origen, destino):
        if str(destino).endswith("correcciones_pendientes.csv"):
            raise PermissionError("abierto en Excel")
        reemplazar(origen, destino)

    monkeypatch.setattr(os, "replace", falla_pendientes)
    with pytest.raises(PermissionError):
        cor.aprobar(raiz, ["2"], "revisado")
    if not cor.leer(raiz, cor.MANUALES).empty:
        assert any(a.startswith("(MANUAL) corrección de registros: mover 2") for a in aprobaciones(raiz))
    assert not list((raiz / "02_depuracion").glob("*.tmp"))



def test_aprobar_que_no_se_pudo_guardar_lo_anota(tmp_path, monkeypatch):
    # revisión de la tanda C: la línea (APROBADO) ya estaba escrita y el reemplazo falló
    import os
    raiz = _con_pendiente(tmp_path)
    reemplazar = os.replace

    def falla(origen, destino):
        if str(destino).endswith("correcciones_pendientes.csv"):
            raise PermissionError("abierto en Excel")
        reemplazar(origen, destino)

    monkeypatch.setattr(os, "replace", falla)
    with pytest.raises(PermissionError):
        cor.aprobar(raiz, ["2"], "revisado")
    texto = (raiz / "bitacora.md").read_text(encoding="utf-8")
    assert "no se pudo guardar completa" in texto and "abierto en Excel" in texto
    assert texto.index("(APROBADO) (MANUAL) corrección de registros") < texto.index("no se pudo guardar")
