# Opciones de estilo del mapa (v2) — Diseño corto

Fecha: 2026-12-22. Decisión del usuario: **ampliar las opciones** de `opciones_mapa.json` (en vez de
un archivo de retoques) para que el mapa de *Paraphidippus* quede reproducible y editable en vivo.

## Por qué

`mapas/Mapa Paraphidippus aurantius Mexico/scripts/25_mapa.py` (mapa aprobado) y `28_mapa_cc_by.py`
(versión CC BY) llaman a `componer_mapa` y después retocan la composición. En la v2 eso ya no se
puede repetir: la guarda detiene el script a la segunda corrida. Además los retoques no quedan en
las opciones, así que no se sincronizan ni se ven en vivo.

## Opciones nuevas (nombres: decisión de Claude)

Todas opcionales; sin ellas el mapa sale como hoy.

| Opción | Valor | Qué hace (lo que hoy hace 25_mapa.py) |
|---|---|---|
| `titulo_formato` | `{"fuente": "Century Gothic", "tamano": 30, "negrita": true, "alineacion": "centro"}` | letra y alineación del título |
| `marco_mapa` | `false` | quita el marco del mapa principal |
| `escala_fija` | `14000000` | fija la escala del mapa principal (después de la extensión) |
| `barra_escala` | `{"km_por_tramo": 140, "tramos": 4, "tramos_izquierda": 0}` | tramos fijos de la barra |
| `escala_numerica` | `true` | etiqueta `escala_numerica`: "Escala 1:14 000 000 · cada tramo = 1 cm = 140 km" (de `escala_fija` y `barra_escala`) |
| `norte_imagen` | `"arrows/NorthArrow_05.svg"` | imagen del norte (ruta dentro de las SVG de QGIS o ruta del proyecto), en negro |
| `leyenda` | `{"titulo": "", "fondo": false}` | título y fondo de la leyenda |
| `color_puntos` | `"#c05cd6"` | un color para todas las categorías de Registros |
| `texto_registros` | texto | reemplaza la línea "Registros: …" de Fuentes |
| `autor_extra` | texto | se agrega tras " · " al texto del autor |
| en cada capa: `opacidad` | `0.99` | opacidad de la capa (la vegetación se rasteriza en el PDF) |

Las posiciones de 25_mapa.py van en `posiciones` (ya existe), la extensión en `extension` (ya
existe). La etiqueta `escala_numerica` es un elemento conocido (entra en `IDS_CONOCIDOS`, sus
posiciones en `posiciones`).

## Reglas

- Como las demás opciones: al actualizar solo se reaplica lo que cambió; si pisa algo hecho a mano
  se anota `revisar a mano`. Las que la foto puede describir (p. ej. el texto del título) siguen
  igual; las nuevas no se copian desde ediciones a mano en esta versión (anotado como límite).
- **Versión CC BY** (28): un solo `mapa.qgz` por estudio, así que la variante se arma en una copia
  temporal del proyecto con sus opciones y solo se traen `mapa_cc_by.png/pdf/qgz`; el mapa aprobado
  no se toca.
- Validar tipos y valores antes de tocar el proyecto (como las opciones de hoy).

## Prueba

Copia de *Paraphidippus* fuera del original: componer con las opciones nuevas y comparar el PNG con
el `mapa.png` aprobado (mismo tamaño; diferencias solo de suavizado). Los scripts nuevos
(`29_mapa.py`, `30_mapa_cc_by.py`) se dejan en el proyecto real **sin correrlos**: correrlos rehace
el mapa aprobado y eso lo decide el usuario.

## Fuera de alcance

Copiar a las opciones nuevas los cambios hechos a mano en QGIS (letra, marco, escala…): quedan en
el `.qgz` en vivo y se anotan como `revisar a mano` si una regeneración los pisa.
