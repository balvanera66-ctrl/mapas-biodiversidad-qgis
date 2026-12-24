# mapas-biodiversidad-qgis

Plugin de [Claude Code](https://claude.com/claude-code) para elaborar mapas de biodiversidad con QGIS de principio a fin: desde validar nombres científicos y descargar registros hasta exportar un mapa listo para un artículo, tesis o cartel. Está pensado para biólogos, no para programadores: conversas con Claude y el plugin hace el trabajo mecánico; las decisiones científicas son tuyas.

## Qué hace

Una skill coordinadora (`mapas-biodiversidad`) y ocho subagentes (taxónomo, depurador, capas, percepción remota, cartógrafo, revisor, modelador y epidemiólogo) hacen el trabajo en fases:

| Fase | Qué pasa |
|---|---|
| 0. Entrevista | Especies, área, tipo de mapa, destino, SRC, fuentes. Crea la carpeta del proyecto. |
| 1. Taxonomía | Valida los nombres contra Catalogue of Life (el catálogo vigente de GBIF) y detecta sinónimos. |
| 2. Descarga y depuración | Descarga GBIF e iNaturalist/NaturaLista; marca registros dudosos (duplicados, coordenadas vacías o en 0,0, atípicos, en el mar, etc.) y, ya con el limpio, calcula AOO y EOO por especie. |
| 3. Capas y SRC | Elige el sistema de referencia, reproyecta y recorta capas. |
| 4. Satélite (opcional) | Escenas Landsat/Sentinel con poca nubosidad. |
| 5. Mapa | Composición en QGIS; exporta PNG a 300 ppp, PDF y `.qgz`. |
| 6. Revisión | Lista de problemas por gravedad y párrafo de métodos. |
| 7. Mapas web (opcional) | Un archivo HTML para compartir: privado, con puntos exactos, o público, en cuadrícula. |
| 8. Modelo de distribución (opcional) | Dónde hay clima adecuado para una especie y dónde conviene buscarla, con validación, métodos y dos mapas. |
| 9. Mapa de casos (opcional) | Casos de una enfermedad por estado o municipio, con la especie que la transmite o la guarda encima. |

**Seis aprobaciones.** El flujo se detiene seis veces y espera tu "sí": (1) plan del proyecto, (2) nombres dudosos y sinónimos, (3) registros a excluir, (4) capas y SRC, (5) vista previa del mapa, (6) problemas de la revisión que se corrigen. Si pides mapas web hay una séptima, si pides un modelo de distribución, una octava, y si pides un mapa de casos, una novena. Nada se excluye y ningún nombre se cambia sin tu aprobación, y todo queda en `bitacora.md`. Los datos originales (`00_originales/`) nunca se modifican.

## Requisitos

- QGIS LTR 3.28 o más reciente (Windows 11 es la plataforma principal).
- Python 3.9 o más reciente (3.9 es el mínimo del paquete, porque es el de QGIS 3.28; las pruebas corren en 3.11). Los modelos de distribución piden 3.11 o más reciente.
- [Claude Code](https://claude.com/claude-code).
- Conexión a internet para las descargas y la validación taxonómica.

## Instalación

En Claude Code:

```
/plugin marketplace add balvanera66-ctrl/mapas-biodiversidad-qgis
/plugin install mapas-biodiversidad-qgis@mapas-biodiversidad-qgis
```


El código Python vive en el paquete `mapasbio`. Para Python normal, la skill pide permiso antes de instalarlo (`python -m pip install -e "<carpeta del plugin>"`). Ese comando es solo para el Python normal del sistema, nunca para el de QGIS. Los modelos de distribución necesitan además el extra `modelos` (`python -m pip install -e "<carpeta del plugin>[modelos]"`), que la skill también pide permiso para instalar; sin él, todo lo demás funciona. Para las tasas de los mapas de casos y para leer tablas en Excel hace falta el extra `zoonosis` (`openpyxl`), que se instala igual.

### Que QGIS pueda importar `mapasbio`

Las partes que usan QGIS (reproyectar, recortar, marcar puntos en el mar, componer el mapa) se ejecutan con el Python de QGIS, siempre a través del lanzador `correr_en_qgis.py` de la raíz del plugin, en Git Bash:

```bash
"<QGIS>/bin/python-qgis-ltr.bat" "<carpeta del plugin>/correr_en_qgis.py" "<proyecto>/scripts/05_mapa.py"
```

Detalles comprobados con QGIS 3.44.16 en Windows:

- No sirve `PYTHONPATH`: el `.bat` de QGIS lo borra (`etc/ini/python3.bat` hace `SET PYTHONPATH=`). El lanzador agrega la carpeta del plugin a la ruta de búsqueda de Python y luego corre el script.
- `<QGIS>` va en forma corta, sin espacios: `cygpath -m -s "/c/Program Files/QGIS 3.44.16"` da algo como `C:/PROGRA~1/QGIS34~1.16`. Si el `.bat` y el script tienen espacios en la ruta, `cmd` quita las comillas y falla con `"C:\Program" no se reconoce`.
- `<carpeta del plugin>` conviene darla en forma Windows con barras normales (`cygpath -m "$(pwd)"` desde la carpeta).

Esos scripts también necesitan `pandas` y `PyYAML`. QGIS 3.44 ya los trae; compruébalo con `"<QGIS>/bin/python-qgis-ltr.bat" "<carpeta del plugin>/correr_en_qgis.py" -c "import mapasbio, pandas, yaml"`. Si a tu QGIS le faltan, instálalos en la carpeta del plugin, no en QGIS:

```bash
"<QGIS>/bin/python-qgis-ltr.bat" -m pip install --target "<carpeta del plugin>/.venv-qgis/Lib/site-packages" pandas pyyaml
```

Si pip quiere instalar `numpy` ahí, no sigas: taparía el `numpy` de QGIS. Nunca instales nada con `pip` dentro del Python de QGIS; todo va en `.venv-qgis/`.

## Ejemplo de uso

Abre Claude Code y escribe:

> Hazme un mapa de distribución de Bufo marinus en la península de Yucatán

Claude te entrevista, crea la carpeta del proyecto y avanza fase por fase pidiéndote aprobación. Aquí verás, por ejemplo, que *Bufo marinus* es sinónimo de *Rhinella marina* y te preguntará si lo cambia. El caso completo está en [`ejemplos/rhinella-marina-yucatan/`](ejemplos/rhinella-marina-yucatan/proyecto.yaml). Para probar el plugin sin instalarlo: `claude --plugin-dir .` desde la carpeta del repositorio.

## QGIS en vivo

Con el conector QGIS MCP (se instala aparte) ves en tu QGIS abierto cómo se arma el proyecto y
puedes editarlo a mano; tus cambios se copian a las opciones y la bitácora. Instalación y
requisitos: [`referencias/qgis-en-vivo.md`](skills/mapas-biodiversidad/referencias/qgis-en-vivo.md).
Sin el conector todo funciona igual, con QGIS sin ventana.

Proyectos hechos con la versión 1: la primera vez, la composición "Mapa" se rehace entera (la
anterior queda en `05_mapas/estado/mapa_v1.qgz`). Un script de la v1 que retoca la composición
después de `componer_mapa` (p. ej. agrega texto o una escala numérica) hay que reescribirlo, como
opciones en `05_mapas/opciones_mapa.json` o como elementos puestos a mano en QGIS, antes de
volver a correrlo: si no, cada corrida apila sus retoques. Si el script que corre es así, la
bitácora lo nombra y, mientras no se reescriba, `componer_mapa` con un diccionario se niega a
correr desde él (los scripts viejos que ya no se corren no se miran).

## Mapas web

Cada mapa web es un solo archivo HTML: se abre con doble clic en cualquier navegador, sin internet.

| | `PRIVADO_mapa.html` | `publico_mapa.html` |
|---|---|---|
| Para quién | Solo quien puede conocer las localidades | Cualquiera |
| Localidades | Puntos exactos | Cuadros de ~1, ~10 o ~100 km, o la especie no se muestra |
| Datos | Especie, fecha, fuente, institución, licencia, titular y enlace al registro | Número de registros, años y fuentes |

Tú apruebas el nivel de cada especie. Comparte solo `publico_mapa.html`, nunca la carpeta. El plugin no sube nada a
internet; al terminar te explica cómo depositarlo en un repositorio con DOI.

- El fondo sale de tu mapa de QGIS: no hay calles ni imágenes de internet.
- No sirve para medir: usa la proyección de los mapas de internet. El mapa del artículo sigue siendo el PDF.
- No esconde lo que ya es público: muchos registros están con coordenadas exactas en GBIF o iNaturalist.
- Si el uso es comercial, lista los registros y las capas que no lo permiten. No es una opinión legal.

## Modelos de distribución

A partir de tus registros depurados y del clima, el modelo (Maxent, con el paquete `elapid`) estima dónde hay condiciones
adecuadas para una especie. Tú apruebas antes el área, las variables y el grupo de comparación. El resultado queda en
`07_modelos/<especie>/`:

- un mapa de idoneidad y otro de zonas para muestrear: buen clima donde GBIF no tiene registros del grupo de la especie;
- `metodos.md`, con el párrafo para el artículo, los límites, las referencias y la tabla ODMAP;
- la validación, con un veredicto: útil, débil, no usar o no se modela. Si no se debe usar, lo dice y no hace mapas.

Ten en cuenta:

- Es idoneidad climática relativa, de 0 a 1. No es probabilidad de presencia, ni abundancia, ni prueba de que la especie esté ahí.
- Compara la especie con los lugares donde se ha registrado su grupo en GBIF, para no confundir dónde vive con dónde se busca.
- Usa el clima de CHELSA 1981–2010 (~1 km). No incluye vegetación, uso de suelo ni clima futuro.
- Las zonas para muestrear no consideran caminos, permisos, propiedad ni seguridad.
- Solo vale dentro del área de estudio, y necesita registros en al menos 20 cuadros de ~1 km.
- Los archivos del modelo no llevan escritas las coordenadas de tus registros, pero con `idoneidad.tif` (o su copia en
  `mapa_idoneidad/`), `zonas_muestreo.csv` y `modelo.json`, alguien que ya tenga casi todos los registros puede deducir el cuadro de ~1 km de los que
  falten. No se ha medido si también se puede con los mapas en PNG o PDF. Si tienes registros sin publicar o con ubicación
  reservada, Claude te pregunta antes: el modelo se hace solo con los públicos o la carpeta no se entrega.
- La primera vez baja 15 capas de clima recortadas a tu área.

## Mapas de casos (zoonosis)

Coropletas de casos de una enfermedad por estado o municipio, con hasta 5 especies del proyecto (o el mapa de idoneidad de
una) encima. Los casos salen de una tabla tuya, del Anuario de Morbilidad de la DGE (solo por estado) o de la base abierta
de dengue (la vigente solo trae el año en curso). La tasa usa la población de CONAPO y los límites son los del Marco
Geoestadístico del INEGI. El resultado queda en `08_zoonosis/<enfermedad>_<periodo>/`: `casos.csv`, `metodos.md` y el mapa.

- La superposición de la especie y los casos no mide relación entre ellas.
- Los conteos de 1 a 4 casos se muestran tal cual; su tasa es inestable.
- Ahí solo llegan conteos por unidad, ninguna fila por paciente. La carpeta `mapa/` sí lleva las coordenadas de tus
  registros: comparte solo el PNG o el PDF.
- No hace estadística, y los envenenamientos por animales ponzoñosos no entran.

## Estructura de un proyecto

```
mi-proyecto/
├── proyecto.yaml       configuración (especies, área, SRC, fuentes...)
├── bitacora.md         acciones y aprobaciones, con fecha
├── 00_originales/      datos crudos; nunca se modifican
├── 01_taxonomia/       nombres.csv, nom059.csv
├── 02_depuracion/      registros_marcados.csv, limpio.csv, exclusiones.json, instituciones_*.csv; secreto_modelos.txt (no lo compartas)
├── 03_capas/           raster/, vector/, capas.json
├── 04_satelite/        escenas y productos
├── 05_mapas/           mapa.png, mapa.pdf, mapa.qgz, mapa.json, creditos.csv
├── 06_web/             PRIVADO_mapa.html, publico_mapa.html, titulares.csv, fondo/
├── 07_modelos/         una carpeta por especie: idoneidad, zonas para muestrear, metodos.md y mapas
├── 08_zoonosis/        una carpeta por enfermedad y periodo: casos.csv, metodos.md y mapa
├── scripts/            scripts numerados para regenerar el mapa
└── informes/           informes de cada fase, areas_uicn.csv y revision.md
```

## Uso de IA en publicaciones

Este plugin usa IA y no lo oculta. El revisor redacta, en el párrafo de métodos, la declaración de uso de IA; si quedan decisiones sin aprobar, usa una frase que lo indica. Ningún paso borra o falsea la procedencia de los archivos: la bitácora y los scripts numerados documentan qué hizo la IA y qué aprobaste tú. Revisa y adapta la declaración a las normas de tu revista o institución.

## Limitaciones conocidas

- Las partes que usan PyQGIS se probaron con QGIS 3.44.16 LTR en Windows 11 (primera corrida real, diciembre de 2026: `docs/correcciones-primera-corrida.md`). Otras versiones y sistemas no se han probado.
- NOM-059: `01_taxonomia/nom059.csv` busca cada especie en la lista de 2010 (modificada en 2019, vigente hasta el 2027-06-18) y en la de 2026 (desde el 2027-06-19). Las listas van dentro del plugin: si la Semarnat las actualiza, hay que actualizar el plugin. La búsqueda usa los nombres del proyecto y, si solo una lista tiene la especie, los sinónimos que esa lista da: una especie listada con otro nombre, o separada de una especie listada, puede no detectarse. No estar en ellas con los nombres buscados no significa que la especie no esté en riesgo; las coincidencias por sinónimo quedan por confirmar. La norma solo aplica en México. Si una especie está listada, la revisión avisa antes de publicar sus localidades; no mueve ni oculta puntos (para compartir sin localidades exactas está el mapa web público).
- Las áreas (`informes/areas_uicn.csv`: AOO en celdas de 2 × 2 km y EOO como polígono convexo mínimo, según las guías de la UICN, versión 16) son un apoyo para el artículo, no una evaluación de riesgo: nunca dan una categoría. Cubren solo el área de estudio; si la especie vive también fuera, no se comparan con los umbrales de la UICN. Tampoco distinguen registros antiguos ni errantes.
- El motivo `precision_baja` es una aproximación (coordenadas redondeadas a 2 decimales o menos).
- `cerca_de_capital` y `cerca_de_centroide` (1 km) usan tablas de Natural Earth; cada catálogo calcula el centro de un estado de forma distinta, así que un registro puesto en el centro de otro catálogo puede no marcarse. `cerca_de_institucion` (100 m) consulta GRSciColl y sin conexión queda sin evaluar. Las observaciones de iNaturalist no se evalúan.
- Las observaciones obscurecidas o privadas de iNaturalist (p. ej. especies amenazadas) llegan con coordenadas desplazadas al azar dentro de una celda de ~0.2° (unos 20 km), no vacías. En GBIF se reconocen porque `informationWithheld` dice que la incertidumbre se aumentó. Se marcan con el motivo `coord_oculta` y su incertidumbre es la precisión pública; el plugin no puede recuperar la ubicación real. Las descargas de GBIF hechas antes de guardar ese campo no permiten saber cuáles están ocultas.
- Las copias de esas observaciones que llegan por GBIF (misma coordenada y fecha) también se marcan como `coord_oculta`.
- `atipico_geografico` marca registros a más de 100 km (`umbral_atipico_km`) del registro más cercano de la misma especie; no compara contra un mapa de distribución.
- `en_mar` no marca puntos a menos de 2 km (`margen_m`) de la costa de la capa de tierra; con Natural Earth 1:10m una isla pequeña puede quedar fuera de la capa.
- La revisión de la distribución del nombre aceptado (`revisar_en_area`) se basa en los conteos de GBIF del género en el área: detecta separaciones como la de *Rhinella horribilis*, pero la decisión se confirma en el catálogo del grupo.
- `fuera_de_fechas` lee fechas ISO completas (AAAA-MM-DD), solo año y mes (AAAA-MM), solo año (AAAA) e intervalos
  `a/b`; con filtro de fechas, las que no se leen, faltan o cruzan el límite quedan como `fecha_desconocida`.
  Otros formatos (p. ej. 05/01/2020) no se interpretan: también salen como `fecha_desconocida`.
- Las citas y licencias de `skills/mapas-biodiversidad/referencias/fuentes.md` deben verificarse en cada sitio antes de publicar.

## Hoja de ruta (versión 2)

- Análisis estadísticos sobre los datos limpios.
- Envenenamientos por animales ponzoñosos.

## Contribuir

Ver [CONTRIBUTING.md](CONTRIBUTING.md).

## Licencia

MIT. Autor: Genaro Balvanera Archundia. Incluye [Leaflet](https://leafletjs.com) 1.9.4 (BSD-2-Clause).
