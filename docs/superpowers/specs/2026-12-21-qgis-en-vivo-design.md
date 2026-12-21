# QGIS en vivo (versión 2, parte 1) — Diseño

Fecha: 2026-12-21. Sigue al diseño de la versión 1 (`docs/2026-12-20-skill-mapas-qgis-diseno.md`,
sección 6).

## 1. Para qué

El usuario quiere **ver el flujo de trabajo en QGIS mientras pasa**, desde los registros hasta el
diseño del mapa, para poder intervenir si quiere hacer algo distinto. Y quiere que **todo quede
editable con las herramientas normales de QGIS**, para cambiar cosas él mismo.

Hoy (v1) cada fase corre con QGIS sin ventana y al final solo se ve `mapa.png`. El `mapa.qgz` ya
es editable (capas y composición como elementos), pero `componer_mapa` lo arma de cero cada vez
que se regenera y **borra lo que el usuario cambió a mano**.

## 2. Metas, no metas y anti-metas

**Metas**
- Con QGIS abierto, las fases que producen capas cargan sus resultados en el proyecto abierto, y
  la composición del mapa se arma ahí, a la vista del usuario.
- El usuario puede editar a mano cualquier cosa (capas, estilos, composición) en cualquier momento.
- **El proyecto abierto manda:** después de abrirlo, Claude ya no lo regenera de cero. Edita ese
  mismo proyecto.
- **Los cambios manuales vuelven a los scripts** (decisión del usuario, "ambas"):
  - se detectan comparando el proyecto con el último estado conocido y se anotan en la bitácora;
  - lo que `opciones_mapa.json` sabe describir pasa a `opciones_mapa.json`;
  - lo que no sabe describir (un recuadro, una flecha, una etiqueta extra) se guarda como el XML
    con el que QGIS describe ese elemento, y la regeneración lo vuelve a colocar;
  - si algo no se puede reconstruir igual, se anota como "revisar a mano" y no se finge que quedó.
- Sin QGIS abierto, todo funciona como en la v1.

**No metas (en esta parte)**
- Mapas web, modelos de distribución y zoonosis (otras partes de la v2).
- Controlar QGIS en otra computadora o por red.
- Deshacer propio: se usa el deshacer de QGIS.

**Anti-metas** (fracaso aunque "funcione")
- Perder un cambio que el usuario hizo a mano.
- Un cambio hecho en vivo que no queda en ningún script ni en la bitácora.
- Correr en QGIS código que no quedó guardado en `scripts/`.
- Saltarse cualquiera de los 6 puntos de aprobación de la v1 por estar en vivo.

## 3. Restricciones

- Windows 11, QGIS 3.44.16 LTR (Python 3.12), Claude Code. Rutas con espacios (ver la v1).
- Las reglas de la v1 siguen: bitácora, scripts numerados, nada se excluye sin aprobación,
  `00_originales/` intocable, declarar el uso de IA.
- El plugin `mapasbio` no incluye ni copia código del conector (GPL-2.0); el usuario lo instala
  aparte.

## 4. Enfoques considerados

- **A. Conector existente de QGIS para Claude (elegido por el usuario).** Plugin en QGIS más
  servidor MCP en Claude Code. Menos código propio; la reproducibilidad se asegura con reglas de
  uso (sección 5.2).
- **B. Plugin propio de mapasbio** que solo corre scripts de `scripts/` dentro de QGIS.
  Reproducible por construcción, pero hay que programarlo y mantenerlo. No elegido.
- **Recargar el `.qgz` cuando cambie el archivo.** Descartado: no es en vivo y borra los cambios
  manuales.

**Cuál conector (decisión de Claude):** `nkarasiak/qgis-mcp`. Frente a `jjsantos01/qgis_mcp`:
es el "QGIS MCP" publicado en el repositorio oficial de complementos de QGIS (plugins.qgis.org, ID 4831; no hay uno hecho por el proyecto QGIS), está mantenido (v0.16.2 estable ahí, diciembre de 2026), se instala desde el administrador de complementos de
QGIS, soporta QGIS 3.28+ y Windows, tiene herramientas de composición y captura de pantalla, token
opcional y escucha solo en `localhost`. El de jjsantos01 se probó solo en QGIS 3.22, no tiene
licencia visible ni herramientas de composición.

