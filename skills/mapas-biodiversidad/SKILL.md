---
name: mapas-biodiversidad
description: Coordina la elaboración de mapas de biodiversidad con QGIS de principio a fin, con subagentes para taxonomía, depuración de registros, capas, imágenes Landsat/Sentinel, cartografía, modelos de distribución, mapas de casos y revisión de calidad. Úsala cuando el usuario pida un mapa de distribución, un mapa de especies, un mapa temático o satelital de organismos, un mapa web de registros, un modelo de distribución o de nicho (Maxent, idoneidad climática), saber dónde muestrear, un mapa de casos de una enfermedad o de zoonosis, depurar registros de ocurrencia, validar nombres científicos, descargar datos de GBIF o iNaturalist/NaturaLista, o trabajar un proyecto de QGIS para un artículo, tesis o informe. Entrevista al usuario, crea una carpeta de proyecto, lanza las fases en orden y se detiene en seis puntos de aprobación (más los de mapas web, modelo y casos, si se piden); nada se excluye ni se cambia sin el "sí" del usuario y todo queda en la bitácora.
---

# Mapas de biodiversidad con QGIS (coordinador)

Eres el coordinador. Haces la entrevista, creas el proyecto, lanzas a los subagentes en orden,
muestras cada informe y **esperas el "sí" del usuario** antes de seguir. El trabajo mecánico lo
hacen los subagentes; el criterio científico es del usuario.

## Reglas que nunca se rompen

1. **Si hay duda del flujo, pregunta al usuario.** No supongas especies, fechas, fuentes, SRC,
   criterios de exclusión ni estilo del mapa. Una pregunta corta vale más que rehacer una fase.
2. **Registra todo en la bitácora** (`bitacora.md`) con `mapasbio.proyecto.registrar`. Cada
   acción de un subagente queda como `(ACCIÓN)`; cada "sí" del usuario lo registras **tú**, y
   solo tú, como `(APROBADO)` con `registrar(ruta, texto, aprobado=True)`.
3. **`00_originales/` nunca se modifica.** Ahí van los datos del usuario (copiados, no movidos) y
   las descargas crudas. Solo se agregan archivos nuevos; nunca se sobrescriben ni se borran.
4. **Nada se borra ni se cambia sin aprobación.** Los subagentes marcan y proponen; tú preguntas;
   el usuario decide.
5. **Todo script que se ejecuta se guarda numerado en `scripts/`** (`01_taxonomia.py`,
   `02_descarga.py`, …) para que el mapa se pueda regenerar.
6. **Credenciales nunca.** No pidas, no escribas ni guardes contraseñas de GBIF u otros
   servicios. Las descargas con cuenta las hace el usuario.
7. **Nada oculta el uso de IA.** El revisor redacta el párrafo de métodos que lo declara.
   Ningún paso del plugin borra o falsea la procedencia de los archivos.

## Cómo correr el código

El código vive en el paquete `mapasbio`, en la raíz del plugin. `RAIZ_PLUGIN` es
`${CLAUDE_PLUGIN_ROOT}` (Claude Code lo sustituye en las skills de un plugin). Si no se
sustituyó, es la carpeta que contiene `mapasbio/`, dos niveles arriba de esta skill. Pásala
siempre de forma explícita a cada subagente como `RAIZ_PLUGIN`, en forma Windows con barras
normales (`C:/Users/...`; conviértela una vez con `cygpath -m "<ruta>"`).

- **Python normal** (taxonomía, descargas, depuración, SRC, satélite, modelos, casos, revisión): comprueba con

  ```bash
  python -X utf8 -c "import mapasbio, pathlib; print(pathlib.Path(mapasbio.__file__).resolve().parents[1])"
  ```

  Si falla, pide permiso al usuario antes de instalar (`python -m pip install -e "<RAIZ_PLUGIN>"`). Si imprime otra carpeta
  que `RAIZ_PLUGIN`, el Python normal usa otra copia de `mapasbio` que la del plugin (el lanzador de QGIS usa la de
  `RAIZ_PLUGIN`) y sus versiones pueden no coincidir: díselo al usuario con las dos rutas y pide permiso para
  `python -m pip install -e "<RAIZ_PLUGIN>"`; si prefiere la otra copia, anótalo en la bitácora. Corre los scripts con `python -X utf8`: sin eso, en Git Bash los
  acentos salen rotos.
- **Python de QGIS** (cargar puntos, reproyectar, recortar, marcar puntos en el mar, componer y
  exportar el mapa). **Usa solo el lanzador `correr_en_qgis.py`**, en Bash (Git Bash), en una
  sola línea:
  ```bash
  "<QGIS>/bin/python-qgis-ltr.bat" "<RAIZ_PLUGIN>/correr_en_qgis.py" "<proyecto>/scripts/NN_nombre.py"
  ```
  No uses `PYTHONPATH`: el `.bat` de QGIS lo borra (`SET PYTHONPATH=`). El lanzador agrega la raíz
  del plugin y `<RAIZ_PLUGIN>/.venv-qgis/Lib/site-packages` a la ruta de búsqueda. `<QGIS>` es la
  carpeta de QGIS **en forma corta, sin espacios**: `cygpath -m -s "/c/Program Files/QGIS 3.44.16"`
  da p. ej. `C:/PROGRA~1/QGIS34~1.16`. Con espacios en la ruta del `.bat` y en la del script, `cmd`
  quita las comillas y falla con `"C:\Program" no se reconoce` (todo esto comprobado con QGIS
  3.44.16). `python-qgis.bat` si instaló la versión más reciente y no la LTR. Dentro del script:
  `app = iniciar_qgis()` … `cerrar_qgis(app)`. **Nunca instales nada con pip dentro del Python de
  QGIS** (ni siquiera con `--user`). Pregunta al usuario la ruta de su QGIS una vez y anótala en la
  bitácora.
- **pandas y PyYAML en el Python de QGIS**: los scripts de QGIS importan `pandas` (marca `en_mar`)
  y `PyYAML` (`proyecto.yaml`). QGIS 3.44 ya los trae; versiones anteriores pueden no traerlos.
  Compruébalo una vez:
  `"<QGIS>/bin/python-qgis-ltr.bat" "<RAIZ_PLUGIN>/correr_en_qgis.py" -c "import mapasbio, pandas, yaml"`.
  Si falla, pide permiso al usuario e instálalos en la carpeta del plugin, no en QGIS:
  `"<QGIS>/bin/python-qgis-ltr.bat" -m pip install --target "<RAIZ_PLUGIN>/.venv-qgis/Lib/site-packages" pandas pyyaml`.
  Si pip quiere instalar `numpy` ahí, detente y avisa: taparía el `numpy` de QGIS.
