# QGIS en vivo (v2, parte 1) — Plan de construcción

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Con QGIS abierto y el conector "QGIS MCP" (nkarasiak, 0.16.2), cada fase se ve en el
proyecto del estudio, el usuario puede editarlo todo a mano, y sus cambios vuelven a
`opciones_mapa.json`, a elementos XML o a correcciones aprobadas, para que la regeneración sin
ventana dé lo mismo.

**Architecture:** Los scripts de `scripts/` siguen siendo la única forma de cambiar el proyecto:
el conector solo los ejecuta (`correr_script`) y se usa para leer y hacer capturas. Los mismos
scripts corren sin ventana con `correr_en_qgis.py`; `iniciar_qgis`/`cerrar_qgis` detectan el modo.
Una "foto" del proyecto (`05_mapas/estado/foto.json`) se compara con el proyecto guardado para
detectar los cambios manuales antes de cada cambio de Claude y después de cada aprobación.

**Tech Stack:** PyQGIS 3.44 (Python 3.12), pandas, PyYAML, pytest; conector QGIS MCP 0.16.2
(plugin de plugins.qgis.org + `uvx ... qgis-mcp-server`). Sin dependencias nuevas en `mapasbio`.

**Spec:** `docs/superpowers/specs/2026-12-21-qgis-en-vivo-design.md`

## Global Constraints

- QGIS 3.44.16 LTR en Windows 11; rutas con espacios; scripts de QGIS con `correr_en_qgis.py`.
- Plugin y servidor del conector en **la misma versión fija: 0.16.2**. Token `QGIS_MCP_TOKEN`
  obligatorio; nunca escrito en el chat, el repo ni la bitácora.
- Del conector **solo** se usan: la herramienta de correr código (siempre con la línea de
  `correr_script`), `ping`/diagnóstico, información de proyecto/capas/composición, `save_project`,
  `render_map` y `get_canvas_screenshot`. Ninguna otra herramienta que cambie el proyecto.
- `mapasbio` no copia ni incluye código del conector (GPL-2.0).
- Reglas de la v1: bitácora, scripts numerados, 6 aprobaciones, `00_originales/` intocable,
  declarar el uso de IA.
- Cambios del usuario en la bitácora con el texto empezando por `(MANUAL) `; correcciones de
  registros con `aprobado=True`.
- Nunca se rehace `05_mapas/mapa.qgz` de cero si tiene cambios manuales sin copiar.

## Review Focus

1. **El usuario tiene abierto otro proyecto** (o uno sin guardar) cuando Claude corre un script
   en vivo → el script se niega con un mensaje claro y no toca ese proyecto. Prueba en Task 2.
2. **Un script viejo** (p. ej. `27_mapa.py` de *Rhinella*) llama a `componer_mapa(RUTA, opciones)`
   con el diccionario dentro → primera vez crea `opciones_mapa.json`; si el archivo ya existe,
   error que pide editar el archivo (no pisa cambios copiados). Prueba en Task 3.
3. **El usuario borra un elemento obligatorio** (la escala) a mano → se anota `(MANUAL)`, queda en
   `opciones["quitados"]`, y el revisor lo sigue reportando como faltante. Prueba en Task 4.
4. **Un XML de elemento manual corrupto o de otra versión** → la regeneración sigue, no lo pone, y
   anota "revisar a mano". Prueba en Task 5.
5. **Corrección de registro rechazada** → el punto vuelve a su lugar en `registros.gpkg` y no
   queda nada en `correcciones_manuales.csv`. Prueba en Task 6.

---

### Task 1: Comprobar el conector (manual, con el usuario)

**Files:**
- Create: `skills/mapas-biodiversidad/referencias/qgis-en-vivo.md`

**Interfaces:**
- Produces: la línea exacta que se pasa a la herramienta de correr código, el nombre real de esa
  herramienta y de las de lectura/guardar/captura, y el límite de tiempo de ejecución. Las tareas
  2 y 8 usan estos nombres.

- [ ] **Step 1:** Con el usuario: instalar "QGIS MCP" 0.16.2 desde el administrador de
  complementos; definir `QGIS_MCP_TOKEN` como variable de entorno de usuario de Windows (el
  usuario la escribe, Claude no la ve); pulsar "Start Server".
- [ ] **Step 2:** Con el usuario: `claude mcp add -s user qgis -- uvx --from <zip del tag v0.16.2> qgis-mcp-server`
  (el token se toma de la misma variable de entorno). Reiniciar Claude Code.
