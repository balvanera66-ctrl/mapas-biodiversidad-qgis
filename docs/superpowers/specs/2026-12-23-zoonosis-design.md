# Diseño del paso 5: zoonosis

Fecha: 2026-12-23. Estado: aprobado por el usuario el 2026-12-23.

## Para qué

Mapas de casos de una enfermedad por estado o municipio (coropletas), con la especie que la transmite o la guarda
encima, para **artículos académicos**. Tienen que poder citarse y repetirse igual que los mapas de especies.

Lo que dijo el usuario:
- Uso académico, por ahora.
- El mapa muestra casos **y** la especie transmisora (la opción de "solo casos" queda cubierta: la especie es opcional).
- Los casos salen de dos lados: tablas que le manden (por estado o por municipio) y portales abiertos cuando los haya.
- Forma elegida: un paso opcional más dentro del proyecto de especie (A).

**Sería un fracaso** que el mapa sugiriera que la especie causa los casos de un municipio (es una coincidencia en el
mapa, no una relación medida), que una tasa salida de 1 caso en un municipio de 300 habitantes pareciera un brote, que
una tabla con claves mal unidas pintara casos en el municipio equivocado sin avisar, o que un archivo entregado
permitiera reconocer a un paciente.

**No incluye por ahora:** estadística (correlaciones, regresiones, suavizado bayesiano de tasas, conglomerados), series
de tiempo animadas, leer los PDF del Boletín Epidemiológico semanal, otros países, y publicar la coropleta en el mapa
web del paso 3.

## Formas consideradas

- **A. Paso opcional dentro del proyecto de especie (elegida por el usuario).** Aprobación 9, subagente propio, carpeta
  `08_zoonosis/`. La especie ya está depurada en el mismo proyecto. A cambio, quien solo quiere casos crea un proyecto
  de especie de todos modos.
- **B. Tipo de proyecto aparte.** Más limpio para "solo casos", pero duplica entrevista, capas y composición, y obliga a
  enlazar dos proyectos para el mapa combinado, que es el que el usuario eligió.
- **C. Solo tablas propias, sin portales ni tasas.** Lo más pequeño; deja fuera los portales que pidió y los conteos
  crudos casi nunca sirven en un artículo.

## Qué ve el usuario

```
Zoonosis: enfermedad de Chagas, 2015–2024        (valores de ejemplo)
  Fuente de casos   Anuario de Morbilidad (DGE), por estado
  Unidades          32 estados · 0 sin unir · 4 sin casos
  Medida            tasa anual promedio por 100 mil hab. (población CONAPO)
  Especie encima    Triatoma dimidiata · 1 240 registros depurados
  Avisos            3 estados con menos de 5 casos en total: su tasa es inestable
  Archivos          casos.csv · mapa.png/pdf · metodos.md
```

## Datos

**Casos, tres entradas** (una por corrida; el usuario elige):

1. **Tabla propia** (CSV o Excel). Columnas mínimas: clave INEGI (2 dígitos estado o 5 dígitos estado+municipio),
   año, casos. Opcionales: nombre, sexo, grupo de edad (se suman). Se valida: claves que existen en el catálogo del
   INEGI, años enteros, casos enteros ≥ 0, sin filas repetidas por clave y año. Los nombres no se usan para unir;
   solo para avisar si no coinciden con la clave. Si la tabla trae una fila por paciente (columna de fecha o folio,
   o claves repetidas sin columna de casos), se cuenta por clave y año y se avisa; la tabla original no se copia a
   ningún entregable.
2. **Anuario de Morbilidad de la DGE** (datos abiertos, CSV en ZIP por año, 2015 en adelante; diccionario aparte).
   Casos nuevos por enfermedad, estado y año. Solo nivel estatal. Se baja a `00_originales/casos/` y se cita con la
   fecha de descarga.
3. **Base abierta de dengue de la DGE** (CSV en ZIP, actualizada cada semana, con diccionario). Trae una fila por caso
   con estado y municipio de residencia; se cuenta por clave y año, y la base original se queda en
   `00_originales/casos/`. Por omisión cuentan solo los casos confirmados; el usuario puede pedir también los
   probables, y `metodos.md` dice cuáles se usaron (*verificar en el diccionario los nombres de las columnas y los
   valores de estatus al programar*). Es la única base abierta con municipio que encaja: dengue no es zoonosis en
   sentido estricto, pero lo transmite *Aedes aegypti* (decisión del usuario: entra).

