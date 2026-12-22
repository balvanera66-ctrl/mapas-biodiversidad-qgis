# Diseño del paso 3: mapas web

Fecha: 2026-12-22. Estado: aprobado por el usuario el 2026-12-22.

## Para qué

Que el usuario pueda compartir su mapa como un archivo que se abre en el navegador. Lo usaría para acompañar un
artículo, revisar datos con colegas, divulgar y entregar a clientes. Eso pide dos versiones del mismo mapa:

| | Privada | Pública |
|---|---|---|
| Quién la abre | Solo a quien se le envíe | Cualquiera |
| Localidades | Puntos exactos | Cuadros de una cuadrícula, con el número de registros |
| Al tocar un punto o cuadro | Especie, fecha, fuente, institución, incertidumbre, marcas, licencia y enlace al registro | Especie, número de registros, años y fuentes |
| Filtros | Especie, fuente, años y marcas | Especie |

**Sería un fracaso** que la versión pública permitiera sacar una localidad exacta, o que alguien confundiera
los dos archivos.

## Formas consideradas

- **A. Un solo archivo HTML (elegida por el usuario).** Se abre con doble clic y sin internet; se envía o se
  guarda junto al artículo. A cambio, el fondo es sencillo y hay que reducir las capas.
- **B. Página con mapa base de internet.** Más detalle, pero depende de un servicio ajeno y de sus condiciones.
- **C. Exportar con `qgis2web`.** Menos código, pero exporta los puntos exactos y depende de otro complemento.

## Cómo se ve

```
┌───────────────────────────────────────────────┐
│ Paraphidippus aurantius                       │
│ Versión pública · localidades a ~10 km        │
├───────────────────────────────┬───────────────┤
│  [+]                          │ Especie       │
│  [-]        ▒▒                │ ▒ 1  ▓ 2–10   │
│          ▒▒ ▓▓ ▒▒             │ █ más de 10   │
│             ██ ▓▓   ← toca    │               │
│                ▒▒     un      │ Capas         │
│                       cuadro  │ [x] ANP       │
├───────────────────────────────┴───────────────┤
│ Fuentes, licencias, cómo citar y fecha        │
└───────────────────────────────────────────────┘
```

La privada lleva una franja fija: **"PRIVADO: contiene localidades exactas. No publicar."** En el teléfono el
panel pasa abajo.

## Precisión de la versión pública

