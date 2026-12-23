# Modelos de distribución — Plan de construcción

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Estimar con Maxent dónde hay clima adecuado para una especie, validarlo por zonas y entregar los mapas y los
métodos para un artículo y las zonas para muestrear.

**Architecture:** Python normal baja el recorte de CHELSA y la densidad de registros del grupo en GBIF, propone las
decisiones, y solo con la línea aprobada entrena, valida y escribe en `07_modelos/<especie>/`. El Python de QGIS arma dos
mapas en subcarpetas propias con `componer_mapa`, sin tocar `05_mapas/`.

**Tech Stack:** `elapid` 1.0.4 (MIT, opcional; trae scikit-learn, geopandas y matplotlib), rasterio, pandas, PyQGIS 3.44,
pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-modelos-distribucion-design.md`

## Global Constraints

- Español en textos, errores y nombres; UTF-8 explícito; `from __future__ import annotations`. Todo módulo de `mapasbio`
  importa en Python 3.9 y **sin `elapid`**: `elapid`, `sklearn`, `geopandas` y `matplotlib` se importan dentro de las
  funciones. Sin ellos: `RuntimeError` que dice `pip install "mapasbio[modelos]"` y Python 3.11.
- Las pruebas no usan red: `obtener` falso o archivos locales. Las que necesitan `elapid` usan `pytest.importorskip`.
- Nada se instala en el Python del usuario ni en el de QGIS. Las pruebas con `elapid` corren en el entorno desechable que
  da el controlador.
- El código nunca registra una aprobación. Sin la línea aprobada no se entrena.
- Ningún archivo de `07_modelos/` lleva coordenadas ni `id_registro` de los registros. A GBIF nunca se envían coordenadas de
  registros; solo claves de taxón y el rectángulo del área.
- `00_originales/` solo recibe archivos nuevos. `limpio.csv` y `05_mapas/` no se modifican. No escribir en `mapas/`: probar
  sobre copias. Escritura atómica con `proyecto.escribir_atomico`.
- "Idoneidad climática relativa", nunca "probabilidad de presencia". Nunca se escribe una categoría de la UICN.
- Commits locales en la rama `paso-4`. **Sin push.**

## Review Focus

1. Un mosaico de GBIF falla y se cuenta como "nadie ha buscado" → debe detenerse; solo 204 es cero (Task 2).
2. Todos los registros caen en una sola zona, o una zona queda con uno o dos → se unen zonas o no se modela, con el motivo
   (Task 3).
3. `area.poligono` vacío, con otro SRC o con ruta inexistente → usa el rectángulo, reproyecta o lo dice (Task 4).
4. Se corrige un registro después de aprobar → no corre con la aprobación vieja, y el revisor avisa si ya había modelo
   (Tasks 4 y 6).
5. Proyecto anterior, sin `07_modelos/` ni `elapid` → todo lo demás funciona igual (Tasks 5 y 6).

---

### Task 1: Clima de CHELSA

**Files:**
- Create: `mapasbio/clima.py`
- Modify: `skills/mapas-biodiversidad/referencias/fuentes.md`, `agents/capas.md`
- Test: `tests/test_clima.py`

**Interfaces:**
- Produces: `VARIABLES: dict[str, str]` (15, en orden de preferencia: `bio01, bio12, bio04, bio15, bio05, bio06, bio07, bio02,
  bio03, bio13, bio14, bio16, bio17, bio10, bio11`; valor = nombre en español);
  `bajar_clima(ruta: Path, bbox: list[float], abrir=rasterio.open) -> dict[str, Path]`;
  `leer_pila(archivos: dict[str, Path]) -> tuple[np.ndarray, Affine]` (float32 `(n, alto, ancho)` ya en unidades reales).

- [ ] **Step 1: Pruebas que fallan** (`abrir` devuelve un GeoTIFF mundial chico hecho en `tmp_path`, uint16, escala 0.1,
  desplazamiento −273.15, nodata 65535)

```python
def test_recorte_alineado():      # bbox (-92.51, 17.83, -86.7, 21.7): los bordes del recorte caen en la rejilla original
def test_unidades_reales():       # crudo 3000 → 26.85 °C; nodata → NaN
def test_no_baja_dos_veces():     # segunda llamada con el mismo bbox: abrir no se llama
def test_bbox_distinto_archivo_nuevo():  # no sobrescribe el anterior en 00_originales/capas/chelsa/
def test_corte_a_medias():        # abrir falla en la variable 7: RuntimeError que la nombra, sin .tmp; al repetir sigue desde la 7
def test_capas_json():            # cada archivo queda con licencia "CC0 1.0" y la cita de Brun et al. 2022
def test_sin_trimestres_mixtos(): # {"bio08","bio09","bio18","bio19"} no está en VARIABLES
```

- [ ] **Step 2:** `python -m pytest tests/test_clima.py -q` → falla: no existe el módulo.
- [ ] **Step 3: Implementar.** URL: `https://zhc-c.s3.cloud.switch.ch/chelsa02/chelsa/global/bioclim/<bioNN>/1981-2010/CHELSA_<bioNN>_1981-2010_V.2.1.tif`,
  leída con `/vsicurl/` y ventana (bloques de 512; 2.6 s por variable para México, medido el 2026-12-23). `rasterio.Env` con
  `GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"` y `GDAL_HTTP_TIMEOUT=60`. Archivo:
  `00_originales/capas/chelsa/<bioNN>_<8 hex del bbox>.tif`, con la escala y el desplazamiento originales.
