# Skill de mapas de biodiversidad con QGIS — Documento de diseño

Fecha: 2026-12-20 · Estado: borrador para aprobación

## 1. Intención y porqué

Usuario: biólogo dedicado a la investigación. Hace análisis de biodiversidad con registros de
muestreos de campo y de bases de datos abiertas, y mapas estáticos para estudios y artículos.
A veces le piden mapas temáticos más elaborados. Trabaja con todo tipo de organismos, incluidas
enfermedades zoonóticas, sobre todo en México pero en cualquier región.

Problema: el proceso completo tarda de horas a días. Lo más lento es la **depuración de datos**:
quitar registros atípicos y duplicados y revisar uno por uno, en páginas web, que cada nombre
de especie sea el nombre aceptado actual.

Objetivo: una skill de Claude Code con un agente coordinador y subagentes especializados que
haga el trabajo mecánico de principio a fin y deje el criterio científico en manos del usuario.
Al cerrar cada fase entrega un informe y espera la aprobación del usuario.

## 2. Metas, no-metas y anti-metas

**Metas**
- Pasar de "especies + área de estudio + mis datos de campo" a un mapa estático de calidad de
  publicación, con todo guardado en una sola carpeta de proyecto.
- Automatizar la validación taxonómica: nombre aceptado actual, sinónimos y fuente citada.
- Marcar registros atípicos y duplicados explicando el motivo de cada marca.
- Cargar y procesar capas raster y vectoriales e imágenes Landsat y Sentinel.
- Producir mapas con estilo profesional y científico, incluidos temáticos con siluetas o fotos
  pequeñas de los organismos.
- Dejar el trabajo reproducible: scripts y bitácora que permitan regenerar el mapa.
- Revisar la calidad al final con un subagente revisor para que no queden huecos que afecten
  al estudio.

**Fuera de la versión 1, planeado para la versión 2** (decisión del usuario; ver sección 6)
- Control en vivo de QGIS (QGIS MCP).
- Mapas web interactivos.
- Modelos de distribución de especies y análisis estadísticos. En la versión 1 la skill entrega
  los datos limpios listos para esos análisis.
- Mapas de enfermedades zoonóticas (casos por municipio o estado, coropletas, boletines
  epidemiológicos).

**Excluido en todas las versiones**
- **Ocultar que se usó IA.** No se incluye ningún paso para borrar o falsear la procedencia de
  los archivos. Los archivos ya salen de QGIS y no llevan marca de agua de IA. Los metadatos de
  autor e institución se llenan con los datos del usuario. Muchas revistas exigen declarar el
  uso de herramientas de IA, y ocultarlo pondría en riesgo el estudio. Para eso, el revisor
  redacta un párrafo de métodos que lo declare correctamente.

**Anti-metas** (sería un fracaso aunque "funcione")
- Borrar registros o cambiar nombres sin dejar rastro ni pedir aprobación.
- Mapas sin escala, norte, leyenda, coordenadas, sistema de referencia o créditos de fuentes.
- Resultados que no se puedan reproducir o citar (fuentes, fechas de descarga, DOI de GBIF).
- Sobrescribir los datos originales del usuario.

## 3. Restricciones

- Windows 11. QGIS todavía no está instalado. El usuario lo instalará cuando haga falta
  (versión LTR, 3.28 o más reciente, que también exige el plugin QGIS MCP).
- Los scripts corren con el Python que trae QGIS (PyQGIS, sin interfaz gráfica).
- Textos en español y archivos en UTF-8, para no perder acentos ni la ñ.
- Fuentes de registros: GBIF, iNaturalist/NaturaLista, datos abiertos de CONABIO (SNIB),
  datos abiertos de la UNAM y otras de uso libre que agregue el usuario.
- Fuentes de nombres: World Spider Catalog, The Reptile Database, Amphibian Species of the
  World y el árbol taxonómico de GBIF / Catalogue of Life para los demás grupos (para plantas:
  World Flora Online o POWO).