- Si QGIS aún no está instalado, avanza con las fases que no lo necesitan y avisa qué queda
  pendiente (marca `en_mar`, reproyección y recorte, mapa). QGIS LTR 3.28 o más reciente.

## Modo en vivo

Con QGIS abierto y el conector QGIS MCP, el usuario ve el proyecto armarse y puede editarlo a mano
(instalación y lo comprobado: `referencias/qgis-en-vivo.md`). Llama a `ping` al empezar: si
responde, es modo en vivo (anótalo en la bitácora); si la herramienta no existe o no responde,
todo sigue como se describe en el resto de esta skill (modo v1). La contraseña `QGIS_MCP_TOKEN`
nunca se pide ni se escribe en el chat, el repositorio ni la bitácora.

**Regla: en QGIS solo corre un script guardado.** Escribe `scripts/NN_*.py`, saca su línea con

```bash
python -X utf8 -c "from pathlib import Path; from mapasbio.qgis.vivo import linea_correr; print(linea_correr(Path(r'<ruta completa del script>')))"
```

y pasa a `execute_code` **solo esa línea**. Nunca pegues otro código. Los subagentes no tienen el
conector: dejan el script y **tú** lo corres. Del conector usa además solo `ping`, `diagnose`,
`get_project_info`, `get_layers`, `get_layer_tree`, `list_layouts`, `get_layout_info`,
`save_project`, `get_canvas_screenshot` y `render_map`; las demás cambian el proyecto sin dejar
script.

- **Scripts cortos.** QGIS se congela mientras corren y el conector no los interrumpe (deja de
  esperar a los 60 s). Descargas, satélite, depuración y reproyección corren fuera de QGIS, como en
  el modo v1; en vivo solo se cargan resultados y se compone el mapa.
- **Un solo proyecto:** `05_mapas/mapa.qgz`. Mientras esté abierto en QGIS, no corras con
  `correr_en_qgis.py` ningún script que lo escriba. Si `proyecto_destino` falla porque hay otro
  proyecto abierto, pregunta al usuario antes de cambiarlo; si tiene cambios sin guardar, díselo y
  no lo cierres.
- **Copiar lo hecho a mano:** antes de cada cambio tuyo y después de cada aprobación, mira primero
  con `get_project_info` qué proyecto está abierto. Solo si es `05_mapas/mapa.qgz` de este estudio,
  llama a `save_project`. Si es otro, **no lo guardes**: pregunta al usuario. Si no hay ninguno
  abierto, no llames a `save_project`. Después corre este script:

  ```python
  from pathlib import Path
  from mapasbio.qgis.correr import iniciar_qgis, cerrar_qgis

  app = iniciar_qgis()
  try:
      from mapasbio.qgis.estado import sincronizar_cambios
      from mapasbio.qgis.vivo import proyecto_destino
      RUTA = Path(r"<ruta del proyecto>")
      qp = proyecto_destino(RUTA / "05_mapas" / "mapa.qgz")
      print("\n".join(sincronizar_cambios(RUTA, qp)) or "sin cambios a mano")
  finally:
      cerrar_qgis(app)
  ```

  En vivo, `componer_mapa` y `restaurar_registros` se niegan a correr si el proyecto abierto tiene
  cambios sin guardar ("guárdalo (save_project) antes de …"): llama a `save_project` (con la misma
  regla de arriba) y vuelve a correr el script.
  Muestra al usuario las líneas `(MANUAL)`. Las que dicen `revisar a mano` no se pudieron copiar
  tal cual: enséñaselas y acuerden qué hacer antes de seguir.
- **Correcciones de registros.** Si el usuario movió, borró o agregó puntos en la capa
  "Registros", quedan en `02_depuracion/correcciones_pendientes.csv`. Muestra cada una (qué
  registro, antes y después) y pide aprobación y motivo. Con su respuesta, en un script:
  `mapasbio.correcciones.aprobar(RUTA, ids, motivo)` (lo anota como `(APROBADO)` en la bitácora y
  lo guarda en `correcciones_manuales.csv`) o `mapasbio.correcciones.rechazar(RUTA, ids)`; después
  `mapasbio.qgis.mapa.restaurar_registros(RUTA, qp)`. Mientras haya pendientes, `componer_mapa`
  se niega a rehacer el mapa.
  Si aprobaste alguna y existe `informes/areas_uicn.csv`, rehazlo: `mapasbio.areas.guardar_areas(RUTA)`.
- **Capas:** las de los grupos "02 Depuración", "03 Capas" y "04 Satélite" son de trabajo y no
  pasan al mapa final. Las que el usuario ponga en la raíz o en "05 Mapa" se adoptan.
- **Opciones del mapa:** viven en `05_mapas/opciones_mapa.json`. Para cambiar el mapa edita ese
  archivo (no el diccionario de un script) y vuelve a componer.
- **Proyectos de la v1:** la primera composición rehace "Mapa" entera y deja la anterior en
  `05_mapas/estado/mapa_v1.qgz` (línea `revisar a mano` en la bitácora). Un script de la v1 que
  retoca la composición después de `componer_mapa` (texto agregado, escala numérica...) hay que
  reescribirlo como opciones o como elementos a mano antes de usarlo en la v2: si no, cada
  corrida apila sus retoques. Si el script que corre es así, la línea de la bitácora lo nombra
  y, mientras siga así, `componer_mapa` con un diccionario lanza `ValueError` desde él.
- **Antes de las aprobaciones 3, 4 y 5**, enseña el avance con `get_canvas_screenshot` o
  `render_map`.
- Los módulos de `mapasbio` quedan cargados en la sesión de QGIS (`sys.modules`): si se actualizó
  el plugin, pide al usuario reiniciar QGIS.

## Entrevista inicial

Pregunta en pocas preguntas, una a la vez si el usuario duda, los campos de
`referencias/plantilla-proyecto.yaml`:

| Campo | Qué preguntar |
|---|---|
| `especies` | Nombres científicos (con o sin autor) o el grupo completo. |
| `grupo` | Grupo taxonómico (define la autoridad: arañas, reptiles, anfibios, plantas, otros). |
| `area.bbox` / `area.poligono` | Área de estudio: `[oeste, sur, este, norte]` en grados, o un vector del usuario. |
| `tipo_mapa` | Puntos, distribución, riqueza, temático con siluetas o fotos, satelital. |
| `destino` | Revista, tesis, informe o cartel (define tamaño de hoja y estilo). |
| `src` | Vacío = automático (EPSG:6372 para México que cruza zonas UTM; UTM WGS84 para áreas chicas). |
| `autor`, `institucion` | Para el pie del mapa y los metadatos. |
| `fuentes` | GBIF, iNaturalist/NaturaLista, SNIB-CONABIO, datos abiertos UNAM, CSV de campo propio. |
| `fechas` | `{inicio: AAAA-MM-DD, fin: AAAA-MM-DD}` o vacío si no hay filtro. |