- [ ] **Step 4:** Pasan. Comprobar en vivo una variable para `-92.6,17.7,-86.7,21.8` y anotar tiempo y rango en el informe.
- [ ] **Step 5:** `fuentes.md`: ficha de CHELSA (CC0, cita, DOI `10.16904/envidat.332`) y WorldClim corregido: "uso académico y
  no comercial; no se permite redistribuir ni uso comercial sin permiso (worldclim.org/about.html, 2026-12-23)". Buscar y citar
  una fuente publicada para excluir bio8, bio9, bio18 y bio19; si no se confirma, decir que es una decisión de precaución.
- [ ] **Step 6: Commit** `feat(clima): recortes de CHELSA y licencia de WorldClim`

### Task 2: Esfuerzo de observación

**Files:**
- Create: `mapasbio/esfuerzo.py`
- Test: `tests/test_esfuerzo.py`

**Interfaces:**
- Consumes: `taxonomia.URL`, `URL_OCURRENCIAS`, `COL_XR`, `taxonomia._limpiar`; `descarga._pedir`.
- Produces: `proponer_grupo(especie: str, bbox, obtener=requests.get) -> dict`
  (`{"clave", "nombre", "rango", "registros", "registros_especie", "proporcion", "cumple": bool, "opciones": [...]}`);
  `celdas_con_registros(clave: str, bbox, transform: Affine, forma: tuple[int, int], obtener=requests.get) -> np.ndarray` (bool).

- [ ] **Step 1: Pruebas que fallan** (mosaico de prueba armado a mano en bytes dentro del test)

```python
def test_grupo_mas_cercano_con_5_por_ciento():  # 5206 de 20424, 99115 y 183076 → "Arachnida", proporcion ≈ 0.028
def test_ningun_grupo_cumple():          # cumple False; clave la del grupo más amplio; opciones trae todos
def test_especie_no_encontrada():        # ValueError que nombra la especie
def test_celda_correcta():               # punto (x=0, y=0) del mosaico z6 (22, 12) → lon -118.125, lat 56.25, celda que le toca
def test_varias_geometrias():            # MoveTo con cuenta 3 y deltas zigzag negativos → 3 celdas
def test_204_es_cero():                  # rejilla toda False, sin error
def test_error_detiene():                # 500 en un mosaico tras los reintentos → RuntimeError; no regresa rejilla
def test_borde_del_mosaico():            # coordenada fuera de 0..511 (margen del mosaico) no se repite ni sale del área
```