- Las descargas de GBIF que generan DOI requieren la cuenta del usuario. Las credenciales las
  pone el usuario; la skill nunca las escribe ni las guarda en texto plano.

## 4. Enfoques considerados

| Enfoque | Ventaja | Costo |
|---|---|---|
| A. Scripts PyQGIS sin interfaz | Automático, reproducible, funciona con QGIS cerrado | No se ve en vivo |
| B. Control en vivo con QGIS MCP | Se ve y se retoca en el momento | Requiere QGIS abierto, menos reproducible |
| C. Python sin QGIS | No depende de QGIS | El usuario quiere trabajar y retocar en QGIS |

**Elegido por el usuario: A + B.** A es la base y se construye primero. B se agrega después
como ventana en vivo. Regla: todo cambio hecho en vivo también queda registrado como script o
en la bitácora.

Para B se usa el plugin **QGIS MCP** (repositorio `nkarasiak/qgis-mcp`, licencia MIT, también
en el repositorio oficial de plugins de QGIS). Se instala tal cual. Solo se hace una copia
(fork) si en la versión 2 necesitamos cambiarlo.

## 5. Diseño (versión 1)

### 5.1 Carpeta de proyecto

```
<nombre-proyecto>/
  proyecto.yaml           # especies, área, escala, SRC, autor, institución, fuentes
  bitacora.md             # cada acción, con fecha, y cada aprobación del usuario
  00_originales/          # datos del usuario y descargas crudas; NUNCA se modifican
  01_taxonomia/           # tabla de nombres: original → aceptado | fuente | estado
  02_depuracion/          # registros marcados, motivos, CSV limpio final
  03_capas/raster/  03_capas/vector/
  04_satelite/            # escenas, composiciones, índices
  05_mapas/               # proyecto .qgz, exportaciones PNG/PDF, créditos de imágenes
  scripts/                # todo script ejecutado, numerado en orden
  informes/               # un informe por fase + revisión de calidad
```

### 5.2 Agentes

**Coordinador** (la skill en sí)
- Entrevista inicial corta: especies o grupo, área de estudio, tipo de mapa (distribución,
  temático, satelital), datos propios y destino (revista, tesis, informe).
- Crea la carpeta y `proyecto.yaml` y lanza las fases en orden.
- Al terminar cada fase muestra el informe y **espera el "sí"** del usuario.
- Si hay una duda sobre el flujo de trabajo, pregunta al usuario y no supone.

**Subagente taxonómico**
- Elige la autoridad según el grupo y consulta los nombres por lote.
- Entrega la tabla original → aceptado, con fuente, fecha de consulta y estado
  (aceptado / sinónimo / dudoso / no encontrado).
- Solo los dudosos y no encontrados pasan a revisión del usuario.

**Subagente depurador**
- Descarga registros de las fuentes elegidas y los une con el CSV de campo del usuario.
- Marca, sin borrar: coordenadas vacías, fuera de rango o en 0,0; centroides de país o estado;
  sedes de museos e institutos; puntos en el mar para especies terrestres (y al revés);
  duplicados; atípicos geográficos; registros fuera de las fechas de interés.
- Informe: cuántos registros se marcaron por cada motivo, con ejemplos. El usuario aprueba qué
  se excluye. Lo aprobado genera el CSV limpio.

**Subagente de capas y geoprocesos**
- Descarga y carga capas: límites (INEGI, Natural Earth), relieve, clima (WorldClim), uso de
  suelo, áreas protegidas (CONANP, WDPA) y las que pida el usuario.
- Reproyecta, recorta al área de estudio y extrae valores de los rasters en los puntos.
- Elige el SRC según el área (por ejemplo, EPSG:6372 para México completo y UTM para áreas
  pequeñas), explica por qué y deja que el usuario lo cambie.

