# Coordenadas sospechosas, áreas UICN y NOM-059 (v2, paso 2) — Diseño corto

Fecha: 2026-12-22. Estado: **aprobado por el usuario el 2026-12-22.** Las decisiones de abajo son
propuestas de Claude, salvo las que dicen otra cosa.

## Para qué

- **Coordenadas sospechosas:** detectar registros cuya coordenada no es el sitio de colecta, sino la capital,
  el centro del estado o el museo donde está el ejemplar.
- **Áreas UICN:** dar AOO y EOO por especie como apoyo para el artículo. No es una evaluación de riesgo.
- **NOM-059:** decir si la especie está listada y avisar antes de publicar sus localidades.

Se hacen en este orden, cada parte con su commit. Ninguna depende de otra.

## Parte 1. Coordenadas sospechosas

Tres motivos nuevos, separados porque cada uno se aprueba por su cuenta:

| Motivo | Se marca a | Referencia |
|---|---|---|
| `cerca_de_capital` | 1 km o menos | Natural Earth, lugares poblados (dominio público) |
| `cerca_de_centroide` | 1 km o menos | centro de cada estado y país, calculado de los polígonos de Natural Earth; además, el campo `distanceFromCentroidInMeters` que ya entrega GBIF |
| `cerca_de_institucion` | 100 m o menos | GRSciColl, el registro de colecciones de GBIF (189 instituciones de México con coordenada) |

**No se marcan las observaciones de iNaturalist**, ni sus copias en GBIF (`datasetKey`
`50c9509d-…`): las ubica quien observa, no quien cataloga un ejemplar. Lo respalda la medición en los
`limpio.csv` actuales, sin esa regla:

| Registros a 1 km o menos | *Paraphidippus* (5,206) | *Rhinella* (1,282) |
|---|---|---|
| Capital | 23, todos de iNaturalist | 7 (4 de GBIF) |
| Centroide | 29, todos de iNaturalist (Ciudad de México) | 0 |
| Institución | 523 (63 a 100 m) | 13 (1 a 100 m) |

Hay muchos registros reales en jardines y campus; por eso la distancia a instituciones es de 100 m.

- Son marcas: nada se excluye sin la Aprobación 3.
- Las tablas de Natural Earth van dentro del plugin (`mapasbio/datos/`, incluidas en `pyproject.toml`).
  La de instituciones se consulta al marcar y se guarda en `02_depuracion/`, porque no confirmé su licencia
  para redistribuirla. Sin red, el motivo queda "no evaluado" y se dice en el informe.
- Las distancias entran en `PARAMETROS` y en el párrafo de métodos.
- `precision_baja` se queda como está.
- Se tocan: `depuracion.py`, `descarga.py`, `revision.py`, `agents/depurador.md`, `SKILL.md`, `README.md`,
  `fuentes.md`, `pyproject.toml` y sus pruebas.

**Límite:** cada catálogo calcula el centro de un estado de forma distinta. Un registro puesto en el centro
de otro catálogo puede quedar a más de 1 km y no marcarse.

## Parte 2. Áreas UICN

Módulo nuevo `mapasbio/areas.py`, sin QGIS. Escribe `informes/areas_uicn.csv`, una fila por especie.

- **AOO:** celdas ocupadas de 2 × 2 km, por 4 km². Se prueban varios orígenes de la cuadrícula y se da el
  valor mínimo.
- **EOO:** polígono convexo mínimo. Si sale menor que la AOO, se iguala a la AOO.
- **Proyección:** equivalente (conserva áreas), centrada en los registros de cada especie. EPSG:6372 y UTM no
  conservan áreas, así que el SRC del mapa no se usa. La conversión usa `rasterio`, que ya es dependencia.
- **Registros:** los del mapa final (`limpio.csv` más correcciones aprobadas). Los de `coord_oculta` no
  cuentan para la AOO, porque están desplazados hasta unos 20 km; sí para la EOO. El CSV dice cuántos son.
