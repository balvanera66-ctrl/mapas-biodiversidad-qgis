"""Coropleta de casos de una enfermedad, con las especies (o el mapa de idoneidad de una) encima.

Solo lee lo que dejó casos.generar (propuesta.json, casos.csv y metodos.md) con la librería estándar: casos.py necesita
rasterio, que el Python de QGIS no trae. Si los datos cambiaron después de casos.generar no se nota aquí: antes de correr
esto, casos.atrasado con el Python normal.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import yaml
from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsFillSymbol,
    QgsGeometry,
    QgsLinePatternFillSymbolLayer,
    QgsLineSymbol,
    QgsRectangle,
    QgsRendererCategory,
    QgsSimpleLineSymbolLayer,
    QgsVectorLayer,
)

from mapasbio.capas_registro import registrar_capa
from mapasbio.mapa_opciones import guardar_opciones, leer_opciones
from mapasbio.proyecto import aprobaciones, cargar_config, escribir_atomico, huella_mapa_casos
from mapasbio.qgis import modelo
from mapasbio.qgis.capas import _a_temporal_y_reemplazar, _abrir, reproyectar
from mapasbio.qgis.estado import leer_foto, sincronizar_cambios
from mapasbio.qgis.mapa import _soltar_archivos, componer_mapa
from mapasbio.qgis.vivo import en_vivo, proyecto_destino
from mapasbio.src import elegir_src

_RAMPA = ("#fee5d9", "#fcae91", "#fb6a4a", "#de2d26", "#a50f15")
# Okabe-Ito sin naranja, bermellón ni rosa, que se pierden sobre la rampa roja
_PUNTOS = ["#0072B2", "#F0E442", "#009E73", "#56B4E9", "#000000"]
_CASOS = "03_capas/vector/casos.gpkg"
_PUNTOS_CSV = "02_depuracion/puntos.csv"
# opciones que salen de la propuesta: mandan cuando cambia la propuesta; si no, se respeta lo editado a mano
_DE_LA_PROPUESTA = ("titulo", "capas", "mostrar_puntos", "puntos", "paleta_puntos",
                    "tamano_punto")


def _revisar(ruta: Path, carpeta: Path) -> tuple[dict, list[dict]]:
    """(propuesta.json, filas de casos.csv); ValueError si no está aprobada o no se ha generado."""
    archivo = carpeta / "propuesta.json"
    if not archivo.exists():
        raise ValueError(f"Falta la propuesta de {carpeta.name}: corre casos.proponer.")
    p = json.loads(archivo.read_text(encoding="utf-8"))
    if p["linea"] not in aprobaciones(ruta):
        raise ValueError(f"Falta que el usuario apruebe. Línea que falta en la bitácora:\n{p['linea']}")
    metodos, tabla = carpeta / "metodos.md", carpeta / "casos.csv"
    if not tabla.exists() or not metodos.exists() or f"\n{p['linea']}\n" not in metodos.read_text(encoding="utf-8"):
        raise ValueError(f"casos.csv de {carpeta.name} no existe o no es de la propuesta aprobada: corre casos.generar.")
    with open(tabla, encoding="utf-8", newline="") as f:
        return p, list(csv.DictReader(f))


def _capa_limites(ruta: Path, d: dict) -> str:
    """"archivo|layername=capa" de los límites; sin layername, la del nivel, como casos._marco."""
    from osgeo import ogr

    if "|layername=" in d["limites"]:
        return d["limites"]
    fuente = ogr.Open(str(ruta / d["limites"]))
    nombres = [fuente.GetLayer(i).GetName() for i in range(fuente.GetLayerCount())] if fuente else []
    posibles = [n for n in nombres if n.lower().endswith("ent" if d["nivel"] == "estado" else "mun")] or nombres
    if len(posibles) != 1:
        raise ValueError(f"límites: no se sabe qué capa de {d['limites']} usar: vuelve a correr casos.proponer con "
                         "|layername=<capa>.")
    return f"{d['limites']}|layername={posibles[0]}"


def _unir(limites, filas: list[dict], src: str, salida: Path) -> Path:
    """GeoPackage con las unidades de casos.csv, en `src`."""
    import processing

    capa = QgsVectorLayer("MultiPolygon?field=clave:string&field=nombre:string&field=casos:integer"
                          "&field=tasa:double&field=clase:string", "casos", "memory")
    capa.setCrs(limites.crs())  # puede no tener código EPSG: no va en la URI
    geometrias = {str(f["CVEGEO"]): QgsGeometry(f.geometry()) for f in limites.getFeatures()}
    faltan = [r["clave"] for r in filas if r["clave"] not in geometrias]
    if faltan:
        raise ValueError(f"Los límites no traen las claves de casos.csv: {', '.join(faltan)}. Vuelve a correr "
                         "casos.proponer.")
    nuevas = []
    for r in filas:
        f = QgsFeature(capa.fields())
        g = geometrias[r["clave"]]
        g.convertToMultiType()
        f.setGeometry(g)
        f.setAttributes([r["clave"], r["nombre"], int(r["casos"]), float(r["tasa"]) if r["tasa"] else None, r["clase"]])
        nuevas.append(f)
    capa.dataProvider().addFeatures(nuevas)
    salida.parent.mkdir(parents=True, exist_ok=True)
    return _a_temporal_y_reemplazar(salida, lambda t: processing.run("native:reprojectlayer", {
        "INPUT": capa, "TARGET_CRS": QgsCoordinateReferenceSystem(src), "OUTPUT": str(t)}))


def _numero(x: float) -> str:
    """4 cifras significativas, como metodos.md, sin notación científica."""
    return f"{float(f'{x:.4g}'):,.10g}".replace(",", " ")


def _etiquetas(cortes: list[float], medida: str) -> list[str]:
    etiquetas, antes = [], 0
    for corte in cortes:
        primero, ultimo = int(antes) + 1, int(corte)
        if medida == "casos" and primero <= ultimo:
            etiquetas.append(str(ultimo) if primero == ultimo else f"{primero}–{ultimo}")
        else:
            etiquetas.append(f"> {_numero(antes)} a {_numero(corte)}")
        antes = corte
    return etiquetas


def _estilo(gpkg: Path, etiquetas: list[str], bordes: bool = False) -> Path:
    """Guarda el .qml por clases; el nombre cambia con las clases, para que componer_mapa vuelva a cargarlo.

    Con `bordes` (sobre el mapa de idoneidad) no hay relleno: el color de la clase va en el borde.
    """
    def relleno(color: str) -> QgsFillSymbol:
        return QgsFillSymbol.createSimple({"color": color, "outline_color": "#555555", "outline_width": "0.15"})

    def borde(color: str, trazo: str = "solid") -> QgsFillSymbol:
        linea = QgsSimpleLineSymbolLayer.create({"line_color": color, "line_width": "0.7", "line_style": trazo})
        linea.setDrawInsidePolygon(True)  # por dentro: el borde del vecino no tapa el color de la unidad
        simbolo = QgsFillSymbol()
        simbolo.changeSymbolLayer(0, linea)
        return simbolo

    if bordes:
        cero, clase, sin_dato = borde("#cccccc"), borde, borde("#777777", "dash")
    else:
        cero, clase, sin_dato = relleno("#ffffff"), relleno, relleno("#bdbdbd")
        rayas = QgsLinePatternFillSymbolLayer()
        rayas.setLineAngle(45)
        rayas.setDistance(1.5)
        rayas.setSubSymbol(QgsLineSymbol.createSimple({"color": "#555555", "width": "0.2"}))
        sin_dato.appendSymbolLayer(rayas)
    categorias = [QgsRendererCategory("0", cero, "0")]
    categorias += [QgsRendererCategory(str(i), clase(_RAMPA[i - 1]), e) for i, e in enumerate(etiquetas, 1)]
    categorias.append(QgsRendererCategory("sin dato", sin_dato, "Sin dato"))
    capa = _abrir(gpkg)[0]
    capa.setRenderer(QgsCategorizedSymbolRenderer("clase", categorias))
    qml = gpkg.with_name(f"casos_{hashlib.sha256(json.dumps([etiquetas, bordes]).encode('utf-8')).hexdigest()[:8]}.qml")
    capa.saveNamedStyle(str(qml))
    return qml


def _puntos(ruta: Path, d: dict, destino: Path) -> list[str]:
    """Escribe los puntos de las especies elegidas (limpio.csv con las correcciones aprobadas) y regresa las que tienen
    alguno, en el orden de la propuesta."""
    from mapasbio.web import _anios, _registros  # con pandas: solo si hay especies

    df = _registros(ruta)
    df = df[df["especie"].isin(d["especies"])]
    if d["solo_periodo"]:
        anios = [_anios([f]) for f in df["fecha"]]
        df = df[[bool(a) and a[0] >= min(d["anios"]) and a[1] <= max(d["anios"]) for a in anios]]
    presentes = [e for e in d["especies"] if (df["especie"] == e).any()]
    if not presentes:
        return []
    archivo = destino / _PUNTOS_CSV
    archivo.parent.mkdir(parents=True, exist_ok=True)
    escribir_atomico(archivo, lambda t: df[["id_registro", "especie", "lat", "lon"]].to_csv(t, index=False,
                                                                                            encoding="utf-8"))
    return presentes


def _fuente_casos(d: dict) -> tuple[str, str]:
    dge = "Términos de Libre Uso de Datos Abiertos de la DGE"
    fuente, licencia = {
        "tabla": ("casos: tabla propia", "según su origen"),
        "anuario": ("casos: SSA/DGE/SINAVE, Anuario de Morbilidad", dge),
        "dengue": ("casos: SSA/DGE/SINAVE, datos abiertos de dengue", dge)}[d["fuente"]]
    if d["medida"] == "tasa":
        fuente += "; población: SGCONAPO (2024)"
    return fuente, licencia


def _extension(capa: Path) -> list[float]:
    e = _abrir(capa)[0].extent()
    e.grow(0.03 * max(e.width(), e.height()))
    return [e.xMinimum(), e.yMinimum(), e.xMaximum(), e.yMaximum()]


def mapa_zoonosis(ruta: Path, carpeta: Path) -> dict:
    """Hace la coropleta de lo que dejó casos.generar en `carpeta`/mapa/, con su proyecto de QGIS; regresa lo que
    regresa componer_mapa.

    Toma el SRC y, si están, el encuadre y el estilo del mapa del proyecto; conserva lo hecho a mano y no toca 05_mapas/,
    07_modelos/ ni limpio.csv. ValueError, sin crear nada, si la propuesta no está aprobada y generada.
    """
    if en_vivo():
        raise ValueError("El mapa de zoonosis se hace fuera de QGIS, con su Python desde la consola: son dos proyectos.")
    ruta, carpeta = Path(ruta), Path(carpeta)
    p, filas = _revisar(ruta, carpeta)
    d = p["decisiones"]
    capa_limites = _capa_limites(ruta, d)
    registro = modelo._capa_registrada(ruta, capa_limites)
    limites = _abrir(ruta / capa_limites)[0]
    del_mapa = leer_opciones(ruta)
    if del_mapa.get("contexto"):
        modelo._capa_registrada(ruta, del_mapa["contexto"])
        _abrir(ruta / del_mapa["contexto"])
    especies = d["especies"]
    del_modelo = modelo._revisar(ruta, especies[0]) if d["encima"] == "modelo" and especies else None
    cfg = cargar_config(ruta)
    bbox = (cfg.get("area") or {}).get("bbox") or []
    # solo lo que usa el mapa: la carpeta puede compartirse
    cfg = {**{k: cfg[k] for k in ("autor", "institucion", "fuentes") if k in cfg},
           "src": cfg.get("src") or elegir_src(bbox if len(bbox) == 4 else p["area"]["bbox"])[0]}
    src, destino = cfg["src"], carpeta / "mapa"
    modelo._revisar_src(destino, src)

    _soltar_archivos()
    # las que se ven en el mapa: solo esas van en el título y en el texto
    dibujadas = especies if del_modelo or not especies else _puntos(ruta, d, destino)
    con_puntos = bool(dibujadas) and not del_modelo
    gpkg = _unir(limites, filas, src, destino / _CASOS)
    qml = _estilo(gpkg, _etiquetas(p["cortes"], d["medida"]), bool(del_modelo))
    anios = f"{d['anios'][0]}–{d['anios'][-1]}" if len(d["anios"]) > 1 else str(d["anios"][0])
    fuente, licencia = _fuente_casos(d)
    registrar_capa(destino, gpkg, src, f"{registro['fuente']}; {fuente}", f"{registro['licencia']}; {licencia}")
    nivel = "Por estado" if d["nivel"] == "estado" else "Por municipio"
    medida = "Tasa por 100 000 hab." if d["medida"] == "tasa" else "Casos"
    capas = [{"ruta": _CASOS, "nombre": f"{medida}, {nivel.lower()}", "estilo": qml.relative_to(destino).as_posix()}]
    if del_modelo:
        origen, m, _ = del_modelo
        raster = reproyectar(origen / "idoneidad.tif", src, destino / "03_capas" / "raster" / "idoneidad.tif")
        modelo._estilo("idoneidad", raster, raster.with_suffix(".qml"))
        registrar_capa(destino, raster, src, *modelo._fuente_idoneidad(m))
        capas.insert(0, {"ruta": "03_capas/raster/idoneidad.tif", "nombre": "Idoneidad climática relativa",
                         "estilo": "03_capas/raster/idoneidad.qml"})  # abajo de los bordes de las unidades
    contexto = modelo._contexto(ruta, destino, src)
    if contexto:
        registrar_capa(destino, contexto[0], src, contexto[1]["fuente"], contexto[1]["licencia"])
        contexto = contexto[0].relative_to(destino).as_posix()
    escribir_atomico(destino / "proyecto.yaml", lambda t: t.write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8"))

    qgz, manuales = destino / "05_mapas" / "mapa.qgz", []
    if qgz.exists():  # antes de leer las opciones: algo pudo cambiar a mano en QGIS
        manuales = sincronizar_cambios(destino, proyecto_destino(qgz))
    opciones, antes = leer_opciones(destino), modelo._leer_calculado(destino)
    primera = not opciones.get("titulo")

    heredadas = modelo._heredadas(ruta, destino)
    titulo = f"Casos de {d['enfermedad']} {nivel.lower()}, {anios}"
    if dibujadas:
        titulo = modelo._dos_renglones(heredadas, titulo, ", ".join(f"<i>{e}</i>" for e in dibujadas))
    if del_modelo:
        titulo = modelo._titulo(titulo, del_modelo[1]["veredicto"] == "débil")
    registros = ""
    if dibujadas:
        registros = ("Idoneidad climática relativa: no es probabilidad de presencia. " if del_modelo else
                     f"Registros: consultados en {', '.join(map(str, cfg.get('fuentes') or [])) or '(sin fuentes)'}. ")
        registros += "La superposición no mide relación entre la especie y los casos."
    calculado = {
        "titulo": titulo,
        "leyenda": del_mapa.get("leyenda"),
        # chicos: con el tamaño de un mapa de especies tapan la coropleta
        "tamano_punto": min(float(del_mapa.get("tamano_punto") or 2.4), 1.2),
        "capas": capas, "mostrar_puntos": con_puntos, "puntos": _PUNTOS_CSV if con_puntos else None,
        "paleta_puntos": _PUNTOS if con_puntos else None, "extension": _extension(gpkg), "contexto": contexto,
        "texto_registros": registros or "Casos: conteos agregados por unidad."}
    if primera:  # lo que ya hubiera es de la sincronización
        base = {**calculado, **heredadas}
        base.update({k: calculado[k] for k in _DE_LA_PROPUESTA})
        opciones = {**base, **opciones}
    else:
        for k, v in calculado.items():
            if k in _DE_LA_PROPUESTA:
                if v != antes.get(k):
                    if k == "capas":  # las que el usuario agregó a mano se quedan
                        nuestras = {c["ruta"] for c in [*v, *(antes.get(k) or [])]}
                        v = v + [c for c in opciones.get(k) or []
                                 if (c if isinstance(c, str) else c["ruta"]) not in nuestras]
                    opciones[k] = v
            elif opciones.get(k) == antes.get(k):  # nadie lo cambió a mano
                opciones[k] = v
    opciones = {k: v for k, v in opciones.items() if v is not None}
    opciones.setdefault("extension", calculado["extension"])
    if del_modelo:  # también si el título se editó a mano
        opciones["titulo"] = modelo._titulo(opciones["titulo"], del_modelo[1]["veredicto"] == "débil")
    escribir_atomico(destino / modelo._CALCULADO, lambda t: t.write_text(
        json.dumps(calculado, ensure_ascii=False), encoding="utf-8"))
    if not primera:
        guardar_opciones(destino, opciones)
    # la primera vez las guarda componer_mapa, solo si el mapa sale: una mala heredada del proyecto no se queda aquí
    r = componer_mapa(destino, opciones if primera else None)
    marco = (leer_foto(destino) or {}).get("extension")
    unidades = _abrir(gpkg)[0].extent()
    if marco and not QgsRectangle(*marco).contains(unidades):
        manuales.append("(MANUAL) revisar a mano: el encuadre del mapa de zoonosis deja fuera parte de las unidades; "
                        "para verlas todas, quita 'extension' (y 'escala_fija', si está) de su opciones_mapa.json")
    faltan = [e for e in especies if e not in dibujadas]
    if faltan:
        manuales.append(f"(MANUAL) revisar a mano: sin registros en el periodo de los casos, no salen en el mapa de "
                        f"zoonosis: {', '.join(faltan)}")
    huella = huella_mapa_casos(carpeta, p["linea"])
    escribir_atomico(destino / "casos.sha256", lambda t: t.write_text(huella, encoding="utf-8"))
    return {**r, "manuales": manuales + r["manuales"]}
