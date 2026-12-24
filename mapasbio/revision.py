"""Revisor de calidad de un proyecto terminado y redacción del párrafo de métodos (sin QGIS)."""
from __future__ import annotations

import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Optional

try:
    from typing import TypedDict
except ImportError:  # pragma: no cover
    from typing_extensions import TypedDict

import pandas as pd
import yaml

from mapasbio.correcciones import aplicar_correcciones, coordenada_valida
from mapasbio.depuracion import MOTIVOS_EXCLUIBLES
from mapasbio.mapa_opciones import ARCHIVO as OPCIONES_MAPA
from mapasbio.mapa_textos import es_original
from mapasbio.nom059 import consultar, mayor_riesgo, nombres_por_especie
from mapasbio.proyecto import aprobaciones, cargar_config, clave_fuente, huella_mapa_casos
from mapasbio.src import MEXICO, elegir_src
from mapasbio.taxonomia import nombres_aprobados

Problema = TypedDict("Problema", {"gravedad": str, "tema": str, "detalle": str})

_ORDEN = ["ALTA", "MEDIA", "BAJA"]
FRASE_IA = ("El procesamiento y la cartografía se apoyaron en Claude (Anthropic) mediante el plugin "
            "mapas-biodiversidad-qgis; todas las decisiones fueron revisadas y aprobadas por los autores.")
FRASE_ALTERNA = ("El procesamiento y la cartografía se apoyaron en Claude (Anthropic) mediante el plugin "
                 "mapas-biodiversidad-qgis; las decisiones de los autores constan en la bitácora del proyecto.")
# lo que usan esta revisión y mapasbio.qgis.modelo
_CAMPOS_MODELO = {"especie": str, "linea": str, "veredicto": str, "comercial": bool, "nom059": (str, type(None)),
                  "tierra": str, "fecha_grupo": str, "area": dict, "grupo": dict}
_ORIGINAL = re.compile(r"^(.+?)_(\d{4}-\d{2}-\d{2})(?:_\d+)?\.csv$")


def _json(ruta: Path, tipo):
    """(datos, error): error None si el archivo falta (se omite) o se lee bien; texto si existe pero no sirve."""
    if not ruta.exists():
        return None, None
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as e:
        return None, f"{ruta.name} no se puede leer ({type(e).__name__})."
    if not isinstance(datos, tipo):
        return None, f"{ruta.name} tiene un formato inesperado."
    return datos, None


def _config(ruta: Path):
    try:
        c = cargar_config(ruta)
    except FileNotFoundError:
        return {}, None
    except (OSError, yaml.YAMLError, UnicodeDecodeError, RecursionError) as e:
        return {}, f"proyecto.yaml no se puede leer ({type(e).__name__})."
    return (c, None) if isinstance(c, dict) else ({}, "proyecto.yaml tiene un formato inesperado.")


def _csv(ruta: Path, columnas):
    if not ruta.exists():
        return None, None
    try:
        df = pd.read_csv(ruta, encoding="utf-8", dtype=str).fillna("")
    except pd.errors.EmptyDataError:
        df = pd.DataFrame(columns=columnas)
    except (OSError, ValueError, pd.errors.ParserError) as e:
        return None, f"{ruta.name} no se puede leer ({type(e).__name__})."
    if not set(columnas) <= set(df.columns):
        return None, f"{ruta.name} no tiene las columnas esperadas: {', '.join(columnas)}."
    return df, None


def _src_proyecto(config: dict) -> Optional[str]:
    if config.get("src"):
        return str(config["src"])
    try:
        bbox = (config.get("area") or {}).get("bbox") or []
        return elegir_src([float(x) for x in bbox])[0] if len(bbox) == 4 else None
    except (TypeError, ValueError, AttributeError):
        return None


def _aprobadas(ruta: Path):
    """(aprobaciones, error): bitácora ausente = sin aprobaciones; ilegible = error."""
    try:
        return aprobaciones(ruta), None
    except FileNotFoundError:
        return [], None
    except (OSError, ValueError) as e:  # UnicodeDecodeError es ValueError
        return [], f"bitacora.md no se puede leer ({type(e).__name__}): ningún motivo cuenta como aprobado."


def _sinonimos_sin_aprobar(nombres: pd.DataFrame, aprobadas: List[str]) -> List[str]:
    """Nombres originales SINONIMO sin la línea aprobada `nombre: <original> → <aceptado> (`."""
    out = []
    for _, f in nombres[nombres["estado"] == "SINONIMO"].iterrows():
        pref = f"nombre: {f['nombre_original']} → {f.get('nombre_aceptado', '')} ("
        if not f.get("nombre_aceptado") or not any(a.startswith(pref) for a in aprobadas):
            out.append(f["nombre_original"])
    return out


def _lista_str(x) -> bool:
    return isinstance(x, list) and all(isinstance(i, str) for i in x)


def _toca_mexico(config: dict) -> bool:
    """El área cruza el rectángulo que contiene a México (también entran países vecinos)."""
    try:
        oeste, sur, este, norte = (float(x) for x in config["area"]["bbox"])
    except (KeyError, TypeError, ValueError):
        return False
    return oeste <= MEXICO[2] and este >= MEXICO[0] and sur <= MEXICO[3] and norte >= MEXICO[1]


def _nom059(ruta: Path, config: dict, nombres, aprobadas: List[str]):
    """(avisos, sin_consultar, existe el CSV, error) de 01_taxonomia/nom059.csv.

    avisos: (fila, línea que falta aprobar) por especie listada. Con el área en México, las especies de
    nombres.csv que el CSV no trae se buscan aquí mismo (sin red) y van también en sin_consultar.
    """
    estatus, error = _csv(ruta / "01_taxonomia" / "nom059.csv",
                          ["nombre_aceptado", "categoria_2010", "categoria_2026",
                           "coincidencia_2010", "coincidencia_2026"])
    if error:
        return [], [], True, error
    filas = [] if estatus is None else estatus.to_dict("records")
    sin = []
    if _toca_mexico(config):
        esperadas = nombres_por_especie([] if nombres is None else nombres.to_dict("records"))
        sin = [e for e in esperadas if e not in {f["nombre_aceptado"] for f in filas}]
        filas += [{"nombre_aceptado": e, **consultar(esperadas[e])} for e in sin]
    avisos = []
    for f in filas:
        c10, c26 = f["categoria_2010"], f["categoria_2026"]
        if c10 or c26:
            linea = (f"localidades: {f['nombre_aceptado']} se publican "
                     f"(NOM-059: {mayor_riesgo([c10, c26]) or c10 or c26})")
            if linea not in aprobadas:
                avisos.append((f, linea))
    return avisos, sin, estatus is not None, None


