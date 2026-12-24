"""Lectura del CSV de campo y depuración de registros (marcar, aprobar, excluir)."""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from mapasbio.descarga import COLUMNAS, EXTRAS_GBIF, coordenada_oculta
from mapasbio.proyecto import escribir_atomico
from mapasbio.taxonomia import _limpiar

MOTIVOS = ("coord_vacia", "fuera_de_rango", "coord_cero", "precision_baja",
           "duplicado", "atipico_geografico", "fuera_de_fechas", "coord_oculta", "incertidumbre_alta",
           "base_no_silvestre", "fecha_desconocida")
# en_mar y fuera_del_area los marca el Python de QGIS (mapasbio.qgis.capas), no marcar_registros.
# observacion_no_vigente la marca mapasbio.descarga.marcar_copias_no_vigentes (consulta iNaturalist).
# cerca_de_* las marca mapasbio.sospechosas.marcar_sospechosas.
MOTIVOS_EXCLUIBLES = MOTIVOS + ("en_mar", "fuera_del_area", "observacion_no_vigente",
                                "cerca_de_capital", "cerca_de_centroide", "cerca_de_institucion")
_SINONIMOS = {
    "lat": {"lat", "latitud", "latitude", "decimallatitude"},
    "lon": {"lon", "longitud", "longitude", "decimallongitude", "lng"},
    "especie": {"especie", "species", "scientificname", "nombrecientifico"},
    "fecha": {"fecha", "eventdate", "date"},
    "id_registro": {"idregistro", "gbifid"},
    "institucion": {"institucion", "institutioncode"},
    "incertidumbre_m": {"incertidumbrem", "coordinateuncertaintyinmeters"},
}
# símbolos de grados/minutos/segundos o una letra de hemisferio pegada a un número ("20.5N", "N 20.5")
_DMS = re.compile(r"[°º'\"]|\d\s*[NSEWOnsewo]\s*$|^\s*[NSEWOnsewo]\s*\d")
_VACIOS = {"na", "nan", "null", "n/a", "#n/a", "none", "-"}  # R escribe NA; pandas, NaN; Excel, #N/A


def _norm_texto(nombre: str) -> str:
    s = unicodedata.normalize("NFKD", str(nombre))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _norm(nombre: str) -> str:
    return re.sub(r"[\s_\-]", "", _norm_texto(nombre))


def _numero(serie: pd.Series, nombre: str) -> pd.Series:
    serie = serie.str.strip()
    serie = serie.mask(serie.str.lower().isin(_VACIOS), "")
    if serie.str.contains(_DMS).any():
        raise ValueError(f"La columna {nombre} parece estar en grados, minutos y segundos; "
                         "conviértela a grados decimales antes de importarla.")
    num = pd.to_numeric(serie.str.replace(",", ".", regex=False), errors="coerce")
    num = num.where(np.isfinite(num))  # "inf" no es una coordenada: cae en "valores no numéricos"
    malos = serie[(serie != "") & num.isna()]
    if len(malos):
        raise ValueError(f"Valores no numéricos en {nombre}: {malos.iloc[0]!r}")
    return num


