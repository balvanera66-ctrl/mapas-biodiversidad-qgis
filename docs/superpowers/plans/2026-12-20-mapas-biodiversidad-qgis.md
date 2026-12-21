# Mapas de biodiversidad con QGIS (v1) — Plan de construcción

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un plugin público de Claude Code (skill coordinadora + 6 subagentes + scripts Python/PyQGIS) que lleva de "especies + área + CSV de campo" a un mapa estático de publicación, con aprobación del usuario en cada fase.

**Architecture:** La skill y los subagentes son archivos Markdown que dirigen el trabajo. El trabajo pesado lo hacen funciones Python pequeñas en el paquete `mapasbio`: las partes puras (taxonomía, descarga, depuración, revisión, satélite) corren con Python normal y tienen pruebas sin QGIS; las partes de QGIS (`mapasbio/qgis/`) corren con el Python de QGIS y sus pruebas se saltan si QGIS no está instalado. Cada fase escribe en la carpeta del proyecto y en `bitacora.md`.

**Tech Stack:** Python 3.11, pandas, requests, numpy, rasterio, pystac-client (Microsoft Planetary Computer), PyQGIS (QGIS LTR ≥ 3.28), pytest, PyYAML.

**Spec:** `docs/2026-12-20-skill-mapas-qgis-diseno.md`

## Global Constraints

- Idioma de textos, informes, nombres de carpetas y mensajes: español.
- Todo archivo de texto se lee y escribe en UTF-8.
- `00_originales/` nunca se modifica ni se sobrescribe.
- Ningún registro se excluye y ningún nombre se cambia sin aprobación registrada en `bitacora.md`.
- QGIS LTR 3.28 o más reciente; Windows 11 es la plataforma principal.
- Credenciales (GBIF u otras) nunca se escriben en archivos del proyecto ni del repositorio.
- Exportación: PNG a 300 ppp + PDF + `.qgz`.
- SRC por defecto: EPSG:6372 para México completo o áreas que cruzan zonas UTM; UTM WGS84 de la zona para áreas pequeñas.
- Licencia MIT. Nombre del plugin: `mapas-biodiversidad-qgis`.
- Nada de pasos que oculten el uso de IA; el revisor redacta la declaración de uso.
- El repositorio se construye en una carpeta durable elegida por el usuario (no en la carpeta temporal de la sesión). Publicar en GitHub solo con permiso explícito del usuario (Task 12).

## Review Focus

1. CSV de campo con coma decimal, encabezados en español (`latitud`, `longitud`) o coordenadas en grados-minutos-segundos → se leen bien o se rechazan con mensaje claro, nunca en silencio. (Task 5, `test_leer_csv_campo_*`)
2. Nombres con autor y año o subespecie (`Bufo marinus (Linnaeus, 1758)`) → se resuelven igual que el binomio. (Task 3, `test_nombre_con_autor`)
3. Sin internet o error del servicio → error claro y nada escrito a medias. (Task 3 y 4, `test_error_de_red_no_escribe`)
4. Área de estudio que cruza zonas UTM → EPSG:6372, no una zona UTM equivocada. (Task 6, `test_src_cruza_zonas`)
5. Repetir una fase → no borra originales ni decisiones ya aprobadas. (Task 2, `test_crear_proyecto_existente_no_sobrescribe`)

---

## Estructura de archivos

```
mapas-biodiversidad-qgis/
  .claude-plugin/plugin.json          # metadatos del plugin
  .claude-plugin/marketplace.json     # para instalar con /plugin
  skills/mapas-biodiversidad/SKILL.md # coordinador
  skills/mapas-biodiversidad/referencias/
      fuentes.md                      # fuentes de registros, capas y autoridades
      plantilla-proyecto.yaml
  agents/taxonomo.md  depurador.md  capas.md  percepcion-remota.md  cartografo.md  revisor.md
  mapasbio/__init__.py
  mapasbio/proyecto.py                # carpeta, config, bitácora
  mapasbio/taxonomia.py               # nombres aceptados
  mapasbio/descarga.py                # GBIF, iNaturalist/NaturaLista
  mapasbio/depuracion.py              # lectura de CSV de campo, marcas, exclusiones
  mapasbio/src.py                     # elección de SRC (puro)
  mapasbio/satelite.py                # STAC, NDVI, composiciones
  mapasbio/revision.py                # revisor y párrafo de métodos
  mapasbio/qgis/capas.py              # PyQGIS: cargar, reproyectar, recortar, tierra/mar
  mapasbio/qgis/mapa.py               # PyQGIS: composición y exportación
  tests/  (un archivo por módulo; tests/qgis/ se salta sin QGIS)
  ejemplos/rhinella-marina-yucatan/proyecto.yaml
  pyproject.toml  README.md  CONTRIBUTING.md  LICENSE
```