class _Metas(HTMLParser):
    """Los <meta name="mapasbio-..."> de una página web; de uno repetido vale el primero."""

    def __init__(self):
        super().__init__()
        self.datos = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and (a.get("name") or "").startswith("mapasbio-"):
            self.datos.setdefault(a["name"][len("mapasbio-"):], a.get("content") or "")


def _leer_web(archivo: Path):
    """(texto, {marca: valor}) de una página web; vacíos o incompletos si no se puede leer."""
    texto, lector = "", _Metas()
    try:
        texto = archivo.read_text(encoding="utf-8")
        lector.feed(texto)
    except (OSError, ValueError, AssertionError):  # AssertionError: HTMLParser con "<![x["
        pass
    return texto, lector.datos


def _marcas_web(metas: dict, publico: bool):
    """(huella, comercial, {especie: nivel}) con que se generó la página; None si no se pueden leer."""
    try:
        niveles = json.loads(metas.get("niveles", "")) if publico else {}
    except (ValueError, RecursionError):
        return None
    huella, comercial = metas.get("huella"), metas.get("comercial")
    if (not huella or comercial not in ("si", "no") or not isinstance(niveles, dict)
            or not all(isinstance(n, str) for n in niveles.values())):
        return None
    return huella, comercial == "si", niveles


def _motivo(e: Exception) -> str:
    """El error en un renglón (va en una tabla) y sin punto final."""
    motivo = str(e) if type(e) is ValueError else f"{type(e).__name__}: {e}"
    return " · ".join(li.strip() for li in motivo.splitlines() if li.strip()).rstrip(".")


def _mapa_web(ruta: Path, aprobadas: Optional[List[str]]):
    """[(gravedad, detalle)] de las páginas de 06_web/. `aprobadas` None: la bitácora no se pudo leer."""
    if not any((ruta / "06_web").glob("*.html")):
        return []
    from mapasbio import web  # web importa este módulo
    salida = []
    for version, nombre in web.ARCHIVOS.items():
        archivo = ruta / "06_web" / nombre
        if not archivo.exists():
            continue
        publico = version == "publico"
        texto, metas = _leer_web(archivo)
        # la privada no lleva niveles; en la pública, un texto de un registro llevaría las comillas escapadas
        if publico and ('"version":"privado"' in texto
                        or {"huella", "comercial"} <= set(metas) and "niveles" not in metas):
            salida.append(("ALTA", f"06_web/{nombre} es la versión privada guardada con el nombre de la pública: "
                           "contiene localidades exactas. No lo compartas: bórralo y genera la pública con "
                           "mapasbio.web.generar."))
            continue
        marcas = _marcas_web(metas, publico)
        if marcas is None:
            salida.append(("MEDIA", f"06_web/{nombre} no se puede leer o no trae las marcas de mapasbio: no se sabe si "
                           f"está al día. {'No lo compartas hasta volver a generarlo' if publico else 'Vuelve a generarlo'} "
                           "con mapasbio.web.generar."))
            continue
        huella, comercial, niveles = marcas
        if aprobadas is None and (publico or comercial):
            continue  # ya hay un problema ALTA: Bitácora
        rehacer = f'vuelve a generarlo con mapasbio.web.generar(RUTA, "{version}", {comercial})'

        distintos, altas = [], []
        for especie, nivel in niveles.items():
            base = web.linea_nivel(especie, "1°").rpartition(" a ")[0]
            aprobado = next((n for b, _, n in (a.rpartition(" a ") for a in reversed(aprobadas)) if b == base), None)
            if aprobado != nivel:
                distintos.append(f"{especie} sale a {nivel} y " + (f"lo último aprobado es «{aprobado}»" if aprobado else
                                                                  "no hay un nivel aprobado"))
        if distintos:
            altas.append(f"06_web/{nombre} no corresponde a los niveles aprobados: {'; '.join(distintos)}. No lo "
                         f"compartas: aprueba el nivel que falte y {rehacer}.")
        if publico:
            fondo, _ = _json(ruta / "06_web" / "fondo" / "fondo.json", dict)
            try:
                linea = web.linea_capas(ruta) if (fondo or {}).get("capas") else None
            except Exception:  # sin fondo, o atrasado: lo dice web.huella más abajo
                linea = None
            if linea and linea not in aprobadas:
                altas.append(f"06_web/{nombre}: falta aprobar que ninguna capa del fondo se hizo con los registros "
                             f"(dejaría ver las localidades). No lo compartas. Línea que falta: «{linea}». Después "
                             f"{rehacer}.")
        salida += [("ALTA", d) for d in altas]

        try:
            # con una ALTA, la pública no se puede calcular o ya se sabe distinta: se mira lo que comparte con la privada
            hoy = web.huella(ruta, "privado" if altas else version, comercial)
            if not altas and hoy != huella:
                salida.append(("MEDIA", f"06_web/{nombre} está atrasado: los datos, el mapa o las opciones cambiaron "
                               f"después de generarlo. {rehacer[0].upper()}{rehacer[1:]}."))
        except Exception as e:  # el revisor informa de cualquier archivo roto; nunca se detiene
            salida.append(("MEDIA", f"06_web/{nombre} no se puede comprobar si está al día: {_motivo(e)}. "
                           f"Después {rehacer}."))
    return salida


def _texto(x: str) -> bool:
    """No vacío, de un renglón y que se puede guardar en UTF-8 (JSON admite medios caracteres)."""
    return bool(x.strip()) and len(x.splitlines()) == 1 and x == x.encode("utf-8", "ignore").decode("utf-8")