- **Nunca se escribe una categoría** (CR, EN, VU). El informe aclara que el cálculo cubre solo el área de
  estudio: si la especie vive también fuera, los valores no se comparan con los umbrales de la UICN.
- El párrafo de métodos los menciona solo si existe el CSV.

**Por comprobar al programar:** las reglas de EOO menor que AOO y del origen de la cuadrícula son de memoria.
No pude abrir las guías oficiales de la UICN; hay que leerlas y citar la versión.

## Parte 3. NOM-059

**La norma acaba de cambiar.** El DOF publicó la NOM-059-SEMARNAT-2026 el 21 de diciembre de 2026:

- Entra en vigor a los 180 días naturales, hacia el 19 de junio de 2027. Hasta entonces rige la de 2010, con
  su modificación de 2019 y su fe de erratas de 2020.
- Su lista adjunta vale desde esa fecha hasta que la Semarnat publique otra por acuerdo.
- La lista viene en tabla, con sinónimos. La leí completa: 2,759 filas (1,170 Pr, 943 A, 599 P, 47 E).
- Ni *Rhinella* ni *Paraphidippus* aparecen en ella.

Se incluyen **las dos listas**, cada una con su periodo de vigencia; el informe dice la categoría de hoy y la
que tendrá con la nueva.

| Lista | Fuente | Estado |
|---|---|---|
| 2026 | [DOF, 21/12/2026](https://dof.gob.mx/nota_detalle.php?codigo=5808289&fecha=21/12/2026) | leída; se convierte a CSV |
| 2010, modificada en 2019 | [DOF, 14/11/2019](https://dof.gob.mx/nota_detalle_popup.php?codigo=5578808) (lista completa) y [fe de erratas, 04/03/2020](https://sidof.segob.gob.mx/notas/getDoc/5588344) | leída; 2,678 filas (1,183 Pr, 912 A, 535 P, 48 E) |

El diseño aprobado proponía la copia de dataMares (UC San Diego) cotejada con el DOF. Su página bloquea programas
automáticos, así que se usó directamente el DOF, que era la fuente que mandaba.

EncicloVida queda descartada: respondió "en mantenimiento" al consultarla.

- Módulo nuevo `mapasbio/nom059.py`. Busca el nombre aceptado y el publicado. Una coincidencia por
  **sinónimo** de la lista se muestra como "por confirmar". Si solo está listada una subespecie, se dice cuál.
- El estatus se escribe en `01_taxonomia/nom059.csv` y se muestra en la Aprobación 2.
- **Aviso de especie sensible:** si una especie está listada en cualquier categoría, el revisor agrega un
  problema MEDIO hasta que la bitácora tenga la línea aprobada
  `localidades: <especie> se publican (NOM-059: <categoría>)`.
- El aviso no mueve ni oculta puntos. Reducir la precisión publicada se diseña en el paso 3 (mapas web).
- Fuera de México la norma no aplica: el informe lo aclara si el área sale del país.

## Alternativas descartadas

- **Copiar las tablas de CoordinateCleaner o `catalogue-of-centroids`:** más completas, pero el primero es
  GPL-3 y el segundo se basa en parte en él. Este plugin es MIT.
- **Consultar todo por internet:** siempre al día, pero sin red no funciona y dos corridas pueden dar
  resultados distintos.
- **Solo la lista de 2026:** más simple, pero hoy no es la vigente.

## Fuera de alcance

Categorías UICN, tendencias poblacionales, CITES y la Lista Roja. Los dos mapas ya aprobados no se vuelven a
depurar.

## Pruebas

- Sin red real, con `obtener` falso, como las demás.
- Parte 1: un registro de museo en una capital se marca; el mismo punto en iNaturalist y en su copia de GBIF, no.
- Parte 2: figuras de área conocida; una, dos y tres localidades; puntos alineados; un registro oculto.
- Parte 3: *Ambystoma mexicanum* y *Panthera onca* salen P en la lista de 2026; conteo por categoría igual al
  de arriba; cambio de lista por fecha; sinónimo "por confirmar".
