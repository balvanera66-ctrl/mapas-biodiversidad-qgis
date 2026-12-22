# Correcciones encontradas en la prueba en vivo (2026-12-21)

Proyecto de prueba: copia de *Rhinella* (`mapas/Prueba en vivo Rhinella`), QGIS 3.44.16 LTR con
el conector QGIS MCP 0.16.2, en Windows 11.

1. **Lienzo en blanco al abrir el proyecto en vivo.** `proyecto_destino` lee `mapa.qgz` en el
   proyecto abierto, pero un `.qgz` guardado sin ventana no trae la vista del lienzo, así que QGIS
   sigue mostrando la extensión del proyecto vacío anterior. En la prueba se resolvió con un script
   que acerca la vista (`29_vivo_vista.py`). Pendiente: que `proyecto_destino` acerque el lienzo a
   los registros al abrir el proyecto en vivo.
   **Corregido (5f56351)**: al leer `mapa.qgz` en vivo el lienzo se acerca a "Registros" (o a la extensión total).
2. **Elemento manual sin nombre en la bitácora.** El rectángulo dibujado a mano se anota como
   `(MANUAL) elemento nuevo {2c0942cc-…}` (su uuid). Pendiente: decir el tipo ("rectángulo",
   "etiqueta", "flecha") y su posición.
   **Corregido (5f56351)**: la bitácora dice el tipo y la posición ("elemento nuevo: rectángulo en x=…, y=…"), o el id si tiene.
3. **Coordenadas "O" en vivo y "W" sin ventana.** Con QGIS en español la cuadrícula dice 92°O; al
   regenerar sin ventana dice 92°W. El mapa regenerado no es idéntico. Pendiente: fijar el sufijo
   de la cuadrícula en `componer_mapa` (con QGIS en español y sin ventana, "O"), o como opción.
   **Corregido (5f56351)**: la cuadrícula usa una expresión propia; opción `hemisferios` ("en" por omisión, "es" para "O").
   Una composición ya armada conserva su formato anterior hasta que cambie `hemisferios` o se vuelva a armar.
4. **"opciones del mapa cambiadas: posiciones, tamano_punto 1.6→1.0"** nombra también la posición
   de la leyenda, que ya tenía su línea `(MANUAL)`. Es la línea doble que avisó la revisión final;
   no confunde, pero sobra.
   **Corregido (5f56351)**: la línea ya no repite lo que la sincronización anotó como `(MANUAL)`.
5. Sin ventana, GDAL imprime `ERROR 6: The PNG driver does not support update access to existing
   datasets.` al exportar. El PNG sale bien; es ruido.

Dos detalles menores **corregidos** después: una expresión de coordenadas editada a mano que se
reescribe deja su línea `(MANUAL) revisar a mano`, y un elemento manual sin nombre que se mueve o
cambia de texto se nombra por su tipo, no por su uuid.

## Lo que salió bien

- Fases a la vista en QGIS: "02 Depuración" (2367 registros marcados, color por motivo),
  "03 Capas" y "05 Mapa"; la leyenda del mapa solo lleva las capas de "05 Mapa".
- El proyecto de la v1 se rehízo una vez y quedó la copia `05_mapas/estado/mapa_v1.qgz`.
- Cambios a mano detectados: leyenda movida (pasó a `opciones_mapa.json`), rectángulo (guardado en
  `elementos_manuales/`), dos puntos movidos (pendientes). Uno aprobado con motivo, otro rechazado
  y devuelto a su lugar; la sincronización siguiente no dio cambios falsos.
- "Puntos más chicos" (1.6 → 1.0) conservó la leyenda y el rectángulo.
- Regenerado sin ventana en otra carpeta solo con opciones, elementos manuales y corrección
  aprobada: misma composición, mismo n = 1 282, el punto aprobado en su lugar nuevo y el rechazado
  en el original (salvo el sufijo de las coordenadas, punto 3).