def _leer_modelos(ruta: Path):
    """[(carpeta, modelo.json, error)] de 07_modelos/; con error, los datos no sirven. Solo la propuesta no cuenta."""
    salida = []
    for archivo in sorted((ruta / "07_modelos").glob("*/modelo.json")):
        m, error = _json(archivo, dict)
        if not error:
            malos = [k for k, tipo in _CAMPOS_MODELO.items() if k not in m or not isinstance(m[k], tipo)
                     or isinstance(m[k], str) and not _texto(m[k])]
            if not malos and m["veredicto"] not in ("útil", "débil", "no usar", "no se modela"):
                malos = ["veredicto"]
            if malos:
                error = f"modelo.json tiene datos que faltan o no son válidos: {', '.join(malos)}."
        salida.append((archivo.parent, m, error))
    return salida


def _parrafo_modelo(carpeta: Path) -> Optional[str]:
    try:
        texto = (carpeta / "metodos.md").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    m = re.search(r"^## Párrafo\n(.+?)(?=^## |\Z)", texto, re.M | re.S)
    return m and m[1].strip()


def _mapas_modelo(carpeta: Path) -> List[str]:
    return [n for n in ("mapa_idoneidad", "mapa_muestreo") if (carpeta / n).is_dir()]


def _modelo_sin_aprobar(carpeta: Path, m: dict, aprobadas: List[str]) -> List[str]:
    """Líneas que le faltan al modelo en la bitácora: la de sus decisiones; con mapas y NOM-059, la de publicarlos, y si se
    puede usar, la aprobación final."""
    from mapasbio import modelo  # modelo importa web, y web este módulo
    lineas = [m["linea"]]
    if m["nom059"] and m["veredicto"] in ("útil", "débil") and _mapas_modelo(carpeta):
        lineas.append(f"modelo: el mapa de {m['especie']} se publica (NOM-059)")
    if m["veredicto"] in ("útil", "débil"):
        lineas.append(modelo.linea_final(carpeta))
    return [li for li in lineas if li not in aprobadas]


def _modelos(ruta: Path, aprobadas: Optional[List[str]]):
    """[(gravedad, detalle)] de los modelos de 07_modelos/. `aprobadas` None: la bitácora no se pudo leer."""
    salida = []
    for carpeta, m, error in _leer_modelos(ruta):
        if error:
            salida.append(("ALTA", f"07_modelos/{carpeta.name}: {error} No uses el modelo ni sus mapas; vuelve a correr "
                           "modelo.ajustar."))
            continue
        from mapasbio import modelo  # modelo importa web, y web este módulo
        especie, mapas = m["especie"], _mapas_modelo(carpeta)
        for linea in _modelo_sin_aprobar(carpeta, m, aprobadas) if aprobadas is not None else []:
            if linea.startswith("modelo aprobado: "):
                salida.append(("MEDIA", f"Falta la aprobación final del modelo de {especie}: enseña al usuario el veredicto y los "
                               f"mapas y, solo con su sí, regístrala. Línea que falta: «{linea}»."))
                continue
            salida.append(("ALTA", (f"El modelo de {especie} no está aprobado: no lo uses." if linea == m["linea"] else
                                    f"{especie} está en la NOM-059 ({m['nom059']}) y falta aprobar que los mapas de su modelo "
                                    "se publiquen: pueden guiar a quien colecta.")
                           + f" Línea que falta: «{linea}»."))
        apartar = ("pregunta al usuario si se apartan o se borran esas carpetas. Mientras estén, no entregues "
                   f"07_modelos/{carpeta.name}/.")
        if m["veredicto"] in ("no usar", "no se modela"):
            if mapas:
                salida.append(("ALTA", f"El veredicto del modelo de {especie} es «{m['veredicto']}» y quedan mapas de una corrida "
                               f"anterior ({', '.join(mapas)}): no los uses y {apartar}"))
        else:
            huella = hashlib.sha256((carpeta / "modelo.json").read_bytes()).hexdigest().encode()
            marcas = {n: carpeta / n / "modelo.sha256" for n in mapas}
            ajenos = [n for n, marca in marcas.items() if not marca.is_file() or marca.read_bytes().strip() != huella]
            if ajenos:
                salida.append(("ALTA", f"Los mapas del modelo de {especie} ({', '.join(ajenos)}) no corresponden al modelo de hoy "
                               "o quedaron a medias: no los uses. Vuelve a correr mapasbio.qgis.modelo.mapas_modelo o "
                               f"{apartar}"))
            if m["veredicto"] == "débil":
                salida.append(("MEDIA", f"El modelo de {especie} es débil: dilo donde lo publiques."))
        if not _parrafo_modelo(carpeta):
            salida.append(("MEDIA", f"Falta el párrafo de métodos del modelo de {especie}: 07_modelos/{carpeta.name}/metodos.md no "
                           "está o no se puede leer. Vuelve a correr modelo.ajustar."))
        if aprobadas is None and m["comercial"]:
            continue  # sin bitácora no se sabe qué registros entraban; ya hay un problema ALTA: Bitácora
        try:
            if modelo.atrasado(ruta, carpeta):
                salida.append(("MEDIA", f"El modelo de {especie} está atrasado: ya no corresponde a los registros, el área, la "
                               "tierra firme o la propuesta de hoy. Si hay correcciones de registros pendientes, primero se "
                               "aprueban o se rechazan. Después vuelve a correr modelo.proponer, enseña la propuesta al usuario "
                               "para aprobar su línea y corre modelo.ajustar."))
        except Exception as e:  # el revisor informa de cualquier archivo roto; nunca se detiene
            salida.append(("MEDIA", f"No se puede comprobar si el modelo de {especie} está al día: {_motivo(e)}."))
    return salida