def leer_csv_campo(ruta: Path, fuente: str = "campo") -> pd.DataFrame:
    """CSV del usuario o de una fuente descargada a mano (SNIB-CONABIO, UNAM...) a las columnas de las descargas.

    `fuente` queda en la columna fuente y como prefijo de los id que falten ("snib-conabio-1"); los id se
    numeran por archivo. Si el CSV trae `url_origen` (enlace al registro original, p. ej. SNIB ->
    NaturaLista) se conserva, salvo con fuente="campo" (el registro del usuario no es copia de nadie).
    La descarga oficial de GBIF (tabuladores, gbifID...) se lee con fuente="GBIF" y conserva
    basisOfRecord, datasetKey y license; con informationWithheld agrega coord_oculta. Lee UTF-8; si no lo es, ANSI de Windows (cp1252, el "CSV" de
    Excel) con un aviso y attrs["codificacion"] = "cp1252"; nada más se adivina.
    """
    datos = Path(ruta).read_bytes()
    try:
        texto, codificacion = datos.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError as error_utf8:
        # con secuencias UTF-8 completas es UTF-8 con un byte dañado: leerlo como cp1252 daría "MÃ©rida".
        # Solo secuencias completas: en cp1252 "á…" (e1 85) o "í”" (ed 94) no lo son.
        if re.search(rb"[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xf4][\x80-\xbf]{3}", datos):
            raise ValueError(f"{Path(ruta).name} mezcla codificaciones: es UTF-8 pero el byte "
                             f"{error_utf8.start} no lo es; ábrelo y guárdalo de nuevo como «CSV UTF-8».") \
                from error_utf8
        try:
            texto, codificacion = datos.decode("cp1252"), "cp1252"
        except UnicodeDecodeError as e:
            raise ValueError(f"{Path(ruta).name} no está en UTF-8 ni en ANSI de Windows (cp1252); guárdalo "
                             "desde Excel como «CSV UTF-8 (delimitado por comas)».") from e
        warnings.warn(f"{Path(ruta).name} no está en UTF-8: se leyó como ANSI de Windows (cp1252). "
                      "Revisa acentos y ñ, y dile al usuario.", UserWarning, stacklevel=2)
    cab = texto.splitlines()[0] if texto else ""
    sep = max((",", ";", "\t"), key=cab.count)  # empate: coma
    # la descarga de GBIF (tabuladores) no usa comillas: una " suelta en una localidad juntaría filas
    crudo = pd.read_csv(io.StringIO(texto), sep=sep, dtype=str, keep_default_na=False,
                        quoting=csv.QUOTE_NONE if sep == "\t" else csv.QUOTE_MINIMAL)
    col = {}
    for c in crudo.columns:
        for destino, nombres in _SINONIMOS.items():
            if _norm(c) in nombres and destino not in col:
                col[destino] = c
    for obligatoria in ("lat", "lon"):
        if obligatoria not in col:
            raise ValueError(f"El CSV no tiene columna de {'latitud' if obligatoria == 'lat' else 'longitud'}.")
    if "especie" not in col:
        raise ValueError("El CSV no tiene columna de especie (especie, species, scientificName o "
                         f"nombre científico); columnas: {list(crudo.columns)}.")
    n = len(crudo)
    vacio = pd.Series([""] * n, index=crudo.index)
    out = pd.DataFrame({d: crudo[col[d]] if d in col else vacio for d in COLUMNAS})
    nombre = next((c for c in crudo.columns if _norm(c) == "scientificname"), None)
    if nombre is not None:  # como la API: sin species (p. ej. a género), el scientificName publicado
        out["especie"] = out["especie"].where(out["especie"].str.strip() != "", crudo[nombre])
    estado = next((c for c in crudo.columns if _norm(c) == "occurrencestatus"), None)
    if estado is not None and crudo[estado].str.strip().str.upper().eq("ABSENT").any():
        warnings.warn(f"{Path(ruta).name}: {int(crudo[estado].str.strip().str.upper().eq('ABSENT').sum())} "
                      "registros con occurrenceStatus ABSENT (ausencias); pide la descarga con "
                      "occurrenceStatus = PRESENT o pregunta al usuario.", UserWarning, stacklevel=2)
    out["lat"] = _numero(out["lat"], "latitud")
    out["lon"] = _numero(out["lon"], "longitud")
    sin_id = out["id_registro"].str.strip() == ""
    prefijo = re.sub(r"[^a-z0-9]+", "-", _norm_texto(fuente)).strip("-") or "campo"
    out.loc[sin_id, "id_registro"] = [f"{prefijo}-{i + 1}" for i in np.flatnonzero(sin_id)]
    out["fuente"] = fuente
    extras = {"url_origen": "urlorigen"} if prefijo != "campo" else {}
    extras.update({k: _norm(k) for k in EXTRAS_GBIF})
    for nombre, norm in extras.items():
        c = next((c for c in crudo.columns if _norm(c) == norm), None)
        if c is not None:
            out[nombre] = crudo[c]
    out = out[[c for c in out.columns if c in COLUMNAS or c in extras]].reset_index(drop=True)
    if "informationWithheld" in out:
        out["coord_oculta"] = out["informationWithheld"].map(coordenada_oculta).astype(bool)
    out.attrs["codificacion"] = codificacion
    return out