- [ ] **Step 3:** Comprobar, anotando el resultado de cada uno: `ping`/diagnóstico responde; la
  herramienta de correr código ejecuta
  `import runpy; runpy.run_path(r"<ruta con espacios>/prueba.py", run_name="__main__")` y el
  script ve `qgis.utils.iface` distinto de `None` y `QgsProject.instance()`; `save_project` guarda;
  información de composición y captura funcionan; sin token el servidor rechaza la conexión.
  Medir el límite de tiempo con un script que duerme 30 s, 60 s, 120 s.
- [ ] **Step 4:** Si correr código no puede ejecutar un archivo, **detenerse** y volver con el
  usuario (el diseño depende de eso).
- [ ] **Step 5:** Escribir `referencias/qgis-en-vivo.md`: instalación (pasos 1–2), nombres reales
  de las herramientas permitidas, límite de tiempo medido, versión probada 0.16.2 y QGIS 3.44.16.
- [ ] **Step 6:** Commit `docs: instalación y comprobación del conector QGIS MCP`.

### Task 2: Modo en vivo y `correr_script`

**Files:**
- Create: `mapasbio/qgis/vivo.py`
- Modify: `mapasbio/qgis/correr.py` (`iniciar_qgis`, `cerrar_qgis`)
- Test: `tests/test_vivo.py` (sin QGIS), `tests/qgis/test_vivo.py`

**Interfaces:**
- Produces:
  - `en_vivo() -> bool` — `True` si `qgis.utils.iface` existe y no es `None`.
  - `linea_correr(script: Path) -> str` — la línea para la herramienta de correr código: agrega
    la raíz del plugin a `sys.path` y llama `correr_script(r"<script>")`. Sin QGIS.
  - `correr_script(script: Path) -> None` — `ValueError` si `script` no está en una carpeta
    `scripts/` cuyo padre tiene `proyecto.yaml`; si no, `runpy.run_path(..., run_name="__main__")`.
  - `proyecto_destino(qgz: Path) -> QgsProject` — en vivo: `QgsProject.instance()` si su
    `fileName()` es `qgz`; si está vacío y sin cambios, lo lee de `qgz` (o lo guarda ahí si no
    existe); si es otro archivo o tiene cambios sin guardar (`isDirty()`), `ValueError` con el
    nombre del abierto. Sin ventana: `QgsProject()` nuevo, leyendo `qgz` si existe.
  - `iniciar_qgis()` devuelve `QgsApplication.instance()` sin crear otra si `en_vivo()`;
    `cerrar_qgis(app)` no hace nada si `en_vivo()`.

- [ ] **Step 1: Pruebas que fallan.** `tests/test_vivo.py`: `test_linea_correr_tiene_ruta_con_espacios`
  (la línea contiene `correr_script(r"` y la ruta exacta con espacios, y compila con `compile`);
  `test_correr_script_fuera_de_scripts_rechaza` (archivo en `tmp_path/otro/x.py` → `ValueError`);
  `test_correr_script_corre` (proyecto con `proyecto.yaml` y `scripts/01.py` que escribe un archivo
  → el archivo existe). `tests/qgis/test_vivo.py`: `test_en_vivo_falso_sin_ventana`;
  `test_proyecto_destino_otro_abierto_rechaza` y `test_proyecto_destino_sucio_rechaza` (con
  `monkeypatch` de `qgis.utils.iface` y `QgsProject.instance()` apuntando a otro archivo / con
  `setDirty(True)`); `test_iniciar_qgis_en_vivo_reusa_instancia`.
- [ ] **Step 2:** `pytest tests/test_vivo.py -v` → FAIL; QGIS:
  `"<QGIS>/bin/python-qgis-ltr.bat" "<RAIZ>/correr_en_qgis.py" -m pytest tests/qgis/test_vivo.py -q` → FAIL.
- [ ] **Step 3:** Implementar en `mapasbio/qgis/vivo.py` (importa `qgis` solo dentro de las
  funciones que lo necesitan, para que `linea_correr` y `correr_script` se prueben sin QGIS) y en
  `correr.py`.
- [ ] **Step 4:** Las dos corridas → PASS; `pytest -q` sin regresiones.
- [ ] **Step 5:** Commit `feat(vivo): correr scripts dentro del QGIS abierto`.

### Task 3: `opciones_mapa.json`

**Files:**
- Create: `mapasbio/mapa_opciones.py`
- Modify: `mapasbio/qgis/mapa.py` (`componer_mapa`, `_colocar` por id)
- Test: `tests/test_mapa_opciones.py`, `tests/qgis/test_mapa.py`