---

### Task 1: Esqueleto del repositorio y del plugin

**Files:**
- Create: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `pyproject.toml`, `LICENSE`, `mapasbio/__init__.py`, `tests/conftest.py`
- Test: `tests/test_plugin.py`

**Interfaces:**
- Produces: fixture `tests/conftest.py::qgis_disponible` (bool) y marcador `@pytest.mark.qgis` que salta si `import qgis.core` falla.

- [x] **Step 1:** `git init`, rama `main`.
- [x] **Step 2: Write the failing test** `test_plugin_json_valido`: `plugin.json` carga como JSON, `name == "mapas-biodiversidad-qgis"`, `license == "MIT"`; `marketplace.json` lista un plugin con ese mismo nombre y `source == "./"`.
- [x] **Step 3:** Run `pytest tests/test_plugin.py -v` → FAIL (archivo no existe).
- [x] **Step 4:** Crear los archivos. `pyproject.toml` con dependencias de Tech Stack (sin PyQGIS) y extra `[test]` con pytest.
- [x] **Step 5:** Run `pytest -v` → PASS.
- [x] **Step 6:** Commit `feat: esqueleto del plugin`.

### Task 2: Carpeta de proyecto, configuración y bitácora

**Files:**
- Create: `mapasbio/proyecto.py`, `skills/mapas-biodiversidad/referencias/plantilla-proyecto.yaml`
- Test: `tests/test_proyecto.py`

**Interfaces:**
- Produces:
  - `CARPETAS: tuple[str, ...] = ("00_originales","01_taxonomia","02_depuracion","03_capas/raster","03_capas/vector","04_satelite","05_mapas","scripts","informes")`
  - `crear_proyecto(ruta: Path, config: dict) -> Path` — crea carpetas, `proyecto.yaml`, `bitacora.md`; si ya existe, solo crea lo que falta y no toca nada existente.
  - `cargar_config(ruta: Path) -> dict`
  - `registrar(ruta: Path, accion: str, aprobado: bool = False) -> None` — agrega línea `- [AAAA-MM-DD HH:MM] (APROBADO|ACCIÓN) texto` a `bitacora.md`.
  - `aprobaciones(ruta: Path) -> list[str]` — textos de las líneas APROBADO.
- Plantilla YAML con claves: `especies`, `grupo`, `area` (`bbox: [oeste, sur, este, norte]` o `poligono`), `tipo_mapa`, `destino`, `src` (vacío = automático), `autor`, `institucion`, `fuentes`, `fechas`.

- [x] **Step 1: Write the failing tests:** `test_crear_proyecto_crea_carpetas` (todas las de `CARPETAS` existen); `test_crear_proyecto_existente_no_sobrescribe` (archivo previo en `00_originales/` y `proyecto.yaml` editado siguen idénticos tras segunda llamada); `test_utf8` (autor `"José Peña"` sobrevive ida y vuelta); `test_registrar_y_aprobaciones`.
- [x] **Step 2:** Run `pytest tests/test_proyecto.py -v` → FAIL.
- [x] **Step 3:** Implementar con `pathlib` y `yaml.safe_dump(..., allow_unicode=True)`.
- [x] **Step 4:** Run → PASS.
- [x] **Step 5:** Commit `feat: carpeta de proyecto y bitácora`.

### Task 3: Resolución taxonómica

**Files:**
- Create: `mapasbio/taxonomia.py`
- Test: `tests/test_taxonomia.py`

**Interfaces:**
- Consumes: `registrar` (Task 2).
- Produces:
  - `resolver_nombres(nombres: list[str], obtener=requests.get) -> list[dict]` — una fila por nombre con claves `nombre_original, nombre_aceptado, autoridad, estado, confianza, fuente, fecha_consulta`. `estado` ∈ `ACEPTADO | SINONIMO | REVISAR | NO_ENCONTRADO`.
  - `guardar_tabla(filas: list[dict], ruta_proyecto: Path) -> Path` → `01_taxonomia/nombres.csv`.