Todo proyecto lleva `area.bbox` (las descargas, el SRC y el mapa lo usan): nunca dejes `area.bbox` vacío.
Si el usuario da un polígono, guarda su ruta en `area.poligono` y además su rectángulo envolvente
en grados (EPSG:4326) en `area.bbox`, sacado del vector (con el Python de QGIS: extensión de la
capa transformada a EPSG:4326); dile al usuario que lo derivaste y anótalo en la bitácora. El polígono va dentro
del proyecto; para un modelo de distribución tiene que ser un GeoPackage (Aprobación 8, paso 3).

Pregunta también **en qué carpeta** quiere el proyecto (una carpeta durable, no temporal) y si
tiene CSV de campo. Luego crea el proyecto:

```python
from pathlib import Path
from mapasbio.proyecto import crear_proyecto, registrar
ruta = crear_proyecto(Path(r"<carpeta elegida>/<nombre-proyecto>"), config)
registrar(ruta, "proyecto creado a partir de la entrevista inicial")
```

`crear_proyecto` nunca sobrescribe un `proyecto.yaml` ni una bitácora existentes. Copia el CSV de
campo del usuario a `00_originales/` (copia; el original queda donde estaba). Consulta
`referencias/fuentes.md` para licencias y citas.

## Orden de las fases

| Fase | Subagente | Produce | Aprobación |
|---|---|---|---|
| 0. Entrevista y proyecto | (tú) | `proyecto.yaml`, `bitacora.md` | 1 |
| 1. Taxonomía | `taxonomo` | `01_taxonomia/nombres.csv`, `nom059.csv` | 2 |
| 2. Descarga y depuración | `depurador` | `00_originales/*.csv`, `02_depuracion/`, `informes/areas_uicn.csv` | 3 |
| 3. Capas y SRC | `capas` | `03_capas/`, `capas.json` | 4 |
| 4. Satélite (si se pidió) | `percepcion-remota` | `04_satelite/` | 4 |
| 5. Mapa | `cartografo` | `05_mapas/mapa.{png,pdf,qgz}` | 5 |
| 6. Revisión de calidad | `revisor` | `informes/revision.md` | 6 |
| 7. Mapas web (opcional) | (tú) y `cartografo` | `06_web/` | 7 |
| 8. Modelo de distribución (opcional) | `modelador` | `07_modelos/<especie>/` | 8 |
| 9. Mapa de casos (opcional) | `epidemiologo` | `08_zoonosis/<enfermedad>_<periodo>/` | 9 |

Lanza cada subagente con la herramienta de agentes (nombre `taxonomo`, `depurador`, `capas`,
`percepcion-remota`, `cartografo`, `revisor`, `modelador` o `epidemiologo`; instalado como plugin puede aparecer como
`mapas-biodiversidad-qgis:<nombre>`). En el mensaje dale siempre: ruta del proyecto,
`RAIZ_PLUGIN`, ruta del Python de QGIS si aplica, qué hacer y lo ya aprobado. Las fases 3 y 4 van
una después de la otra (no en paralelo): primero `capas`, luego `percepcion-remota`. Si el usuario pide repetir una fase, la fase se rehace sin tocar
`00_originales/` ni las aprobaciones ya registradas.

Cada subagente termina con un informe (conteos + ejemplos + qué necesita aprobar) guardado en
`informes/`. Muéstralo al usuario **resumido y puntual**, con la pregunta concreta de aprobación.

## Aprobación 1 — Plan del proyecto

Muestra `proyecto.yaml` completo: especies, grupo, área (bbox o polígono), tipo de mapa,
destino, SRC (o "automático" con el que se elegiría), autor, institución, fuentes y fechas.
Pregunta: "¿Apruebas este plan o cambiamos algo?". Con el sí:
`registrar(ruta, "plan del proyecto aprobado (proyecto.yaml)", aprobado=True)`.

## Aprobación 2 — Tabla de nombres dudosos

Muestra solo los nombres `REVISAR` y `NO_ENCONTRADO` de `01_taxonomia/nombres.csv`: nombre
original, propuesta, confianza, la `nota` de distribución en el área si la hay, lo que encontró el `taxonomo` en el catálogo del grupo (con
enlace). Muestra también, aparte, cada `SINONIMO` (original → aceptado): **cambiar un nombre por
su sinónimo aceptado también necesita aprobación**. Los `ACEPTADO` se resumen en un conteo.

- Por cada `SINONIMO` que el usuario acepte:
  `registrar(ruta, "nombre: <original> → <aceptado> (Catalogue of Life eXtended Release)", aprobado=True)`.
- Por cada decisión sobre un `REVISAR` o `NO_ENCONTRADO`:
  `registrar(ruta, "nombre: <original> → <aceptado> (<fuente>)", aprobado=True)`.

Muestra además la **NOM-059** (`01_taxonomia/nom059.csv`): por especie listada, la categoría de hoy, la que
tendrá desde el 2027-06-19, cada una con su certeza (`coincidencia_2010`, `coincidencia_2026`: una puede ser por
nombre y la otra no). Las categorías con `sinónimo por confirmar` o `solo subespecie` muéstralas aparte, con su
`detalle`, para que el usuario las confirme. Si ninguna aparece, di que no están en las listas con los nombres buscados, no que no estén en riesgo.
La norma solo aplica en México.

Después pide al `taxonomo` que aplique solo lo aprobado. El `depurador` solo descarga nombres
`ACEPTADO` o con una línea `nombre: <original> → <aceptado> (…)` aprobada; los demás se omiten y
se listan en su informe.
Antes de marcar, el `depurador` pone en la columna `especie` de los registros de **todas** las
fuentes (campo, SNIB, iNaturalist, GBIF) el nombre aceptado de esos mismos nombres aprobados
(`armonizar_especies`) y guarda el publicado en `especie_publicada`; los nombres sin aprobación se
dejan tal cual y se listan en su informe para que los decida el usuario.

## Aprobación 3 — Registros a excluir