Los envenenamientos por animales ponzoñosos (base SVEIAP) tendrán **su propio paso, aparte de este** (decisión del
usuario). Las bases de influenza/COVID-19 y febriles exantemáticas no entran.

**Límites.** Marco Geoestadístico del INEGI (estados y municipios), la versión que corresponda al periodo de los casos.
Va a `00_originales/capas/` y se registra en `capas.json` como cualquier capa. Claves que la tabla trae y el Marco no
(municipios creados o fusionados después) se listan; nunca se adivinan ni se asignan al municipio vecino.

**Población.** Proyecciones de CONAPO por estado y municipio y año (la serie vigente; *verificar al programar cuál es y
su licencia*). Se usa la población de cada año del periodo.

**Especies.** `limpio.csv` con las correcciones aprobadas, como en los mapas del paso 1. Pueden ir **hasta 5 especies
del proyecto** encima del mismo mapa, cada una con su símbolo (decisión del usuario). Si va una sola y tiene un modelo
aprobado y al día (paso 4), se puede poner su mapa de idoneidad en lugar de los puntos, nunca los dos a la vez; con
varias especies, solo puntos.

## Medidas y clases

- **Tasa anual promedio por 100 mil habitantes:** casos del periodo ÷ suma de la población de cada año × 100 000.
  Es la medida por omisión. *Decisión mía:* es la que se usa en los boletines y los artículos.
- **Casos** (conteo crudo): solo si el usuario lo pide; el mapa lo dice en el título de la leyenda.
- **Clases:** cortes naturales (Jenks) sobre los valores mayores que cero, 5 clases; el cero va en su propia clase
  (blanco) y "sin dato" en gris con rayas. *Decisión mía:* con muchos ceros, los cuantiles repiten cortes. El método y
  los cortes quedan en `metodos.md`. El usuario puede pedir cuantiles o cortes propios.
- **Tasas inestables:** toda unidad con menos de 5 casos en el periodo se avisa en la propuesta y se lista en
  `metodos.md`. No se suaviza ni se esconde (eso es estadística, fuera de este paso). *Umbral: decisión mía, 5,
  frecuente en salud pública.*
- **Rampa de color** de una sola tonalidad, de claro a oscuro, que se lea en blanco y negro. Los puntos de la especie,
  en un color que contraste con la rampa y con borde.

## Decisiones que toma el usuario

En la Aprobación 9, en este orden: enfermedad y código (nombre del Anuario o el de su tabla), fuente de casos,
nivel (estado o municipio; el Anuario solo da estado), periodo, medida (tasa o casos), especies encima (ninguna,
hasta 5 con sus registros, o el modelo si es una sola) y, para tablas propias, de dónde salió y si se puede publicar.

## Resultados

En `08_zoonosis/<enfermedad>_<periodo>/`:
- `casos.csv`: una fila por unidad (clave, nombre, casos, población, tasa, clase, aviso). Es lo que se pinta.
- `mapa/05_mapas/mapa.{qgz,png,pdf}`: con la composición de siempre (`componer_mapa`), en una subcarpeta con forma de
  proyecto, como `mapa_idoneidad/` del paso 4.
- `metodos.md`: fuentes con fecha de descarga, fórmula, clases, unidades sin unir, tasas inestables, licencias, y la
  frase de que la superposición no mide relación entre la especie y los casos.
- Línea en la bitácora con `(APROBADO)` para la propuesta y para el mapa final, como en los pasos anteriores.

## Privacidad y licencias

- A `casos.csv` y a los mapas solo llegan conteos agregados por unidad. Ninguna fila por paciente sale de
  `00_originales/casos/`.
- Los conteos bajos por municipio (1 a 4) se muestran tal cual, como suelen publicarse (decisión del usuario); su tasa
  se avisa como inestable.
- Datos de la DGE: Términos de Libre Uso de Datos Abiertos de la DGE (*verificar el texto al programar*). INEGI:
  Términos de Libre Uso de la Información del INEGI (*verificar*). Tablas propias: el usuario dice la fuente y si se
  puede publicar; sin respuesta, el mapa no se marca como publicable.
- Los registros de la especie siguen las reglas que ya existen (coordenadas ocultas, NOM-059, uso comercial).

## Piezas

- `mapasbio/casos.py` (Python normal): leer y validar tabla propia, bajar y leer el Anuario, catálogo de claves,
  población, tasa, clases, avisos, escribir `casos.csv` y `metodos.md`.