- [ ] **Step 2:** Correrlas → fallan.
- [ ] **Step 3: Implementar.** `https://api.gbif.org/v2/map/occurrence/density/6/{x}/{y}.mvt` con `srs=EPSG:4326`, `taxonKey`,
  `checklistKey=COL_XR`. En z6 cada mosaico mide 180/64 = 2.8125° y 512 píxeles: `lon = -180 + (x + px/512)·2.8125`,
  `lat = 90 - (y + py/512)·2.8125` (usar el centro del píxel). Capa `occurrence`. Decodificador propio de protobuf, solo lo
  que usa este servicio (sin dependencia nueva). Hasta 4 peticiones a la vez y los mismos reintentos que `_pedir` (que hoy
  regresa JSON: sacar de ahí la parte común que regresa la respuesta, sin cambiar su comportamiento). El grupo se busca de
  género hacia arriba en `classification`, con `decimalLatitude`/`decimalLongitude` del área.
- [ ] **Step 4:** Pasan, también `tests/test_descarga.py`. En vivo: *Paraphidippus aurantius* en México propone Araneae (conteos comparables de GBIF); anotar
  celdas y segundos.
- [ ] **Step 5: Commit** `feat(esfuerzo): grupo de comparación y celdas con registros desde GBIF`

### Task 3: Ajuste y validación

**Files:**
- Create: `mapasbio/maxent.py`
- Modify: `pyproject.toml` (`modelos = ["elapid>=1.0.4,<2; python_version >= '3.11'"]`)
- Test: `tests/test_maxent.py`

**Interfaces:**
- Produces:
  `nuevo(funciones: list[str], suavizado: float, semilla: int = 1)` → estimador con `.fit(X: DataFrame, y)` y `.predict(X)` (cloglog);
  `boyce(pred_fondo, pred_presencias) -> float`; `omision(pred_prueba, corte: float) -> float`;
  `corte_10(pred_entrenamiento) -> float`; `zonas(lon, lat, n: int = 5, semilla: int = 1) -> tuple[np.ndarray, np.ndarray]`
  (zona de cada presencia, centros); `asignar(lon, lat, centros) -> np.ndarray`;
  `quitar_repetidas(X: DataFrame, orden: list[str], limite: float = 0.7) -> list[str]`;
  `validar(X, y, zona) -> dict` (`{"ajustes": [...], "elegido": {...}, "auc", "boyce", "omision"`: cada medida con
  `promedio`, `min`, `max`, `"modelos_por_zona": [...]}`); `veredicto(cuadros: int, medidas: dict) -> tuple[str, list[str]]`;
  `fuera_de_lo_observado(X, X_fondo) -> np.ndarray` (bool).

- [ ] **Step 1: Pruebas que fallan**

```python
def test_boyce_a_mano():          # más presencias cuanto mayor la predicción → > 0.9; al revés → < -0.9; todo igual → 0.0
def test_omision():               # corte_10 de 1..100 deja fuera 10; omision([.1,.5,.9], .4) == 1/3
def test_quitar_repetidas():      # b = 2a, c independiente, orden [a,b,c] → [a,c]; r = -0.9 también se quita
def test_zonas_chicas_se_unen():  # 60 puntos en 4 grupos y 2 sueltos → ninguna zona con menos de 5
def test_una_sola_zona():         # menos de 3 zonas útiles → ValueError "no se puede validar por zonas"
def test_prueba_fuera_del_entrenamiento():  # con espía en nuevo(): ninguna fila de la zona k entra al ajuste k, ni del fondo
def test_suavizado_actua():       # más suavizado → menos coeficientes distintos de 0 (falla con el ajuste original de elapid)
def test_converge():              # con 2000 presencias, funciones cuadráticas recuperan la especie virtual: Spearman > 0.95
def test_corrige_sesgo():         # 4 semillas: con fondo del grupo, Spearman contra la verdad mayor que con fondo uniforme
def test_repetible():             # misma semilla → mismas predicciones
def test_sin_relacion_no_es_util():  # presencias al azar entre los cuadros del grupo → veredicto distinto de "útil"
def test_veredicto():             # 19 → "no se modela"; 20 → "débil"; 50 con auc .7, boyce .5, omisión .25 → "útil";
                                  # auc .59 → "no usar"; boyce 0 → "no usar"; motivos no vacíos salvo en "útil"
def test_sin_elapid():            # importación bloqueada → RuntimeError con pip install "mapasbio[modelos]"
```