- El revisor no da problemas ALTA en el original ni en la copia; el párrafo de métodos menciona
  "1 registro movido" con aprobación y motivo.

## Ronda de estabilidad (2026-12-22)

Hallazgos pendientes de revisiones anteriores, cada uno con su prueba:

- **Componer en vivo con cambios sin guardar.** Si fallaba, se releía `mapa.qgz` y se perdían las
  ediciones a mano no guardadas (y la siguiente sincronización las daba por deshechas a mano). Ahora
  `componer_mapa` (con `mapa.qgz` ya existente) y `restaurar_registros` se niegan en vivo: "guárdalo
  (save_project) antes de …". La skill lo dice en "Modo en vivo".
- **`mapa.qgz` a medio escribir.** Antes de reescribirlo se copia a `05_mapas/estado/mapa_anterior.qgz`
  (una sola copia, se reemplaza cada vez); si la escritura falla, se repone y se lanza el error.
- **Opciones mal formadas.** `posiciones` (no 4 valores, ancho sin alto, no números) y `extension` (no 4
  números, mínimo ≥ máximo) dan un `ValueError` que nombra la clave, antes de tocar el proyecto.
- **`foto.json` o `aplicado.json` dañados o editados a mano.** Error claro que nombra el archivo y dice
  qué se pierde si se borra; no se toman por ausentes.
- **Contexto de transformación.** `cambios_en_registros` usa el de la capa (su proyecto), no el global.
- **Párrafo de métodos.** Con correcciones aprobadas dice cuántos registros quedan en el mapa final
  (`limpio.csv` + aprobadas); si no cuadran, no lo afirma.
- **Capa agregada a mano cuyo estilo no se puede guardar.** Su línea dice `(MANUAL) revisar a mano`.
- **Referencia de `escala_fija`.** Un cambio solo de `posiciones` (sin `escala_fija` ni "mapa") ya no
  toma la escala actual como la que escribió el código.

## Auditoría 2026-12-22, tanda A

Cuatro hallazgos de la auditoría de estabilidad, cada uno con su prueba:

- **Cambio de SRC con el mapa ya hecho (C1).** Antes se reutilizaba la capa Registros en el SRC
  viejo con coordenadas del nuevo: los puntos caían lejos (de Yucatán a Venezuela) y la etiqueta
  seguía diciendo el SRC anterior, sin error. Ahora `componer_mapa` lanza `ValueError` antes de
  tocar nada: nombra los dos SRC y dice que se borre la composición "Mapa" en QGIS y se vuelva a
  componer (o que se deje el `src` anterior). Se eligió el error y no la actualización en su lugar
  porque esta tendría que rehacer capa, mapas, etiqueta, cuadrícula y ubicación, y una `extension`
  de las opciones quedaría en unidades del SRC anterior sin que nada lo note. Una prueba
  comprueba que, tras borrar la composición, el punto (-89, 21) queda en su lugar en EPSG:6372.
  La comprobación mira los dos mapas de la composición y la capa Registros que se reutilizaría
  (por id, aunque esté renombrada): un ítem cambiado a mano al SRC nuevo no la salta.
  El mapa de ubicación no cuenta: puede estar en otro SRC por decisión del usuario (QGIS
  reproyecta); se respeta al actualizar y su encuadre se calcula en su propio SRC.
- **Registros sin coordenadas (I1).** Las filas con lat/lon vacías, no numéricas o fuera de rango
  ya no entran a la capa ni a los n de la leyenda; queda una línea en la bitácora con cuántas son
  (siguen en `limpio.csv`; la línea solo se repite si el número cambia). El párrafo de métodos
  no los cuenta en el mapa final y dice cuántos no se dibujaron. `cambios_en_registros` las salta, y también los puntos sin geometría
  de mapas anteriores: un punto agregado a mano ya no tumba la sincronización con `float("")`.
