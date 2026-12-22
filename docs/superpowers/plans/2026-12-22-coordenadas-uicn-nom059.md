# Coordenadas sospechosas, áreas UICN y NOM-059 — Plan de construcción

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Marcar registros puestos en capitales, centroides o instituciones; calcular AOO y EOO por especie; y
decir el estatus NOM-059 con un aviso antes de publicar localidades.

**Architecture:** Tres módulos nuevos de Python normal (`sospechosas.py`, `areas.py`, `nom059.py`), sin QGIS.
Las tablas de referencia van en `mapasbio/datos/` como CSV. `revision.py` y los textos de la skill y los
agentes los conectan al flujo. `marcar_registros` no cambia.

**Tech Stack:** pandas, numpy, requests, rasterio (solo para proyectar), pytest. Sin dependencias nuevas.

**Spec:** `docs/superpowers/specs/2026-12-22-coordenadas-uicn-nom059-design.md`

## Global Constraints

- Español en textos, errores y nombres; UTF-8 explícito; `from __future__ import annotations`; Python 3.9.
- Las pruebas no usan red: `obtener` falso.
- Nada se excluye, renombra ni aprueba sin el usuario. `00_originales/` no se modifica.
- No copiar datos ni código de CoordinateCleaner ni de `catalogue-of-centroids`.
- Nunca se escribe una categoría UICN (CR, EN, VU).
- No tocar `mapas/`: los dos mapas aprobados no se vuelven a depurar.
- Commits locales en la rama `paso-2`. **Sin push.**

## Review Focus

1. El servicio de instituciones no responde → las otras dos marcas se hacen y esta queda "no evaluado" (Task 1).
2. Se vuelve a marcar una tabla ya marcada → los motivos no se duplican (Task 1).
3. Especie con uno o dos registros, o con todos ocultos → hay resultado, no un error (Task 2).
4. El nombre trae autor y año, o mayúsculas distintas → la especie listada se encuentra igual (Task 3).
5. Proyecto anterior, sin `nom059.csv` ni `areas_uicn.csv` → la revisión y los métodos funcionan (Tasks 2 y 3).

---

### Task 1: Coordenadas sospechosas

**Files:**
- Create: `mapasbio/sospechosas.py`, `mapasbio/datos/capitales.csv`, `mapasbio/datos/centroides.csv`,
  `herramientas/generar_referencias.py`
- Modify: `mapasbio/depuracion.py` (`MOTIVOS_EXCLUIBLES`, `PARAMETROS`, comentario `shortcut`),
  `mapasbio/descarga.py` (`EXTRAS_GBIF`), `mapasbio/revision.py` (`_umbrales`), `pyproject.toml`,
  `agents/depurador.md`, `skills/mapas-biodiversidad/SKILL.md` (Aprobación 3), `README.md` (limitaciones),
  `skills/mapas-biodiversidad/referencias/fuentes.md`
- Test: `tests/test_sospechosas.py`, `tests/test_descarga.py`, `tests/test_revision.py`

**Interfaces:**
- Consumes: `depuracion._haversine_km`, `depuracion.agregar_motivo`, `descarga._pedir`, `descarga.INAT_EN_GBIF`.
- Produces:
  - `descargar_instituciones(bbox: list[float], obtener=requests.get, dormir=time.sleep) -> pd.DataFrame`
    (columnas `nombre, lat, lon`; `https://api.gbif.org/v1/grscicoll/institution`, `active=true`, paginada;
    solo las que caen en `bbox`; omite coordenadas vacías y 0,0).
  - `marcar_sospechosas(df: pd.DataFrame, instituciones: pd.DataFrame | None = None, umbral_capital_m: float = 1000, umbral_centroide_m: float = 1000, umbral_institucion_m: float = 100) -> pd.DataFrame`
  - Motivos `cerca_de_capital`, `cerca_de_centroide`, `cerca_de_institucion`, en `MOTIVOS_EXCLUIBLES` (no en
    `MOTIVOS`: los marca otra función, como `en_mar`). Columna `referencia_cercana`, p. ej. `Mérida (capital), 340 m`.
  - `PARAMETROS` gana `umbral_capital_m`, `umbral_centroide_m`, `umbral_institucion_m`.

- [ ] **Step 1: Generar las tablas.** `herramientas/generar_referencias.py` descarga de
  `nvkelso/natural-earth-vector` (dominio público) `ne_10m_populated_places_simple`,
  `ne_10m_admin_0_countries` y `ne_10m_admin_1_states_provinces`, y escribe `capitales.csv` (`nombre,pais,lat,lon`;
  `featurecla` que contiene "capital") y `centroides.csv` (`nombre,tipo,pais,lat,lon`; `tipo` es `estado` o
  `pais`; centroide ponderado por área de todas las partes). Comprobar: 32 capitales de México.
