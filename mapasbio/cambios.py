"""Foto del proyecto QGIS y diferencias entre dos fotos (sin QGIS)."""
from __future__ import annotations

import copy

TOLERANCIA_MM = 0.1
# QGIS les da el tamaño según cómo mida el texto (distinto con ventana y sin ella): de ellas solo cuenta el lugar
AUTO_TAMANO = ("QgsLayoutItemScaleBar", "QgsLayoutItemLegend")
IDS_CONOCIDOS = {"titulo", "mapa", "norte", "escala", "mapa_ubicacion", "leyenda", "src", "fuentes", "autor",
                 "escala_numerica"}


def _conocido(ident: str) -> bool:
    return ident in IDS_CONOCIDOS or ident.startswith("silueta_")


def _igual_pos(a, b) -> bool:
    if len(a) != len(b):
        return False
    return all((x is None) == (y is None) and (x is None or abs(x - y) <= TOLERANCIA_MM) for x, y in zip(a, b))


HUELLAS = ("leyenda", "ubicacion", "cuadricula", "capas_mapa", "capas_ubicacion")  # lo que las opciones no describen


def _numero(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def iguales(a, b) -> bool:
    """a == b, con tolerancia en números y listas de números (extensiones)."""
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and all(map(_numero, a + b)):
        return all(abs(p - q) < 1e-9 for p, q in zip(a, b))
    if _numero(a) and _numero(b):
        return abs(a - b) < 1e-9
    return a == b


def _dif(tipo, clave, antes, ahora, ident="") -> dict:
    return {"tipo": tipo, "clave": clave, "antes": antes, "ahora": ahora, "id": ident}


def diferencias(antes: dict, ahora: dict) -> list[dict]:
    """Cambios entre dos fotos (ver mapasbio.qgis.estado.foto)."""
    out = []
    ca, cb = antes.get("capas", {}), ahora.get("capas", {})
    for ruta in cb.keys() - ca.keys():
        out.append(_dif("capa_nueva", ruta, None, cb[ruta]))
    for ruta in ca.keys() - cb.keys():
        out.append(_dif("capa_quitada", ruta, ca[ruta], None))
    for ruta in ca.keys() & cb.keys():
        for campo, tipo in (("nombre", "nombre_capa"), ("visible", "visible"),
                            ("filtro", "filtro"), ("estilo_hash", "estilo")):
            if ca[ruta].get(campo) != cb[ruta].get(campo):
                out.append(_dif(tipo, ruta, ca[ruta].get(campo), cb[ruta].get(campo)))
    ea, eb = antes.get("elementos", {}), ahora.get("elementos", {})
    for uid in eb.keys() - ea.keys():
        out.append(_dif("elemento_nuevo", uid, None, eb[uid], eb[uid].get("id", "")))
    for uid in ea.keys() - eb.keys():
        out.append(_dif("elemento_quitado", uid, ea[uid], None, ea[uid].get("id", "")))
    for uid in ea.keys() & eb.keys():
        a, b = ea[uid], eb[uid]
        if b.get("tipo") in AUTO_TAMANO:
            if not _igual_pos(a["pos"][:2], b["pos"][:2]):
                out.append({**_dif("posicion", uid, a["pos"], b["pos"][:2] + [None, None], b.get("id", "")),
                            "elemento": b})
        elif not _igual_pos(a["pos"], b["pos"]):
            out.append({**_dif("posicion", uid, a["pos"], b["pos"], b.get("id", "")), "elemento": b})
        if a.get("texto") != b.get("texto"):
            out.append({**_dif("texto", uid, a.get("texto"), b.get("texto"), b.get("id", "")), "elemento": b})
    for clave in ("extension",) + HUELLAS:
        if clave != "extension" and clave not in antes:
            continue  # foto vieja sin esta huella
        xa, xb = antes.get(clave) or None, ahora.get(clave) or None
        if not iguales(xa, xb):
            out.append(_dif(clave, clave, xa, xb))
    if antes.get("puntos_hash") != ahora.get("puntos_hash"):
        out.append(_dif("puntos", "puntos", antes.get("puntos_hash"), ahora.get("puntos_hash")))
    return out


def _indice_capa(capas: list, ruta: str) -> int | None:
    for i, c in enumerate(capas):
        r = c if isinstance(c, str) else c.get("ruta", "")
        r = str(r).replace("\\", "/")
        # una ruta sin "|layername=" vale para el archivo de una sola capa
        if r == ruta or r == ruta.split("|")[0]:
            return i
    return None


def aplicar_diferencias(opciones: dict, difs: list[dict]) -> tuple[dict, list[dict]]:
    """Opciones nuevas (la entrada no se muta) y las diferencias que las opciones no describen."""
    nuevas = copy.deepcopy(opciones)
    pendientes = []
    for d in difs:
        tipo, ident = d["tipo"], d.get("id", "")
        if tipo == "posicion" and _conocido(ident):
            nuevas.setdefault("posiciones", {})[ident] = list(d["ahora"])
        elif tipo == "elemento_quitado" and _conocido(ident):
            quitados = nuevas.setdefault("quitados", [])
            if ident not in quitados:
                quitados.append(ident)
        elif tipo == "texto" and ident == "titulo":
            nuevas["titulo"] = d["ahora"]
        elif tipo == "extension" and d["ahora"] and len(d["ahora"]) == 4:
            nuevas["extension"] = list(d["ahora"])
        elif tipo == "capa_nueva":
            capas = nuevas.setdefault("capas", [])
            if _indice_capa(capas, d["clave"]) is None:  # ya listada (p. ej. de capas.json): no se duplica
                capas.append({"ruta": d["clave"]})
        elif tipo in ("filtro", "nombre_capa", "capa_quitada"):
            capas = nuevas.setdefault("capas", [])
            i = _indice_capa(capas, d["clave"])
            if i is None:  # capa de fondo que las opciones no listan
                pendientes.append(d)
            elif tipo == "capa_quitada":
                del capas[i]
            else:
                entrada = capas[i] if isinstance(capas[i], dict) else {"ruta": capas[i]}
                entrada["filtro" if tipo == "filtro" else "nombre"] = d["ahora"]
                capas[i] = entrada
        else:
            pendientes.append(d)
    return nuevas, pendientes


_TIPOS = {"Shape": "forma", "Label": "etiqueta", "Picture": "imagen", "Polyline": "flecha", "Polygon": "polígono",
          "Map": "mapa", "Legend": "leyenda", "ScaleBar": "escala", "Group": "grupo"}
_FEMENINOS = {"forma", "etiqueta", "imagen", "flecha", "leyenda", "escala", "tabla", "elipse"}


def _tipo_de(e: dict) -> str:
    clase = e.get("tipo", "")
    # las tablas quedan en la composición como marcos (QgsLayoutFrame)
    return e.get("forma") or ("tabla" if clase == "QgsLayoutFrame"
                              else _TIPOS.get(clase.removeprefix("QgsLayoutItem"), "elemento"))


def _en(e: dict) -> str:
    return f"{_tipo_de(e)} en x={e['pos'][0]:.1f}, y={e['pos'][1]:.1f}"


def _elemento(dif: dict) -> str:
    """El id del elemento o, si no tiene, su tipo y posición."""
    return dif["id"] or _en(dif["ahora"] or dif["antes"])


def linea_bitacora(dif: dict) -> str:
    """Línea de bitácora de un cambio hecho a mano en QGIS."""
    nombre = dif.get("id") or dif["clave"]
    tipo, ahora = dif["tipo"], dif["ahora"]
    if tipo == "posicion":
        quien, movido = dif.get("id"), "movida"
        if not quien:
            quien = _tipo_de(dif["elemento"])
            movido = "movida" if quien in _FEMENINOS else "movido"
        texto = f"{quien} {movido} a x={ahora[0]:.1f}, y={ahora[1]:.1f}"
    elif tipo == "texto":
        texto = f"texto de {_elemento({**dif, 'ahora': dif.get('elemento')})} cambiado a «{ahora}»"
    elif tipo == "elemento_nuevo":
        texto = f"elemento nuevo: {_elemento(dif)}"
    elif tipo == "elemento_quitado":
        texto = f"elemento quitado: {_elemento(dif)}"
    elif tipo == "extension":
        texto = "extensión del mapa cambiada"
    elif tipo == "leyenda":
        texto = "leyenda editada a mano"
    elif tipo == "ubicacion":
        texto = "extensión del mapa de ubicación cambiada"
    elif tipo == "cuadricula":
        texto = "intervalo de la cuadrícula cambiado"
    elif tipo in ("capas_mapa", "capas_ubicacion"):
        texto = f"capas del mapa {'mapa' if tipo == 'capas_mapa' else 'mapa_ubicacion'} cambiadas a mano"
    elif tipo == "puntos":
        texto = "puntos editados"
    elif tipo == "capa_nueva":
        texto = f"capa {nombre} agregada"
    elif tipo == "capa_quitada":
        texto = f"capa {nombre} quitada"
    else:  # filtro, nombre_capa, visible, estilo
        texto = f"capa {nombre}: {tipo.replace('_', ' ')} cambiado"
    return f"(MANUAL) {texto}"