- **Salida abierta en QGIS (I8).** `reproyectar` y `recortar` escriben a un temporal y luego lo
  reemplazan. Una salida existente se sobrescribe; si la capa está abierta, sale "Cierra o quita la
  capa X en QGIS … o usa otra ruta de salida" y la salida anterior queda intacta.
- **PDF abierto en un lector (M1).** `componer_mapa` revisa antes de escribir nada que `mapa.png`
  y `mapa.pdf` se puedan reemplazar ("ciérralo y vuelve a correr"). Además exporta a temporales y
  los reemplaza al final: si la exportación falla, no queda un PNG nuevo junto a un PDF viejo, y
  `mapa.json` no cambia.

## Auditoría 2026-12-22, tanda B1

Tres hallazgos de corrección científica, cada uno con su prueba:

- **La taxonomía aprobada no llegaba a los registros (C2).** Un CSV de campo con *Bufo marinus*
  salía en la leyenda como otra especie, su copia en GBIF no se detectaba como duplicado (se
  agrupa por especie y fecha) y los atípicos se calculaban por nombre. Los proyectos reales lo
  resolvían en cada `NN_marcado` con un mapeo a mano (`especie_publicada`) que usaba todo
  `nombres.csv`, aprobado o no. Ahora `armonizar_especies` (en `depuracion`) hace ese mismo
  mapeo para todas las fuentes, solo con los nombres aprobados en la Aprobación 2
  (`taxonomia.nombres_aprobados`: `ACEPTADO`, o `SINONIMO` con su línea en la bitácora), con o
  sin autor; deja el nombre publicado en `especie_publicada` y es repetible. Una subespecie (p.
  ej. de iNaturalist) pasa a la especie solo si la especie está aprobada. Lo no aprobado no se
  toca: el depurador lo lista y el revisor marca ALTA las especies de `limpio.csv` que no son un
  nombre aceptado aprobado. Paso nuevo en `agents/depurador.md` (paso 2).
- **`observacion_no_vigente` (I9).** `marcar_copias_no_vigentes` ahora agrega el motivo a
  `motivos` (con `agregar_motivo`, el mismo de `en_mar` y `fuera_del_area`, que ya no lo repite
  al volver a correr y lo quita si la marca desaparece) y compara el taxón actual a rango de
  especie y por nombre aceptado aprobado (`aprobados=`): una observación identificada a
  subespecie o con un sinónimo aprobado sigue vigente. El depurador avisa que hay que volver a
  correrlo al rehacer `NN_marcado`.
- **Umbrales en el párrafo de métodos (I10).** `guardar_depuracion(..., parametros=...)` guarda en
  `exclusiones.json` los umbrales (incertidumbre, distancia de duplicados, atípicos, márgenes de
  `en_mar` y `fuera_del_area`, fechas); una clave desconocida da `ValueError`.
  `redactar_metodos` los pone junto a cada criterio ("incertidumbre_alta (incertidumbre
  declarada de 10 km o más; 521 registros)"). Los `exclusiones.json` anteriores, sin
  `parametros`, dan el párrafo de antes sin error.
- **Revisión de la tanda B1.** Un nombre de varias palabras ya no se lleva solo a la especie
  aprobada: únicamente un trinomio simple de iNaturalist ("Género especie subespecie"); híbridos,
  "?", cf., sensu lato y trinomios de otras fuentes quedan en `sin_aprobar`. La Aprobación 3
  muestra los nombres armonizados y los sin aprobar, con cómo resolverlos. En el marcado, los CSV
  del usuario van primero (entre duplicados se conserva su registro). `parametros` valida tipos.
  El revisor avisa (MEDIA) de cadenas de nombres aprobados (A → B y B → C).
  Una copia con `url_origen` (SNIB de NaturaLista) ya no puede quedarse como el registro conservado
  y dejar a su original marcado como duplicado: de una misma observación sobrevive exactamente un
  registro en cualquier orden de entrada (antes, con SNIB primero, se perdían los dos).
  Si el original no tiene coordenada utilizable (vacía, 0,0 o fuera de rango), su copia no se marca
  como duplicado: es la única ubicación que queda. `leer_csv_campo(..., fuente=)` sirve para SNIB y
  UNAM (fuente real, id con su prefijo, conserva `url_origen`).