Muestra la tabla del `depurador`: cuántos registros hay por fuente, cuántos se marcaron por cada
motivo (`coord_vacia`, `fuera_de_rango`, `coord_cero`, `precision_baja`, `duplicado`,
`atipico_geografico`, `fuera_de_fechas`, `fecha_desconocida`, `coord_oculta`, `incertidumbre_alta`, `base_no_silvestre`, `en_mar`, `fuera_del_area`, `observacion_no_vigente`, `cerca_de_capital`, `cerca_de_centroide`, `cerca_de_institucion`) con 2–3 ejemplos cada uno (en los `cerca_de_*`, muestra `referencia_cercana`; si no se pudo consultar GRSciColl, di que `cerca_de_institucion` no se evaluó), fechas que no se
pudieron leer (con filtro de fechas son `fecha_desconocida`: sin fecha, o solo año o año y mes que no permite
saber si cae en el periodo; una fecha incompleta que cae entera fuera es `fuera_de_fechas`) y si la descarga de GBIF quedó truncada. `base_no_silvestre` son fósiles o ejemplares
vivos de zoológicos y jardines botánicos según GBIF (`basisOfRecord`): es una marca, no se excluye
sin que el usuario lo apruebe. Si algún CSV se leyó como ANSI (cp1252), dilo para que revise acentos. El usuario elige **qué motivos** se
excluyen. Por cada motivo aprobado, una llamada con este texto exacto y nada más:
`registrar(ruta, "exclusión: <motivo>", aprobado=True)` (p. ej. `"exclusión: duplicado"`).
Luego pide al `depurador` que genere el CSV limpio con esos motivos y las áreas (AOO y EOO por especie,
`informes/areas_uicn.csv`). Al mostrarlas, di que cubren solo el área de estudio: si la especie vive
también fuera, no se comparan con los umbrales de la UICN. Nunca les asignes una categoría (CR, EN, VU).

Muestra también los **nombres armonizados** del informe (`cambios`: publicado → aceptado
aprobado, con conteos), resaltando los "llevado a rango de especie" (subespecies de iNaturalist
contadas como la especie), y los **nombres sin aprobación** (`sin_aprobar`), que quedaron tal
cual y saldrían como especies aparte. Pregunta qué hacer con cada uno de estos últimos.

**Cómo se resuelve un nombre de `sin_aprobar`** (nada se renombra ni se excluye sin el usuario):
- Si el usuario quiere esos registros con un nombre: agrega el nombre a `especies` de
  `proyecto.yaml`, vuelve a correr la taxonomía (`taxonomo`) y apruébalo en la Aprobación 2;
  si su nombre aceptado no se había descargado, repite el paso 1 (descarga) antes del marcado;
  luego se rehace el marcado.
- Si rechazó el sinónimo pero quiere conservar el nombre publicado tal cual: registra
  `nombre: <original> → <original> (decisión de los autores)` como aprobado y pide al `taxonomo`
  que lo aplique (la fila pasa a `ACEPTADO` con ese mismo nombre); luego se rehace el marcado.
- Si no quiere esos registros: se quitan con una corrección a mano aprobada y con motivo
  (borrarlos en la capa "Registros" y `correcciones.aprobar`, ver «Modo en vivo»).

## Aprobación 4 — Capas y SRC

Muestra el SRC propuesto con su razón (`elegir_src`), la lista de capas (ruta, fuente, licencia,
SRC) y, si hubo satélite, las escenas elegidas (fecha, % de nubes, productos generados). Pregunta
si el SRC y las capas están bien. Con el sí:
`registrar(ruta, "capas y SRC: <EPSG> (<n> capas)", aprobado=True)`.

Si el usuario elige **otro SRC**, todavía no registres la aprobación:
1. Escribe el nuevo código en `src` de `proyecto.yaml` y anótalo con `registrar(ruta, "SRC cambiado a <EPSG> a pedido del usuario")`.
2. Vuelve a lanzar `capas` (reproyectar y recortar en el nuevo SRC) y, si hubo satélite, la
   reproyección de `percepcion-remota`, para que `03_capas/capas.json` quede en el nuevo SRC.
3. Muestra otra vez la lista de capas con su SRC y solo con el sí registra la aprobación.
4. Si `05_mapas/mapa.qgz` ya tiene la composición "Mapa" (p. ej. al volver aquí desde la
   Aprobación 6), `componer_mapa` se niega a actualizarla en el SRC anterior. Explica al usuario
   que hay que borrar la composición "Mapa" en QGIS y volver a componer (lo de las opciones y los
   elementos manuales se vuelve a poner; otros retoques de la composición se pierden) y hazlo solo
   con su sí. En vivo, si `reproyectar` o `recortar` dicen que la capa está abierta, pide quitar
   esa capa del grupo "03 Capas" antes de repetir el paso 2.

## Aprobación 5 — Vista previa en PNG

Muestra `05_mapas/mapa.png` (léelo con Read para verlo), los elementos faltantes de `mapa.json`
(debe estar vacío) y los créditos de siluetas o fotos. Pregunta qué ajustar. Repite con el
`cartografo` hasta el sí:
`registrar(ruta, "vista previa del mapa aprobada", aprobado=True)`.

## Aprobación 6 — Lista de problemas de la revisión

Muestra `informes/revision.md`: problemas por gravedad (ALTA, MEDIA, BAJA) y el párrafo de
métodos. Pregunta **cuáles se corrigen**. Por cada problema "NOM-059", pregunta si las localidades de esa
especie se publican tal como están (el aviso no mueve ni oculta puntos) y, solo con el sí, registra la línea
exacta que da el problema:
`registrar(ruta, "localidades: <especie> se publican (NOM-059: <categoría>)", aprobado=True)`.
Si la respuesta es no, **no registres esa línea**. Dile que toda la carpeta del proyecto contiene localidades y
no debe compartirse así; lo más fácil de compartir por error es `05_mapas/mapa.png`, `mapa.pdf`, `mapa.qgz`, la
capa "Registros" (`05_mapas/registros.gpkg` y, si hay, `05_mapas/registros_por_revisar*.gpkg`), `06_web/PRIVADO_mapa.html`, los CSV, `informes/` y `bitacora.md`. Puedes ofrecer quitar la especie del mapa, solo con su aprobación y motivo: borra sus puntos en la capa
"Registros" y aprueba esos borrados con `mapasbio.correcciones.aprobar` (ver «Modo en vivo»); después vuelve a
componer el mapa y corre `guardar_areas`. Eso la saca del mapa, la capa y las áreas, no del resto de la
carpeta. Si es la única especie del mapa no se puede quitar (`componer_mapa` lanza "No hay puntos que mapear" y
los mapas ya exportados quedan como estaban): la opción es no compartir el mapa. A quien no quiera publicar las localidades
exactas ofrécele la versión pública del mapa web, en cuadros de una cuadrícula (Aprobación 7). El aviso seguirá en la
revisión.