**Interfaces:**
- Produces (sin QGIS):
  - `ARCHIVO = "05_mapas/opciones_mapa.json"`
  - `leer_opciones(proyecto: Path) -> dict` — `{}` si no existe; `ValueError` si no es un objeto JSON.
  - `guardar_opciones(proyecto: Path, opciones: dict) -> Path` — UTF-8, `ensure_ascii=False`,
    escritura atómica (`.tmp` + `os.replace`, como `guardar_resultado`).
  - Claves nuevas en las opciones: `posiciones: {id_elemento: [x, y, ancho, alto]}` (mm; `ancho`
    y `alto` pueden ser `null` para tamaño automático), `extension: [xmin, ymin, xmax, ymax]` en el
    SRC del proyecto, `quitados: [id_elemento]`, y en cada capa de `capas` las claves opcionales
    `filtro` (expresión de QGIS) y `estilo` (ruta a `.qml`).
- `componer_mapa(ruta_proyecto: Path, opciones: dict | None = None, exportar: bool = True) -> dict`:
  con `None` lee `opciones_mapa.json` (`ValueError` si no existe); con un dict y sin archivo, lo
  guarda y sigue; con un dict y archivo existente distinto, `ValueError("…edita 05_mapas/opciones_mapa.json…")`.
  Las posiciones fijas de hoy (título, mapa, norte, escala, ubicación, leyenda, src, fuentes,
  autor) son el valor por omisión; `posiciones[id]` las reemplaza. `extension` reemplaza el cálculo
  por los puntos. `filtro` → `setSubsetString`; `estilo` → `loadNamedStyle`.

- [ ] **Step 1: Pruebas que fallan.** `test_leer_opciones_sin_archivo` (`{}`);
  `test_guardar_y_leer_utf8` (`"Península"` ida y vuelta); `test_leer_opciones_no_objeto` (`[]` →
  `ValueError`). QGIS: `test_componer_con_dict_crea_archivo`;
  `test_componer_con_dict_y_archivo_distinto_rechaza`; `test_posicion_de_leyenda`
  (`posiciones={"leyenda": [30, 40, None, None]}` → `positionWithUnits()` x=30, y=40);
  `test_extension_fija`; `test_filtro_de_capa` (`"fuente = 'GBIF'"` → `subsetString()` igual).
- [ ] **Step 2:** Correr → FAIL.
- [ ] **Step 3:** Implementar. `_colocar` recibe el id y busca `opciones["posiciones"].get(id)`.
- [ ] **Step 4:** Correr → PASS; `tests/qgis -q` completo sin regresiones (las pruebas viejas
  pasan su dict y no tienen archivo).
- [ ] **Step 5:** Commit `feat(mapa): opciones del mapa en opciones_mapa.json`.

### Task 4: Foto del proyecto y diferencias

**Files:**
- Create: `mapasbio/cambios.py` (sin QGIS), `mapasbio/qgis/estado.py`
- Test: `tests/test_cambios.py`, `tests/qgis/test_estado.py`

**Interfaces:**
- Produces (sin QGIS, `mapasbio/cambios.py`):
  - Forma de la foto: `{"capas": {ruta_relativa: {"nombre", "visible", "filtro", "estilo_hash"}},
    "elementos": {uuid: {"id", "tipo", "pos": [x, y, w, h], "texto"}}, "extension": [4 floats],
    "puntos_hash": str}`. `texto` solo en etiquetas.
  - `diferencias(antes: dict, ahora: dict) -> list[dict]` — cada una
    `{"tipo": <ver abajo>, "clave": str, "antes": ..., "ahora": ...}`. Tipos:
    `posicion`, `texto`, `extension`, `filtro`, `nombre_capa`, `visible`, `estilo`, `capa_nueva`,
    `capa_quitada`, `elemento_nuevo`, `elemento_quitado`, `puntos`. Posiciones con tolerancia de
    0.1 mm.
  - `aplicar_diferencias(opciones: dict, difs: list[dict]) -> tuple[dict, list[dict]]` —
    devuelve opciones nuevas (no muta la entrada) y las diferencias que no describe
    (`elemento_nuevo`, `estilo`, `puntos`, y `texto` de elementos sin id conocido). `posicion` de
    un id conocido → `posiciones`; `elemento_quitado` con id → `quitados`; `texto` del id `titulo`
    → `titulo`; `extension`, `filtro`, `nombre_capa`, `capa_nueva` (`{"ruta"}` al final de
    `capas`), `capa_quitada` → `opciones`.
  - `linea_bitacora(dif: dict) -> str` — empieza con `(MANUAL) ` (p. ej.
    `(MANUAL) leyenda movida a x=12.0, y=140.0`).