## Auditoría 2026-12-22, tanda B2

Lectura de los CSV que de verdad usan los biólogos y descargas que no se caen:

- **CSV de Excel en ANSI (I2).** `leer_csv_campo` lee UTF-8 y, si no lo es, cp1252 (el "CSV" de
  Excel en español), con un `UserWarning` y `attrs["codificacion"]` para que el agente lo diga.
  Ninguna otra codificación se adivina: error claro que pide guardarlo como «CSV UTF-8».
- **`NA`, `NaN`, `null` y notación científica (I3).** Cuentan como vacíos (`coord_vacia`) en vez
  de rechazarse como grados-minutos-segundos; `1e-3` se lee como número. GMS solo se detecta con
  `°`, `º`, `'`, `"` o una letra de hemisferio pegada a un número (`20.5N`, `N 20.5`).
- **Descarga oficial de GBIF (I4).** Se detecta el tabulador (sin comillas, como la exporta GBIF) y
  se reconocen `gbifID`, `coordinateUncertaintyInMeters` e `institutionCode`. Se lee con
  `fuente="GBIF"`: el `gbifID` queda como `id_registro`.
- **Reintentos (I5).** `_pedir` reintenta 3 veces (1, 2, 4 s, o `Retry-After`) ante timeout,
  caída de conexión, 429 y 5xx; un 4xx no se reintenta. 1 s de pausa entre páginas de
  iNaturalist. El error final nombra la página. La espera se inyecta (`dormir=`) en las pruebas.
- **Fósiles y ejemplares vivos (I6).** La descarga de GBIF guarda `basisOfRecord` y
  `marcar_registros` marca `base_no_silvestre` (`FOSSIL_SPECIMEN`, `LIVING_SPECIMEN`). Es una
  marca para la Aprobación 3, nunca una exclusión automática; sin la columna nadie se marca. El
  párrafo de métodos explica el criterio.
- **DOI de GBIF (I7).** La descarga guarda `datasetKey` y `license`, y
  `descarga.conteo_derived_dataset(limpio)` da `datasetKey,count,titulo` (la forma de
  `informes/gbif_derived_dataset.csv` de los proyectos) para registrar el derived dataset. Solo
  cuentan los registros de fuente GBIF: las observaciones de la API de iNaturalist no se pueden
  verificar en GBIF (solo recibe parte, según licencia) y se reportan aparte
  (`attrs["inat_sin_verificar"]`); un registro que GBIF ya no tiene (404) va a `attrs["faltan"]`.
  El `gbif_derived_dataset.csv` que ya tiene Paraphidippus declara 5203 observaciones de la API
  de iNaturalist como si estuvieran en GBIF: hay que regenerarlo con `conteo_derived_dataset` antes
  de registrar el DOI (listaría solo los 3 registros de GBIF; las observaciones de iNaturalist se
  citan como iNaturalist).
- **Revisión, ronda 1.** Un UTF-8 con un byte dañado ya no se lee entero como cp1252 (daba
  "MÃ©rida"): error de codificación mezclada con la posición del byte. `Retry-After` de más de
  60 s da un error claro en vez de colgarse. `N/A`, `#N/A`, `None` y `-` también son vacíos. La
  descarga oficial de GBIF usa `scientificName` si `species` está vacía y avisa de ausencias
  (`occurrenceStatus ABSENT`).
- **Revisión de la tanda B1.** Con la fuente por omisión (`"campo"`) ya no se conserva
  `url_origen`: el registro del usuario no puede volverse copia de una observación. Un CSV sin
  columna de especie da error en vez de dejar `especie` vacía. El depurador avisa que los id se
  numeran por archivo.