**Subagente de percepción remota**
- Busca escenas Landsat o Sentinel-2 por área, fechas y porcentaje de nubes.
- Aplica máscara de nubes y arma composiciones (color natural, falso color) e índices (NDVI y
  otros que se pidan).

**Subagente cartógrafo**
- Arma la composición de impresión en QGIS con elementos obligatorios: título, escala, norte,
  leyenda, cuadrícula de coordenadas, mapa de ubicación, SRC, fuentes y autor.
- Estilo científico sobrio y una paleta legible, también para personas con daltonismo.
- Mapas temáticos: siluetas de PhyloPic o fotos con licencia libre (iNaturalist), con el
  crédito registrado.
- Exporta PNG a 300 ppp y PDF, y guarda el `.qgz` para retoques a mano.

**Subagente revisor de calidad**
- Se ejecuta al final y cuando el usuario lo pide.
- Revisa: nombres sin resolver; exclusiones sin aprobación; SRC coherente entre capas;
  elementos cartográficos completos; fuentes, licencias y DOI citados; que los scripts
  regeneren el mapa; legibilidad.
- Redacta un párrafo de métodos (fuentes, fechas, criterios de depuración, autoridades
  taxonómicas, software y uso de IA) listo para el artículo.
- Entrega una lista de problemas ordenada por gravedad. No corrige nada sin aprobación.

### 5.3 Puntos de aprobación

1. Tras la entrevista: el plan del proyecto (`proyecto.yaml`).
2. Tras la taxonomía: la tabla de nombres dudosos.
3. Tras la depuración: los registros a excluir.
4. Tras capas y satélite: las capas y el SRC.
5. Tras el mapa: la vista previa en PNG.
6. Tras la revisión: la lista de problemas y cuáles se corrigen.

## 6. Versión 2

- **QGIS en vivo:** instalar el plugin QGIS MCP y conectarlo a Claude Code. Con QGIS abierto,
  el usuario ve el proyecto y pide ajustes ("mueve la leyenda"). Cada ajuste en vivo se anota
  en la bitácora y en un script, para que el mapa se pueda regenerar.
- **Mapas web interactivos** a partir del mismo proyecto.
- **Modelos de distribución y análisis estadísticos** sobre los datos limpios.
- **Zoonosis:** casos por municipio o estado, mapas de coropletas y fuentes epidemiológicas.

## 7. Caso de prueba (decisión mía, el usuario puede cambiarlo)

*Rhinella marina* (sapo de caña) en la península de Yucatán, con registros de GBIF y
NaturaLista. Sirve para probar: sinónimo conocido (*Bufo marinus*) contra Amphibian Species of
the World, muchos registros con atípicos y duplicados reales, capas de relieve y áreas
protegidas, y un mapa temático con silueta. Si el usuario aporta un CSV de campo propio, se suma.

## 8. Distribución: repositorio público en GitHub (decisión del usuario)

No se instala en la computadora del usuario por ahora. Se publica como repositorio público
para que otras personas aporten.
- Se empaqueta como **plugin de Claude Code** (skill + subagentes juntos), con su archivo de
  marketplace, para que cualquiera lo instale con un solo comando.
- Incluye: `README.md` en español (qué hace, requisitos, instalación, ejemplo),
  `CONTRIBUTING.md` (cómo proponer cambios, cómo agregar una fuente de datos o una autoridad
  taxonómica), `LICENSE` y el caso de prueba como ejemplo.
- Licencia MIT, la misma que QGIS MCP (decisión mía).
- Antes de publicar, el usuario confirma el nombre del repositorio y la cuenta de GitHub. La
  publicación se hace con su permiso explícito.

## 9. Lo que queda a criterio del constructor

- Bibliotecas concretas de Python para las consultas y la depuración.
- Estructura interna de los archivos de la skill y de los subagentes, y de `proyecto.yaml`.
- Umbrales por defecto para los atípicos, siempre explicados en el informe.
- Plantilla visual exacta de la composición, que se ajustará con el primer mapa real.