- Servicio: `https://api.gbif.org/v1/species/match?name=<nombre>&verbose=true`. Reglas: `matchType == "NONE"` → NO_ENCONTRADO; `matchType == "FUZZY"` o `confidence < 90` o `status == "DOUBTFUL"` → REVISAR; `status` SYNONYM/HETEROTYPIC_SYNONYM/HOMOTYPIC_SYNONYM → SINONIMO con `nombre_aceptado = species`; ACCEPTED → ACEPTADO. `fuente = "GBIF Backbone Taxonomy"`. El subagente taxónomo confirma los REVISAR en el catálogo especializado (Task 10).

- [x] **Step 1: Write the failing tests** con un `obtener` falso que devuelve JSON grabado:
  - `test_sinonimo`: `"Bufo marinus"` → `estado == "SINONIMO"`, `nombre_aceptado == "Rhinella marina"`.
  - `test_fuzzy_revisar`, `test_no_encontrado`.
  - `test_nombre_con_autor`: `"Bufo marinus (Linnaeus, 1758)"` da el mismo resultado que `"Bufo marinus"`.
  - `test_error_de_red_no_escribe`: `obtener` lanza `requests.ConnectionError` → `resolver_nombres` lanza `RuntimeError` con texto que contiene `"sin conexión"` y no se crea `nombres.csv`.
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Implementar; quitar autor/año con regex sobre paréntesis y años antes de consultar.
- [x] **Step 4:** Run → PASS.
- [x] **Step 5:** Commit `feat: resolución taxonómica`.

### Task 4: Descarga de registros

**Files:**
- Create: `mapasbio/descarga.py`
- Test: `tests/test_descarga.py`

**Interfaces:**
- Produces:
  - `COLUMNAS = ["id_registro","especie","lat","lon","fecha","fuente","institucion","incertidumbre_m"]`
  - `descargar_gbif(nombre_aceptado: str, bbox: list[float], obtener=requests.get) -> pd.DataFrame` — `https://api.gbif.org/v1/occurrence/search`, `hasCoordinate=true`, páginas de 300 hasta `endOfRecords`.
  - `descargar_inaturalist(nombre_aceptado: str, bbox: list[float], obtener=requests.get) -> pd.DataFrame` — `https://api.inaturalist.org/v1/observations`, `quality_grade=research`, `per_page=200`, paginación por `id_above`.
  - `guardar_crudo(df, ruta_proyecto, fuente: str) -> Path` → `00_originales/<fuente>_<fecha>.csv`; nunca sobrescribe (agrega sufijo).
- SNIB-CONABIO y UNAM: importación manual del CSV que el usuario baja; documentado en `fuentes.md` (Task 10).

- [x] **Step 1: Write the failing tests:** `test_gbif_paginacion` (dos páginas falsas → filas sumadas, columnas == `COLUMNAS`); `test_inat_normaliza_columnas`; `test_sin_resultados` (DataFrame vacío con `COLUMNAS`); `test_error_de_red_no_escribe`; `test_guardar_crudo_no_sobrescribe`.
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Implementar.
- [x] **Step 4:** Run → PASS.
- [x] **Step 5:** Commit `feat: descarga GBIF e iNaturalist`.

### Task 5: Lectura del CSV de campo y depuración

**Files:**
- Create: `mapasbio/depuracion.py`
- Test: `tests/test_depuracion.py`

**Interfaces:**
- Consumes: `COLUMNAS` (Task 4), `aprobaciones` (Task 2).
- Produces:
  - `leer_csv_campo(ruta: Path) -> pd.DataFrame` — devuelve `COLUMNAS` (`fuente="campo"`); reconoce `lat|latitud|latitude|decimalLatitude` y equivalentes de longitud; acepta coma decimal; si detecta grados-minutos-segundos lanza `ValueError` con texto `"grados, minutos y segundos"`.
  - `MOTIVOS = ("coord_vacia","fuera_de_rango","coord_cero","precision_baja","duplicado","atipico_geografico","fuera_de_fechas")`
  - `precision_baja` = lat y lon con ≤ 2 decimales: señal típica de centroides de país/estado y sedes de colecciones. shortcut: aproximación sin tabla de centroides; agregar tabla de centroides e instituciones en v2.
  - `marcar_registros(df, fechas: tuple[str, str] | None = None) -> pd.DataFrame` — agrega una columna booleana `marca_<motivo>` por motivo y `motivos` (texto). No quita filas.
  - `aplicar_exclusiones(df, motivos_aprobados: list[str]) -> pd.DataFrame` — quita solo filas marcadas por motivos aprobados.
  - `resumen(df) -> dict[str, int]` — conteo por motivo para el informe.