Sigue la guía de GBIF ([Chapman 2020](https://docs.gbif.org/sensitive-species-best-practices/en/)), que recomienda
agrupar por cuadrícula de grados y desaconseja mover los puntos al azar.

| Nivel | Tamaño aproximado | Se propone para |
|---|---|---|
| 0.01° | 1 km | Especies que no están en la NOM-059 |
| 0.1° | 10 km | Especies en la NOM-059, incluidas las "por confirmar" |
| 1° | 100 km | A elección, para especies muy buscadas |
| No mostrar | — | A elección |

- La propuesta no se aplica sola: **el usuario aprueba el nivel de cada especie en cada mapa**. No existe el
  nivel "exacto" en la versión pública.
- La NOM-059 no mide el riesgo de saqueo. El plugin pregunta si la especie se colecta o se vende, aunque no esté
  en la lista.
- **El archivo público no contiene** coordenadas exactas, identificadores, enlaces a registros, fechas completas
  ni nombres de personas o instituciones. Los cuadros se calculan antes de escribirlo.
- Los registros con coordenada oculta no se dibujan en la pública, porque ya están desplazados y caerían en un
  cuadro falso; una nota dice cuántos son. En la privada salen con otro símbolo.
- **Límite que se dice siempre:** muchos de estos registros ya son públicos y exactos en GBIF o iNaturalist. La
  cuadrícula evita divulgarlos más; no los esconde.

## Capas y peso

Medido con los dos mapas actuales, simplificando a 500 m:

| Capa | Original | En el archivo |
|---|---|---|
| Estados (*Paraphidippus*) | dentro de los 249 MB | 0.6 MB |
| ANP (*Paraphidippus*) | dentro de los 249 MB | 0.7 MB |
| Vegetación (*Paraphidippus*) | dentro de los 249 MB | 39 MB: no cabe, va como imagen |

- **Fondo:** QGIS dibuja en una sola imagen las capas que no están en la leyenda y las de tipo imagen (relieve,
  vegetación), con el mismo estilo del mapa aprobado.
- **Capas de la leyenda:** van como líneas y polígonos simplificados que se prenden y apagan. Si una pasa de
  1.5 MB, también va como imagen.
- Meta: 5 MB o menos. Si pasa de 10 MB se avisa, porque muchos correos no lo aceptan.
- El acercamiento se limita al detalle real de las capas, y en la pública al tamaño del cuadro.
- El mapa web no sirve para medir: usa la proyección de los mapas de internet. El del artículo sigue siendo el
  PDF.

## Licencias

**Problema encontrado:** las descargas actuales no guardan la licencia de cada registro. En una muestra de hoy:

| Muestra | Permiten uso comercial | Solo uso no comercial | Sin licencia (todos los derechos reservados) |
|---|---|---|---|
| GBIF, *Rhinella horribilis*, 300 | 29 | 271 | 0 |
| iNaturalist, *Paraphidippus aurantius*, 200 | 10 | 147 | 43 |

- Las descargas nuevas guardan `license` (el nombre que ya usa GBIF) y `titular`.
- Para los proyectos que ya existen, una consulta aparte escribe `02_depuracion/licencias.csv`. No toca
  `limpio.csv` ni `00_originales/`.
- Al generar se pregunta si el uso es **comercial**. Si lo es, el plugin se detiene y lista las capas y los
  registros que no lo permiten o cuya licencia no se conoce. El usuario decide si los quita o si tiene permiso,
  y queda en la bitácora.
- Esto importa a quien cobre por un mapa: en esas muestras, sin permisos perdería cerca del 90 % de los registros.
  No afecta a la herramienta en sí, que no incluye registros de GBIF ni de iNaturalist.
- El pie muestra fuentes, licencias y cuántos registros hay de cada una. En la privada, cada registro lleva su
  licencia y su titular.
- Esto ayuda a cumplir las licencias; no es una opinión legal.

## Flujo y archivos

Va después de la Aprobación 6 y es opcional. Aprobación 7:

1. Qué versiones se generan y si el uso es comercial.
2. Para la pública, el nivel de cada especie. Se registra
   `mapa web público: <especie> a <nivel>`, y solo entonces se genera.
3. El usuario abre el archivo y lo aprueba.

El resultado queda en `06_web/PRIVADO_mapa.html` y `06_web/publico_mapa.html`.

- `mapasbio/web.py`: cuadrícula, licencias y escritura del HTML. Python normal.
- `mapasbio/qgis/web.py`: imagen de fondo y capas simplificadas, a partir de `mapa.qgz`, sin modificarlo.
- `mapasbio/plantillas/`: la página y [Leaflet](https://leafletjs.com) 1.9.4 (licencia BSD-2, compatible con MIT)
  incluido dentro del archivo.
- Usa `limpio.csv` con las correcciones aprobadas, igual que el mapa final. Con correcciones pendientes no genera.
- El revisor avisa si el archivo web quedó atrasado respecto a los datos, y da un problema ALTO si el público
  tiene un nivel distinto al aprobado.
- La línea `localidades: … se publican` sigue siendo para el mapa del artículo; no autoriza la versión web.
- El plugin **no sube nada a internet**. Para un artículo, las instrucciones explican cómo depositar el archivo
  público en un repositorio con DOI.

## Seguridad

Los textos de los registros los escribieron otras personas. Se muestran siempre como texto, nunca como código, y
solo se aceptan enlaces `http` y `https`. La página no carga nada de internet ni envía datos.

## Fuera de alcance

Mapa base de internet, publicación automática, versión en inglés, contraseñas, fotos de los registros y varios
mapas en una página.

## Pruebas

- **Privacidad:** se generan datos con coordenadas, identificadores y nombres reconocibles y se comprueba que
  ninguno aparece en el archivo público, en ningún formato.
- Cuadrícula: bordes, coordenadas negativas y el mismo resultado al repetir; los ocultos no se dibujan y se cuentan.
- Sin nivel aprobado, o con correcciones pendientes, no se genera.
- Uso comercial con una capa o un registro no comercial, o sin licencia: se detiene y los nombra.
- Textos con código dentro: se ven como texto.
- En QGIS: las dos versiones de los dos mapas reales, sobre copias, abiertas en el navegador en computadora y
  tamaño de teléfono.