def _clave(nombre) -> str:
    """Nombre para comparar: sin autor entre paréntesis ni año, espacios simples, minúsculas."""
    return _limpiar(nombre if isinstance(nombre, str) else "").lower()


def _claves_aprobadas(aprobados: dict[str, str]) -> dict[str, str]:
    claves = {_clave(a): a for a in aprobados.values()}  # el nombre aceptado se queda igual
    claves.update({_clave(o): a for o, a in aprobados.items()})  # el original manda si choca
    return claves


_EPITETO = re.compile(r"^[a-z][a-z-]+$")
_NO_EPITETO = {"x", "complex", "group", "var", "subsp", "ssp", "forma", "agg"}  # rangos o híbridos, no subespecies


def binomio_de_trinomio(nombre) -> str | None:
    """"Género especie subespecie" -> "Género especie"; None para cualquier otra forma.

    Solo un tercer epíteto en minúsculas (no "x" de híbrido): "×", "?", cf., aff., sensu lato,
    autores o más de tres palabras no se adivinan.
    """
    palabras = _limpiar(nombre if isinstance(nombre, str) else "").split()
    if len(palabras) == 3 and _EPITETO.match(palabras[2]) and palabras[2] not in _NO_EPITETO:
        return " ".join(palabras[:2])
    return None


def nombre_aprobado(nombre, claves: dict[str, str], subir_a_especie: bool = False) -> tuple[str | None, bool]:
    """(nombre aceptado, llevado a especie) según las claves de _claves_aprobadas; (None, False) si no hay.

    Con `subir_a_especie` (solo nombres de iNaturalist: descendientes del taxón consultado), un
    trinomio cuyo binomio está aprobado se lleva al nombre aceptado de esa especie.
    """
    k = _clave(nombre)
    if k in claves:
        return claves[k], False
    binomio = binomio_de_trinomio(nombre) if subir_a_especie else None
    if binomio and _clave(binomio) in claves:
        return claves[_clave(binomio)], True
    return None, False


def armonizar_especies(df: pd.DataFrame, aprobados: dict[str, str]) -> tuple[pd.DataFrame, list[str], list[str]]:
    """Pone en `especie` el nombre aceptado aprobado (Aprobación 2) y deja el publicado en `especie_publicada`.

    `aprobados`: original -> aceptado de mapasbio.taxonomia.nombres_aprobados. Se aplica a todas las
    fuentes antes de marcar, para que duplicados y atípicos se calculen por especie y la leyenda no
    muestre sinónimos como especies aparte. Los nombres sin aprobación se dejan tal cual; un
    trinomio solo se lleva a la especie aprobada si viene de iNaturalist (ver nombre_aprobado).
    Si `especie_publicada` ya existe (otra corrida), se parte de ella: nunca se pierde el nombre publicado.
    Devuelve (tabla, cambios, sin_aprobar): textos para la bitácora y el informe, con conteos.
    """
    out = df.copy()
    especie = out["especie"].fillna("").astype(str)
    if "especie_publicada" in out:
        previa = out["especie_publicada"].fillna("").astype(str)
        especie = previa.where(previa != "", especie)
    claves = _claves_aprobadas(aprobados)
    inat = out["fuente"].fillna("").astype(str).str.lower().eq("inaturalist") if "fuente" in out \
        else pd.Series(False, index=out.index)
    resultado = [nombre_aprobado(e, claves, i) for e, i in zip(especie, inat)]
    out["especie_publicada"] = especie
    out["especie"] = [a if a else e for (a, _), e in zip(resultado, especie)]
    cambios, sin_aprobar = {}, {}
    for e, (a, a_especie) in zip(especie, resultado):
        if a is None:
            sin_aprobar[e] = sin_aprobar.get(e, 0) + 1
        elif a != e:
            cambios[(e, a, a_especie)] = cambios.get((e, a, a_especie), 0) + 1
    registros = lambda n: f"{n} {'registro' if n == 1 else 'registros'}"
    return (out,
            [f"{e} -> {a} ({registros(n)}{'; llevado a rango de especie' if s else ''})"
             for (e, a, s), n in cambios.items()],
            [f"{e or '(sin nombre)'} ({registros(n)})" for e, n in sin_aprobar.items()])