def _leer_zoonosis(ruta: Path):
    """[(carpeta, propuesta.json, error)] de las carpetas de 08_zoonosis/ con resultados. Solo la propuesta no cuenta."""
    salida = []
    for carpeta in sorted((ruta / "08_zoonosis").glob("*")):
        if not any((carpeta / n).exists() for n in ("casos.csv", "metodos.md", "mapa")):
            continue
        p, error = _json(carpeta / "propuesta.json", dict)
        if not error:
            try:
                d = p["decisiones"]
                if not (_texto(p["linea"]) and _texto(d["enfermedad"]) and _texto(d["fuente"]) and d["anios"]
                        and all(isinstance(a, int) for a in d["anios"])):
                    raise ValueError
            except (LookupError, TypeError, AttributeError, ValueError):
                error = "propuesta.json falta o tiene datos que faltan o no son válidos."
        salida.append((carpeta, p, error))
    return salida


def _zoonosis_sin_aprobar(carpeta: Path, p: dict, aprobadas: List[str]) -> List[str]:
    """Líneas que le faltan en la bitácora: la de la propuesta y, si ya hay mapa, la aprobación final."""
    lineas = [p["linea"]]
    if (carpeta / "mapa" / "05_mapas" / "mapa.png").exists():
        lineas.append(f"mapa de zoonosis aprobado: {p['linea']}")
    return [li for li in lineas if li not in aprobadas]


def _zoonosis(ruta: Path, aprobadas: Optional[List[str]]):
    """[(gravedad, detalle)] de 08_zoonosis/. `aprobadas` None: la bitácora no se pudo leer."""
    salida = []
    for carpeta, p, error in _leer_zoonosis(ruta):
        nombre = f"08_zoonosis/{carpeta.name}"
        if error:
            salida.append(("ALTA", f"{nombre}: {error} No uses sus casos ni su mapa; vuelve a correr casos.proponer."))
            continue
        d = p["decisiones"]
        que = f"{d['enfermedad']} {min(d['anios'])}-{max(d['anios'])}"
        faltan = _zoonosis_sin_aprobar(carpeta, p, aprobadas) if aprobadas is not None else []
        for linea in faltan:
            if linea == p["linea"]:
                salida.append(("ALTA", f"Los casos de {que} no están aprobados: no uses {nombre}. Línea que falta: «{linea}»."))
            else:
                salida.append(("MEDIA", f"Falta la aprobación final del mapa de {que}: enséñalo al usuario y, solo con su sí, "
                               f"regístrala. Línea que falta: «{linea}»."))
        mapa = carpeta / "mapa"
        if (mapa / "05_mapas" / "mapa.png").exists() and (carpeta / "casos.csv").exists():
            huella = huella_mapa_casos(carpeta, p["linea"]).encode()
            marca = mapa / "casos.sha256"
            if not marca.is_file() or marca.read_bytes().strip() != huella:
                salida.append(("ALTA", f"El mapa de {que} no corresponde a los casos de hoy o quedó a medias: no lo uses. Vuelve "
                               "a correr mapasbio.qgis.coropleta.mapa_zoonosis."))
        if d["fuente"] == "tabla" and aprobadas is not None:
            prefijo = f"zoonosis: tabla de {d['enfermedad']} publicable: "
            respuesta = next((li[len(prefijo):] for li in reversed(aprobadas) if li.startswith(prefijo)), None)
            if respuesta != "sí":
                salida.append(("MEDIA", f"La tabla propia de {que} " + (
                    "no tiene registrado si se puede publicar" if respuesta is None else
                    f"tiene registrado que se puede publicar: {respuesta}") + ". No publiques el mapa ni casos.csv sin un sí "
                    f"del usuario. Línea: «{prefijo}<sí|no|no sé>»."))
        if p["linea"] in faltan:
            continue  # sin aprobar no importa si además está atrasado
        rehacer = ("Vuelve a correr casos.proponer, enseña la propuesta al usuario para aprobar su línea y corre "
                   "casos.generar y el mapa.")
        try:
            from mapasbio import casos  # casos importa web, y web este módulo
            if casos.atrasado(ruta, carpeta):
                casos.linea_zoonosis(ruta, carpeta)  # si no se puede calcular, dice por qué
                salida.append(("MEDIA", f"Los casos de {que} están atrasados: casos.csv o metodos.md faltan o ya no "
                               f"corresponden a los datos de hoy. {rehacer}"))
        except Exception as e:  # el revisor informa de cualquier archivo roto; nunca se detiene
            salida.append(("MEDIA", f"No se puede comprobar si los casos de {que} están al día: {_motivo(e)}. {rehacer}"))
    return salida


def _parrafo_zoonosis(carpeta: Path, p: dict) -> Optional[str]:
    """La introducción, la medida y las clases de metodos.md, con la advertencia sobre las especies."""
    try:
        texto = (carpeta / "metodos.md").read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    titulo = re.search(r"^# Métodos: (.+)\n+(.+)$", texto, re.M)
    medida = re.search(r"^## Medida y clases\n+(.+?)(?=^## |\Z)", texto, re.M | re.S)
    if not (titulo and medida):
        return None
    frases = [f"Mapa de casos de {titulo[1]}.", titulo[2], *medida[1].split("\n\n")]
    if p["decisiones"].get("especies"):
        frases += re.findall(r"^La superposición .+$", texto, re.M)
    return " ".join(f.strip() for f in frases if f.strip())


