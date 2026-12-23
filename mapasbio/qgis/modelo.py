"""Mapas para artículo del modelo de distribución: idoneidad climática y zonas para muestrear, sin puntos."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import yaml
from qgis.core import (
    QgsColorRampShader,
    QgsCoordinateReferenceSystem,
    QgsFillSymbol,
    QgsGradientColorRamp,
    QgsGradientStop,
    QgsPalettedRasterRenderer,
    QgsRasterShader,
    QgsRectangle,
    QgsSimpleFillSymbolLayer,
    QgsSingleBandPseudoColorRenderer,
    QgsSingleSymbolRenderer,
)
from qgis.PyQt.QtGui import QColor

from mapasbio.capas_registro import registrar_capa
from mapasbio.mapa_opciones import guardar_opciones, leer_opciones
from mapasbio.mapa_textos import leer_capas
from mapasbio.proyecto import aprobaciones, cargar_config, escribir_atomico
from mapasbio.qgis.capas import _abrir, reproyectar
from mapasbio.qgis.estado import leer_aplicado, leer_foto, sincronizar_cambios
from mapasbio.qgis.mapa import _mismo_src, _soltar_archivos, componer_mapa
from mapasbio.qgis.vivo import en_vivo, proyecto_destino
from mapasbio.src import elegir_src

_MAPAS = {"idoneidad": ("idoneidad.tif", "Idoneidad climática relativa"),
          "muestreo": ("zonas_muestreo.tif", "Zonas para muestrear")}
# opciones del mapa del proyecto que valen sin puntos; las demás hablan de los registros o de sus capas de fondo
_ESTILO = ("tamano", "dpi", "hemisferios", "extension", "titulo_formato", "marco_mapa", "escala_fija", "barra_escala",
           "escala_numerica", "norte_imagen", "leyenda", "posiciones", "quitados")
_VIRIDIS = ("#440154", "#482475", "#414487", "#355f8d", "#2a788e", "#21918c", "#22a884", "#44bf70", "#7ad151", "#bddf26",
            "#fde725")
_DEBIL = " (modelo débil)"
_CALCULADO = "05_mapas/estado/calculado.json"  # lo que puso el código en las opciones: si sigue igual, se recalcula


def _capa_registrada(ruta: Path, capa: str) -> dict:
    archivo = str(capa).split("|")[0].replace("\\", "/")
    registro = next((c for c in leer_capas(ruta) if str(c["ruta"]).split("|")[0] == archivo), None)
    if registro is None:
        raise ValueError(f"{archivo} no está en 03_capas/capas.json: regístrala con registrar_capa para que el mapa diga su "
                         "fuente y su licencia.")
    return registro


def _revisar(ruta: Path, especie: str) -> tuple[Path, dict, str]:
    """(carpeta del modelo, modelo.json, su SHA-256); ValueError si no se deben hacer los mapas."""
    if en_vivo():
        raise ValueError("Los mapas del modelo se hacen fuera de QGIS, con su Python desde la consola: son dos proyectos.")
    hallados = []
    for archivo in sorted((ruta / "07_modelos").glob("*/modelo.json")):
        datos = archivo.read_bytes()
        m = json.loads(datos.decode("utf-8"))
        if m["especie"] == especie:
            hallados.append((archivo.parent, m, hashlib.sha256(datos).hexdigest()))
    if len(hallados) != 1:
        raise ValueError(f"Falta el modelo de {especie}: corre modelo.ajustar." if not hallados else
                         f"Hay más de un modelo de {especie}: {', '.join(h[0].name for h in hallados)}. Deja solo uno en "
                         "07_modelos/.")
    m, aprobadas = hallados[0][1], aprobaciones(ruta)
    if m["veredicto"] not in ("útil", "débil"):
        raise ValueError(f"El veredicto del modelo de {especie} es «{m['veredicto']}»: no se hacen mapas.")
    if m["linea"] not in aprobadas:
        raise ValueError(f"El modelo de {especie} no está aprobado. Línea que falta en la bitácora:\n{m['linea']}")
    publicar = f"modelo: el mapa de {especie} se publica (NOM-059)"
    if m["nom059"] and publicar not in aprobadas:
        raise ValueError(f"{especie} está en la NOM-059 ({m['nom059']}) y el mapa puede guiar a quien colecta: pregunta al "
                         f"usuario si se publica. Línea que falta en la bitácora:\n{publicar}")
    return hallados[0]


def _estilo(cual: str, capa: Path, qml: Path) -> None:
    capa = _abrir(capa)[0]
    if cual == "idoneidad":
        rampa = QgsGradientColorRamp(QColor(_VIRIDIS[0]), QColor(_VIRIDIS[-1]), False,
                                     [QgsGradientStop(i / 10, QColor(c)) for i, c in enumerate(_VIRIDIS[1:-1], 1)])
        funcion = QgsColorRampShader(0, 1, rampa, QgsColorRampShader.Interpolated)
        funcion.classifyColorRamp(len(_VIRIDIS))
        sombreado = QgsRasterShader()
        sombreado.setRasterShaderFunction(funcion)
        pintar = QgsSingleBandPseudoColorRenderer(capa.dataProvider(), 1, sombreado)
        pintar.setClassificationMin(0)
        pintar.setClassificationMax(1)
    elif cual == "muestreo":  # solo el valor 1: lo que no está en las clases queda transparente
        pintar = QgsPalettedRasterRenderer(capa.dataProvider(), 1, [QgsPalettedRasterRenderer.Class(
            1, QColor("#D55E00"), "Idóneo y sin registros del grupo en GBIF")])
    else:
        simbolo = QgsFillSymbol.createSimple({"style": "no", "outline_color": "#222222", "outline_width": "0.2"})
        if cual == "limites_idoneidad":  # con centro blanco: así se ve sobre el morado, sobre el amarillo y sobre el papel
            simbolo.symbolLayer(0).setStrokeWidth(0.35)
            simbolo.appendSymbolLayer(QgsSimpleFillSymbolLayer.create(
                {"style": "no", "outline_color": "#ffffff", "outline_width": "0.12"}))
        pintar = QgsSingleSymbolRenderer(simbolo)
    capa.setRenderer(pintar)
    capa.saveNamedStyle(str(qml))


def _titulo(texto: str, debil: bool) -> str:
    """El título, también si se editó a mano, siempre dice si el modelo es débil."""
    texto = texto.replace(_DEBIL, "")
    if not debil or "modelo débil" in texto:
        return texto
    cierre = "</span>" if texto.endswith("</span>") else ""
    return texto[:len(texto) - len(cierre)] + _DEBIL + cierre


def _leer_calculado(destino: Path) -> dict:
    archivo = destino / _CALCULADO
    return json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else {}


def _calcular(cfg: dict, raster: Path, contexto: str | None) -> dict:
    e = _abrir(raster)[0].extent()
    e.grow(0.03 * max(e.width(), e.height()))
    fuentes = ", ".join(str(f) for f in cfg.get("fuentes") or []) or "(sin fuentes)"
    return {"extension": [e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()], "contexto": contexto,
            "texto_registros": f"Registros: consultados en {fuentes}. No es probabilidad de presencia."}


def _deja_fuera(destino: Path, raster: Path) -> bool:
    """El encuadre corta celdas con datos (las esquinas vacías que deja la reproyección no cuentan)."""
    import numpy as np
    from osgeo import gdal

    d = gdal.Open(str(raster))
    a, nodata, (x, dx, _, y, _, dy) = d.ReadAsArray(), d.GetRasterBand(1).GetNoDataValue(), d.GetGeoTransform()
    filas, columnas = np.nonzero(~np.isnan(a) & (a != nodata))
    marco = (leer_foto(destino) or {}).get("extension")
    return bool(marco and filas.size) and not QgsRectangle(*marco).contains(QgsRectangle(
        x + dx * int(columnas.min()), y + dy * (int(filas.max()) + 1), x + dx * (int(columnas.max()) + 1),
        y + dy * int(filas.min())))


def _heredadas(ruta: Path, destino: Path) -> dict:
    """Las opciones del mapa del proyecto que valen en un mapa derivado (sin sus capas ni sus textos)."""
    del_mapa = leer_opciones(ruta)
    o = {k: del_mapa[k] for k in _ESTILO if del_mapa.get(k) is not None}
    if "extension" not in o:  # escala y barra eran para el encuadre de los puntos
        for k in ("escala_fija", "escala_numerica", "barra_escala"):
            o.pop(k, None)
    if o.get("escala_numerica"):
        o["autor_extra"] = f"Escala válida al imprimir en {o.get('tamano', 'A4')} al 100 %"
    o["quitados"] = [i for i in o.get("quitados", []) if i not in ("titulo", "leyenda", "fuentes")]
    imagen = ruta / o["norte_imagen"] if o.get("norte_imagen") else None
    if imagen is not None and imagen.is_file():
        copia = destino / "05_mapas" / f"norte{imagen.suffix}"
        copia.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(imagen, copia)
        o["norte_imagen"] = copia.relative_to(destino).as_posix()
    return o


def _dos_renglones(o: dict, arriba: str, abajo: str) -> str:
    """El título de dos renglones; ajusta en `o` el formato para que quepan."""
    # dos renglones en el alto del título (mm): el segundo, a 0.55 del primero
    alto = (o.get("posiciones") or {}).get("titulo", [0, 0, 0, None])[3] or 12
    formato = o.get("titulo_formato") or {}
    tamano = min(formato.get("tamano", 18), int(alto / 0.66))
    o["titulo_formato"] = {**formato, "tamano": tamano}
    return f'{arriba}\n<span style="font-size:{round(tamano * 0.55)}pt">{abajo}</span>'


def _opciones(ruta: Path, destino: Path, especie: str, texto: str, raster: Path, calculado: dict) -> dict:
    """Las del mapa del proyecto que valen aquí, con las capas y los textos del modelo."""
    o = _heredadas(ruta, destino)
    titulo = _dos_renglones(o, f"<i>{especie}</i>", texto)
    capas = [{"ruta": f"03_capas/raster/{raster.name}", "nombre": texto, "estilo": f"03_capas/raster/{raster.stem}.qml"},
             {"ruta": "03_capas/vector/limites.gpkg", "nombre": "Límites", "estilo": "03_capas/vector/limites.qml"}]
    return {**{k: v for k, v in calculado.items() if v}, **o, "mostrar_puntos": False, "capas": capas,
            "titulo": titulo}


def _contexto(ruta: Path, destino: Path, src: str) -> tuple[Path, dict] | None:
    """(copia en `destino` del mapa de contexto del proyecto, su registro), si tiene."""
    contexto = leer_opciones(ruta).get("contexto")
    if not contexto:
        return None
    capa, tipo = _abrir(ruta / contexto)
    nombre = f"contexto_{Path(contexto.split('|')[0]).stem}{'.gpkg' if tipo == 'vector' else '.tif'}"
    copia = reproyectar(ruta / contexto, src, destino / "03_capas" / "vector" / nombre)
    capa.saveNamedStyle(str(copia.with_suffix(".qml")))  # junto a la capa: QGIS lo aplica al abrirla
    return copia, _capa_registrada(ruta, contexto)


def _fuente_idoneidad(m: dict) -> tuple[str, str]:
    """(fuente, licencia) del mapa de idoneidad de modelo.json."""
    return ("CHELSA-bioclim 2.1, 1981-2010 (Brun et al. 2022, https://doi.org/10.16904/envidat.332) y registros de "
            f"{m['grupo']['nombre']} en GBIF, {m['fecha_grupo']}", "clima: CC0 1.0; GBIF: la de cada conjunto de datos")


def _mapa(ruta: Path, origen: Path, m: dict, cual: str, cfg: dict) -> dict:
    _soltar_archivos()  # los de una llamada anterior en este proceso
    archivo, texto = _MAPAS[cual]
    destino, src = origen / f"mapa_{cual}", cfg["src"]
    raster = reproyectar(origen / archivo, src, destino / "03_capas" / "raster" / archivo)
    limites = reproyectar(ruta / m["tierra"], src, destino / "03_capas" / "vector" / "limites.gpkg")
    _estilo(cual, raster, raster.with_suffix(".qml"))
    _estilo(f"limites_{cual}", limites, limites.with_suffix(".qml"))
    registrar_capa(destino, raster, src, *_fuente_idoneidad(m))
    capas = [(limites, _capa_registrada(ruta, m["tierra"]))]
    contexto = _contexto(ruta, destino, src)
    if contexto:
        capas.append(contexto)
        contexto = contexto[0].relative_to(destino).as_posix()
    for capa, registro in capas:
        registrar_capa(destino, capa, src, registro["fuente"], registro["licencia"])
    escribir_atomico(destino / "proyecto.yaml", lambda t: t.write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8"))

    qgz, manuales = destino / "05_mapas" / "mapa.qgz", []
    if qgz.exists():  # antes de leer las opciones: el título pudo cambiar a mano en QGIS
        manuales = sincronizar_cambios(destino, proyecto_destino(qgz))
    opciones, antes, calculado = leer_opciones(destino), _leer_calculado(destino), _calcular(cfg, raster, contexto)
    primera = not opciones.get("titulo")
    if primera:
        opciones = {**_opciones(ruta, destino, m["especie"], texto, raster, calculado), **opciones}
    else:
        for k in antes:
            if opciones.get(k) == antes[k]:  # nadie lo cambió a mano
                opciones[k] = calculado[k]
    opciones = {k: v for k, v in opciones.items() if v is not None}
    opciones.setdefault("extension", calculado["extension"])
    opciones["titulo"] = _titulo(opciones["titulo"], m["veredicto"] == "débil")
    escribir_atomico(destino / _CALCULADO, lambda t: t.write_text(
        json.dumps(calculado, ensure_ascii=False), encoding="utf-8"))
    if not primera:
        guardar_opciones(destino, opciones)
    # la primera vez las guarda componer_mapa, solo si el mapa sale: una mala heredada del proyecto no se queda aquí
    r = componer_mapa(destino, opciones if primera else None)
    if _deja_fuera(destino, raster):
        manuales.append(f"(MANUAL) revisar a mano: el encuadre del mapa de {cual} deja fuera parte del modelo; para verlo "
                        "completo, quita 'extension' (y 'escala_fija', si está) de su opciones_mapa.json")
    return {**r, "manuales": manuales + r["manuales"]}


def _revisar_src(destino: Path, src: str) -> None:
    """ValueError si el mapa ya está hecho en otro SRC, antes de reproyectar o escribir nada."""
    qgz, aplicado = destino / "05_mapas" / "mapa.qgz", leer_aplicado(destino)
    if qgz.exists() and aplicado:
        qp = proyecto_destino(qgz)
        layout = qp.layoutManager().layoutByName("Mapa")
        if layout is not None:
            o, calculado = leer_opciones(destino), _leer_calculado(destino)
            _mismo_src(layout, qp, QgsCoordinateReferenceSystem(src),
                       {} if o.get("extension") == calculado.get("extension") else o, aplicado)


def mapas_modelo(ruta: Path, especie: str) -> dict[str, dict]:
    """Hace el mapa de idoneidad y el de zonas para muestrear en 07_modelos/<especie>/mapa_<cual>/, cada uno con su
    proyecto de QGIS; da {"idoneidad": ..., "muestreo": ...} con lo que regresa componer_mapa.

    La primera vez toman el estilo del mapa del proyecto (05_mapas/opciones_mapa.json, si existe); después manda el
    opciones_mapa.json de cada uno y se conserva lo hecho a mano; la extensión del ráster, la línea de los registros y
    el mapa de contexto se recalculan mientras nadie los cambie. No lee ni copia registros y no toca 05_mapas/ del
    proyecto. ValueError, sin crear nada, si el modelo no está aprobado o no sirve, o si la especie está en la NOM-059
    y falta aprobar que se publique.
    """
    ruta, especie = Path(ruta), " ".join(especie.split())
    origen, m, huella = _revisar(ruta, especie)
    for capa in (m["tierra"], leer_opciones(ruta).get("contexto")):
        if capa:
            _capa_registrada(ruta, capa)
            _abrir(ruta / capa)
    cfg = cargar_config(ruta)
    bbox = (cfg.get("area") or {}).get("bbox") or []  # el mismo orden que el mapa del proyecto
    # solo lo que usa el mapa: la carpeta puede compartirse
    cfg = {**{k: cfg[k] for k in ("autor", "institucion", "fuentes") if k in cfg},
           "src": cfg.get("src") or elegir_src(bbox if len(bbox) == 4 else m["area"]["bbox"])[0]}
    for cual in _MAPAS:
        _revisar_src(origen / f"mapa_{cual}", cfg["src"])
    mapas = {}
    for cual in _MAPAS:
        mapas[cual] = _mapa(ruta, origen, m, cual, cfg)
        # al final: si algo falla, la huella no coincide y se sabe que el mapa está atrasado
        escribir_atomico(origen / f"mapa_{cual}" / "modelo.sha256", lambda t: t.write_text(huella, encoding="utf-8"))
    return mapas