- [ ] **Step 2:** Correrlas → fallan.
- [ ] **Step 3: Implementar.** Subclase de `elapid.MaxentModel` con `use_sklearn=True` siempre (el resultado no debe depender de
  que haya `glmnet`). Sustituye solo el estimador, comprobado el 2026-12-23 en Windows:

```python
def fit(self, f, y, sample_weight):  # penalización de maxnet: suma(w·pérdida) + n_presencias·suma(r_j·|b_j|)
    r = compute_regularization(y, f, feature_labels=..., beta_multiplier=...)
    r = np.maximum(r, 1e-6); media = r.mean(); r = r / media   # sin dividir entre la media, liblinear no converge
    l = LogisticRegression(C=1 / (y.sum() * media), l1_ratio=1.0, solver="liblinear", intercept_scaling=100,
                           tol=1e-5, max_iter=1000).fit(f / r, y, sample_weight=sample_weight)
    self.coef_ = l.coef_ / r
```

  Si no converge, `RuntimeError`, no un aviso. Ajustes: `[linear]`, `[linear, quadratic]`, `[linear, quadratic, hinge]` × 1, 2, 4.
  Elegido: mejor Boyce promedio; entre los que quedan a un error estándar o menos, el de menos funciones y luego más
  suavizado. Boyce: 101 ventanas de 0.1 del rango, Spearman, sin valores seguidos repetidos (como `ecospat`); sin variación,
  0.0. El fondo de cada zona es el de los puntos cuyo centro más cercano es el de esa zona. Longitudes multiplicadas por
  cos(latitud media) antes de agrupar. Fuera de lo observado: alguna variable fuera del mínimo–máximo del fondo.
- [ ] **Step 4:** Pasan en el entorno desechable en menos de un minuto; con el Python del sistema, sin `elapid`, se omiten las que
  lo piden y pasan las demás.
- [ ] **Step 5: Commit** `feat(maxent): ajuste con la regularización de Maxent y validación por zonas`

### Task 4: Propuesta, corrida y resultados

**Files:**
- Create: `mapasbio/modelo.py`
- Modify: `mapasbio/web.py` (`_linea_permiso` y `_para_uso_comercial` reciben `uso: str = "mapa web"`, que encabeza las dos
  líneas; las del mapa web no cambian ni una letra), `mapasbio/proyecto.py` (`07_modelos` en `CARPETAS`)
- Test: `tests/test_modelo.py`, `tests/test_web.py`

**Interfaces:**
- Consumes: Tasks 1–3; `web._registros`, `web._para_uso_comercial`; `nom059.consultar`.
- Produces:
  `proponer(ruta, especie: str, tierra: str, prioridad: list[str] = [], grupo: str | None = None, comercial: bool = False, obtener=requests.get) -> dict`,
  que escribe `07_modelos/<carpeta>/propuesta.json`; `linea_modelo(ruta, especie) -> str`; `ajustar(ruta, especie) -> dict` (el
  contenido de `modelo.json`); `atrasado(ruta, carpeta: Path) -> bool`; `carpeta(ruta, especie) -> Path`.

- [ ] **Step 1: Pruebas que fallan** (proyecto virtual en `tmp_path`: clima sintético de 200 × 200, tierra en GeoPackage, `obtener`
  falso)