- [ ] **Step 2: Escribir las pruebas que fallan** en `tests/test_sospechosas.py`. `_df(**cambios)` arma una fila
  de GBIF; `MERIDA` son las coordenadas de esa capital leídas de `capitales.csv`.

```python
def test_museo_en_capital_se_marca_y_observacion_no():
    df = pd.concat([_df(lat=MERIDA[0], lon=MERIDA[1]),
                    _df(lat=MERIDA[0], lon=MERIDA[1], fuente="iNaturalist"),
                    _df(lat=MERIDA[0], lon=MERIDA[1], datasetKey=INAT_EN_GBIF),
                    _df(lat=MERIDA[0], lon=MERIDA[1], fuente="SNIB-CONABIO",
                        url_origen="https://www.inaturalist.org/observations/1")], ignore_index=True)
    out = marcar_sospechosas(df)
    assert list(out["marca_cerca_de_capital"]) == [True, False, False, False]
    assert out["motivos"][0] == "cerca_de_capital" and "Mérida" in out["referencia_cercana"][0]

def test_centroide_por_tabla_y_por_campo_de_gbif():
    # lejos de toda referencia, pero GBIF dice que está a 500 m de un centroide; 1500 m no se marca
    df = pd.concat([_df(lat=20.0, lon=-95.0, distanceFromCentroidInMeters=500),
                    _df(lat=20.0, lon=-95.0, distanceFromCentroidInMeters=1500)], ignore_index=True)
    assert list(marcar_sospechosas(df)["marca_cerca_de_centroide"]) == [True, False]

def test_institucion_a_100_m():
    inst = pd.DataFrame({"nombre": ["Museo"], "lat": [20.0], "lon": [-95.0]})
    df = pd.concat([_df(lat=20.0005, lon=-95.0), _df(lat=20.002, lon=-95.0)], ignore_index=True)  # 56 y 222 m
    assert list(marcar_sospechosas(df, inst)["marca_cerca_de_institucion"]) == [True, False]

def test_sin_instituciones_no_evaluado():
    out = marcar_sospechosas(_df())
    assert "marca_cerca_de_institucion" not in out and "marca_cerca_de_capital" in out

def test_repetir_no_duplica_y_sin_coordenada_no_falla():
    df = pd.concat([_df(lat=MERIDA[0], lon=MERIDA[1]), _df(lat=None, lon=None)], ignore_index=True)
    dos = marcar_sospechosas(marcar_sospechosas(df))
    assert list(dos["motivos"]) == ["cerca_de_capital", ""]
```

  Además: `test_descargar_instituciones_pagina_y_filtra` (dos páginas, una fuera del `bbox`, una en 0,0: queda
  una). En `test_descarga.py`, que `distanceFromCentroidInMeters` llega a la tabla. En `test_revision.py`,
  que el párrafo de métodos dice `a 1 km o menos de una capital` con `umbral_capital_m: 1000`.
- [ ] **Step 3: Correrlas y ver que fallan.** `python -m pytest tests/test_sospechosas.py -q` → error de importación.
- [ ] **Step 4: Implementar** con las firmas de arriba. En `pyproject.toml`:
  `[tool.setuptools.package-data]` con `mapasbio = ["datos/*.csv"]`.
- [ ] **Step 5: Actualizar los textos.** En `agents/depurador.md`, `NN_marcado` llama a `marcar_sospechosas`
  después de `marcar_registros`, y guarda las instituciones en `02_depuracion/instituciones_AAAA-MM-DD.csv`; si
  `descargar_instituciones` da `RuntimeError`, sigue con `None` y el informe dice "no evaluado". `PARAMETROS` del
  paso 3 incluye los tres umbrales. `SKILL.md` lista los motivos y pide mostrar `referencia_cercana` en los
  ejemplos. `fuentes.md` agrega GRSciColl ("verificar la licencia vigente en el sitio").
- [ ] **Step 6: Correr todo.** `python -m pytest -q` → sin fallas.
- [ ] **Step 7: Medir en los dos mapas, solo lectura.** Aplicar la función a los `limpio.csv` en memoria y
  comparar con el diseño: *Paraphidippus* baja de 23 y 29 a 0 en capital y centroide.
- [ ] **Step 8: Commit.** `feat(depuracion): marcas de capital, centroide e institución`

### Task 2: Áreas UICN

**Files:**
- Create: `mapasbio/areas.py`
- Modify: `mapasbio/revision.py` (`redactar_metodos`), `agents/depurador.md` (paso nuevo tras el limpio),
  `README.md`, `skills/mapas-biodiversidad/SKILL.md`, `skills/mapas-biodiversidad/referencias/fuentes.md`
