# Cómo contribuir

Gracias por ayudar. Este documento explica cómo preparar el entorno, correr las pruebas y agregar fuentes de datos o autoridades taxonómicas.

## Preparar el entorno

```bash
python -m pip install -e ".[test]"
```

## Correr las pruebas

```bash
python -m pytest -q
```

Las pruebas que necesitan PyQGIS están marcadas con `qgis` y se omiten si QGIS no está disponible. El Python de QGIS no trae pytest y puede no traer pandas ni PyYAML, que los módulos de `mapasbio.qgis` necesitan (`marcar_en_mar` importa pandas; `mapa.py` lee `proyecto.yaml` con PyYAML). No se le instala nada con `pip`; en su lugar se crea un entorno virtual aparte, solo como lugar donde guardar pytest y compañía, y su `site-packages` se agrega al `PYTHONPATH` (el mismo que usan los scripts del plugin; sin verificar todavía con un QGIS real):

```bash
"<QGIS>/bin/python-qgis-ltr.bat" -m venv --system-site-packages .venv-qgis
.venv-qgis/Scripts/python -m pip install pytest pandas pyyaml requests
```

Las pruebas se corren con el `.bat`, que prepara el entorno de QGIS (DLL y variables); no uses `.venv-qgis/Scripts/python` directamente. En Windows `PYTHONPATH` separa con `;`:

```bash
PYTHONPATH="<carpeta del repositorio>;<carpeta del repositorio>/.venv-qgis/Lib/site-packages" "<QGIS>/bin/python-qgis-ltr.bat" -m pytest -m qgis -q
```

`<carpeta del repositorio>` va en forma Windows (`C:/Users/...`, de `cygpath -m "$(pwd)"`), nunca `/c/Users/...`: Git Bash no traduce esas rutas dentro de un `PYTHONPATH` separado con `;`.

Esto nunca modifica el intérprete propio de QGIS; todo se instala en `.venv-qgis/`.

## Convenciones

- Español en textos, mensajes de error, informes y nombres.
- Archivos en UTF-8 (`encoding="utf-8"` explícito al leer y escribir).
- Todo módulo de `mapasbio` empieza con `from __future__ import annotations` y debe importar en Python 3.9 (el de QGIS 3.28).
- Las pruebas no usan red real: inyecta un `obtener` falso (ver `tests/test_ejemplo.py`).
- TDD: primero la prueba que falla, después el código mínimo.

## Agregar una fuente de datos

1. En `mapasbio/descarga.py`, escribe una función `descargar_<fuente>(nombre_aceptado, bbox, obtener=requests.get)` que devuelva un `DataFrame` con las `COLUMNAS` (`id_registro`, `especie`, `lat`, `lon`, `fecha`, `fuente`, `institucion`, `incertidumbre_m`) más la columna booleana `coord_oculta` (True si la fuente publicó coordenadas desplazadas a propósito; usa `_tabla`). Usa `_pedir` para que los errores de red den un mensaje claro y no se escriba nada a medias.
2. Agrega la fuente en `skills/mapas-biodiversidad/referencias/fuentes.md`: URL, licencia (o "verificar la licencia vigente en el sitio" si no estás seguro) y cómo citar.
3. Escribe una prueba en `tests/test_descarga.py` con un `obtener` falso que devuelva JSON con la forma real de la API, y comprueba columnas, paginación y el error de red.
4. Menciónala en `agents/depurador.md` y en la entrevista de `SKILL.md` si el usuario debe poder elegirla.

## Agregar una autoridad taxonómica

Hoy la resolución usa GBIF Backbone Taxonomy (`mapasbio/taxonomia.py`).

1. Agrega una función de resolución que devuelva filas con las `COLUMNAS` de `taxonomia.py` y los estados `ACEPTADO`, `SINONIMO`, `REVISAR` o `NO_ENCONTRADO`, aceptando `obtener` inyectable.
2. Regístrala en `fuentes.md` (URL, licencia, cómo citar) y, si es específica de un grupo (arañas, anfibios, plantas), en `agents/taxonomo.md` como catálogo de contraste.
3. Prueba en `tests/test_taxonomia.py` con respuestas falsas: aceptado, sinónimo, nombre con autor y año, no encontrado y error de red.

## Regla de oro

Nada puede borrar datos ni registrar aprobaciones sin el usuario. `00_originales/` nunca se modifica; ningún registro se excluye ni se cambia un nombre sin un "sí" registrado en `bitacora.md` por el coordinador. Los cambios que rompan esta regla no se aceptan.
