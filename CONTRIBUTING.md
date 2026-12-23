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

Las que ajustan modelos de distribución necesitan `elapid` (Python 3.11 o más reciente) y se omiten si no está. Para correrlas sin tocar tu Python, usa un entorno aparte (`.venv/` está ignorado por git). En Git Bash:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[test,modelos]"
.venv/Scripts/python -m pytest -q tests/test_maxent.py tests/test_modelo.py
```

`mapasbio` debe poder importarse sin `elapid`: impórtalo dentro de las funciones. Proponer un modelo y revisarlo tampoco lo necesitan. Corre siempre también las pruebas con un Python que no lo tenga.

Las pruebas de casos (zoonosis) que leen Excel necesitan `openpyxl` (extra `zoonosis`) y se omiten si no está. Sus datos, en
`tests/datos/zoonosis/`, son inventados: nunca pongas filas reales de pacientes.

Las pruebas que necesitan PyQGIS están en `tests/qgis/`, marcadas con `qgis`, y se omiten si QGIS no está disponible. El Python de QGIS no trae pytest. No se le instala nada: pytest va en la carpeta `.venv-qgis/Lib/site-packages` del repositorio (ignorada por git), que el lanzador `correr_en_qgis.py` agrega a la ruta de búsqueda. Desde la carpeta del repositorio, en Git Bash:

```bash
Q=$(cygpath -m -s "/c/Program Files/QGIS 3.44.16")   # forma corta, sin espacios
"$Q/bin/python-qgis-ltr.bat" -m pip install --target "$(cygpath -m "$(pwd)")/.venv-qgis/Lib/site-packages" pytest
"$Q/bin/python-qgis-ltr.bat" "$(cygpath -m "$(pwd)")/correr_en_qgis.py" -m pytest tests/qgis -q
```

No uses `PYTHONPATH` (el `.bat` de QGIS lo borra) ni un `venv` creado con el Python de QGIS (su `python.exe` no arranca sin las variables del `.bat`). Las pruebas de satélite necesitan `rasterio` y se corren con el Python normal. Todo esto se comprobó con QGIS 3.44.16: 247 pruebas de QGIS pasan (y 770 con el Python normal, 53 omitidas; con `elapid` no se volvió a medir tras el paso 5). Si repartes las de QGIS en varios procesos, da a cada uno su propia carpeta en `TEMP` y `TMP`: compartiéndola, QGIS a veces no puede guardar `mapa.qgz`.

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

Hoy la resolución usa Catalogue of Life eXtended Release, vía la API de GBIF (`mapasbio/taxonomia.py`).

1. Agrega una función de resolución que devuelva filas con las `COLUMNAS` de `taxonomia.py` y los estados `ACEPTADO`, `SINONIMO`, `REVISAR` o `NO_ENCONTRADO`, aceptando `obtener` inyectable.
2. Regístrala en `fuentes.md` (URL, licencia, cómo citar) y, si es específica de un grupo (arañas, anfibios, plantas), en `agents/taxonomo.md` como catálogo de contraste.
3. Prueba en `tests/test_taxonomia.py` con respuestas falsas: aceptado, sinónimo, nombre con autor y año, no encontrado y error de red.

## Regla de oro

Nada puede borrar datos ni registrar aprobaciones sin el usuario. `00_originales/` nunca se modifica; ningún registro se excluye ni se cambia un nombre sin un "sí" registrado en `bitacora.md` por el coordinador. Los cambios que rompan esta regla no se aceptan.