## 5. Diseño

### 5.1 Instalación y conexión
- El usuario instala "QGIS MCP" desde el administrador de complementos de QGIS y pulsa
  "Start Server".
- Claude Code: `claude mcp add -s user qgis -- uvx --from <zip de una versión fija> qgis-mcp-server`.
  Plugin y servidor en **la misma versión fija** (el conector lo exige; la estable del repositorio de QGIS, hoy 0.16.2); la versión probada se
  anota en `fuentes.md` / README.
- **Token obligatorio** (`QGIS_MCP_TOKEN`): sin él, cualquier programa local puede correr código
  en QGIS. La skill guía cómo ponerlo en ambos lados sin escribirlo en el chat ni en el repo.
- La skill detecta si hay conexión (herramienta `ping` o similar). Sin conexión: modo v1.

### 5.2 Regla de reproducibilidad (el centro del diseño)
- **Todo cambio al proyecto pasa por un script de `scripts/`.** Claude escribe primero
  `scripts/NN_<qué>.py` y después pide al conector que lo ejecute dentro de QGIS con su
  herramienta de correr código, leyendo el archivo (no pegando código distinto). Lo que corre en
  vivo es exactamente lo que queda guardado.
- Las herramientas del conector que **solo leen** se usan libremente: información del proyecto,
  capas, composición, capturas de pantalla y renders para mostrar el avance.
- Las herramientas del conector que **cambian** el proyecto directamente (agregar capas,
  estilos, elementos de la composición, etc.) **no se usan**: no dejan script.
- Cada script de vivo se puede correr también sin QGIS abierto con `correr_en_qgis.py`, para
  regenerar. Los scripts detectan en cuál de los dos modos están.
- Bitácora: se anota cada script corrido en vivo; los cambios del usuario llevan la etiqueta
  `(MANUAL)`.

### 5.3 Qué se ve en vivo, fase por fase
Las fases sin QGIS (taxonomía, descargas, depuración en pandas) siguen fuera de QGIS. Sus
resultados se cargan como capas al terminar. En el proyecto abierto, un grupo por fase:
- **Depuración:** registros crudos y marcados por motivo (cada motivo con su color), y después el
  limpio. Ayuda a ver las exclusiones en la aprobación 2.
- **Capas:** capas originales, reproyectadas y recortadas, con su estilo.
- **Satélite:** escenas e índices (NDVI, etc.).
- **Mapa:** la composición se arma en el proyecto abierto. Antes de cada aprobación, Claude
  muestra una captura.
Los grupos de trabajo (crudos, marcados) se pueden apagar u ocultar; el mapa final usa solo las
capas que elige `opciones_mapa.json`.

### 5.3b El proyecto en vivo (decisiones de Claude tras la revisión)
- **Un solo proyecto por estudio:** `05_mapas/mapa.qgz`, con los grupos de cada fase y la
  composición. Los grupos de trabajo se guardan en el mismo archivo y la regeneración también
  los reconstruye (solo es cargar capas); la prueba de regeneración compara la composición.
- Si el usuario tiene abierto otro proyecto, Claude pregunta antes de abrir `mapa.qgz` en su
  lugar; si el abierto tiene cambios sin guardar, se lo dice y no lo cierra.
- **El archivo guardado es la referencia.** Antes de comparar, Claude pide al conector que guarde
  el proyecto (guardar no cambia el contenido). Lo que el usuario no guardó también queda, porque
  se guarda primero.
- PNG y PDF se exportan, como en la v1, en la aprobación 5 y al terminar.
- **También sin QGIS abierto** se compara primero `mapa.qgz` con el último estado (la comparación
  lee el archivo sin ventana). Así se conservan los cambios hechos con el conector apagado.
  Nunca se rehace `mapa.qgz` de cero si tiene cambios manuales sin copiar.