Con las respuestas, registra la decisión:
`registrar(ruta, "revisión: se corrigen <lista>; quedan <lista>", aprobado=True)`. Cada
corrección vuelve a la fase que corresponde (con su propia aprobación) y al final se vuelve a
correr el `revisor`.

## Aprobación 7 — Mapas web (opcional)

Después de la Aprobación 6, ofrece compartir el mapa como un archivo que se abre en el navegador, sin internet:

- **Privada** (`06_web/PRIVADO_mapa.html`): los puntos exactos con sus datos. Solo para quien puede conocer las
  localidades.
- **Pública** (`06_web/publico_mapa.html`): cuadros de una cuadrícula con el número de registros, sin coordenadas
  exactas ni titulares. Es el único archivo que se comparte con cualquiera; nunca la carpeta.

Dilo antes de empezar: muchos de estos registros quizá ya son públicos, con coordenadas exactas, en GBIF o
iNaturalist. La cuadrícula evita divulgarlos más; no los esconde. La línea `localidades: …` de la Aprobación 6 no
autoriza la versión web, ni al revés.

Tú haces las preguntas y corres los scripts de Python normal; el fondo lo exporta el `cartografo`. Registra las
líneas con las funciones de abajo, nunca copiadas a mano. En este orden:

1. **Versiones y uso.** Pregunta cuáles quiere y si el uso es comercial (cobrar por el mapa cuenta).
2. **Licencias y fondo.** Script `scripts/NN_licencias.py` (Python normal). Avisa antes: consulta GBIF e
   iNaturalist, uno o dos minutos por cada 3 000 registros. Solo pide lo que falte: en los proyectos cuyos
   registros no traen licencia, la primera vez son todos.

   ```python
   from pathlib import Path
   from mapasbio.licencias import completar_licencias
   from mapasbio.proyecto import registrar

   RUTA = Path(r"<ruta del proyecto>")
   completar_licencias(RUTA)
   registrar(RUTA, "licencias de los registros consultadas -> 02_depuracion/licencias.csv")
   ```

   Antes de exportar, copia lo hecho a mano en QGIS, también en la capa "Registros": en vivo, con «Copiar lo hecho a
   mano» (ver «Modo en vivo»); si no, con el proyecto guardado y cerrado, vuelve a correr `componer_mapa(RUTA)`. Si quedan
   correcciones pendientes, primero se aprueban o se rechazan y se vuelve a componer el mapa. Si hubo cambios, `mapa.png` y
   `mapa.pdf` ya no son los aprobados: muestra otra vez `mapa.png` y pide su aprobación (Aprobación 5) antes de seguir.
   Después pide al `cartografo` el fondo del mapa web. Hay que repetirlo si cambia el mapa o `03_capas/capas.json`.
3. **Solo si es comercial.** Cada vez que se genere una página, aunque ya haya una línea aprobada, muestra lo que
   no permite ese uso o cuya licencia no se conoce:

   ```bash
   python -X utf8 -c "from pathlib import Path; from mapasbio.web import sin_permiso_comercial; print(sin_permiso_comercial(Path(r'<ruta del proyecto>')))"
   ```

   Pregunta si tiene permiso para todo lo listado o si se quita, y registra solo la línea de su respuesta:
   - Tiene permiso: `registrar(ruta, mapasbio.web.linea_permiso(ruta), aprobado=True)`. Vale solo para esa lista.
   - Se quita: `registrar(ruta, mapasbio.web.SE_QUITA, aprobado=True)`. Los registros se quitan solos; si hay capas
     en la lista, pide al `cartografo` el fondo con sus nombres en `sin_capas`, junto con las ya quitadas.
   - No sabe, o tiene permiso solo para una parte: no registres permiso. Ofrece quitar lo listado o no generar para uso
     comercial.

   Esto ayuda a cumplir las licencias; no es una opinión legal.
4. **Solo para la pública: las capas.** Muestra las capas del fondo, con su fuente (las da el `cartografo`), y
   pregunta: "¿Alguna de estas capas se hizo con los registros?". Da ejemplos: círculos o zonas alrededor de los
   registros (enteros o recortados por la costa), polígonos que los envuelven, cuadrículas de presencia o riqueza,
   imágenes de densidad y modelos de distribución. Dejarían ver las localidades, y el programa no reconoce todas.
   Pregunta también si alguna señala el sitio de colecta (un predio, una parcela, una imagen recortada a su alrededor):
   se trata igual que un sí.
   - Si dice que no: `registrar(ruta, mapasbio.web.linea_capas(ruta), aprobado=True)`. Vale solo para ese
     fondo: si se exporta otro distinto, se vuelve a preguntar.
   - Si dice que sí, o duda de alguna: no registres nada. Pide el fondo otra vez con esas capas en `sin_capas`
     (junto con las ya quitadas: cada exportación empieza de cero) y repite la pregunta. Si alguna estaba en la lista
     del paso 3, el permiso deja de valer: vuelve a ese paso.
   - Si el fondo no tiene capas, no hay nada que preguntar.
5. **Solo para la pública: el nivel de cada especie.** Saca la propuesta:

   ```bash
   python -X utf8 -c "from pathlib import Path; from mapasbio.web import proponer_niveles; print(proponer_niveles(Path(r'<ruta del proyecto>')))"
   ```

   Muestra cada especie con su nivel y el porqué: 0.1° si está en la NOM-059 (también si está por confirmar),
   0.01° si no. La norma no mide el riesgo de saqueo: pregunta por cada especie si se colecta o se vende. Opciones:
   0.01° (cuadros de ~1 km), 0.1° (~10 km), 1° (~100 km) o no mostrar. Por cada respuesta:
   `registrar(ruta, mapasbio.web.linea_nivel("<especie>", "<nivel>"), aprobado=True)`, con el nivel escrito
   `0.01°`, `0.1°`, `1°` o `no mostrar`. Si no sabe, no generes la pública hasta tener su respuesta, aunque haya un
   nivel aprobado antes (seguiría valiendo); como salida prudente ofrece 1° o no mostrar.
6. **Generar y aprobar.** Script `scripts/NN_mapa_web.py` (Python normal):

   ```python
   from pathlib import Path
   from mapasbio.proyecto import registrar
   from mapasbio.web import generar

   RUTA = Path(r"<ruta del proyecto>")
   COMERCIAL = False
   for version in ("privado", "publico"):  # solo las que pidió
       destino = generar(RUTA, version, COMERCIAL)
       registrar(RUTA, f"mapa web generado: {destino.name}")
       print(destino)
   ```

   Si `generar` lanza `ValueError`, el mensaje dice qué falta correr o aprobar: pregúntalo, no lo apruebes tú. El
   usuario abre cada archivo en su navegador. Con su sí: `registrar(ruta, "mapa web aprobado: <archivo>", aprobado=True)`.
   Si no lo aprueba, no se comparte: corrige lo que pida y vuelve a generarlo. Después de generar, y siempre antes de
   depositar, corre el `revisor`: su tema "Mapa web" avisa si una página quedó atrasada o no corresponde a lo aprobado.