- Reglas: duplicado = misma `especie`, `lat`/`lon` redondeados a 4 decimales y misma `fecha` (se conserva el primero). Atípico geográfico = distancia al punto mediano de la especie > mediana + 3·MAD (solo si la especie tiene ≥ 10 registros). Punto en el mar y centroides se marcan en Task 6 (necesitan capas).

- [x] **Step 1: Write the failing tests:** `test_leer_csv_campo_coma_decimal`, `test_leer_csv_campo_encabezados_espanol`, `test_leer_csv_campo_dms_rechaza`; uno por cada motivo (`test_marca_coord_cero`, etc.); `test_marcar_no_quita_filas` (`len` igual); `test_aplicar_solo_aprobados` (marcado por `duplicado` sin aprobar sigue presente).
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Implementar con pandas/numpy.
- [x] **Step 4:** Run → PASS.
- [x] **Step 5:** Commit `feat: depuración de registros`.

### Task 6: SRC y capas con PyQGIS

**Files:**
- Create: `mapasbio/src.py`, `mapasbio/qgis/__init__.py`, `mapasbio/qgis/capas.py`
- Test: `tests/test_src.py`, `tests/qgis/test_capas.py`

**Interfaces:**
- Produces:
  - `elegir_src(bbox: list[float]) -> tuple[str, str]` — `(codigo_epsg, razon)`. Si el bbox cabe en una sola zona UTM y mide < 6° de ancho → `EPSG:326NN` (norte) o `EPSG:327NN` (sur); si está dentro de México y cruza zonas → `EPSG:6372`; fuera de México y cruzando zonas → `EPSG:4326` con razón que pide confirmar.
  - `cargar_puntos(csv: Path, crs_destino: str) -> QgsVectorLayer`
  - `reproyectar(capa_ruta: Path, crs: str, salida: Path) -> Path` (vector o raster, vía `processing.run`)
  - `recortar(capa_ruta: Path, mascara: Path, salida: Path) -> Path`
  - `marcar_en_mar(df: pd.DataFrame, tierra: Path) -> pd.DataFrame` — agrega `marca_en_mar`.
  - `registrar_capa(ruta_proyecto, ruta_capa, crs, fuente, licencia) -> None` — agrega a `03_capas/capas.json` (lista de `{ruta, crs, fuente, licencia, fecha}`).
  - Script de arranque `mapasbio/qgis/correr.py` que inicializa `QgsApplication` sin interfaz y `processing`; documentar cómo invocarlo con `python-qgis-ltr.bat` de OSGeo4W.

- [x] **Step 1: Write the failing tests:** `test_src_area_chica` (bbox en Yucatán dentro de zona 16 → `EPSG:32616`); `test_src_cruza_zonas` (bbox de todo México → `EPSG:6372`); `test_src_fuera_mexico_pide_confirmar`. En `tests/qgis/` (marcados `qgis`): `test_reproyectar_cambia_crs`, `test_recortar_reduce_extension`, `test_marcar_en_mar`.
- [x] **Step 2:** Run `pytest tests/test_src.py -v` → FAIL.
- [x] **Step 3:** Implementar.
- [x] **Step 4:** Run `pytest -v` → PASS (QGIS: saltadas si no está instalado; correr con el Python de QGIS cuando esté).
- [x] **Step 5:** Commit `feat: SRC y geoprocesos`.

### Task 7: Percepción remota

**Files:**
- Create: `mapasbio/satelite.py`
- Test: `tests/test_satelite.py`

**Interfaces:**
- Produces:
  - `buscar_escenas(bbox, fechas: tuple[str, str], coleccion: str, max_nubes: int = 20) -> list[dict]` — STAC de Planetary Computer; `coleccion` ∈ `"sentinel-2-l2a" | "landsat-c2-l2"`; devuelve `id, fecha, nubes, assets`.
  - `ndvi(rojo: np.ndarray, nir: np.ndarray) -> np.ndarray` — `(nir-rojo)/(nir+rojo)`, NaN donde la suma es 0.
  - `componer(escena: dict, bandas: list[str], bbox, salida: Path) -> Path` — GeoTIFF recortado con máscara de nubes (SCL para Sentinel-2, QA_PIXEL para Landsat).
  - `COMPOSICIONES = {"color_natural": {...}, "falso_color": {...}}` por colección.