### 5.4 Cambios en el código de la v1
- **`opciones_mapa.json` es nuevo** (decisión de Claude): hoy las opciones del mapa están dentro
  de `scripts/NN_mapa.py` y `mapa.json` es solo el recibo de lo exportado (rutas y `faltantes`,
  que lee el revisor). Las opciones pasan a `05_mapas/opciones_mapa.json`, que el script lee; las
  posiciones y tamaños que hoy están fijos en `mapa.py` (leyenda, escala, norte, textos) se
  vuelven opciones con los valores actuales por omisión. `mapa.json` sigue igual.
- `componer_mapa` hoy arma "un proyecto QGIS propio" y **no toca el proyecto abierto**. Necesita
  poder trabajar sobre el proyecto abierto (`QgsProject.instance()`) y, una vez que existe la
  composición, **editarla en lugar de rehacerla**.
- La regeneración (sin QGIS abierto) aplica `opciones_mapa.json` y después los elementos manuales
  guardados (5.5).

### 5.5 Copiar los cambios manuales
- Después de cada aprobación y antes de cada cambio de Claude, un script compara el proyecto
  abierto con el último estado guardado (`05_mapas/estado/`).
- Diferencias que `opciones_mapa.json` describe (posición y tamaño de leyenda, escala, títulos, tamaño de
  puntos, colores, orden y nombres de capas, etc.) → se actualiza `opciones_mapa.json`.
- Elementos que no describe → `05_mapas/elementos_manuales/<id>.xml` (XML del elemento de QGIS).
  La regeneración los inserta igual.
- Lo que no se pueda reconstruir → bitácora `(MANUAL) revisar a mano: …`.
- Todo cambio detectado se anota en la bitácora con `(MANUAL)`.
- Si el usuario cambia una capa (no la composición), por ejemplo su estilo, el estilo se guarda
  en `.qml` junto a la capa y el script del mapa lo carga.

- Cambios del usuario en la composición, estilos, extensión del mapa, filtros de capa o capas
  nuevas que agregue: se copian sin pedir aprobación (los hizo él) y quedan en la bitácora con
  `(MANUAL)`. Una capa nueva se registra con su ruta y estilo para que la regeneración la cargue.
- Cambios del usuario a los **datos de los registros** (mover, borrar o agregar puntos), decisión
  del usuario: **corrección con aprobación**. Las capas de registros se pueden editar en QGIS.
  Claude detecta el cambio, lo muestra (qué registro, antes y después) y pide aprobación y motivo.
  Lo aprobado se guarda en `02_depuracion/correcciones_manuales.csv` (identificador, acción,
  valores, motivo, fecha), que se aplica después de la depuración aprobada, así que la
  regeneración da lo mismo. Queda en la bitácora con `(MANUAL)` y `aprobado=True`, y el párrafo de
  métodos lo menciona. Si no se aprueba, el punto vuelve a como estaba. Nunca se toca
  `00_originales/`.

## 6. Riesgos conocidos
- Primer paso del plan: comprobar con el conector instalado que su herramienta de correr código
  puede ejecutar un archivo por su ruta (si solo acepta texto, se le pasa una línea que lee y
  corre el archivo), y que la versión y el token funcionan como dice su documentación.
- El conector tiene un límite de tiempo para correr código. Las tareas largas (descargas,
  satélite) corren fuera de QGIS y solo se carga el resultado.
- Dependemos de un proyecto ajeno: versión fija y probada; si cambia, se actualiza a propósito.
- La comparación de cambios manuales no cubrirá todo al principio; lo que no cubra se marca
  "revisar a mano".

## 7. Pruebas
- Unitarias (sin QGIS): leer y escribir `opciones_mapa.json` desde una lista de diferencias.
- Con QGIS (marcadas `qgis`): detectar un cambio de posición de leyenda; guardar y volver a poner
  un elemento manual por XML; regenerar sin QGIS y comparar la composición.
- Manual: el proyecto de *Rhinella* con QGIS abierto, de la depuración al mapa, moviendo algo a
  mano en medio y regenerando al final.

## 8. Queda a criterio de quien construya
- El formato de `05_mapas/estado/` y cómo se calcula la diferencia.
- Qué campos exactos de la composición cubre `opciones_mapa.json` en la primera versión.
- Cómo detecta un script si corre dentro de QGIS abierto o sin ventana.
- Nombres y colores de los grupos de cada fase.
