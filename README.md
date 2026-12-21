# mapas-biodiversidad-qgis

Plugin de [Claude Code](https://claude.com/claude-code) para elaborar mapas de biodiversidad con QGIS de principio a fin: desde validar nombres científicos y descargar registros hasta exportar un mapa listo para un artículo, tesis o cartel. Está pensado para biólogos, no para programadores: conversas con Claude y el plugin hace el trabajo mecánico; las decisiones científicas son tuyas.

## Qué hace

Una skill coordinadora (`mapas-biodiversidad`) y seis subagentes (taxónomo, depurador, capas, percepción remota, cartógrafo y revisor) hacen el trabajo en fases:

| Fase | Qué pasa |
|---|---|
| 0. Entrevista | Especies, área, tipo de mapa, destino, SRC, fuentes. Crea la carpeta del proyecto. |
| 1. Taxonomía | Valida los nombres contra GBIF Backbone Taxonomy y detecta sinónimos. |
| 2. Descarga y depuración | Descarga GBIF e iNaturalist/NaturaLista; marca registros dudosos (duplicados, coordenadas vacías o en 0,0, atípicos, en el mar, etc.). |
| 3. Capas y SRC | Elige el sistema de referencia, reproyecta y recorta capas. |
| 4. Satélite (opcional) | Escenas Landsat/Sentinel con poca nubosidad. |
| 5. Mapa | Composición en QGIS; exporta PNG a 300 ppp, PDF y `.qgz`. |
| 6. Revisión | Lista de problemas por gravedad y párrafo de métodos. |

**Seis aprobaciones.** El flujo se detiene seis veces y espera tu "sí": (1) plan del proyecto, (2) nombres dudosos y sinónimos, (3) registros a excluir, (4) capas y SRC, (5) vista previa del mapa, (6) problemas de la revisión que se corrigen. Nada se excluye y ningún nombre se cambia sin tu aprobación, y todo queda en `bitacora.md`. Los datos originales (`00_originales/`) nunca se modifican.

## Requisitos

- QGIS LTR 3.28 o más reciente (Windows 11 es la plataforma principal).
- Python 3.9 o más reciente (3.9 es el mínimo del paquete, porque es el de QGIS 3.28; las pruebas corren en 3.11).
- [Claude Code](https://claude.com/claude-code).
- Conexión a internet para las descargas y la validación taxonómica.

## Instalación

En Claude Code:

```
/plugin marketplace add <usuario>/mapas-biodiversidad-qgis
/plugin install mapas-biodiversidad-qgis@mapas-biodiversidad-qgis
```

(`<usuario>` es la cuenta de GitHub donde se publica el repositorio.)

El código Python vive en el paquete `mapasbio`. Para Python normal, la skill pide permiso antes de instalarlo (`python -m pip install -e "<carpeta del plugin>"`). Ese comando es solo para el Python normal del sistema, nunca para el de QGIS.

### Que QGIS pueda importar `mapasbio`

Las partes que usan QGIS (reproyectar, recortar, marcar puntos en el mar, componer el mapa) se ejecutan con el Python de QGIS. Para que el Python de QGIS encuentre `mapasbio` se usa solo el método `PYTHONPATH` (para correr las pruebas de QGIS, ver CONTRIBUTING.md), en Git Bash (en Windows `PYTHONPATH` separa con `;`):

```bash
PYTHONPATH="<carpeta del plugin>;<carpeta del plugin>/.venv-qgis/Lib/site-packages" "/c/Program Files/QGIS 3.34.0/bin/python-qgis-ltr.bat" "<proyecto>/scripts/05_mapa.py"
```

Dentro de `PYTHONPATH`, `<carpeta del plugin>` va en forma Windows con barras normales (`C:/Users/...`; la obtienes con `cygpath -m "$(pwd)"` desde la carpeta). Si la escribes como `/c/Users/...`, Git Bash no la traduce y QGIS no encuentra `mapasbio`.

Esos scripts también necesitan `pandas` y `PyYAML`, que el Python de QGIS puede no traer. La segunda ruta los toma de un entorno aparte, `.venv-qgis`, creado con el propio Python de QGIS (sin verificar con un QGIS real):

```bash
"/c/Program Files/QGIS 3.34.0/bin/python-qgis-ltr.bat" -m venv --system-site-packages "<carpeta del plugin>/.venv-qgis"
"<carpeta del plugin>/.venv-qgis/Scripts/python" -m pip install pandas pyyaml
```

Si pip quiere instalar o cambiar `numpy` en `.venv-qgis`, no sigas: taparía el `numpy` de QGIS. Nunca instales nada con `pip` dentro del Python de QGIS; todo va en `.venv-qgis/`.

## Ejemplo de uso

Abre Claude Code y escribe:

> Hazme un mapa de distribución de Bufo marinus en la península de Yucatán

Claude te entrevista, crea la carpeta del proyecto y avanza fase por fase pidiéndote aprobación. Aquí verás, por ejemplo, que *Bufo marinus* es sinónimo de *Rhinella marina* y te preguntará si lo cambia. El caso completo está en [`ejemplos/rhinella-marina-yucatan/`](ejemplos/rhinella-marina-yucatan/proyecto.yaml). Para probar el plugin sin instalarlo: `claude --plugin-dir .` desde la carpeta del repositorio.

## Estructura de un proyecto

```
mi-proyecto/
├── proyecto.yaml       configuración (especies, área, SRC, fuentes...)
├── bitacora.md         acciones y aprobaciones, con fecha
├── 00_originales/      datos crudos; nunca se modifican
├── 01_taxonomia/       nombres.csv
├── 02_depuracion/      registros_marcados.csv, limpio.csv, exclusiones.json
├── 03_capas/           raster/, vector/, capas.json
├── 04_satelite/        escenas y productos
├── 05_mapas/           mapa.png, mapa.pdf, mapa.qgz, mapa.json, creditos.csv
├── scripts/            scripts numerados para regenerar el mapa
└── informes/           informes de cada fase y revision.md
```

## Uso de IA en publicaciones

Este plugin usa IA y no lo oculta. El revisor redacta, en el párrafo de métodos, la declaración de uso de IA; si quedan decisiones sin aprobar, usa una frase que lo indica. Ningún paso borra o falsea la procedencia de los archivos: la bitácora y los scripts numerados documentan qué hizo la IA y qué aprobaste tú. Revisa y adapta la declaración a las normas de tu revista o institución.

## Limitaciones conocidas

- Las partes que usan PyQGIS (capas, marca de puntos en el mar, composición del mapa) están escritas y con pruebas, pero aún no se han ejecutado en un QGIS real.
- El motivo `precision_baja` es una aproximación (coordenadas redondeadas a 2 decimales o menos), sin tablas de centroides ni de instituciones.
- Las observaciones obscurecidas o privadas de iNaturalist (p. ej. especies amenazadas) llegan con coordenadas desplazadas al azar dentro de una celda de ~0.2° (unos 20 km), no vacías. Se marcan con el motivo `coord_oculta` y su incertidumbre es la precisión pública; el plugin no puede recuperar la ubicación real.
- Las copias de esas mismas observaciones que llegan por GBIF no se marcan como `coord_oculta` (GBIF no trae ese dato en la misma forma). Si descargas de ambas fuentes, revisa los registros de GBIF cuya columna `institucion` sea iNaturalist y tengan incertidumbre grande.
- `fuera_de_fechas` solo revisa fechas en formato ISO (AAAA-MM-DD); las demás no se verifican.
- Las citas y licencias de `skills/mapas-biodiversidad/referencias/fuentes.md` deben verificarse en cada sitio antes de publicar.

## Hoja de ruta (versión 2)

- QGIS en vivo con QGIS MCP: ajustes sobre el proyecto abierto ("mueve la leyenda"), anotados en la bitácora y en scripts.
- Mapas web interactivos a partir del mismo proyecto.
- Modelos de distribución y análisis estadísticos sobre los datos limpios.
- Zoonosis: casos por municipio o estado y mapas de coropletas.

## Contribuir

Ver [CONTRIBUTING.md](CONTRIBUTING.md).

## Licencia

MIT. Autor: Genaro Balvanera Archundia.