def revisar_proyecto(ruta: Path) -> List[Problema]:
    ruta = Path(ruta)
    ps: List[Problema] = []

    def add(g, tema, detalle):
        ps.append({"gravedad": g, "tema": tema, "detalle": detalle})

    def ok(dato_error, tema):
        dato, error = dato_error
        if error:
            add("ALTA", tema, error)
        return dato

    config = ok(_config(ruta), "Configuración") or {}
    if not isinstance(config.get("area") or {}, dict):
        add("ALTA", "Configuración", "proyecto.yaml: 'area' tiene un formato inesperado.")
    aprobadas, err_bitacora = _aprobadas(ruta)
    ok((aprobadas, err_bitacora), "Bitácora")

    nombres, err = _csv(ruta / "01_taxonomia" / "nombres.csv", ["nombre_original", "estado"])
    if err:
        add("ALTA", "Taxonomía", err)
    elif nombres is None:
        add("ALTA", "Taxonomía", "Taxonomía no realizada: falta 01_taxonomia/nombres.csv.")
    else:
        for _, f in nombres[nombres["estado"].isin(["REVISAR", "NO_ENCONTRADO"])].iterrows():
            add("ALTA", "Taxonomía", f"Nombre sin resolver: {f['nombre_original']} ({f['estado']}).")
        for n in _sinonimos_sin_aprobar(nombres, aprobadas):
            add("ALTA", "Taxonomía", f"Sinónimo sin aprobación en la bitácora: {n}.")
        esp = config.get("especies") or []
        if not _lista_str(esp):
            add("ALTA", "Configuración", "proyecto.yaml: 'especies' tiene un formato inesperado.")
            esp = []
        faltan = [e for e in esp if e not in set(nombres["nombre_original"])]
        if nombres.empty or faltan:
            add("ALTA", "Taxonomía incompleta",
                "Especies sin resultado en nombres.csv: " + (", ".join(map(str, faltan)) or "(archivo vacío)") + ".")
        aprob = nombres_aprobados(nombres.to_dict("records"), aprobadas)
        for o, a in aprob.items():  # cadena A -> B y B -> C: B no es el nombre final
            if a != o and aprob.get(a, a) != a:
                add("MEDIA", "Taxonomía", f"Cadena de nombres: {o} → {a}, pero {a} → {aprob[a]} también está "
                    f"aprobado; revisa cuál es el nombre aceptado (los registros de {o} quedan como {a}).")
        limpio_n, _ = _csv(ruta / "02_depuracion" / "limpio.csv", ["especie"])
        if limpio_n is not None:  # sin columna especie (u otro error de lectura): lo revisan otras líneas
            validos = set(aprob.values())
            c = limpio_n.loc[~limpio_n["especie"].isin(validos), "especie"].value_counts()
            if len(c):
                add("ALTA", "Taxonomía", "limpio.csv tiene registros con nombres que no son un nombre aceptado "
                    "aprobado (saldrían como especies aparte en la leyenda): "
                    + ", ".join(f"{k or '(sin nombre)'} ({_n(int(v), 'registro', 'registros')})" for k, v in c.items())
                    + ". Armoniza los nombres (armonizar_especies) o resuelve su taxonomía.")

    avisos, sin, hay_estatus, err = _nom059(ruta, config, nombres, aprobadas)
    if err:
        add("ALTA", "NOM-059", err)
    for f, linea in avisos:
        cada = "; ".join(f"{a}: {c} ({f[f'coincidencia_{a}']})" if c else f"{a}: no listada"
                         for a, c in (("2010", f["categoria_2010"]), ("2026", f["categoria_2026"])))
        add("MEDIA", "NOM-059", f"{f['nombre_aceptado']} está en la NOM-059 ({cada}). {f.get('detalle', '')}. Antes "
            f"de publicar sus localidades falta la línea aprobada «{linea}». La norma solo aplica en México.")
    if not err and _toca_mexico(config) and (sin or not hay_estatus):
        add("BAJA", "NOM-059 no consultada", "El área toca México y " + (
            "01_taxonomia/nom059.csv no incluye: " + ", ".join(sin) if hay_estatus else
            "falta 01_taxonomia/nom059.csv") + " (mapasbio.nom059.guardar_estatus).")

    excl = ok(_json(ruta / "02_depuracion" / "exclusiones.json", dict), "Depuración") or {}
    motivos = excl.get("motivos", [])
    if not _lista_str(motivos):
        add("ALTA", "Depuración", "exclusiones.json: 'motivos' tiene un formato inesperado.")
        motivos = []
    for m in motivos:
        if f"exclusión: {m}" not in aprobadas:  # coincidencia exacta (R12)
            add("ALTA", "Depuración", f"Exclusión sin aprobación en la bitácora: {m}.")

    mapa_err = _json(ruta / "05_mapas" / "mapa.json", dict)
    mapa = ok(mapa_err, "Mapa")
    if mapa is not None:
        for k in ("qgz", "png", "pdf"):
            v = mapa.get(k)
            if not isinstance(v, str) or not v or not (ruta / v).exists():
                add("ALTA", "Mapa", f"Falta la exportación {k}.")
        falt = mapa.get("faltantes") or []
        if not isinstance(falt, list):
            add("ALTA", "Mapa", "mapa.json: 'faltantes' tiene un formato inesperado.")
        elif falt:
            add("ALTA", "Mapa", "Elementos faltantes en la composición: " + ", ".join(map(str, falt)) + ".")
    elif mapa_err[1] is None:
        add("ALTA", "Mapa", "Mapa no exportado: falta 05_mapas/mapa.json.")

    pend = ok(_csv(ruta / "02_depuracion" / "correcciones_pendientes.csv", ["id_registro", "accion"]), "Registros")
    if pend is not None and len(pend):
        add("ALTA", "Registros", f"{_n(len(pend), 'cambio manual sin aprobar', 'cambios manuales sin aprobar')} "
            "(02_depuracion/correcciones_pendientes.csv).")

    capas = ok(_json(ruta / "03_capas" / "capas.json", list), "Capas") or []
    if any(not isinstance(c, dict) for c in capas):
        add("ALTA", "Capas", "capas.json tiene un formato inesperado.")
        capas = [c for c in capas if isinstance(c, dict)]
    src = _src_proyecto(config)
    for c in capas:
        # los originales (clima de CHELSA) no se dibujan: se quedan en su SRC
        if src and c.get("crs") != src and not es_original(c):
            add("MEDIA", "SRC", f"La capa {c.get('ruta')} está en {c.get('crs')} y el proyecto usa {src}.")
    sin = [str(c.get("ruta", "?")) for c in capas if not c.get("fuente") or not c.get("licencia")]
    if sin:
        add("MEDIA", "Capas sin fuente o licencia", ", ".join(sin))

    cred = ok(_csv(ruta / "05_mapas" / "creditos.csv", ["imagen", "credito"]), "Créditos")
    if cred is None:
        cred = pd.DataFrame(columns=["imagen", "credito"])
    sin_credito = [r["imagen"] for _, r in cred.iterrows() if not r["credito"].strip()]
    con = set(cred["imagen"])
    sil = mapa.get("siluetas", []) if mapa else []
    sil = [s.get("imagen") if isinstance(s, dict) else s for s in sil] if isinstance(sil, list) else None
    if sil is None or not _lista_str(sil):
        add("ALTA", "Mapa", "mapa.json: 'siluetas' tiene un formato inesperado.")
        sil = []
    sin_credito += [s for s in sil if s not in con]
    if sin_credito:
        add("MEDIA", "Imágenes sin crédito", ", ".join(sin_credito))

    scripts = ruta / "scripts"
    if not scripts.is_dir() or not any(p.is_file() for p in scripts.iterdir()):
        add("BAJA", "Scripts", "No hay scripts en scripts/: el flujo no es reproducible.")

    for gravedad, detalle in _mapa_web(ruta, None if err_bitacora else aprobadas):
        add(gravedad, "Mapa web", detalle)
    for gravedad, detalle in _modelos(ruta, None if err_bitacora else aprobadas):
        add(gravedad, "Modelo", detalle)
    for gravedad, detalle in _zoonosis(ruta, None if err_bitacora else aprobadas):
        add(gravedad, "Zoonosis", detalle)

    return sorted(ps, key=lambda p: _ORDEN.index(p["gravedad"]))  # sorted es estable