- Produces (QGIS, `mapasbio/qgis/estado.py`):
  - `foto(qp: QgsProject, proyecto: Path) -> dict`; `guardar_foto(proyecto: Path, foto: dict) -> Path`
    (`05_mapas/estado/foto.json`); `leer_foto(proyecto: Path) -> dict | None`.
  - `estilo_hash` = sha1 del QML que da `exportNamedStyle`; `puntos_hash` = sha1 de las
    geometrías y `id_registro` de la capa "Registros" ordenadas.

- [ ] **Step 1: Pruebas que fallan.** `test_sin_cambios` (`diferencias(f, f) == []`);
  `test_movimiento_bajo_tolerancia` (0.05 mm → `[]`); `test_leyenda_movida` (→ `posicion` y
  `aplicar_diferencias` pone `posiciones["leyenda"]`); `test_titulo_editado`;
  `test_elemento_nuevo_no_descrito` (queda en la segunda lista); `test_escala_quitada`
  (→ `quitados == ["escala"]`, Review Focus 3); `test_capa_nueva`; `test_no_muta_entrada`;
  `test_linea_bitacora_manual`. QGIS: `test_foto_detecta_leyenda_movida` (componer, guardar foto,
  mover la leyenda, nueva foto → una diferencia `posicion` con clave del uuid de la leyenda e id
  `leyenda`).
- [ ] **Step 2:** Correr → FAIL. **Step 3:** Implementar. **Step 4:** Correr → PASS.
- [ ] **Step 5:** Commit `feat(cambios): foto del proyecto y diferencias`.

### Task 5: Sincronizar cambios manuales y editar el proyecto abierto

**Files:**
- Modify: `mapasbio/qgis/estado.py`, `mapasbio/qgis/mapa.py`
- Test: `tests/qgis/test_estado.py`, `tests/qgis/test_mapa.py`

**Interfaces:**
- Consumes: `proyecto_destino` (Task 2), `leer_opciones`/`guardar_opciones` (Task 3),
  `diferencias`/`aplicar_diferencias`/`linea_bitacora` (Task 4).
- Produces:
  - `sincronizar_cambios(proyecto: Path, qp: QgsProject) -> list[str]` — compara `foto(qp)` con
    `leer_foto`; aplica lo describible a `opciones_mapa.json`; cada `elemento_nuevo` →
    `05_mapas/elementos_manuales/<uuid>.xml` con `QgsLayoutItem.writeXml`; cada `estilo` →
    `saveNamedStyle` en `05_mapas/estilos/<nombre_archivo_capa>.qml` y `capas[i]["estilo"]`;
    `puntos` → lo deja a Task 6 (solo lo devuelve en la lista). Escribe cada línea con
    `registrar(proyecto, linea)`, guarda la foto nueva y devuelve las líneas. Sin foto previa:
    guarda la foto y devuelve `[]`.
  - `poner_elementos_manuales(layout: QgsPrintLayout, proyecto: Path) -> list[str]` — inserta cada
    XML con `layout.addItemsFromXml`; un XML que no se puede leer → no se pone y devuelve
    `(MANUAL) revisar a mano: <archivo>` (también a la bitácora).
  - `componer_mapa` (cambia): toma el proyecto con `proyecto_destino(05_mapas/mapa.qgz)`; si
    `mapa.qgz` existe, llama primero a `sincronizar_cambios`. Si la composición "Mapa" ya existe,
    **la actualiza** (título, puntos y su simbología, capas, posiciones, extensión, `quitados`) sin
    tocar elementos que no tengan id de `ELEMENTOS_OBLIGATORIOS` ni `silueta_*`; si no existe, la
    arma como hoy y luego llama `poner_elementos_manuales`. Cambiar `tamano` de hoja con una
    composición existente → `ValueError` que dice qué cambia. Al final guarda el `.qgz`, exporta
    si `exportar`, y guarda la foto.
  - Los ids de `quitados` no se crean; `verificar_layout` los sigue dando como faltantes.