def _haversine_km(lat, lon, lat0, lon0):
    la, lo, la0, lo0 = map(np.radians, (lat, lon, lat0, lon0))
    a = np.sin((la - la0) / 2) ** 2 + np.cos(la0) * np.cos(la) * np.sin((lo - lo0) / 2) ** 2
    return 12742 * np.arcsin(np.sqrt(a))


def _vecino_mas_cercano_km(lat: np.ndarray, lon: np.ndarray, bloque: int = 500) -> np.ndarray:
    # shortcut: matriz por bloques (n x bloque); con más de ~50 000 coordenadas usar un índice espacial
    salida = np.empty(len(lat))
    for i in range(0, len(lat), bloque):
        d = _haversine_km(lat[None, :], lon[None, :], lat[i:i + bloque, None], lon[i:i + bloque, None])
        d[np.arange(d.shape[0]), np.arange(i, i + d.shape[0])] = np.inf
        salida[i:i + bloque] = d.min(axis=1)
    return salida


def _ids_unicos(df: pd.DataFrame) -> None:
    """ValueError si un id_registro se repite (p. ej. un gbifID igual a un id de iNaturalist): una corrección
    a mano de ese id movería o borraría los dos. No se cambian los id aquí: las correcciones guardadas los usan."""
    ids = df["id_registro"].fillna("").astype(str).str.strip()
    rep = df[(ids != "") & ids.duplicated(keep=False)]
    if len(rep):
        fuentes = rep.groupby(ids[rep.index], sort=True)["fuente"].agg(
            lambda f: ", ".join(dict.fromkeys(f.astype(str)))) if "fuente" in rep else ids[rep.index].value_counts()
        det = "; ".join(f"{k} ({v})" for k, v in list(fuentes.items())[:10])
        raise ValueError(f"{fuentes.size} id_registro repetidos al unir las fuentes: {det}. Una corrección a mano de "
                         "uno de ellos afectaría a todos. Pregunta al usuario cómo distinguirlos (p. ej. un "
                         "prefijo de fuente en una de ellas, 'gbif-123'; si son varios archivos de campo, una fuente distinta por "
                         "archivo en MANUALES) antes de marcar; no los cambies sin su "
                         "aprobación ni si ya hay correcciones a mano de esos registros.")


def _periodo(fecha) -> tuple:
    """(inicio, fin) que cubre una fecha completa, solo año y mes, solo año o un intervalo "a/b" de GBIF;
    (NaT, NaT) si no se lee."""
    texto = "" if pd.isna(fecha) else str(fecha).strip()
    if "/" in texto:
        a, _, b = texto.partition("/")
        return _periodo(a)[0], _periodo(b)[1]
    if re.fullmatch(r"\d{4}", texto):
        return pd.Timestamp(f"{texto}-01-01"), pd.Timestamp(f"{texto}-12-31")
    if re.fullmatch(r"\d{4}-\d{2}", texto):
        inicio = pd.to_datetime(texto + "-01", errors="coerce", format="%Y-%m-%d")
        return inicio, inicio + pd.offsets.MonthEnd(0)
    dia = pd.to_datetime(texto[:10], errors="coerce", format="%Y-%m-%d")
    return dia, dia