def _n(n: int, sing: str, plur: str) -> str:
    return f"{n} {sing if n == 1 else plur}"


def _gbif_sin_evaluar(ruta: Path, usados) -> bool:
    """Hay registros de GBIF en limpio.csv de una descarga sin informationWithheld (proyectos de antes)."""
    limpio, _ = _csv(ruta / "02_depuracion" / "limpio.csv", ["lat", "lon"])
    if limpio is None or "fuente" not in limpio or not (limpio["fuente"].map(clave_fuente) == "gbif").any():
        return False
    if "informationWithheld" not in limpio:
        return True
    # con crudos viejos y nuevos mezclados la columna existe: se mira la cabecera de cada crudo de GBIF usado
    for p in (ruta / "00_originales").glob("*.csv"):
        m = _ORIGINAL.match(p.name)
        if m and clave_fuente(m.group(1)) == "gbif" and (usados is None or p.name in usados):
            with open(p, encoding="utf-8", errors="replace") as f:
                if "informationWithheld" not in f.readline():
                    return True
    return False


def redactar_metodos(ruta: Path, version_qgis: Optional[str] = None) -> str:
    ruta = Path(ruta)
    config, err_config = _config(ruta)
    aprobadas, err_bitacora = _aprobadas(ruta)
    frases = []
    pendientes = any((err_config, err_bitacora))  # entrada ilegible: no se puede afirmar que todo se aprobó

    excl, err_excl = _json(ruta / "02_depuracion" / "exclusiones.json", dict)
    usados = (excl or {}).get("crudos")  # los crudos que unió la depuración; sin la lista (proyectos de antes): todos
    usados = set(usados) if _lista_str(usados) else None
    fechas = {}  # fuente ("GBIF", "iNaturalist/NaturaLista" e "inaturalist" son la misma) -> fechas
    nombre = {}
    fuentes = config.get("fuentes") or []
    for f in fuentes if _lista_str(fuentes) else []:
        nombre.setdefault(clave_fuente(f), f)
    originales = ruta / "00_originales"
    for p in sorted(originales.glob("*.csv")) if originales.is_dir() else []:
        m = _ORIGINAL.match(p.name)
        if m and (usados is None or p.name in usados):
            k = clave_fuente(m.group(1))
            nombre.setdefault(k, m.group(1))
            if m.group(2) not in fechas.setdefault(k, []):  # varias descargas del mismo día: una sola fecha
                fechas[k].append(m.group(2))
    if nombre:
        # con la lista de crudos, una fuente configurada sin archivo usado se dice (no se calla)
        partes = [f"{f} (descargado el {', '.join(sorted(fechas[k]))})" if k in fechas
                  else f"{f} (sin registros)" if usados is not None else str(f) for k, f in nombre.items()]
        frases.append("Los registros de presencia se obtuvieron de " + "; ".join(partes) + ".")

    capas, err = _json(ruta / "03_capas" / "capas.json", list)
    opciones, err_opc = _json(ruta / OPCIONES_MAPA, dict)
    pendientes |= err_opc is not None
    pedidas = (opciones or {}).get("capas")
    pedidas = {(ruta / str(p.get("ruta") if isinstance(p, dict) else p).split("|")[0]).resolve()
               for p in (pedidas if isinstance(pedidas, list) else [])}
    # un original (p. ej. el clima bajado) solo se cita si se pidió en el mapa
    citas = list(dict.fromkeys(f"{c.get('fuente')} ({c.get('licencia')})" for c in capas or []
                               if isinstance(c, dict) and c.get("fuente")
                               and (not es_original(c) or (ruta / str(c.get("ruta"))).resolve() in pedidas)))
    if citas:
        frases.append("Capas geográficas: " + "; ".join(citas) + ".")

    nombres, err = _csv(ruta / "01_taxonomia" / "nombres.csv", ["nombre_original", "estado"])
    pendientes |= err is not None
    avisos, _, _, err = _nom059(ruta, config, nombres, aprobadas)
    pendientes |= err is not None or bool(avisos)  # localidades de especies listadas sin decidir
    if nombres is not None and len(nombres):
        aut = ", ".join(sorted({x for x in nombres.get("fuente", []) if x})) or "la autoridad taxonómica consultada"
        sin_aprobar = set(_sinonimos_sin_aprobar(nombres, aprobadas))
        res = nombres[(nombres["estado"] == "ACEPTADO")
                      | ((nombres["estado"] == "SINONIMO") & ~nombres["nombre_original"].isin(sin_aprobar))]
        nota = res["nota"].fillna("").astype(str) if "nota" in res else pd.Series("", index=res.index)
        escritura = int(((res["estado"] == "SINONIMO") & nota.str.contains("escritura")).sum())
        sinon = int((res["estado"] == "SINONIMO").sum()) - escritura
        pend = len(nombres) - len(res)
        pendientes |= pend > 0
        f = (f"Los nombres científicos se validaron con {aut}: se {'resolvió' if len(res) == 1 else 'resolvieron'} "
             f"{_n(len(res), 'nombre', 'nombres')}")
        if sinon:
            f += f", {_n(sinon, 'de ellos sinónimo actualizado', 'de ellos sinónimos actualizados')} al nombre aceptado"
        if escritura:
            f += f", {_n(escritura, 'corrección de escritura', 'correcciones de escritura')}"
        if pend:
            f += f"; {_n(pend, 'quedó pendiente', 'quedaron pendientes')} de revisión"
        frases.append(f + ".")

    motivos = (excl or {}).get("motivos")
    pendientes |= err_excl is not None or (motivos is not None and not _lista_str(motivos))
    # sin taxonomía o sin depuración no hay decisiones que respalden "todas fueron revisadas y aprobadas"
    pendientes |= nombres is None or excl is None
    if motivos and _lista_str(motivos):
        c = excl.get("conteos", {})
        c = c if isinstance(c, dict) else {}
        si = [m for m in motivos if f"exclusión: {m}" in aprobadas]
        no = [m for m in motivos if m not in si]
        umbral = _umbrales(excl.get("parametros"))
        det = lambda ms: "; ".join(f"{m} ({umbral.get(m, '')}{_n(c.get(m, 0), 'registro', 'registros')})"
                                   for m in ms)
        if si:
            frases.append("La depuración excluyó, con aprobación de los autores, los registros con los criterios: " + det(si) + ".")
        if no:
            pendientes = True
            frases.append("Criterios de exclusión sin aprobación registrada: " + det(no) + ".")
    total, conservados = (excl or {}).get("total"), (excl or {}).get("conservados")
    if isinstance(total, int) and isinstance(conservados, int):  # exclusiones.json anteriores no los traen
        f = (f"Tras la depuración se conservaron {conservados} de {_n(total, 'registro', 'registros')} "
             "(un registro puede cumplir varios criterios)")
        limpio_f, _ = _csv(ruta / "02_depuracion" / "limpio.csv", ["lat", "lon"])
        if limpio_f is not None and "fuente" in limpio_f and len(limpio_f):
            c = limpio_f["fuente"].astype(str).value_counts()
            f += "; por fuente: " + ", ".join(f"{k} ({v})" for k, v in c.items())
        frases.append(f + ".")

    limpio, _ = _csv(ruta / "02_depuracion" / "limpio.csv", ["lat", "lon"])
    if limpio is not None:
        # las marcas que quedan en el mapa: sin los registros borrados o movidos a mano
        man_m, _ = _csv(ruta / "02_depuracion" / "correcciones_manuales.csv", ["id_registro", "accion"])
        try:
            en_mapa = aplicar_correcciones(limpio, man_m) if man_m is not None and len(man_m) else limpio
        except (ValueError, KeyError):
            en_mapa = limpio
        conservadas = []
        for k in MOTIVOS_EXCLUIBLES:
            col = f"marca_{k}"
            if col in en_mapa:
                n = int(en_mapa[col].astype(str).str.lower().isin(["true", "1"]).sum())
                if n:
                    conservadas.append(f"{k} ({_n(n, 'registro', 'registros')})")
        if conservadas:
            frases.append("Tras revisarlos, se conservaron por decisión de los autores registros marcados como: "
                          + "; ".join(conservadas) + ".")

    man, err = _csv(ruta / "02_depuracion" / "correcciones_manuales.csv", ["id_registro", "accion"])
    pend, err_pend = _csv(ruta / "02_depuracion" / "correcciones_pendientes.csv", ["id_registro", "accion"])
    pendientes |= err is not None or err_pend is not None or (pend is not None and len(pend) > 0)
    if man is not None and len(man):
        c = man["accion"].value_counts()
        partes = [_n(int(c[a]), f"registro {s}", f"registros {p}") for a, s, p in (
            ("mover", "movido", "movidos"), ("borrar", "borrado", "borrados"), ("agregar", "agregado", "agregados"))
            if a in c]
        frases.append("Después de la depuración se corrigieron a mano, con aprobación y motivo de los autores: "
                      + ", ".join(partes) + " (detalle en 02_depuracion/correcciones_manuales.csv).")
        try:  # limpio.csv + aprobadas, como los arma el mapa; si no cuadran (registro inexistente), no se afirma
            final = aplicar_correcciones(limpio, man) if limpio is not None else None
        except (ValueError, KeyError):
            final = None
        if final is not None:
            fuera = _sin_coordenadas(final)
            quedan = len(final) - fuera
            frases.append(f"{'Quedó' if quedan == 1 else 'Quedaron'} {_n(quedan, 'registro', 'registros')} en el "
                          "mapa final" + (f" ({_no_dibujados(fuera)})" if fuera else "") + ".")
    elif limpio is not None and _sin_coordenadas(limpio):
        frases.append(_no_dibujados(_sin_coordenadas(limpio)).capitalize() + " en el mapa.")

    areas, _ = _csv(ruta / "informes" / "areas_uicn.csv", ["especie", "ocultos", "aoo_km2", "eoo_km2"])
    if areas is not None and len(areas):  # ausente o ilegible: no se mencionan
        ocultos = any(x not in ("", "0") for x in areas["ocultos"])
        frases.append(
            "Para cada especie se calcularon, con los registros conservados y en una proyección que "
            "conserva áreas, el área de ocupación (AOO: celdas de 2 × 2 km, el mínimo entre varios orígenes de la "
            "cuadrícula) y la extensión de presencia (EOO: polígono convexo mínimo, igualada a la AOO si resultó "
            "menor), según las Red List Guidelines de la UICN (versión 16, 2024)"
            + ("; los registros con coordenadas ocultas no se usaron para la AOO y sí para la EOO" if ocultos else "")
            + ". No se asignan categorías de riesgo: si una especie vive también fuera del área de estudio, "
              "estos valores no se comparan con los umbrales de la UICN.")
        if _gbif_sin_evaluar(ruta, usados):
            frases.append("En los registros de GBIF no se pudo evaluar cuáles tienen coordenadas ocultas: la "
                          "descarga no guardó el campo informationWithheld.")

    src = _src_proyecto(config)
    if src:
        frases.append(f"El sistema de referencia de coordenadas del proyecto fue {src}.")

    modelos = []  # el párrafo de cada metodos.md, tal cual: ya trae sus citas
    for carpeta, m, error in _leer_modelos(ruta):
        pendientes |= error is not None or bool(_modelo_sin_aprobar(carpeta, m, aprobadas))
        parrafo, metodos = _parrafo_modelo(carpeta), f"07_modelos/{carpeta.name}/metodos.md"
        modelos.append(f"{parrafo}\n\nLas referencias completas de este modelo están en {metodos}." if parrafo else
                       f"Falta el párrafo del modelo de *{carpeta.name.replace('_', ' ') if error else m['especie']}*: no se "
                       f"pudo leer en {metodos}.")

    for carpeta, p, error in _leer_zoonosis(ruta):
        pendientes |= error is not None or bool(_zoonosis_sin_aprobar(carpeta, p, aprobadas))
        parrafo = None if error else _parrafo_zoonosis(carpeta, p)
        metodos = f"08_zoonosis/{carpeta.name}/metodos.md"
        modelos.append(f"{parrafo}\n\nLas fuentes, los avisos y las licencias de este mapa están en {metodos}." if parrafo
                       else f"Faltan los métodos del mapa de casos de {carpeta.name}: no se pudieron leer en {metodos}.")

    cierre = (f"Los mapas se elaboraron en {'QGIS ' + version_qgis if version_qgis else 'QGIS (versión LTR)'}. "
              + (FRASE_ALTERNA if pendientes else FRASE_IA))
    if modelos:
        return "\n\n".join([" ".join(frases), *modelos, cierre])
    return " ".join([*frases, cierre])


