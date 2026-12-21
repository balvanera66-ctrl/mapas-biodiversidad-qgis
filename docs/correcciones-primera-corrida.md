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

## Pendientes (no bloquean este mapa)

11. **Taxonomía sin geografía** (`mapasbio/taxonomia.py`, `agents/taxonomo.md`): GBIF Backbone
    resolvió *Bufo marinus* → *Rhinella marina*, pero en México la especie es *R. horribilis*
    (Acevedo-Rincón et al. 2016). El taxónomo debe comparar la distribución del nombre aceptado
    con el área del proyecto cuando el catálogo mencione separaciones recientes, y contar
    registros por nombre en el área (iNaturalist dio 0 para *R. marina* y 1204 para
    *R. horribilis*).
12. **Columna `autoridad` vacía** en `nombres.csv`: GBIF no devolvió el autor en la coincidencia.
13. **`atipico_geografico` supone una distribución compacta** (`mapasbio/depuracion.py`): mide la
    distancia al centro de los registros; marcó 187 registros del suroeste, todos dentro de la
    distribución nativa. Necesita otro criterio (p. ej. distancia al vecino más cercano o
    comparación con un polígono de distribución).
14. **`en_mar` con Natural Earth 1:10m** marca islas y costa (Ciudad del Carmen, Cozumel,
    Ambergris Caye): 66 registros reales. Usar una costa más fina o un margen en metros.
15. (Corregido: ver 21.)
16. **ANP marinas**: la capa federal de CONANP incluye reservas marinas que dominan el mapa de una
    especie terrestre. El agente `capas` debería ofrecer recortar las ANP a tierra.
17. **Licencia de la capa de ANP** (geoportal CONABIO, `anpmx`) por confirmar en su metadato.
18. **Caída al cerrar QGIS** (segmentation fault en `exitQgis`, código 139): pasó al correr las
    pruebas con `-x` y en `scripts/14_anp_terrestres.py`, después de guardar todo. Parece darse
    cuando queda viva una capa de Python al cerrar. El trabajo queda guardado, pero el código de
    salida confunde a los agentes: revisar `cerrar_qgis` (liberar capas antes de `exitQgis`).
19. **Advertencia `saveDefaultStyle()` obsoleta** en QGIS 3.44: usar `saveDefaultStyle(categorías)`
    o `saveNamedStyle` en futuras versiones.