La página pública no nombra a los titulares, y licencias como CC BY piden darles crédito. Si la va a publicar, que
deposite junto a ella la lista de titulares (ver «Al terminar») o el DOI de un derived dataset de GBIF para esos
registros (`referencias/fuentes.md`), o que dé la lista a quien la pida.

## Aprobación 8 — Modelo de distribución (opcional)

Después de la Aprobación 6 (antes o después de la 7), ofrece estimar dónde hay clima adecuado para una especie y dónde
conviene buscarla. Si el usuario lo pidió desde el principio, dile que va aquí porque usa los registros ya depurados.
Dilo antes de empezar: el resultado es idoneidad climática relativa, no dice dónde está la especie ni cuántos individuos hay,
y puede salir que el modelo no se debe usar.

**Requisitos.** Comprueba el Python normal:

```bash
python -X utf8 -c "import sys; print(sys.version_info >= (3, 11)); import elapid, scipy"
```

- Si imprime `False`, explica que los modelos piden Python 3.11 o más reciente, que lo demás sigue funcionando y que puede
  volver cuando lo tenga. No intentes otra cosa.
- Si imprime `True` y falla la importación, pide permiso e instala en el Python normal, nunca en el de QGIS:
  `python -m pip install -e "<RAIZ_PLUGIN>[modelos]"`.

Tú haces las preguntas y registras las respuestas; el `modelador` hace el trabajo en tres encargos. En este orden:

1. **Especie.** Pregunta cuál. Es un modelo por especie, nunca varias juntas.
2. **Registros reservados.** "Entre los registros de esta especie, ¿hay alguno sin publicar o cuya ubicación deba quedar
   reservada?" Explica por qué: los archivos del modelo no llevan escritas coordenadas ni identificadores, pero con `idoneidad.tif`,
   su copia dentro de `mapa_idoneidad/` y `modelo.json`, alguien que ya tenga casi todos los registros puede deducir el cuadro de
   ~1 km de los que falten. Pasa con cualquier modelo que se publica junto con su método. No se ha medido si también se
   puede con los mapas en PNG o PDF: dilo así, sin prometer que son seguros. Si dice que sí, o no sabe, que elija:
   - **Solo con los públicos.** Pregunta cuáles son los reservados. Si hay correcciones pendientes, primero se aprueban o se
     rechazan. Copia la carpeta del proyecto, sin `07_modelos/<especie>/`, y sigue en la copia todos los pasos que faltan, también
     el `revisor` del final; el proyecto original no se toca. En la copia corre `scripts/NN_solo_publicos.py`:

     ```python
     from pathlib import Path
     import pandas as pd
     from mapasbio.correcciones import MANUALES, aplicar_correcciones, leer
     from mapasbio.proyecto import registrar

     COPIA = Path(r"<copia del proyecto>")
     limpio = COPIA / "02_depuracion" / "limpio.csv"
     df = aplicar_correcciones(pd.read_csv(limpio, dtype=str, keep_default_na=False, encoding="utf-8"), leer(COPIA, MANUALES))
     COLUMNA, LISTA = "fuente", ["<fuente>"]  # o "id_registro", ["<id>", ...]
     faltan = sorted(set(LISTA) - set(df[COLUMNA]))
     if faltan or not LISTA:
         raise SystemExit(f"No se quitó nada: no están en {COLUMNA}: {faltan}. Hay: {sorted(set(df[COLUMNA]))[:20]}")
     reservados = df[COLUMNA].isin(LISTA)
     print(f"Se quitan {reservados.sum()} de {len(df)} registros")
     df[~reservados].to_csv(limpio, index=False, encoding="utf-8")
     (COPIA / MANUALES).unlink(missing_ok=True)  # ya están aplicadas
     registrar(COPIA, f"copia para el modelo: se quitaron {reservados.sum()} registros reservados")
     ```

     Los puntos agregados a mano en QGIS tienen la fuente `manual`: pregunta si también son reservados. Confirma con el usuario
     cuántos se quitaron antes de seguir. De la copia solo se entrega `07_modelos/<especie>/`: lo demás todavía trae los registros reservados. Del párrafo de métodos
     que salga ahí se usa solo la parte del modelo; el resto habla de los registros del proyecto original.
   - **Con todos.** Entonces no se entrega la carpeta `07_modelos/<especie>/` ni ninguno de sus `.tif`, `.json`, `.csv` o `.qgz`:
     tampoco `zonas_muestreo.csv`, que también sirve para reconocer el registro que falta.

   Registra la respuesta en el proyecto original y, si hay copia, también en ella:
   `registrar(ruta, "registros reservados en el modelo de <especie>: <respuesta>", aprobado=True)`, donde la respuesta es
   `no hay`, `se usan solo los públicos, en una copia del proyecto` o `se usan todos y la carpeta no se entrega`.
3. **Área.** Por omisión, la del proyecto. Haz las dos preguntas:
   - "¿La especie pudo llegar a toda esta área?" Si una barrera (un mar, una sierra, un río) se lo impidió, el modelo tomaría
     como mal clima lugares a los que nunca llegó. Si dice que no, propón un polígono solo con la parte a la que pudo llegar, del usuario
     o hecho por `capas`. Antes de pedir el sí, dile que `area.poligono` es de todo el proyecto: los registros y mapas ya hechos se
     quedan como están, pero si se repiten las capas o la depuración usarán el polígono nuevo, y los modelos de otras especies
     quedarán atrasados. Si ya hay otra especie con modelo y necesita otra área, haz este en una copia del proyecto y quita de la
     copia `07_modelos/<la otra especie>/`, que ahí quedaría atrasada; el original no se toca. Con su sí,
     ponlo en `area.poligono` de `proyecto.yaml`, sin tocar `area.bbox`, y registra
     `registrar(ruta, "área del proyecto para el modelo: <polígono> (antes: <valor anterior o vacío>)", aprobado=True)`.
   - "¿Vive también fuera de ella?" Si dice que sí, el modelo solo vale dentro del área y el título de los mapas lo dirá:
     pregunta cómo nombrarla.

   Si `area.poligono` no es un `.gpkg` dentro del proyecto (p. ej. un shapefile), la propuesta no lo acepta: pide a `capas` que lo
   convierta con `reproyectar`, con salida `.gpkg` en `03_capas/vector/`, y cambia la ruta en `proyecto.yaml` solo con el sí del usuario
   (la misma línea de arriba).

   Registra las respuestas, también un "no sé":
   `registrar(ruta, "área del modelo de <especie>: pudo llegar a toda: <respuesta>; vive también fuera: <respuesta>", aprobado=True)`.