- [x] **Step 1: Write the failing tests:** `test_ndvi_valores` (rojo 0.1, nir 0.5 → 0.6667 ± 1e-4); `test_ndvi_division_cero`; `test_buscar_escenas_filtra_nubes` (cliente STAC falso).
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Implementar con `pystac-client` + `planetary-computer` + `rasterio`.
- [x] **Step 4:** Run → PASS.
- [x] **Step 5:** Commit `feat: percepción remota`.

### Task 8: Composición del mapa y exportación

**Files:**
- Create: `mapasbio/qgis/mapa.py`
- Test: `tests/qgis/test_mapa.py`

**Interfaces:**
- Consumes: `cargar_config` (Task 2), `capas.json` (Task 6).
- Produces:
  - `ELEMENTOS_OBLIGATORIOS = ("titulo","mapa","escala","norte","leyenda","cuadricula","mapa_ubicacion","src","fuentes","autor")`
  - `componer_mapa(ruta_proyecto: Path, opciones: dict) -> dict` — crea `05_mapas/mapa.qgz`, `mapa.png` (300 ppp), `mapa.pdf`; devuelve `{"qgz","png","pdf","faltantes"}`.
  - `verificar_layout(layout: QgsPrintLayout) -> list[str]` — elementos de `ELEMENTOS_OBLIGATORIOS` sin encontrar (identificados por `id` del ítem).
  - `agregar_silueta(layout, imagen: Path, credito: str) -> None` y registro en `05_mapas/creditos.csv`.
- Estilo: paleta apta para daltonismo (Okabe-Ito para categorías), tipografía sans sobria, metadatos del `.qgz` con autor e institución de `proyecto.yaml`.

- [x] **Step 1: Write the failing tests** (marcados `qgis`): `test_componer_mapa_exporta` (existen los 3 archivos; PNG con DPI 300 leído de metadatos); `test_sin_faltantes` (`faltantes == []`); `test_verificar_layout_detecta_faltante` (layout sin escala → `["escala"]`); `test_metadatos_autor`.
- [x] **Step 2:** Run → FAIL (o SKIP sin QGIS).
- [x] **Step 3:** Implementar con `QgsPrintLayout`, `QgsLayoutItemMap`, `QgsLayoutItemScaleBar`, `QgsLayoutItemLegend`, `QgsLayoutItemPicture`, `QgsLayoutExporter`.
- [x] **Step 4:** Run con el Python de QGIS → PASS.
- [x] **Step 5:** Commit `feat: composición y exportación del mapa`.

### Task 9: Revisor de calidad y párrafo de métodos

**Files:**
- Create: `mapasbio/revision.py`
- Test: `tests/test_revision.py`

**Interfaces:**
- Consumes: `aprobaciones` (Task 2), `01_taxonomia/nombres.csv` (Task 3), `02_depuracion/` (Task 5), `03_capas/capas.json` (Task 6), `05_mapas/` (Task 8).
- Produces:
  - `Problema = TypedDict("Problema", {"gravedad": str, "tema": str, "detalle": str})`, `gravedad` ∈ `ALTA | MEDIA | BAJA`.
  - `revisar_proyecto(ruta: Path) -> list[Problema]` ordenada por gravedad. Revisa: nombres en REVISAR/NO_ENCONTRADO (ALTA); exclusiones sin aprobación en bitácora (ALTA); capas con SRC distinto al del proyecto (MEDIA); capas sin fuente o licencia (MEDIA); faltan exportaciones o `faltantes` no vacío (ALTA); imágenes sin crédito (MEDIA); scripts ausentes en `scripts/` (BAJA).
  - `redactar_metodos(ruta: Path) -> str` — párrafo en español con fuentes y fechas de descarga, autoridad taxonómica, criterios y conteos de depuración, SRC, software (QGIS versión) y la frase de uso de IA: "El procesamiento y la cartografía se apoyaron en Claude (Anthropic) mediante el plugin mapas-biodiversidad-qgis; todas las decisiones fueron revisadas y aprobadas por los autores."
  - `escribir_informe(ruta, problemas, metodos) -> Path` → `informes/revision.md`.

- [x] **Step 1: Write the failing tests:** un proyecto de ejemplo en `tmp_path` por cada regla (`test_detecta_nombre_sin_resolver`, `test_detecta_exclusion_sin_aprobar`, `test_detecta_src_distinto`, …); `test_proyecto_limpio_sin_problemas`; `test_metodos_incluye_ia_y_fuentes`.
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Implementar.
- [x] **Step 4:** Run → PASS.
- [x] **Step 5:** Commit `feat: revisor de calidad`.

### Task 10: Skill coordinadora y subagentes

