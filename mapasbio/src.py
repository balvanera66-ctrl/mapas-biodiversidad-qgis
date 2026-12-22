"""Elección del sistema de referencia de coordenadas (SRC) según el área de estudio."""
from __future__ import annotations

import math

MEXICO = (-118.6, 14.3, -86.5, 32.8)


def _zona_utm(lon: float) -> int:
    return min(int(math.floor((lon + 180) / 6)) + 1, 60)


def elegir_src(bbox: list[float]) -> tuple[str, str]:
    """bbox = [oeste, sur, este, norte] en grados (EPSG:4326). Devuelve (código EPSG, razón)."""
    oeste, sur, este, norte = bbox
    zona = _zona_utm(oeste)
    if zona == _zona_utm(este) and este - oeste < 6:
        if sur >= 0:
            return f"EPSG:326{zona:02d}", f"El área cabe en la zona UTM {zona} norte (WGS84)."
        if norte <= 0:
            return f"EPSG:327{zona:02d}", f"El área cabe en la zona UTM {zona} sur (WGS84)."
    m_oeste, m_sur, m_este, m_norte = MEXICO
    if oeste >= m_oeste and sur >= m_sur and este <= m_este and norte <= m_norte:
        # la prueba es un rectángulo: también entran Belice, Guatemala o el sur de Texas
        return "EPSG:6372", ("El área cabe en el rectángulo que contiene a México y no en una sola zona UTM: "
                             "se usa la cónica conforme de Lambert de México (ITRF2008); si el área es de "
                             "otro país, confirma el SRC.")
    return "EPSG:4326", ("El área sale del rectángulo que contiene a México y no cabe en una sola zona UTM: se propone "
                         "WGS84 geográfico (EPSG:4326); confirma o indica el SRC que prefieras.")