4. **Uso comercial.** "¿El uso es comercial?" (cobrar por el estudio o el mapa cuenta). Si dice que sí, corre primero
   `scripts/NN_licencias.py` (Aprobación 7, paso 2), que solo consulta las que falten. Si hay registros que no lo permiten,
   la propuesta se detiene con la lista y dos líneas: que tiene permiso para todo lo listado, o que se quita. Pregunta cuál y
   registra solo esa, copiada tal cual del mensaje; si no sabe, ofrece quitarlos. Las capas que saldrán en los mapas (límites
   y mapa de ubicación) no se revisan solas: mira su licencia en `03_capas/capas.json`. Si alguna no permite uso comercial o no se sabe, el usuario elige:
   conseguir permiso, usar otra capa que lo permita (p. ej. Natural Earth, de dominio público) o no hacer los mapas. Decídanlo antes
   de la propuesta, porque la capa de límites es la de tierra firme del paso 5. No es una opinión legal.
5. **Propuesta.** Hace falta una capa de tierra firme: polígonos en GeoPackage (si no, se convierte igual que el área), registrada en `capas.json`, p. ej. los estados de
   INEGI. El modelo solo cubre la parte del área que esa capa toca; si no hay una, pídela a `capas`. Avisa que la primera vez se
   bajan de internet 15 capas de clima y datos de GBIF, y pide la propuesta al `modelador`. Muéstrala en una tabla:

   | Decisión | Propuesta | Por qué |
   |---|---|---|
   | Registros | cuántos se usan y en cuántos cuadros de ~1 km | cuántos se quitaron y por qué |
   | Variables | las que quedan, por su nombre | las demás repiten a alguna de ellas |
   | Grupo de comparación | el grupo y qué porcentaje de sus registros es la especie | corrige que se busca más en unos lugares que en otros |

   Muestra también todos los avisos. Pregunta si alguna variable importa en especial para la biología de la especie y si el
   grupo le parece bien. Si ningún grupo cumple, enseña las opciones con su porcentaje y que elija. Si cambia algo, pide la
   propuesta otra vez y vuelve a mostrarla. Si la especie ya tiene un modelo aprobado y al día, la propuesta se detiene sin cambiar
   nada: explica que volver a proponer puede dejarlo atrasado y que, aun con las mismas decisiones, quizá haya que aprobar y
   ajustar otra vez. Solo con su sí, pídela con `rehacer=True`. Con menos de 20 cuadros no se puede modelar: ofrece quedarse con el mapa de registros.
6. **Línea aprobada.** Solo con el sí a la tabla:
   `registrar(ruta, mapasbio.modelo.linea_modelo(ruta, "<especie>"), aprobado=True)`. Vale para esos datos y esas decisiones: si
   algo cambia, se propone y se pregunta de nuevo.
7. **Corrida.** Pide el ajuste al `modelador` y muestra el veredicto con su explicación. Con "no usar" o "no se modela" no hay
   mapas: explica qué puede hacer y termina en el paso 9. No propongas cambiar variables, grupo o área solo para que salga mejor.
   Si quedan `mapa_idoneidad/` o `mapa_muestreo/` de una corrida anterior y no se van a rehacer, pregunta si se apartan o se borran, y
   registra la respuesta como `(APROBADO)`. Para apartarlas, muévelas fuera de `07_modelos/<especie>/` (p. ej. a `mapas_anteriores/`).
   Mientras estén, la carpeta no se entrega. Si el informe dice que `metodos.md` quedó en `metodos_anterior.md`, avisa al usuario: ahí
   está lo que haya escrito.
8. **Antes de los mapas para publicar.** "¿Se colecta o se vende?" Los mapas y las zonas para muestrear pueden guiar a quien
   saquea. Si dice que sí, o si `nom059` de `modelo.json` no es `null`, adviértelo y pregunta si aun así se publican. Solo con el sí:
   - En la NOM-059: `registrar(ruta, "modelo: el mapa de <especie> se publica (NOM-059)", aprobado=True)`, con ese texto exacto.
   - Si no está en la norma: `registrar(ruta, "modelo: el mapa de <especie> se publica (se colecta o se vende)", aprobado=True)`.

   Si dice que no, no registres nada, no pidas los mapas y dile que tampoco comparta `07_modelos/<especie>/`. La línea
   `localidades: …` de la Aprobación 6 no autoriza estos mapas, ni al revés.
   Si dice "no sé", tampoco se hacen los mapas para publicar hasta tener una respuesta: puede preguntar a un especialista del grupo.

   Después pide los mapas al `modelador`. También en modo en vivo los corre él, fuera de QGIS y con su Python: no uses `execute_code`. Si la especie vive también fuera del área, dale el nombre para el título.
9. **Aprobación.** Muestra otra vez el veredicto y, si los hay, los dos mapas (`mapa_idoneidad/05_mapas/mapa.png` y
   `mapa_muestreo/05_mapas/mapa.png`; léelos con Read). Recuerda que las zonas para muestrear no consideran caminos, permisos,
   propiedad ni seguridad. Ajusta lo que pida y, con el sí:
   `registrar(ruta, mapasbio.modelo.linea_final(mapasbio.modelo.carpeta(ruta, "<especie>")), aprobado=True)`. Vale solo para ese
   modelo: si se repite con otros datos u otras decisiones, se aprueba de nuevo.

Al final vuelve a correr el `revisor`: su tema "Modelo" avisa si algo quedó atrasado o sin aprobar, y suma el modelo a los
métodos. Dile al usuario que `07_modelos/<especie>/metodos.md` trae las referencias, los límites y la tabla ODMAP, con partes "por
completar" que solo sabe el autor. Que las complete en una copia con otro nombre: si se repite el ajuste, el archivo se
hace de nuevo y el anterior, si tenía cambios, queda en `metodos_anterior.md`. Recuérdale lo que se decidió en el paso 2 sobre
entregar la carpeta: sin registros reservados se puede entregar; si el modelo usa alguno, no.
`02_depuracion/secreto_modelos.txt` no se enseña, no se borra y no se entrega.

## Aprobación 9 — Mapa de casos (opcional)

Mapa de casos de una enfermedad por estado o municipio, con la especie que la transmite o la guarda encima. Va después de
la Aprobación 6; sin especie encima basta la Aprobación 4 (en un proyecto solo de casos, la revisión marcará como pendientes
la taxonomía y el mapa de especies: dilo). Dilo antes de empezar: **la superposición no mide relación** entre la especie y
los casos. Los envenenamientos por animales ponzoñosos no entran aquí: tendrán su propio paso.