def _umbrales(p) -> dict:
    """motivo -> "criterio con su umbral; " desde exclusiones.json["parametros"] (archivos viejos: sin umbrales)."""
    p = p if isinstance(p, dict) else {}
    num = lambda k: p.get(k) if isinstance(p.get(k), (int, float)) and not isinstance(p.get(k), bool) else None
    km = lambda m: f"{m / 1000:g} km" if m >= 1000 else f"{m:g} m"
    out = {"base_no_silvestre": "fósiles o ejemplares vivos en colecciones, como zoológicos o jardines botánicos, "
                                "según el basisOfRecord de GBIF: FOSSIL_SPECIMEN o LIVING_SPECIMEN"}
    if num("umbral_incertidumbre_m") is not None:
        out["incertidumbre_alta"] = f"incertidumbre declarada de {km(num('umbral_incertidumbre_m'))} o más"
    if num("decimales_duplicado") is not None:
        out["duplicado"] = f"misma especie y fecha a menos de ~{111_320 / 10 ** num('decimales_duplicado'):.0f} m"
    if num("umbral_atipico_km") is not None:
        out["atipico_geografico"] = (f"a más de {num('umbral_atipico_km'):g} km del registro más cercano de la "
                                     "misma especie, en especies con al menos 10 registros")
    if num("margen_en_mar_m") is not None:
        out["en_mar"] = f"a más de {km(num('margen_en_mar_m'))} de tierra" if num("margen_en_mar_m") else \
            "fuera de los polígonos de tierra"
    if num("margen_fuera_del_area_m") is not None:
        m = num("margen_fuera_del_area_m")
        out["fuera_del_area"] = f"a más de {km(m)} del área de estudio" if m else "fuera del polígono del área de estudio"
    for clave, motivo, referencia in (
            ("umbral_capital_m", "cerca_de_capital", "de una capital (Natural Earth)"),
            ("umbral_centroide_m", "cerca_de_centroide",
             "del centroide de un estado o país (Natural Earth, o distanceFromCentroidInMeters de GBIF)"),
            ("umbral_institucion_m", "cerca_de_institucion", "de una institución registrada en GRSciColl")):
        if num(clave) is not None:
            out[motivo] = f"a {km(num(clave))} o menos {referencia}, sin evaluar las observaciones de iNaturalist"
    f = p.get("fechas")
    if isinstance(f, list) and len(f) == 2 and all(isinstance(x, str) or x is None for x in f) and any(f):
        out["fuera_de_fechas"] = ("fuera del periodo " + (f"del {f[0]} al {f[1]}" if all(f) else
                                  f"desde el {f[0]}" if f[0] else f"hasta el {f[1]}"))
        out["fecha_desconocida"] = ("sin fecha legible, o con fecha incompleta (solo año, o año y mes) que no permite "
                                    "saber si cae dentro del periodo")
    return {k: v + "; " for k, v in out.items()}


def _sin_coordenadas(df: pd.DataFrame) -> int:
    """Filas que el mapa no dibuja (lat/lon vacías, no numéricas o fuera de rango), como componer_mapa."""
    return sum(not coordenada_valida(a, b) for a, b in zip(df["lat"], df["lon"]))


def _no_dibujados(n: int) -> str:
    return (f"{_n(n, 'registro', 'registros')} de limpio.csv sin coordenadas válidas no se "
            f"{'dibujó' if n == 1 else 'dibujaron'}")


def escribir_informe(ruta: Path, problemas: List[Problema], metodos: str) -> Path:
    ruta = Path(ruta)
    filas = "\n".join(f"| {p['gravedad']} | {p['tema']} | {p['detalle'].replace('|', '/')} |" for p in problemas)
    tabla = ("| Gravedad | Tema | Detalle |\n|---|---|---|\n" + filas) if problemas else "Sin problemas detectados."
    destino = ruta / "informes" / "revision.md"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(f"# Revisión de calidad\n\n## Problemas\n\n{tabla}\n\n## Párrafo de métodos\n\n{metodos}\n",
                       encoding="utf-8")
    return destino