- [ ] **Step 1: Pruebas que fallan.** `test_sincronizar_sin_foto` (`[]` y crea `foto.json`);
  `test_sincronizar_leyenda_movida` (opciones con la posición nueva y una línea `(MANUAL)` en la
  bitácora); `test_recuadro_manual_sobrevive_regeneracion` (agregar un `QgsLayoutItemShape` sin id,
  guardar, `componer_mapa` sin ventana desde cero en otra carpeta copiando `opciones_mapa.json` y
  `elementos_manuales/` → hay un `QgsLayoutItemShape` en la misma posición);
  `test_xml_corrupto_no_detiene` (Review Focus 4); `test_actualizar_no_borra_elemento_manual`
  (segunda llamada a `componer_mapa` con `tamano_punto` distinto → el recuadro manual sigue y el
  tamaño cambió); `test_cambiar_hoja_con_mapa_rechaza`; `test_quitado_sigue_faltante`.
- [ ] **Step 2:** Correr → FAIL. **Step 3:** Implementar. **Step 4:** Correr `tests/qgis -q` → PASS.
- [ ] **Step 5:** Commit `feat(vivo): copiar cambios manuales y editar el mapa sin rehacerlo`.

### Task 6: Correcciones de registros con aprobación

**Files:**
- Create: `mapasbio/correcciones.py` (sin QGIS)
- Modify: `mapasbio/qgis/estado.py`, `mapasbio/qgis/mapa.py`, `mapasbio/revision.py`
- Test: `tests/test_correcciones.py`, `tests/test_revision.py`, `tests/qgis/test_estado.py`

**Interfaces:**
- Produces (sin QGIS):
  - `COLUMNAS = ["id_registro", "accion", "lat_antes", "lon_antes", "lat", "lon", "especie", "motivo", "fecha"]`;
    `accion` ∈ `mover`, `borrar`, `agregar`. Archivos: `02_depuracion/correcciones_pendientes.csv`
    y `02_depuracion/correcciones_manuales.csv`.
  - `aplicar_correcciones(limpio: pd.DataFrame, correcciones: pd.DataFrame) -> pd.DataFrame` — no
    muta; `agregar` usa `fuente="manual"` y `id_registro` `manual-<n>`; un `id_registro` que no
    existe → `ValueError`.
  - `aprobar(proyecto: Path, ids: list[str], motivo: str) -> int` — pasa esas filas de pendientes
    a manuales con `motivo` y `fecha`, `registrar(proyecto, "(MANUAL) corrección de registros …", aprobado=True)`.
    `motivo` vacío → `ValueError`.
  - `rechazar(proyecto: Path, ids: list[str]) -> int` — las quita de pendientes y lo anota.
- Produces (QGIS):
  - `cambios_en_registros(capa: QgsVectorLayer, esperado: pd.DataFrame) -> pd.DataFrame` (filas
    con `COLUMNAS` sin `motivo` ni `fecha`), comparando por `id_registro` con tolerancia de 1e-7°.
  - `sincronizar_cambios` (Task 5) escribe esas filas en `correcciones_pendientes.csv` cuando hay
    diferencia `puntos`, y anota `(MANUAL) cambios en registros pendientes de aprobación: N`.
  - `restaurar_registros(proyecto: Path, qp: QgsProject) -> None` — rehace la capa "Registros"
    (`registros.gpkg`) desde `limpio.csv` + correcciones aprobadas.
  - `componer_mapa` usa `aplicar_correcciones(limpio, manuales)` para los puntos.
- `revisar_proyecto`: `correcciones_pendientes.csv` con filas → problema ALTA "Registros"
  ("N cambios manuales sin aprobar"). `redactar_metodos`: si hay correcciones aprobadas, una frase
  con N por acción y que se aprobaron con motivo (detalle en `02_depuracion/correcciones_manuales.csv`).

- [ ] **Step 1: Pruebas que fallan.** `test_mover`, `test_borrar`, `test_agregar_id_manual`,
  `test_id_inexistente_rechaza`, `test_aprobar_sin_motivo_rechaza`,
  `test_aprobar_mueve_y_registra`, `test_rechazar_no_deja_rastro_en_manuales`;
  `test_revision_pendientes_es_alta`, `test_metodos_menciona_correcciones`. QGIS:
  `test_detecta_punto_movido`, `test_rechazo_restaura_punto` (Review Focus 5: mover, sincronizar,
  `rechazar`, `restaurar_registros` → coordenadas originales y `correcciones_manuales.csv` vacío o
  inexistente).
- [ ] **Step 2:** Correr → FAIL. **Step 3:** Implementar. **Step 4:** Correr las dos suites → PASS.
- [ ] **Step 5:** Commit `feat(depuracion): correcciones manuales de registros con aprobación`.

