# Correcciones encontradas en la primera corrida real (2026-12-20)

Proyecto de prueba: sapo de caña (*Bufo marinus* → *Rhinella horribilis*) en la península de
Yucatán, con QGIS 3.44.16 LTR en Windows 11 y Git Bash. Cada punto dice qué pasó, dónde está en
el código y si ya se corrigió.

## Ya corregidas

1. **El `.bat` de QGIS borra `PYTHONPATH`** (`etc/ini/python3.bat`: `SET PYTHONPATH=`). El método
   documentado nunca encontraba `mapasbio`. → Lanzador `correr_en_qgis.py` (commit 92fd399).
2. **Rutas con espacios**: con espacios en el `.bat` y en el script, `cmd` quita las comillas.
   → `<QGIS>` en forma corta con `cygpath -m -s` (commit 92fd399).
3. **`venv` del Python de QGIS no arranca** sin las variables del `.bat`. → pytest con
   `pip --target .venv-qgis/Lib/site-packages` (commit 92fd399).
4. **Prueba `test_agregar_silueta_registra_credito`** leía el CSV como texto. (commit 92fd399)

## Corregidas en el código del mapa (segunda ronda, con prueba en QGIS 3.44.16)

5. **Cuadrícula sin coordenadas** (`mapasbio/qgis/mapa.py`, `_cuadricula`): las líneas se dibujan
   pero no salen los grados en el borde.
6. **Leyenda con nombres de archivo** ("anp", "estados", "relieve: Band 1 (Gray) 254.9 / 0")
   (`componer_mapa`): no había forma de dar un nombre a cada capa ni de dejar una fuera de la
   leyenda.
7. **Autor sin institución** (`mapasbio/mapa_textos.py`, `texto_autor`): imprimía
   "Autor – , 2026".
8. **Fuentes de capas que no están en el mapa** (`componer_mapa` → `texto_fuentes`): se citaban
   todas las de `capas.json`, también máscaras como el área de estudio.
9. **Nombres científicos sin cursivas** en el título y la leyenda.
10. **Tamaño de punto fijo** (2.4 mm, `_simbologia`): con más de mil registros se enciman.
    → opción `tamano_punto`.
20. **Coordenadas bajo el mapa encimadas con la línea del SRC**: el pie se movió hacia abajo.

Cómo se corrigieron 5–9: `updateBoundingRect()` tras la cuadrícula, precisión 0 y coordenadas
solo a la izquierda, arriba y abajo (margen izquierdo de 20 mm); cada capa de `opciones["capas"]`
puede ser `{"ruta", "nombre", "leyenda": False}`; "Fuentes" cita solo las capas del mapa y del
mapa de ubicación; `texto_autor` sin guion colgante; HTML (`<i>…</i>`) en título y leyenda, y
cursivas automáticas cuando la categoría es `especie` (opción `cursiva`).

## Corregidas tras la revisión de calidad (tercera ronda)

21. **Copias de registros ocultos** (antes punto 15): `marcar_registros` marca `coord_oculta` en
    toda copia (misma especie, coordenada y fecha) de un registro oculto. En este proyecto eran 28
    copias de GBIF que sobrevivían a la exclusión.
22. **Incertidumbre declarada enorme** sin motivo que la cubriera (hasta 1 400 km): nuevo motivo
    `incertidumbre_alta` (umbral `umbral_incertidumbre_m`, 10 km por omisión).
23. **Duplicados a pocos metros**: opción `decimales_duplicado` (3 ≈ 110 m).
24. **GDAL escribía `.aux.xml` en `00_originales/`**: `iniciar_qgis` pone `GDAL_PAM_ENABLED=NO`.
25. **Párrafo de métodos**: cita las capas de `capas.json`, no repite fechas y dice qué marcas se
    conservaron por decisión de los autores.
26. **`fuentes.md`**: entrada de Copernicus DEM con su atribución obligatoria; la de CONANP dice
    leer versión y licencia en el `anpmx.xml` (CC BY-NC 2.5 MX).
27. **N en la leyenda** (`mostrar_n`, por omisión sí) y coordenadas en grados enteros como
    "92°W" cuando el intervalo es de 1° o más.

## Corregidas en la cuarta ronda (las que estaban pendientes)

11. **Taxonomía sin geografía** → `revisar_en_area` (`mapasbio/taxonomia.py`): compara los registros
    de GBIF del género en el área; si el nombre aceptado tiene menos de la cuarta parte y otra
    especie tiene más, la fila pasa a `REVISAR` con una `nota` de conteos. Probado contra GBIF real:
    Yucatán se marca (*R. marina* 244, *R. horribilis* 919); Queensland, donde *R. marina* está
    introducida, no. `agents/taxonomo.md` pide leer la distribución en el catálogo.
12. **`autoridad` vacía en sinónimos** → se pide la autoría del nombre aceptado a GBIF.
13. **`atipico_geografico`** → distancia al registro más cercano de la misma especie
    (`umbral_atipico_km`, 100 km); las copias exactas no cuentan. Datos reales: 0 de 2367 (antes
    187); un punto falso en el Atlántico sí se marca.
14. **`en_mar` con costa gruesa** → `margen_m` (2 km) y columna `dist_tierra_m`. Datos reales: de 66
    quedan 4, a 5.7 y 13 km mar adentro (mediana de los 66: 317 m).
16. **ANP marinas** → `agents/capas.md` propone recortarlas a tierra para especies terrestres.
17. **Licencia de ANP** → CC BY-NC 2.5 MX, leída del `anpmx.xml` (ver 26).
18. **Caída al cerrar QGIS** → reproducida 3 de 3 veces con una capa viva al cerrar. El lanzador
    `correr_en_qgis.py` sale con `os._exit` tras vaciar la salida: 3 de 3 terminan con código 0 y
    el código de error del script se conserva.
19. **`saveDefaultStyle()` obsoleta** → el plugin no la usaba; `agents/capas.md` recomienda
    `saveNamedStyle(ruta.qml)`, comprobado sin advertencias y cargado solo al abrir la capa.

No quedan pendientes de esta corrida.