def marcar_registros(df: pd.DataFrame, fechas: tuple[str, str] | None = None,
                     umbral_incertidumbre_m: float = 10000, decimales_duplicado: int = 4,
                     umbral_atipico_km: float = 100) -> pd.DataFrame:
    """Marca (no borra) cada registro con los motivos de MOTIVOS.

    decimales_duplicado: distancia para duplicados entre registros de la misma especie y fecha,
    4 ≈ 11 m, 3 ≈ 110 m (se mide la distancia real, no la coordenada redondeada).
    umbral_incertidumbre_m: incertidumbre declarada desde la que se marca incertidumbre_alta.
    umbral_atipico_km: atipico_geografico = más lejos que esto del registro más cercano de la misma
    especie (con al menos 10 registros de la especie).
    """
    out = df.copy().reset_index(drop=True)
    if "id_registro" in out:
        _ids_unicos(out)
    lat = pd.to_numeric(out["lat"], errors="coerce")
    lon = pd.to_numeric(out["lon"], errors="coerce")
    ok = lat.notna() & lon.notna()
    m = {"coord_vacia": ~ok}
    m["fuera_de_rango"] = ok & ((lat.abs() > 90) | (lon.abs() > 180))
    m["coord_cero"] = ok & (lat == 0) & (lon == 0)
    # aproximación; capitales, centroides e instituciones los marca mapasbio.sospechosas
    m["precision_baja"] = ok & (lat.round(2) == lat) & (lon.round(2) == lon)
    # Duplicados por distancia real dentro de cada (especie, fecha): redondear partía pares a milímetros
    # de distancia en celdas distintas (19.3695 -> 19.370, 19.3694998 -> 19.369; segunda corrida real).
    umbral_m = 111_320 / 10 ** decimales_duplicado
    # copia que enlaza al registro original ya presente (p. ej. SNIB -> iNat o GBIF)
    copia = pd.Series(False, index=out.index)
    if "url_origen" in out:
        url = out["url_origen"].fillna("").astype(str)
        fuente = out["fuente"].astype(str).str.lower()
        for patron, nombre in ((r"inaturalist\.org/observations/(\d+)", "inaturalist"),
                               (r"gbif\.org/occurrence/(\d+)", "gbif")):
            enlazada = url.str.extract(patron)[0]
            # solo originales con coordenada utilizable: si no, la copia es la única ubicación que queda
            util = ok & ~m["fuera_de_rango"] & ~m["coord_cero"]
            presentes = set(out.loc[(fuente == nombre) & util, "id_registro"].astype(str))
            copia = copia | enlazada.isin(presentes)
    grupo = pd.Series(-1, index=out.index)
    m["duplicado"] = ok & copia
    fechas_str = out["fecha"].fillna("").astype(str)
    for _, idx in out[ok].groupby([out["especie"].astype(str), fechas_str]).groups.items():
        reps = []  # (índice del primero, lat, lon)
        # las copias al final: nunca son el registro que se conserva si su original está (sin importar el orden)
        for i in sorted(idx, key=lambda i: bool(copia[i])):
            for k, la, lo in reps:
                if _haversine_km(lat[i], lon[i], la, lo) * 1000 <= umbral_m:
                    grupo[i] = k
                    m["duplicado"][i] = True
                    break
            else:
                reps.append((i, lat[i], lon[i]))
                grupo[i] = i
    # Distancia al vecino más cercano (otra coordenada de la misma especie). La distancia al centro de
    # los registros marcaba zonas enteras de la distribución nativa cuando los datos se concentran
    # en una ciudad (primera corrida real: 187 registros del suroeste de Yucatán).
    atip = pd.Series(False, index=out.index)
    valido = ok & ~m["fuera_de_rango"]
    for _, idx in out[valido].groupby("especie").groups.items():
        if len(idx) < 10:
            continue
        coords = pd.DataFrame({"a": lat[idx], "o": lon[idx]})
        unicas = coords.drop_duplicates().to_numpy()  # las copias exactas no cuentan como vecinas
        if len(unicas) < 2:
            continue
        cercano = _vecino_mas_cercano_km(unicas[:, 0], unicas[:, 1])
        lejos = {tuple(c) for c, d in zip(unicas, cercano) if d > umbral_atipico_km}
        atip[idx] = [(a, o) in lejos for a, o in zip(coords.a, coords.o)]
    m["atipico_geografico"] = atip
    fdt = pd.Series(False, index=out.index)
    desconocida = pd.Series(False, index=out.index)
    if fechas and any(fechas):
        periodos = out["fecha"].map(_periodo)
        ini, fin = periodos.str[0], periodos.str[1]
        a0 = pd.Timestamp(fechas[0]) if fechas[0] else pd.Timestamp.min  # None: ese extremo queda abierto
        a1 = pd.Timestamp(fechas[1]) if fechas[1] else pd.Timestamp.max
        leida = ini.notna()
        fdt = leida & ((fin < a0) | (ini > a1))  # todo el periodo de la fecha queda fuera
        desconocida = ~fdt & ~(leida & (ini >= a0) & (fin <= a1))  # sin fecha legible o a caballo del límite
    m["fuera_de_fechas"] = fdt
    m["fecha_desconocida"] = desconocida
    # columna coord_oculta de las descargas; leída de CSV y unida con campo puede ser texto o NaN
    oculta = out["coord_oculta"] if "coord_oculta" in out else pd.Series(False, index=out.index)
    oculta = oculta.astype(str).str.strip().str.lower().isin(["true", "1"])
    # una copia (p. ej. GBIF) de un registro oculto lleva la misma coordenada desplazada
    m["coord_oculta"] = oculta | (ok & oculta.groupby(grupo).transform("any"))  # grupo de duplicados de arriba
    incert = pd.to_numeric(out["incertidumbre_m"], errors="coerce") if "incertidumbre_m" in out \
        else pd.Series(np.nan, index=out.index)
    m["incertidumbre_alta"] = ok & (incert >= umbral_incertidumbre_m)
    base = out["basisOfRecord"] if "basisOfRecord" in out else pd.Series("", index=out.index)
    m["base_no_silvestre"] = base.fillna("").astype(str).str.strip().str.upper().isin(
        ["FOSSIL_SPECIMEN", "LIVING_SPECIMEN"])  # fósiles; zoológicos y jardines botánicos
    for k in MOTIVOS:
        out[f"marca_{k}"] = m[k].astype(bool)
    marcas = pd.DataFrame({k: _marca(out, k) for k in MOTIVOS_EXCLUIBLES})  # conserva las marcas previas de QGIS
    out["motivos"] = marcas.apply(lambda r: "; ".join(k for k in MOTIVOS_EXCLUIBLES if r[k]), axis=1)
    return out


