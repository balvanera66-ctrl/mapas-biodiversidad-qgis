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