## Auditoría 2026-12-22, tanda C

Hallazgos menores M2–M11 (M1 ya estaba) y dos pendientes de las revisiones.

- **Fuentes del párrafo de métodos (M2).** "iNaturalist/NaturaLista" de `proyecto.yaml` y el
  prefijo `iNaturalist_` del crudo ya no salen como dos fuentes (se comparan sin mayúsculas y sin
  lo que sigue a "/"). `guardar_depuracion(..., crudos=[...])` anota en `exclusiones.json` los
  archivos que unió el marcado y el párrafo da solo sus fechas; sin esa lista (proyectos de antes)
  sigue dando las de todos los crudos.
- **Frase de IA (M3).** Sin `nombres.csv` o sin `exclusiones.json` ya no se dice que "todas las
  decisiones fueron revisadas y aprobadas" (cambia la prueba del proyecto vacío, que lo afirmaba).
- **`id_registro` repetido entre fuentes (M4).** No se cambia el formato de los id: rompería las
  correcciones guardadas de los proyectos. `marcar_registros` da un error claro si un id se repite
  al unir (con las fuentes de cada uno) y `aplicar_correcciones` se niega a mover o borrar un id
  que está en más de un registro. Los dos proyectos reales no tienen id repetidos.
- **Escrituras atómicas (M5).** `proyecto.escribir_atomico` (temporal + `os.replace`) en
  `guardar_foto`, `guardar_aplicado`, `guardar_depuracion` y los CSV de correcciones. `aprobar`
  escribe todo a temporales, anota la línea (APROBADO) y después reemplaza: una corrección en
  `correcciones_manuales.csv` siempre tiene su línea. Si un archivo está abierto en Excel puede
  quedar la línea sin la corrección (al volver a aprobar se repite la línea); nunca al revés.
- **Bitácora de `sincronizar_cambios` (M6).** Las líneas (MANUAL) se anotan después de guardar la
  foto: un fallo a la mitad ya no deja líneas sueltas que se repiten.
- **Errores de STAC (M7).** Un error de `pystac_client` (401, 5xx) sale como `RuntimeError` claro;
  los errores propios no se disfrazan.
- **`creditos.csv` (M8).** Una fila por silueta y crédito aunque se rehaga la composición.
- **`elegir_src` (M9).** La razón dice "el rectángulo que contiene a México" (también abarca
  Belice, Guatemala y el sur de Texas) y pide confirmar si el área es de otro país.
- **CONTRIBUTING (M10).** Número de pruebas de QGIS al día.
- **Fragmentos del depurador (M11).** Con solo `inicio` (o solo `fin`) en `fechas`, el otro
  extremo queda abierto (`marcar_registros` acepta `None`); con todos los nombres omitidos se
  detiene con un mensaje en vez de `pd.concat([])`.
- **Revisiones.** `_capas_previas` solo resuelve la ruta de un `registros.gpkg` (una URI de
  memoria muy larga hacía fallar `resolve()` en Windows). `conteo_derived_dataset(...,
  usados=informes/gbif_registros_usados.csv)` toma de ahí el `datasetKey` y solo consulta a GBIF
  los registros que no están.
- **Revisión de la tanda C.** Si `aprobar` no puede reemplazar un archivo después de anotar la
  línea (APROBADO), anota que la corrección no se pudo guardar completa y relanza. Con la lista
  de crudos, una fuente de `proyecto.yaml` sin archivo usado sale como "(sin registros)".
  `guardar_depuracion` acepta `fechas` con un solo extremo (`[inicio, None]`) y el párrafo de
  métodos dice "desde el …" o "hasta el …". El depurador lee el CSV de campo con
  `leer_csv_campo(..., fuente=fuente)` y el error de id repetidos sugiere una fuente por archivo de
  campo. `registros.gpkg` se reconoce sin importar mayúsculas.