- `mapasbio/qgis/coropleta.py` (QGIS): unir `casos.csv` a los límites, estilo graduado, poner la especie encima, y
  armar la subcarpeta del mapa para `componer_mapa`. Si `componer_mapa` no admite una capa con estilo graduado y su
  leyenda por clases, se le agrega esa opción en vez de duplicar la composición.
- `agents/epidemiologo.md`: el subagente, con los encargos "propuesta", "mapa" y "métodos".
- `SKILL.md`: Aprobación 9 y su lugar en la tabla de fases; `fuentes.md`: fichas de DGE, INEGI y CONAPO.
- `proyecto.py`: `08_zoonosis` en `CARPETAS`.
- `revisor.md`: tema "Zoonosis" (atrasado, sin aprobar, avisos sin mostrar).

## Si algo falla

- Sin internet: con tabla propia y límites ya bajados se sigue; el Anuario y la población no.
- El Anuario cambia de formato entre años: se lee con el diccionario de ese año; si una columna esperada falta, se
  detiene diciendo cuál y en qué año.
- Claves sin unir: se listan y se pregunta si se sigue sin ellas. Nunca se pinta una unidad sin su clave.

## Pruebas

- `casos.py`: tablas de prueba pequeñas con claves malas, repetidas, negativas, nivel mezclado, una fila por paciente;
  tasa y clases contra valores calculados a mano; un ZIP del Anuario recortado como muestra.
- `coropleta.py`: con QGIS, que la unión, las clases, la clase cero, "sin dato" y la especie encima salgan en el
  `.qgz` y en la leyenda.

## Decisiones mías tras la revisión del diseño

- **Unidades que entran:** las que tocan el área del proyecto (`area.poligono` o, si no hay, `area.bbox`). Con el área de
  todo el país, todas. Jenks, avisos y conteos se calculan solo sobre esas unidades. El mapa usa el encuadre y el SRC del
  proyecto, como `mapa_idoneidad/`.
- **Lugar en el flujo:** la Aprobación 9 va después de la 6, como la 7 y la 8. Sin especie encima basta con tener
  aprobadas las capas y el SRC (Aprobación 4): no hace falta taxonomía ni depuración.
- **Periodo de los registros:** por omisión entran todos los registros depurados; la propuesta y `metodos.md` dicen el
  rango de años de los registros junto al de los casos. El usuario puede pedir solo los del periodo de los casos.
- **Marco Geoestadístico:** se pinta el del último año del periodo. Claves de años anteriores que no existen en él se
  listan con su año y se pregunta si se sigue sin ellas; nunca se reparten entre municipios.
- **Población faltante:** si CONAPO no da un año para una unidad, se usa el año disponible más cercano y se avisa. Si no
  hay población municipal en absoluto, solo se ofrece el conteo de casos.
- **"Publicable":** la respuesta sobre la tabla propia queda en la bitácora; el revisor avisa si falta o si dice que no
  se puede publicar. No se bloquea la generación del mapa.

## Lo que queda al constructor

Nombres de funciones y columnas, cómo detectar una tabla por paciente, cómo guardar el catálogo de claves (archivo
en `mapasbio/datos/` o bajado), y el estilo exacto de la rampa dentro de lo dicho arriba.

## Respuestas del usuario (2026-12-23)

1. Varias especies encima, hasta 5.
2. Entra el dengue; los envenenamientos por animales ponzoñosos van en un paso aparte.
3. Los conteos de 1 a 4 casos se muestran tal cual.

## Cambios después de aprobar el diseño

- **Tasa inestable.** El aviso sale solo para unidades con 1 a 4 casos y solo con la medida «tasa».
- **Dengue.** El año sale de la fecha de inicio de síntomas. La base vigente solo trae el año en curso; se acepta una base
  histórica de la DGE con las mismas columnas.
- **Diagnósticos del Anuario.** Se pueden sumar varios (`diagnosticos`).
- **Claves de estados que no están en los límites.** Solo se cuentan en un aviso.
- **openpyxl** va en el extra opcional `zoonosis`.
- **Marco Geoestadístico** por estado: solo los que toca el área.
- **Con modelo encima**, la idoneidad va opaca abajo y la coropleta, en los bordes de las unidades.
- **Casos al día.** La coropleta en QGIS no recalcula la huella de los datos; el `epidemiologo` corre antes
  `casos.atrasado` con el Python normal.
- **Tablas de casos** (propias o base histórica de dengue) solo en `00_originales/casos/`.
- **Tamaño de punto** en la coropleta: el del mapa del proyecto, con tope de 1.2.