### Task 7: Cada fase carga sus capas en el proyecto

**Files:**
- Modify: `mapasbio/qgis/vivo.py`
- Test: `tests/qgis/test_vivo.py`

**Interfaces:**
- Produces:
  - `GRUPOS = {"depuracion": "02 Depuración", "capas": "03 Capas", "satelite": "04 Satélite", "mapa": "05 Mapa"}`
  - `cargar_en_grupo(qp: QgsProject, fase: str, capas: list[tuple[Path, str]]) -> list` — crea el
    grupo si no existe; una capa con la misma fuente ya cargada se reemplaza, no se duplica;
    `fase` fuera de `GRUPOS` → `ValueError`.
  - `cargar_marcados(qp: QgsProject, marcado_csv: Path) -> QgsVectorLayer` — capa "Registros
    marcados" en el grupo de depuración, categorizada por `motivos` (vacío = "conservado").
  - `componer_mapa` pone las capas del mapa en el grupo "05 Mapa".

- [ ] **Step 1: Pruebas que fallan.** `test_cargar_dos_veces_no_duplica`, `test_fase_invalida`,
  `test_marcados_por_motivo` (CSV con dos motivos y una fila sin motivo → 3 categorías).
- [ ] **Step 2:** Correr → FAIL. **Step 3:** Implementar. **Step 4:** Correr → PASS.
- [ ] **Step 5:** Commit `feat(vivo): grupos por fase en el proyecto`.

### Task 8: Skill y subagentes

**Files:**
- Modify: `skills/mapas-biodiversidad/SKILL.md`, `agents/depurador.md`, `agents/capas.md`,
  `agents/percepcion-remota.md`, `agents/cartografo.md`, `README.md`
- Test: `tests/test_agentes.py`

**Interfaces:**
- Consumes: nombres de herramientas y límite de tiempo de Task 1; funciones de Tasks 2–7.

- [ ] **Step 1: Prueba que falla.** `test_skill_modo_en_vivo`: `SKILL.md` tiene un encabezado
  `## Modo en vivo` y menciona `linea_correr`, `sincronizar_cambios`, `correcciones_pendientes`,
  `QGIS_MCP_TOKEN` y `referencias/qgis-en-vivo.md`; cada uno de los 4 agentes menciona
  `cargar_en_grupo` o `componer_mapa` en su sección de vivo.
- [ ] **Step 2:** `pytest tests/test_agentes.py -v` → FAIL.
- [ ] **Step 3:** Escribir. `## Modo en vivo` en `SKILL.md`: cómo saber si hay conexión; la regla
  (escribir `scripts/NN_*.py`, correrlo con `linea_correr`, nunca pegar otro código); herramientas
  permitidas (Global Constraints); `save_project` y `sincronizar_cambios` antes de cada cambio de
  Claude y después de cada aprobación; mostrar las líneas `(MANUAL)` al usuario; correcciones
  pendientes → mostrar antes/después y pedir aprobación y motivo (`aprobar`/`rechazar` +
  `restaurar_registros`); captura antes de las aprobaciones 3, 4 y 5; otro proyecto abierto →
  preguntar; sin conexión → modo v1. Cada agente: un párrafo "En vivo" con la función que carga su
  resultado. README: sección corta que remite a `referencias/qgis-en-vivo.md`.
- [ ] **Step 4:** `pytest -q` → PASS.
- [ ] **Step 5:** Commit `docs(skill): modo en vivo`.

### Task 9: Prueba de punta a punta (manual, con el usuario)

- [ ] **Step 1:** Copia de `mapas/Mapa Rhinella marina Yucatan` a una carpeta de prueba dentro
  de `mapas/` (la original no se toca). QGIS abierto con el conector.
- [ ] **Step 2:** Desde la depuración: ver los grupos aparecer; en la composición, mover la
  leyenda y dibujar un recuadro a mano; mover un punto de registro y aprobar la corrección; mover
  otro y rechazarla.
- [ ] **Step 3:** Pedir un cambio a Claude ("puntos más chicos") → el recuadro y la leyenda siguen.
- [ ] **Step 4:** Cerrar QGIS, regenerar sin ventana con los scripts en una tercera carpeta →
  comparar `mapa.png` a la vista con el usuario; bitácora con las líneas `(MANUAL)`; revisor sin
  ALTA nuevos.
- [ ] **Step 5:** Anotar lo encontrado en `docs/correcciones-v2-en-vivo.md` y hacer commit.