```python
def test_registros_usados():      # oculto, 1001 m y fuera de tierra no entran; 1000 m y sin dato sí; dos en un cuadro cuentan uno;
                                  # la propuesta trae cuántos se quitaron por cada causa
def test_correcciones_aprobadas_entran():  # y con pendientes: ValueError
def test_linea():                 # "modelo de Rara ficticia: área <...>; variables bio01, bio12; comparado con Arachnida (datos xxxxxxxx)"
def test_sin_aprobar_no_corre():  # ValueError con la línea exacta que falta; no se escribe nada más
def test_cambia_un_registro():    # la línea aprobada deja de valer
def test_poligono():              # vacío → bbox; en EPSG:6372 → reproyectado; ruta inexistente → ValueError que la nombra
def test_19_cuadros():            # proponer lo dice y ajustar no entrena
def test_no_usar_sin_mapas():     # solo modelo.json y metodos.md; si había tif de una corrida anterior, se quitan
def test_archivos_y_rangos():     # idoneidad en [0,1], NaN fuera del área; confianza en {1,2,3}; csv de zonas con aviso y sin coordenadas de registros
def test_zonas_de_muestreo():     # solo idoneidad >= corte, confianza 1 y sin registros del grupo; orden por km2 × idoneidad media
def test_sin_datos_de_registros():# ningún id_registro ni coordenada (6 decimales) en ningún archivo de 07_modelos/
def test_metodos_odmap():         # los cinco apartados; "por completar" donde solo sabe el autor; clima 1981-2010, optimismo de la
                                  # selección, registros sin incertidumbre y área parcial
def test_comercial():             # con licencias NC y sin permiso: ValueError; el permiso del mapa web no vale para el modelo
def test_reanuda():               # si falla a la mitad no queda ningún archivo a medias
```

- [ ] **Step 2:** Correrlas → fallan.
- [ ] **Step 3: Implementar.** Rejilla: la de CHELSA recortada al área y a `tierra` (vector del proyecto, `all_touched=True`). Fondo:
  hasta 10 000 celdas con registros del grupo dentro del área, con semilla 1; menos de 1 000 → aviso en la propuesta. La
  línea resume con SHA-256 las celdas ocupadas, el área, las variables, el grupo y `comercial`. Predicción por bloques de
  200 000 celdas. `confianza`: 3 = fuera de lo observado, 2 = desviación entre los modelos por zona > 0.2, 1 = lo demás.
  Zonas: cuadros de 0.1°, columnas `lat_centro, lon_centro, km2, idoneidad_media`. Importancia por permutación
  (`permutation_importance_scores`, `n_jobs=1`) y respuesta de cada variable en PNG. `modelo.json` guarda decisiones,
  ajustes, medidas, veredicto, versiones y huella, sin rutas absolutas. ODMAP: `https://doi.org/10.1111/ecog.04960`.
- [ ] **Step 4:** Pasan; `tests/test_web.py` sigue igual.
- [ ] **Step 5: Commit** `feat(modelo): propuesta aprobada, corrida, zonas de muestreo y métodos`

### Task 5: Mapas del modelo

**Files:**
- Create: `mapasbio/qgis/modelo.py`
- Modify: `mapasbio/qgis/mapa.py` (opción `mostrar_puntos`, `true` por omisión), `agents/cartografo.md`
- Test: `tests/qgis/test_modelo.py`, `tests/qgis/test_mapa.py`

**Interfaces:**
- Consumes: `idoneidad.tif`, `zonas_muestreo.tif`, `modelo.json` de la Task 4; `componer_mapa`, `capas.reproyectar`.
- Produces: `mapas_modelo(ruta: Path, especie: str) -> dict[str, dict]` (`{"idoneidad": ..., "muestreo": ...}`, lo que regresa
  `componer_mapa`). Cada mapa vive en `07_modelos/<carpeta>/mapa_<cual>/`, un proyecto con su `proyecto.yaml`, `capas.json` y
  `05_mapas/`.

- [ ] **Step 1: Pruebas que fallan**

