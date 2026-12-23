# Diseño del paso 4: modelos de distribución

Fecha: 2026-12-23. Estado: aprobado por el usuario el 2026-12-23.

Lo que cambió después está marcado en el texto o en la última sección, «Cambios después de aprobar el diseño».

## Para qué

Estimar dónde hay condiciones adecuadas para una especie a partir de sus registros y del clima. El usuario lo quiere
para dos cosas, que salen del mismo modelo:

- **Artículo:** mapa de idoneidad, validación y métodos que un revisor de revista pueda seguir.
- **Muestreo:** zonas con buenas condiciones donde casi nadie ha buscado.

**Sería un fracaso** que el mapa mostrara dónde hay observadores en vez de dónde puede vivir la especie, que alguien
leyera la idoneidad como presencia confirmada, o que el programa entregara un modelo malo sin decirlo.

**No incluye por ahora:** clima futuro, especies invasoras proyectadas a otra región, varios algoritmos combinados,
abundancia, vegetación o uso de suelo como variables, y la publicación del modelo en el mapa web.

## Formas consideradas

- **A. Maxent en Python con `elapid` (elegida por el usuario).** Método conocido para registros sin ausencias; licencia
  MIT; se integra con el proyecto. A cambio pide Python 3.11 o más reciente.
- **B. Combinar varios modelos.** Puede acertar algo más, pero es más difícil de explicar y de usar bien.
- **C. Paquetes de R.** Muy usados, pero obligan a instalar R y a mantener dos lenguajes.

## Qué ve el usuario

```
Modelo de Paraphidippus aurantius          (valores de ejemplo)
  Registros usados     4 770 de 5 206 → 2 440 cuadros de 1 km
  Comparado contra     arañas registradas en GBIF
  Variables            6 de 15
  Validación           5 zonas separadas · AUC 0.00 · Boyce 0.00 · omisión 00 %
  Veredicto            útil / débil / no usar, y por qué
  Archivos             idoneidad.tif · confianza.tif · zonas_muestreo.csv · metodos.md
```

## Datos

**Registros.** `limpio.csv` con las correcciones aprobadas. No entran los de coordenada oculta (están desplazados) ni
los de incertidumbre mayor de 1 km. Los que no dicen su incertidumbre sí entran y se cuentan en los métodos. Queda uno
por cuadro de 1 km. Con los datos de hoy:

| | Registros | > 1 km | Sin incertidumbre | Cuadros |
|---|---|---|---|---|
| *Paraphidippus aurantius* | 5 206 | 436 | 1 361 | 2 440 |
| *Rhinella horribilis* | 1 282 | 126 | 325 | 680 |