- Test: `tests/test_areas.py`, `tests/test_revision.py`

**Interfaces:**
- Consumes: `correcciones.aplicar_correcciones`, `correcciones.coordenada_valida`, `proyecto.escribir_atomico`.
- Produces:
  - `aoo_km2(x: np.ndarray, y: np.ndarray) -> int` (metros; celda de 2000 m; mínimo de 10 × 10 orígenes cada 200 m)
  - `eoo_km2(x: np.ndarray, y: np.ndarray) -> float` (polígono convexo; 0 con menos de tres puntos o alineados)
  - `calcular_areas(df: pd.DataFrame) -> pd.DataFrame`, columnas `especie, registros, coordenadas_distintas, ocultos,
    aoo_km2, eoo_km2, eoo_igualada`
  - `guardar_areas(ruta: Path) -> Path` → `informes/areas_uicn.csv`

- [ ] **Step 1: Leer las guías oficiales de la UICN** (Red List Guidelines, versión vigente) y anotar en
  `fuentes.md` versión, sección y cita de: celda de 2 × 2 km, polígono convexo mínimo, EOO menor que AOO y origen
  de la cuadrícula. **Si alguna regla difiere del diseño, parar y decírselo al usuario.**
- [ ] **Step 2: Escribir las pruebas que fallan.**

```python
def test_aoo_cuenta_celdas_y_minimiza_el_origen():
    assert aoo_km2(np.array([0.0]), np.array([0.0])) == 4
    assert aoo_km2(np.array([1900.0, 2100.0]), np.array([500.0, 500.0])) == 4   # una celda con otro origen
    assert aoo_km2(np.array([0.0, 10000.0]), np.array([0.0, 0.0])) == 8

def test_eoo_cuadrado_y_alineados():
    x, y = np.array([0, 10000, 10000, 0, 5000.0]), np.array([0, 0, 10000, 10000, 5000.0])
    assert eoo_km2(x, y) == pytest.approx(100)
    assert eoo_km2(np.array([0, 1, 2.0]), np.array([0, 1, 2.0])) == 0

def test_area_real_en_grados():
    # rectángulo de 1° x 1° junto al ecuador: ~12 309 km² en el elipsoide WGS84
    assert _areas([(0, 0), (0, 1), (1, 1), (1, 0)]).eoo_km2[0] == pytest.approx(12309, rel=0.005)

def test_un_registro_iguala_eoo_a_aoo():
    f = _areas([(20, -90)]).iloc[0]
    assert (f.aoo_km2, f.eoo_km2, f.eoo_igualada) == (4, 4, True)

def test_ocultos_no_cuentan_para_aoo():
    f = _areas([(20, -90), (21, -90), (21, -89)], oculta=[False, False, True]).iloc[0]
    assert f.aoo_km2 == 8 and f.ocultos == 1 and f.eoo_km2 > 1000

def test_todos_ocultos_deja_aoo_vacia():
    assert pd.isna(_areas([(20, -90)], oculta=[True]).aoo_km2[0])
```

  Además: `guardar_areas` aplica las correcciones aprobadas (un registro borrado no cuenta) y ninguna celda
  del CSV es `CR`, `EN` ni `VU`. En `test_revision.py`: el párrafo de métodos menciona AOO y EOO y dice "en el área
  de estudio" si existe el CSV; sin él, no cambia.
- [ ] **Step 3: Correrlas y ver que fallan.** `python -m pytest tests/test_areas.py -q`
- [ ] **Step 4: Implementar.** Proyección por especie con `rasterio.warp.transform` a
  `+proj=laea +lat_0=<c> +lon_0=<c> +datum=WGS84 +units=m`, centrada en la media de sus registros.
- [ ] **Step 5: Actualizar los textos** con la advertencia: si la especie vive también fuera del área de estudio,
  los valores no se comparan con los umbrales de la UICN.
- [ ] **Step 6: Correr todo.** `python -m pytest -q` → sin fallas.
- [ ] **Step 7: Commit.** `feat(areas): AOO y EOO por especie`

### Task 3: NOM-059

**Files:**
- Create: `mapasbio/nom059.py`, `mapasbio/datos/nom059_2026.csv`, `mapasbio/datos/nom059_2010.csv`,
  `herramientas/generar_nom059.py`
- Modify: `mapasbio/revision.py` (`revisar_proyecto`), `agents/taxonomo.md`, `agents/revisor.md`,
  `skills/mapas-biodiversidad/SKILL.md` (Aprobaciones 2 y 6), `README.md`,
  `skills/mapas-biodiversidad/referencias/fuentes.md`