```python
def test_sin_puntos():            # mostrar_puntos False: sin capa "Registros", sin registros.gpkg, "puntos" no es obligatoria, "extension" sí
def test_por_omision_igual():     # sin la opción, el mapa sale como antes (huella de estilo igual)
def test_mapas_modelo():          # dos PNG y PDF; la leyenda dice "Idoneidad climática relativa"; faltantes vacío
def test_debil_en_el_titulo():    # veredicto "débil" → el título lo dice
def test_no_usar():               # ValueError, no se crea nada
def test_no_toca_05_mapas():      # mismos bytes y fechas en 05_mapas/ antes y después
def test_nom059_pide_aprobacion():# especie listada sin la línea "modelo: el mapa de <especie> se publica (NOM-059)" → ValueError que la da
def test_repetir_conserva_lo_manual():  # segunda corrida: lo movido a mano se conserva
```

- [ ] **Step 2:** Correrlas con el Python de QGIS (`CONTRIBUTING.md`, un `TEMP` por proceso) → fallan.
- [ ] **Step 3: Implementar.** Estilo del ráster en `.qml` con rampa viridis de 0 a 1 (apta para daltonismo); muestreo en un solo
  color sobre los límites. `mapasbio.qgis.*` se sigue importando sin pandas.
- [ ] **Step 4:** Pasan las nuevas y las de `test_mapa.py`, `test_estado.py`, `test_vivo.py` y `test_casos_limite.py`.
- [ ] **Step 5: Commit** `feat(mapa): mapas de idoneidad y de muestreo sin puntos`

### Task 6: Revisor, subagente y skill

**Files:**
- Create: `agents/modelador.md`
- Modify: `mapasbio/revision.py`, `agents/revisor.md`, `skills/mapas-biodiversidad/SKILL.md`, `README.md`, `CONTRIBUTING.md`
- Test: `tests/test_revision.py`, `tests/test_agentes.py`

**Interfaces:**
- Consumes: `modelo.atrasado`, `modelo.linea_modelo`, `modelo.json`.

- [ ] **Step 1: Pruebas que fallan**

```python
def test_modelo_atrasado():       # MEDIA, tema "Modelo", nombra la especie
def test_modelo_sin_aprobar():    # ALTA
def test_modelo_json_danado():    # ALTA, sin excepción
def test_sin_modelos_no_avisa():  # proyecto sin 07_modelos/: mismos problemas que antes; sin elapid instalado también
def test_metodos_suman_modelo():  # redactar_metodos incluye el párrafo de metodos.md
# test_agentes.py: AGENTES suma "modelador"; aprobaciones [1..8]; los bloques de código de SKILL.md y modelador.md usan nombres que existen
```

- [ ] **Step 2:** Correrlas → fallan.
- [ ] **Step 3: Implementar.** Aprobación 8 (opcional, después de la 6), en este orden: especie; área, con "¿La especie pudo llegar a
  toda esta área?" y "¿vive también fuera de ella?"; uso comercial; propuesta de variables y grupo en una tabla; línea
  aprobada; corrida; "¿se colecta o se vende?" antes de los mapas para publicar; el usuario ve el veredicto y los mapas y los
  aprueba. Pedir permiso antes de `pip install "<plugin>[modelos]"`. Con Python anterior a 3.11, explicarlo y no intentar
  otra cosa. La descripción del frontmatter no pasa de 1024 caracteres.
- [ ] **Step 4:** Pasan todas las pruebas normales, con y sin `elapid`.
- [ ] **Step 5: Commit** `feat(skill): modelador, Aprobación 8 y revisión de modelos`

### Task 7: De principio a fin y cierre (controlador)

- [ ] **Step 1:** Las dos especies sobre copias, con datos reales de CHELSA y GBIF. Meta: menos de 10 minutos cada una. Las
  aprobaciones se escriben solo en las copias.
- [ ] **Step 2:** Comparar los mapas con lo que se sabe de cada especie y ver los PNG. Buscar en `07_modelos/` las coordenadas y los
  `id_registro` reales: 0 coincidencias. `mapas/` sin cambios.
- [ ] **Step 3:** Todas las pruebas: normales con y sin `elapid`, y QGIS. Actualizar los conteos en `CONTRIBUTING.md`.
- [ ] **Step 4:** Revisión final de la rama y muestras en `vista-previa-modelos/` (fuera de git). Unir a `main` lo decide el
  usuario.