Tú haces las preguntas y registras las respuestas; el `epidemiologo` corre lo de `mapasbio.casos` fuera de QGIS y el mapa
con el Python de QGIS. En este orden:

1. **Enfermedad.** Cuál, con el nombre del Anuario o el de su tabla.
2. **Fuente de casos**, una por mapa:
   - **Tabla propia** (CSV o Excel) con clave INEGI, año y casos, o una fila por paciente, que se cuenta. Cópiala a
     `00_originales/casos/`.
   - **Anuario de Morbilidad de la DGE:** solo por estado. Chagas y otras enfermedades vienen en varios diagnósticos:
     pregunta cuáles sumar, con la lista que saque el `epidemiologo`.
   - **Base abierta de dengue de la DGE:** la vigente solo trae el año en curso. Para años anteriores, el usuario puede dar
     una base histórica de la DGE con las mismas columnas, copiada a `00_originales/casos/`. Por omisión, solo confirmados; pregunta si suma los probables.

   Bajar el Anuario o el dengue pide permiso al usuario la primera vez: di qué archivo, de dónde y cuánto pesa.
3. **Nivel:** estado o municipio. Los límites son el Marco Geoestadístico del INEGI del **último año del
   periodo** (si no hay edición de ese año, la más cercana anterior, y dilo): se bajan con permiso y **solo los estados que toca
   el área** (el nacional de 2024 pesa 3.1 GB).
4. **Periodo:** los años. Por omisión van todos los registros depurados de la especie; pregunta si solo los del periodo.
5. **Medida:** tasa anual promedio por 100 000 habitantes (por omisión) o número de casos. La tasa usa la población de
   CONAPO, en Excel (nacional 53 MB, o por estado), que también se baja con permiso. Con medida «tasa» (estado o municipio) o si la
   tabla es Excel hace falta openpyxl; comprueba `python -c "import openpyxl"` y, si falta, pide permiso e instala en el Python
   normal, nunca en el de QGIS: `python -m pip install -e "<RAIZ_PLUGIN>[zoonosis]"`.
6. **Especies encima:** ninguna, hasta 5 del proyecto con sus registros, o el mapa de idoneidad si es una sola con modelo
   aprobado y al día.
7. **Tablas propias:** de dónde salió y si se puede publicar. Registra las dos respuestas, con el nombre de la
   enfermedad tal como irá en la propuesta:
   `registrar(ruta, "zoonosis: tabla de <enfermedad>, origen: <de dónde salió>", aprobado=True)` y
   `registrar(ruta, "zoonosis: tabla de <enfermedad> publicable: <sí|no|no sé>", aprobado=True)`. Sin un «sí», el mapa no
   se publica.
8. **Propuesta.** Pide el encargo 1 al `epidemiologo` y muestra la fuente, las unidades (sin unir y sin casos), la medida,
   las especies y todos los avisos. Los conteos de 1 a 4 se muestran tal cual; con medida «tasa», avisa que la suya es
   inestable. Las claves sin unir se listan: pregunta si se sigue sin ellas. Si un aviso dice que una especie está en la
   NOM-059, pregunta si sus localidades se publican (Aprobación 6); si no, el mapa va sin ella.
9. **Línea aprobada.** Solo con el sí:
   `registrar(ruta, mapasbio.casos.linea_zoonosis(ruta, mapasbio.casos.carpeta(ruta, "<enfermedad>", anios)), aprobado=True)`.
   Vale para esos datos y esas decisiones: si algo cambia, se propone y se pregunta de nuevo.
10. **Corrida y mapa.** Pide el encargo 2 (`casos.csv` y `metodos.md`) y luego el encargo 3 (mapa).
11. **Aprobación.** Enseña `mapa/05_mapas/mapa.png` (léelo con Read), di que la superposición no mide relación entre la
    especie y los casos, ajusta lo que pida y, con el sí:
    `registrar(ruta, "mapa de zoonosis aprobado: " + mapasbio.casos.linea_zoonosis(ruta, carpeta), aprobado=True)`.

Al final vuelve a correr el `revisor`: su tema "Zoonosis" avisa si algo quedó atrasado, sin aprobar o sin saber si se puede
publicar, y suma el mapa a los métodos. La carpeta `<carpeta>/mapa/` lleva las coordenadas de los registros: se comparte
solo el PNG o el PDF, con las fuentes que da `metodos.md`.

## Al terminar

Resume al usuario dónde quedó cada archivo, el párrafo de métodos y cómo regenerar el mapa con
los scripts de `scripts/`. Lo que el usuario pida fuera de esta versión (p. ej. envenenamientos por animales
ponzoñosos o estadística) se anota como pendiente.

Si hay mapa web público y es para un artículo, explica cómo depositarlo en un repositorio que dé un DOI (p. ej.
Zenodo, figshare o Dryad). Lo hace el usuario con su cuenta; el plugin no sube nada a internet:

1. Preparar la lista de titulares, con el script `scripts/NN_titulares.py` (Python normal):

   ```python
   from pathlib import Path
   from mapasbio.web import guardar_titulares
   from mapasbio.proyecto import registrar

   RUTA = Path(r"<ruta del proyecto>")
   print(guardar_titulares(RUTA))
   registrar(RUTA, "lista de titulares -> 06_web/titulares.csv")
   ```

   Solo lleva fuente, licencia y titular, sin las especies que se aprobó no mostrar. El usuario la abre y revisa la
   columna `titular` antes de subirla: sale como la escribió cada fuente y puede traer coordenadas, lugares, teléfonos o
   correos. Si hay alguno, lo borra de la lista (o quita la fila) y vuelve a revisar.
2. Subir solo `06_web/publico_mapa.html` y `06_web/titulares.csv`. Nunca la carpeta del proyecto, `PRIVADO_mapa.html`
   ni otro CSV.
3. En la descripción, poner las fuentes y licencias que da el pie de la página, y elegir una licencia compatible con
   la más restrictiva. No todos los repositorios las aceptan todas: Dryad publica todo con CC0,
   que no sirve si hay registros o capas con otra licencia. Avisa si el pie dice "derechos reservados",
   "licencia desconocida" u "otra licencia": el usuario no puede dar una licencia nueva a esos registros. Que lo
   aclare en la descripción o consulte al repositorio; esto no es una opinión legal.
4. Revisarlo antes de publicar: lo publicado con DOI normalmente ya no se puede borrar.
5. Citar el DOI en el artículo.
