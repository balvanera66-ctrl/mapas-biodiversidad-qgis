---
name: mapas-biodiversidad
description: Coordina la elaboración de mapas de biodiversidad con QGIS de principio a fin, con subagentes para taxonomía, depuración de registros, capas, imágenes Landsat/Sentinel, cartografía y revisión de calidad. Úsala cuando el usuario pida un mapa de distribución, un mapa de especies, un mapa temático o satelital de organismos, depurar registros de ocurrencia, validar nombres científicos, descargar datos de GBIF o iNaturalist/NaturaLista, o trabajar un proyecto de QGIS para un artículo, tesis o informe. Entrevista al usuario, crea una carpeta de proyecto, lanza las fases en orden y se detiene en seis puntos de aprobación; nada se excluye ni se cambia sin el "sí" del usuario y todo queda en la bitácora.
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

- **Python normal** (taxonomía, descargas, depuración, SRC, satélite, revisión): comprueba con
  `python -c "import mapasbio"`. Si falla, pide permiso al usuario antes de instalar
  (`python -m pip install -e "<RAIZ_PLUGIN>"`).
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
capa transformada a EPSG:4326); dile al usuario que lo derivaste y anótalo en la bitácora.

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
| 1. Taxonomía | `taxonomo` | `01_taxonomia/nombres.csv` | 2 |
| 2. Descarga y depuración | `depurador` | `00_originales/*.csv`, `02_depuracion/` | 3 |
| 3. Capas y SRC | `capas` | `03_capas/`, `capas.json` | 4 |
| 4. Satélite (si se pidió) | `percepcion-remota` | `04_satelite/` | 4 |
| 5. Mapa | `cartografo` | `05_mapas/mapa.{png,pdf,qgz}` | 5 |
| 6. Revisión de calidad | `revisor` | `informes/revision.md` | 6 |

Lanza cada subagente con la herramienta de agentes (nombre `taxonomo`, `depurador`, `capas`,
`percepcion-remota`, `cartografo` o `revisor`; instalado como plugin puede aparecer como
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
  `registrar(ruta, "nombre: <original> → <aceptado> (GBIF Backbone Taxonomy)", aprobado=True)`.
- Por cada decisión sobre un `REVISAR` o `NO_ENCONTRADO`:
  `registrar(ruta, "nombre: <original> → <aceptado> (<fuente>)", aprobado=True)`.

Después pide al `taxonomo` que aplique solo lo aprobado. El `depurador` solo descarga nombres
`ACEPTADO` o con una línea `nombre: <original> → <aceptado> (…)` aprobada; los demás se omiten y
se listan en su informe.

## Aprobación 3 — Registros a excluir

Muestra la tabla del `depurador`: cuántos registros hay por fuente, cuántos se marcaron por cada
motivo (`coord_vacia`, `fuera_de_rango`, `coord_cero`, `precision_baja`, `duplicado`,
`atipico_geografico`, `fuera_de_fechas`, `coord_oculta`, `incertidumbre_alta`, `en_mar`, `fuera_del_area`, `observacion_no_vigente`) con 2–3 ejemplos cada uno, fechas que no se
pudieron leer y si la descarga de GBIF quedó truncada. El usuario elige **qué motivos** se
excluyen. Por cada motivo aprobado, una llamada con este texto exacto y nada más:
`registrar(ruta, "exclusión: <motivo>", aprobado=True)` (p. ej. `"exclusión: duplicado"`).
Luego pide al `depurador` que genere el CSV limpio con esos motivos.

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

## Aprobación 5 — Vista previa en PNG

Muestra `05_mapas/mapa.png` (léelo con Read para verlo), los elementos faltantes de `mapa.json`
(debe estar vacío) y los créditos de siluetas o fotos. Pregunta qué ajustar. Repite con el
`cartografo` hasta el sí:
`registrar(ruta, "vista previa del mapa aprobada", aprobado=True)`.

## Aprobación 6 — Lista de problemas de la revisión

Muestra `informes/revision.md`: problemas por gravedad (ALTA, MEDIA, BAJA) y el párrafo de
métodos. Pregunta **cuáles se corrigen**. Registra la decisión:
`registrar(ruta, "revisión: se corrigen <lista>; quedan <lista>", aprobado=True)`. Cada
corrección vuelve a la fase que corresponde (con su propia aprobación) y al final se vuelve a
correr el `revisor`.

## Al terminar

Resume al usuario dónde quedó cada archivo, el párrafo de métodos y cómo regenerar el mapa con
los scripts de `scripts/`. Lo que el usuario pida fuera de la versión 1 (QGIS en vivo, mapas web,
modelos de distribución, zoonosis) se anota como pendiente para la versión 2.