def _marca(df: pd.DataFrame, motivo: str) -> pd.Series:
    """Columna marca_<motivo>; si falta, nadie está marcado."""
    col = f"marca_{motivo}"
    return df[col].fillna(False).astype(bool) if col in df else pd.Series(False, index=df.index)


def agregar_motivo(out: pd.DataFrame, motivo: str) -> pd.DataFrame:
    """Pone o quita `motivo` en `motivos` según marca_<motivo>; repetirlo no lo duplica."""
    previos = out["motivos"].fillna("").astype(str) if "motivos" in out else pd.Series("", index=out.index)
    out["motivos"] = ["; ".join([x for x in m.split("; ") if x and x != motivo] + ([motivo] if s else []))
                      for m, s in zip(previos, _marca(out, motivo))]
    return out


def _validar(motivos: list[str]) -> None:
    desconocidos = [x for x in motivos if x not in MOTIVOS_EXCLUIBLES]
    if desconocidos:
        raise ValueError(f"Motivos desconocidos: {desconocidos}")


def aplicar_exclusiones(df: pd.DataFrame, motivos_aprobados: list[str]) -> pd.DataFrame:
    _validar(motivos_aprobados)
    quitar = pd.Series(False, index=df.index)
    for k in motivos_aprobados:
        quitar |= _marca(df, k)
    return df[~quitar].reset_index(drop=True)