**Files:**
- Create: `skills/mapas-biodiversidad/SKILL.md`, `skills/mapas-biodiversidad/referencias/fuentes.md`, `agents/{taxonomo,depurador,capas,percepcion-remota,cartografo,revisor}.md`
- Test: `tests/test_agentes.py`

**Interfaces:**
- Consumes: todas las funciones de Tasks 2–9 por nombre.
- `SKILL.md`: frontmatter `name: mapas-biodiversidad` y `description` en español que se active con "mapa de distribución", "mapa de especies", "QGIS", "depurar registros", "GBIF". Cuerpo: entrevista inicial (campos de `proyecto.yaml`), orden de fases, los **6 puntos de aprobación** de la sección 5.3 del diseño (texto exacto de qué se muestra en cada uno), regla "si hay duda del flujo, pregunta", regla "registra todo en bitácora", cómo invocar el Python de QGIS.
- Cada agente: frontmatter `name`, `description`, `tools`; cuerpo con qué funciones usa, qué escribe, formato de su informe (conteos + ejemplos + qué necesita aprobar) y "no borra ni cambia nada sin aprobación". `taxonomo.md` incluye cómo confirmar REVISAR en World Spider Catalog, The Reptile Database, Amphibian Species of the World, World Flora Online/POWO. `revisor.md` no corrige: solo reporta.
- `fuentes.md`: URL, licencia y cómo citar de GBIF, iNaturalist/NaturaLista, SNIB-CONABIO, datos abiertos UNAM, INEGI, Natural Earth, WorldClim, CONANP/WDPA, PhyloPic, Planetary Computer, y los catálogos taxonómicos.

- [x] **Step 1: Write the failing test** `test_frontmatter_agentes`: cada `.md` en `agents/` tiene `name`, `description`, `tools`; `name` == nombre del archivo; `SKILL.md` menciona los 6 agentes por nombre y contiene 6 encabezados `Aprobación`.
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Escribir los archivos.
- [x] **Step 4:** Run → PASS.
- [x] **Step 5:** Commit `feat: skill coordinadora y subagentes`.

### Task 11: Ejemplo de punta a punta y documentación

**Files:**
- Create: `ejemplos/rhinella-marina-yucatan/proyecto.yaml`, `README.md`, `CONTRIBUTING.md`
- Test: `tests/test_ejemplo.py`

**Interfaces:**
- Consumes: todo lo anterior.
- Ejemplo: `especies: ["Bufo marinus"]`, `grupo: anfibios`, `bbox: [-92.5, 17.8, -86.7, 21.7]` (península de Yucatán), fuentes GBIF + iNaturalist, `tipo_mapa: distribucion`.
- README (español): qué hace, requisitos (QGIS LTR ≥ 3.28, Python 3.11), instalación con `/plugin marketplace add <usuario>/mapas-biodiversidad-qgis` y `/plugin install`, un ejemplo de uso, sección "Uso de IA en publicaciones", hoja de ruta v2.
- CONTRIBUTING: cómo correr pruebas, cómo agregar una fuente de datos (función en `descarga.py` que devuelva `COLUMNAS` + entrada en `fuentes.md` + prueba), cómo agregar una autoridad taxonómica.

- [x] **Step 1: Write the failing test** `test_ejemplo_fases_puras` (con red falsa grabada): crear proyecto → resolver nombres (Bufo marinus → Rhinella marina) → descargar → marcar → aplicar exclusiones aprobadas → `revisar_proyecto` sin problemas ALTA de taxonomía/depuración.
- [x] **Step 2:** Run → FAIL. **Step 3:** completar lo que falte. **Step 4:** Run → PASS.
- [x] **Step 5 (manual, requiere QGIS instalado por el usuario):** correr el ejemplo completo desde Claude Code con la skill cargada desde la carpeta del repo (`claude --plugin-dir .`), pasar los 6 puntos de aprobación y revisar `05_mapas/mapa.png` con el usuario.
- [x] **Step 6:** Commit `docs: ejemplo, README y guía de contribución`.

### Task 12: Publicación en GitHub (solo con permiso explícito)

- [x] **Step 1:** Preguntar al usuario nombre del repositorio y cuenta; confirmar que será **público**.
- [x] **Step 2:** Con su "sí": `gh repo create <cuenta>/mapas-biodiversidad-qgis --public --source . --push`.
- [ ] **Step 3:** Verificar desde otra carpeta: `/plugin marketplace add <cuenta>/mapas-biodiversidad-qgis` lista el plugin.