- Test: `tests/test_nom059.py`, `tests/test_revision.py`

**Interfaces:**
- Consumes: `depuracion._clave` (nombre sin autor ni año, en minúsculas), `src.MEXICO`.
- Produces:
  - `lista_vigente(hoy: date) -> str`: `"2010"` hasta el 2027-06-18, `"2026"` desde el 2027-06-19
  - `consultar(nombres: list[str], hoy: date | None = None) -> dict` con `categoria_2010`, `categoria_2026`,
    `categoria_hoy`, `coincidencia` (`nombre`, `sinónimo por confirmar`, `solo subespecie` o vacío) y `detalle`
  - `guardar_estatus(ruta: Path, hoy: date | None = None) -> Path` → `01_taxonomia/nom059.csv`, una fila por
    nombre aceptado; busca el aceptado y el original
  - CSV de datos: `grupo, familia, nombre, autor, sinonimos, distribucion, categoria` (sinónimos separados por `; `)

- [ ] **Step 1: Generar `nom059_2026.csv`** desde la tabla del DOF (código 5808289). Comprobar 2,759 filas:
  1,170 Pr, 943 A, 599 P, 47 E.
> Cambio al ejecutar: dataMares bloquea programas automáticos; la lista de 2010 salió del DOF
> (código 5578808) con su fe de erratas (código 5588344).

- [ ] **Step 2: Generar `nom059_2010.csv`** desde el XLSX de dataMares (169 KB, CC BY 4.0,
  https://doi.org/10.6075/J0CN72FQ), aplicar la fe de erratas del 2020-03-04 y cotejar nombres y categorías con la
  modificación del DOF del 2019-11-14. Donde difieran manda el DOF. **Si no se puede cotejar, parar y decírselo
  al usuario.**
- [ ] **Step 3: Escribir las pruebas que fallan.**

```python
def test_conteos_2026():
    assert Counter(leer_lista("2026")["categoria"]) == {"Pr": 1170, "A": 943, "P": 599, "E": 47}

def test_cambio_de_lista():
    assert lista_vigente(date(2027, 6, 18)) == "2010" and lista_vigente(date(2027, 6, 19)) == "2026"

@pytest.mark.parametrize("n", ["Ambystoma mexicanum", "Ambystoma mexicanum (Shaw & Nodder, 1798)", "PANTHERA ONCA"])
def test_listadas(n):
    r = consultar([n], date(2027, 7, 1))
    assert r["categoria_hoy"] == "P" and r["coincidencia"] == "nombre"

def test_sinonimo_por_confirmar():
    assert consultar(["Ischnoglossa nivalis"])["coincidencia"] == "sinónimo por confirmar"

def test_no_listada():
    r = consultar(["Rhinella horribilis", "Bufo marinus"])
    assert r["categoria_hoy"] == "" and r["coincidencia"] == ""
```

  Además: `solo subespecie`, con una especie de la lista que solo tenga filas de subespecie.
  En `test_revision.py`:
  - especie listada en cualquiera de las dos listas → problema MEDIA "NOM-059"; desaparece con la línea aprobada
    `localidades: <especie> se publican (NOM-059: <categoría>)`;
  - sin `nom059.csv` y con el área en el rectángulo de México → problema BAJA "NOM-059 no consultada"; fuera de
    él, nada.
- [ ] **Step 4: Correrlas y ver que fallan.** `python -m pytest tests/test_nom059.py -q`
- [ ] **Step 5: Implementar** `leer_lista(cual: str) -> pd.DataFrame` y las funciones de arriba.
- [ ] **Step 6: Actualizar los textos.** El taxónomo corre `guardar_estatus` tras `guardar_tabla` y lo pone en el
  informe; la Aprobación 2 muestra la categoría de hoy, la de 2027 y los "por confirmar"; la Aprobación 6 registra
  la línea `localidades: …`. El informe aclara que la norma solo aplica en México. `fuentes.md`: citas del DOF y
  dataMares; EncicloVida no se usa para esto.
- [ ] **Step 7: Correr todo.** `python -m pytest -q` → sin fallas.
- [ ] **Step 8: Commit.** `feat(nom059): estatus en las dos listas y aviso de localidades`

### Task 4: Cierre

- [ ] **Step 1:** Correr las pruebas de QGIS como dice `CONTINUAR.md` (4 procesos) → 165 pasan.
- [ ] **Step 2:** Actualizar los conteos de pruebas en `CONTRIBUTING.md` y el estado en `CONTINUAR.md`.
- [ ] **Step 3:** Revisión final de la rama y commit. Unirla a `main` lo decide el usuario.