**Clima.** [CHELSA-bioclim 2.1](https://www.chelsa-climate.org/datasets/chelsa_bioclim), 1981–2010, ~1 km, CC0. Se baja
solo el recorte del área: una variable para todo México tardó 2.6 s. Va a `00_originales/capas/chelsa/` y se registra en
`capas.json`.
- [WorldClim](https://www.worldclim.org/about.html) no permite uso comercial sin permiso, así que no se usa. Se corrige
  también su ficha en `fuentes.md`, que hoy dice "verificar".
- Se ofrecen 15 de las 19 variables. Quedan fuera bio8, bio9, bio18 y bio19, que mezclan temperatura y lluvia de
  trimestres distintos y pueden dar saltos bruscos en el mapa. *Decisión mía; se cita la fuente al programar.*
- La altitud no entra: en gran parte repite la temperatura, y es el clima lo que se puede interpretar.
- CHELSA también da valores sobre el mar: el área se recorta con una capa de tierra firme del proyecto (límites de INEGI
  o Natural Earth). Sin esa capa no se modela.
- El clima es de 1981–2010 y muchos registros son más recientes. Se dice en los métodos.

**Esfuerzo de observación.** Es la corrección principal. Se compara la especie contra los lugares donde se ha registrado
**su grupo**, no contra todo el territorio: si nadie reporta arácnidos en una sierra, que falte la especie ahí no
dice nada.
- Los lugares salen del servicio de mapas de GBIF, que da conteos por celda sin bajar registros. Comprobado con
  Catalogue of Life: 8 mosaicos y 641 KB para México y alrededores con resolución de ~2.4 km; se usará la más fina.
- El programa propone el grupo más cercano en el que la especie sea 5 % o menos de los registros. *Paraphidippus* es
  5.7 % de los saltícidos del área y 1.3 % de las arañas, contados todos en GBIF y en el mismo rectángulo: propone arañas
  (*corregido al programar: el primer cálculo mezclaba los registros del proyecto con los de GBIF y daba arácnidos*). Con
  un grupo que ella misma domina, la corrección borraría la señal. Si ningún grupo cumple, lo dice y el usuario elige.
- Se busca de género a clase, no más arriba: por encima de la clase se mezclan observadores distintos y el grupo ya no
  mide el esfuerzo. En la península, *Rhinella horribilis* es 6.7 % de los anfibios y el siguiente grupo (Tetrapoda) ya era
  casi todo aves. Si nada cumple hasta la clase, se propone la clase sin darla por buena y el usuario elige.
- Límite: el servicio incluye registros con coordenada oculta o imprecisa del grupo.

## Decisiones que toma el usuario

Antes de modelar, en una sola tabla con la propuesta y el porqué. Nada corre sin su sí en la bitácora:

1. **Especie.** Un modelo por especie; nunca varias juntas.
2. **Área.** Por omisión la del proyecto (`area.poligono`, o `area.bbox` si no hay). Pregunta: "¿La especie pudo llegar a
   toda esta área?" y "¿vive también fuera de ella?". Si vive fuera, el modelo solo vale dentro del área y así se
   titula. Es el caso de *Rhinella* en la península.
3. **Variables.** El programa ordena las 15 y quita las que se repiten entre sí (correlación mayor de 0.7 en valor
   absoluto). El usuario puede dar prioridad a las que importan para la biología de la especie.
4. **Grupo de comparación.**

La línea aprobada guarda las cuatro decisiones y un resumen de los datos. Si cambian, se vuelve a preguntar.

## Modelo y validación

- Maxent de `elapid`, salida cloglog, semilla fija. Hasta 10 000 puntos de comparación, uno por cuadro, tomados de
  cuadros con registros del grupo. Los puntos y los cuadros de la especie usan la misma cuadrícula.
- **Suavizado (agregado al planear):** en Windows, `elapid` 1.0.4 no aplica la regularización de Maxent, sino un valor
  único que casi no cambia con el ajuste. El programa aplica la de Maxent, con un peso por función, como el paquete
  `maxnet` de R. Así el resultado no depende de la computadora.
- **Validación por zonas:** los registros se parten en 5 zonas geográficas; se entrena con 4 y se prueba en la que falta.
  Partir al azar haría parecer mejor el modelo, porque los puntos vecinos se parecen
  ([Roberts et al. 2017](https://www.biometrie.uni-freiburg.de/mitarbeiter/dormann/roberts-et-al-2017-ecography.pdf)).
- Se prueban 9 ajustes (3 niveles de complejidad × 3 de suavizado) y se elige el de mejor Boyce promedio en las zonas de
  prueba; si empatan (diferencia menor que un error estándar), el más sencillo. Como el mismo reparto elige y
  evalúa, el resultado es algo optimista: se dice en los métodos.
- **Medidas:** AUC contra los puntos de comparación, índice de Boyce continuo
  ([Hirzel et al. 2006](https://ui.adsabs.harvard.edu/abs/2006EcMod.199..142H/abstract)) y omisión: qué parte de los
  registros de prueba queda fuera al usar como corte el 10 % más bajo del entrenamiento. Se dan promedio y rango entre
  zonas.
- **Veredicto**, con cortes fijados de antemano. *Los cortes son decisión mía, prudentes y sin norma oficial:*

| Veredicto | Condición | Qué pasa |
|---|---|---|
| No se modela | Menos de 20 cuadros con registros, o menos de 3 zonas que se puedan evaluar | Se detiene y ofrece el mapa de registros |
| No usar | AUC < 0.6 o Boyce ≤ 0 | Entrega solo el informe, sin mapas |
| Débil | De 20 a 49 cuadros, AUC < 0.7, Boyce < 0.5 u omisión > 25 % | Entrega todo con el aviso en el título |
| Útil | Lo demás | Entrega todo |

Una especie generalista, que vive en casi todos los climas del área, puede quedar en "no usar" sin que haya error: el
clima no la distingue. El informe da las dos explicaciones posibles y no elige una.

## Resultados

En `07_modelos/<especie>/`:

- `idoneidad.tif`: de 0 a 1. **No es probabilidad de presencia**; la leyenda dice "Idoneidad climática relativa".
- `confianza.tif`, con tres clases: confiable, cambia mucho entre zonas de validación, y clima fuera de lo observado (el
  grupo no se ha registrado en esas condiciones, así que el modelo adivina).
- `zonas_muestreo.tif` y `.csv`: idoneidad por encima del corte, zona confiable y ningún registro del grupo en el cuadro
  ni en sus 8 vecinos (*corregido al probar con datos reales: el píxel de GBIF, de ~0.6 km, no coincide con el cuadro
  del clima; 82 % de los registros cae en su celda exacta y 96 % en ella o en una vecina. Sin contar los vecinos, 637 de
  los 2 440 cuadros de la especie salían en zonas «sin registros»; con ellos, 135, y se pierde 7 % de la superficie*).
  La tabla agrupa por cuadros de ~10 km y los ordena por superficie e idoneidad. No considera caminos, permisos,
  propiedad ni seguridad: lo dice la propia tabla.
- `variables.csv` y gráficas de respuesta: cuánto pesa cada variable y en qué sentido.
- `metodos.md`: párrafo de métodos y tabla con los apartados de
  [ODMAP](https://doi.org/10.1111/ecog.04960). Lo que solo sabe el autor queda como "por completar", nunca inventado.
- `modelo.json`: decisiones, ajustes, medidas, versiones y huella de los datos, para poder repetirlo.
- **Mapas para el artículo:** uno de idoneidad y otro de muestreo, hechos con `componer_mapa` y las mismas opciones de
  estilo, sobre fondo blanco. Cada uno vive en su carpeta, así que **no toca el mapa de registros ya aprobado**. Se agrega a `componer_mapa` la
  opción de no dibujar los puntos, y así salen por omisión.

El usuario ve el informe y los mapas, y los aprueba antes de usarlos.

## Privacidad y licencias

- `zonas_muestreo` y la idoneidad pueden guiar a quien colecta. Si la especie está en la NOM-059, o el usuario dice que se
  vende o se colecta, el plugin lo advierte y pregunta antes de generar los mapas para publicar.
- El modelo no entra en la versión pública del mapa web; la regla actual ya lo excluye.
- A GBIF solo se le envían el nombre del grupo o de la especie y los mosaicos del área. Nunca las coordenadas.
- Para uso comercial se aplica la misma revisión de licencias del mapa web (`sin_permiso_comercial`), sobre los registros
  que usa el modelo. No es una opinión legal.

## Piezas

- `mapasbio/clima.py`: baja y registra los recortes de CHELSA.
- `mapasbio/esfuerzo.py`: propone el grupo y arma la cuadrícula de esfuerzo.
- `mapasbio/modelo.py`: preparar datos, entrenar, validar y escribir resultados. No usa QGIS.
- `mapasbio/qgis/mapa.py`: opción sin puntos. `mapasbio/revision.py`: avisa si el modelo quedó atrasado respecto a los
  datos (MEDIA) o si hay modelo sin decisiones aprobadas (ALTA), y suma el modelo a los métodos.
- `agents/modelador.md`: subagente nuevo. `SKILL.md`: fase opcional y Aprobación 8, después de la 6.
- `elapid` es una dependencia **opcional**: `pip install mapasbio[modelos]`. El resto sigue funcionando con Python 3.9. Sin
  `elapid` o con un Python anterior a 3.11, el programa explica qué falta. Se instala en el Python normal, solo con
  permiso, nunca en el de QGIS.

## Si algo falla

- Sin internet o con un servicio caído: se detiene sin dejar archivos a medias y se puede reanudar.
- Un mosaico vacío (GBIF contesta 204) significa cero registros; cualquier otro error detiene el cálculo, para no
  confundir "no se pudo leer" con "nadie ha buscado".
- Registros en cuadros fuera de la tierra firme: se descartan, se cuentan y se informan.

## Pruebas

- **Especie virtual:** con una distribución conocida y observadores concentrados en ciudades, el modelo corregido debe
  parecerse más a la verdad que el mismo sin corregir. Es la prueba principal.
- Una especie sin relación con el clima no debe salir "útil".
- Mismos datos y semilla, mismo resultado; 19 cuadros no se modelan y 20 sí.
- Los ocultos y los imprecisos no entran. Ningún registro de prueba cae en su zona de entrenamiento.
- Boyce y omisión contra casos calculados a mano; mosaicos vacíos, con error y en el borde.
- Sin decisiones aprobadas, o si cambian los datos, no corre.
- De principio a fin con las dos especies, sobre copias, sin tocar `mapas/`. Meta: menos de 10 minutos por especie.

## Cambios después de aprobar el diseño

**Al programar y probar con datos reales**

- **Secreto del proyecto.** La línea aprobada lleva un código que resume los datos. Como la línea se comparte, sin más cuidado
  quien conociera casi todos los registros encontraría el que falta probando celdas. El código mezcla un secreto al azar,
  `02_depuracion/secreto_modelos.txt`, que no se enseña ni se entrega.
- **Cuándo no se modela.** Además de los 20 cuadros, hacen falta al menos 3 zonas que se puedan evaluar: con 5 cuadros de la
  especie y 30 celdas de comparación cada una. Con menos, sus medidas cambian demasiado por azar. Una zona que no se evalúa
  sí sirve para entrenar a las demás, y `metodos.md` lo dice.
- **Corte a 2 decimales** (mínimo 0.01). Con todos sus decimales sería el valor de un solo cuadro, el de un registro.
- **`cuadros_propios_en_zonas`.** `modelo.json` y `metodos.md` dicen cuántos cuadros con registros de la especie caen en zonas para
  muestrear. No se quitan del mapa, porque el hueco los señalaría.
- **Polígonos solo en GeoPackage**, tanto el del área como el de tierra firme: fuera de QGIS no hay con qué leer otros formatos.
- **Mapas fuera del modo en vivo y con fondo blanco.** Son dos proyectos de QGIS aparte, y en vivo solo se trabaja en
  `mapa.qgz`. Van sin mar ni países, para que se lean los colores.
- **Especie sin registros en GBIF.** Si GBIF no tiene ninguno en el área, ningún grupo cumple y elige el usuario.

**En la revisión final**

- **Lo que permite deducir el modelo.** Los archivos no llevan escritas coordenadas ni identificadores, pero con `idoneidad.tif`, `zonas_muestreo.csv`, su
  copia dentro de `mapa_idoneidad/` y `modelo.json`, quien ya tenga casi todos los registros puede repetir el ajuste con cada
  candidato y deducir el cuadro de ~1 km del que falta (en la prueba, 8 de 8). Es propio de cualquier modelo que se publica con
  un método repetible: redondear no lo evita, y esconder la semilla quitaría la repetibilidad sin proteger a los grupos con
  menos de 10 000 celdas. No se cambia el cálculo: se dice, y antes de proponer se pregunta si hay registros sin publicar o
  reservados. Si los hay, el modelo se hace solo con los públicos, en una copia del proyecto, o se usan todos y la carpeta no se
  entrega. Con los mapas en PNG y PDF no se midió.
- **Rehacer un modelo al día.** `proponer` se detiene, sin bajar ni escribir nada, salvo con `rehacer=True` y el sí del usuario.
- **`metodos.md` editado.** Si al repetir el ajuste no se puede demostrar que sigue como se generó, se conserva como
  `metodos_anterior.md` (`_2`, `_3`…). El archivo describe además los 9 ajustes, cómo se hicieron las zonas y cómo se extrapola.
- **Aprobación final.** Tiene su propia línea, `modelo aprobado: <especie> (datos <código>)`, con el código de la propuesta. El
  revisor avisa (MEDIA) si el modelo es útil o débil y falta. Los mapas no la exigen: se ven para poder darla.
- `modelo.json` guarda las medidas con 3 decimales y sin los conteos por zona, y el `proyecto.yaml` de cada mapa solo lleva lo que
  el mapa usa.
