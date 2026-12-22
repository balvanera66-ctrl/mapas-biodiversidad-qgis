"""Ejemplo de punta a punta (fases sin QGIS) con red falsa."""
from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd

from mapasbio.depuracion import aplicar_exclusiones, guardar_depuracion, marcar_registros
from mapasbio.descarga import descargar_gbif, descargar_inaturalist, guardar_crudo
from mapasbio.proyecto import aprobaciones, crear_proyecto, registrar
from mapasbio.revision import revisar_proyecto
from mapasbio.taxonomia import guardar_tabla, resolver_nombres

EJEMPLO = Path(__file__).resolve().parent.parent / "ejemplos" / "rhinella-marina-yucatan"


class _Resp:
    def __init__(self, datos):
        self._d = datos

    def raise_for_status(self):
        pass

    def json(self):
        return self._d


def _gbif_registro(i, lat, lon, fecha):
    return {"gbifID": str(1000 + i), "species": "Rhinella marina", "decimalLatitude": lat,
            "decimalLongitude": lon, "eventDate": fecha, "institutionCode": "UNAM",
            "coordinateUncertaintyInMeters": 30.0}


_GBIF = [_gbif_registro(i, 20.1234 + i * 0.0137, -89.4567 + i * 0.0211, f"2019-0{1 + i % 9}-1{i % 9}")
         for i in range(10)]
_GBIF.append(dict(_GBIF[3], gbifID="2001"))               # duplicado de _GBIF[3]
_GBIF.append(_gbif_registro(12, 0.0, 0.0, "2020-05-05"))  # coordenada 0,0
_INAT = [{"id": 500 + i, "taxon": {"name": "Rhinella marina"}, "observed_on": f"2021-03-0{i + 1}",
          "geojson": {"coordinates": [-88.1234 - i * 0.0173, 19.4321 + i * 0.0191]},
          "positional_accuracy": 15} for i in range(3)]


def _obtener(url, params=None, **kw):
    if url.endswith("/species/match"):
        assert params["scientificName"] == "Bufo marinus"
        return _Resp({"diagnostics": {"matchType": "EXACT", "confidence": 98},
                      "usage": {"key": "NP9Y", "canonicalName": "Bufo marinus", "status": "SYNONYM"},
                      "acceptedUsage": {"key": "4S7NY", "canonicalName": "Rhinella marina",
                                        "authorship": "(Linnaeus, 1758)"},
                      "classification": [{"key": "4S7NY", "name": "Rhinella marina", "rank": "SPECIES"}]})
    if "gbif" in url:
        assert params["scientificName"] == "Rhinella marina"
        return _Resp({"results": _GBIF, "endOfRecords": True, "count": len(_GBIF)})
    return _Resp({"results": _INAT})


def _estado(carpeta: Path) -> dict:
    return {p.name: p.read_bytes() for p in carpeta.iterdir()}


def test_ejemplo_fases_puras(tmp_path):
    ruta = tmp_path / "proyecto"
    ruta.mkdir()
    shutil.copy(EJEMPLO / "proyecto.yaml", ruta / "proyecto.yaml")
    crear_proyecto(ruta, {})
    assert "Bufo marinus" in (ruta / "proyecto.yaml").read_text(encoding="utf-8")
    antes = _estado(ruta / "00_originales")

    # Fase 1: taxonomía y aprobación de sinónimo (Aprobación 2)
    filas = resolver_nombres(["Bufo marinus"], obtener=_obtener)
    guardar_tabla(filas, ruta)
    registrar(ruta, "nombre: Bufo marinus → Rhinella marina (Catalogue of Life eXtended Release)", aprobado=True)
    assert "nombre: Bufo marinus → Rhinella marina (Catalogue of Life eXtended Release)" in aprobaciones(ruta)
    nombres = pd.read_csv(ruta / "01_taxonomia" / "nombres.csv", encoding="utf-8")
    assert nombres.loc[0, "estado"] == "SINONIMO" and nombres.loc[0, "nombre_aceptado"] == "Rhinella marina"

    # Fase 2: descarga, marcado y exclusiones aprobadas (Aprobación 3)
    bbox = [-92.5, 17.8, -86.7, 21.7]
    gbif = descargar_gbif("Rhinella marina", bbox, obtener=_obtener)
    inat = descargar_inaturalist("Rhinella marina", bbox, obtener=_obtener)
    nuevos = {guardar_crudo(gbif, ruta, "GBIF").name, guardar_crudo(inat, ruta, "iNaturalist").name}
    marcado = marcar_registros(pd.concat([gbif, inat], ignore_index=True))
    for m in ("duplicado", "coord_cero"):
        registrar(ruta, f"exclusión: {m}", aprobado=True)
    limpio = aplicar_exclusiones(marcado, ["duplicado", "coord_cero"])
    guardar_depuracion(marcado, limpio, ["duplicado", "coord_cero"], ruta)

    lim = pd.read_csv(ruta / "02_depuracion" / "limpio.csv", encoding="utf-8")
    assert len(lim) == len(marcado) - 2
    assert "2001" not in set(lim["id_registro"].astype(str))
    assert not ((lim["lat"] == 0) & (lim["lon"] == 0)).any()

    # originales intactos salvo los crudos nuevos
    despues = _estado(ruta / "00_originales")
    assert set(despues) - set(antes) == nuevos
    assert all(despues[k] == v for k, v in antes.items())

    # Revisión: sin mapa solo quedan ALTA relacionadas con el mapa
    altas = [p for p in revisar_proyecto(ruta) if p["gravedad"] == "ALTA"]
    assert altas and {p["tema"] for p in altas} == {"Mapa"}