def resumen(df: pd.DataFrame) -> dict[str, int]:
    return {k: int(_marca(df, k).sum()) for k in MOTIVOS_EXCLUIBLES}


# umbrales que redactar_metodos sabe reportar (mismos nombres que los argumentos de las funciones)
PARAMETROS = ("umbral_incertidumbre_m", "decimales_duplicado", "umbral_atipico_km",
              "margen_en_mar_m", "margen_fuera_del_area_m", "fechas",
              "umbral_capital_m", "umbral_centroide_m", "umbral_institucion_m")


def guardar_depuracion(marcado: pd.DataFrame, limpio: pd.DataFrame,
                       motivos_aprobados: list[str], ruta_proyecto: Path,
                       parametros: dict | None = None, crudos: list[str] | None = None) -> Path:
    """parametros: umbrales con que se marcó (claves de PARAMETROS), para el párrafo de métodos;
    p. ej. {"umbral_incertidumbre_m": 10000, "decimales_duplicado": 4, "umbral_atipico_km": 100,
    "margen_en_mar_m": 2000, "fechas": ["2000-01-01", "2020-12-31"]}.
    crudos: archivos de 00_originales que se unieron (CRUDOS y MANUALES del marcado); el párrafo de
    métodos da solo sus fechas de descarga."""
    _validar(motivos_aprobados)
    if crudos is not None and not (isinstance(crudos, (list, tuple)) and all(isinstance(c, str) for c in crudos)):
        raise ValueError(f"crudos: {crudos!r}; usa la lista de nombres de archivo de 00_originales.")
    desconocidos = sorted(set(parametros or {}) - set(PARAMETROS))
    if desconocidos:
        raise ValueError(f"Parámetros desconocidos: {desconocidos}; los válidos son {list(PARAMETROS)}")
    for k, v in (parametros or {}).items():
        if k == "fechas":
            if v is not None and not (isinstance(v, (list, tuple)) and len(v) == 2 and any(v) and all(
                    x is None or isinstance(x, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", x) for x in v)):
                raise ValueError(f"Parámetro fechas: {v!r}; usa [inicio, fin] en AAAA-MM-DD (None en el extremo "
                                 "que no hay) o None.")
        elif isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise ValueError(f"Parámetro {k}: {v!r}; debe ser un número (no texto).")
    carpeta = Path(ruta_proyecto) / "02_depuracion"
    carpeta.mkdir(parents=True, exist_ok=True)
    escribir_atomico(carpeta / "registros_marcados.csv", lambda t: marcado.to_csv(t, index=False, encoding="utf-8"))
    destino = carpeta / "limpio.csv"
    escribir_atomico(destino, lambda t: limpio.to_csv(t, index=False, encoding="utf-8"))
    datos = {"motivos": list(motivos_aprobados),
             "conteos": {k: int(_marca(marcado, k).sum()) for k in motivos_aprobados},  # se traslapan
             "total": len(marcado), "conservados": len(limpio)}
    if parametros:
        datos["parametros"] = {k: list(v) if k == "fechas" and v is not None else v
                               for k, v in parametros.items()}
    if crudos is not None:
        datos["crudos"] = list(crudos)
    escribir_atomico(carpeta / "exclusiones.json",
                     lambda t: t.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8"))
    return destino
