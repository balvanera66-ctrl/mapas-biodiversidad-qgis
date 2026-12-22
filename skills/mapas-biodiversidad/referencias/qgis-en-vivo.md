# QGIS en vivo: instalación y comprobación del conector

Conector: **QGIS MCP** de Nicolas Karasiak (plugins.qgis.org, ID 4831; código en
https://github.com/nkarasiak/qgis-mcp, plugin GPL-2.0, servidor MIT). `mapasbio` no incluye su
código: se instala aparte. Probado el 2026-12-21 con **QGIS 3.44.16 LTR en Windows 11** y la
**versión 0.16.2** del plugin y del servidor (tienen que ser la misma).

## Instalación (una vez)

1. **uv** (corre el servidor): `winget install --id=astral-sh.uv -e`.
2. **Contraseña** (`QGIS_MCP_TOKEN`), generada sin mostrarla:
   `[Environment]::SetEnvironmentVariable("QGIS_MCP_TOKEN", [guid]::NewGuid().ToString("N"), "User")`.
   Nunca se escribe en el chat, el repositorio ni la bitácora.
3. **QGIS**: cerrar y abrir (para que lea la contraseña); Complementos → Administrar e instalar
   complementos → "QGIS MCP" (0.16.2). Encender el servidor desde su botón de la barra
   (o marcar "Start MCP server automatically when QGIS opens"). **No** pulsar "Apply Config" del
   configurador: reescribe el comando del paso 4 sin el arreglo de Python.
4. **Claude Code**. El servidor 0.16.2 exige **Python 3.12 o más reciente**; con 3.11 no arranca
   ("No solution found… Python>=3.12"). `uv python install 3.12` baja el intérprete, pero dentro de
   `AppData` uv no puede crear el enlace de versión ("Missing expected target directory for Python
   minor version link"), así que se le da la ruta directa:

       claude mcp add -s user qgis -- "<ruta>/uvx.exe" --python "<ruta>/cpython-3.12.16-windows-x86_64-none/python.exe" --from https://github.com/nkarasiak/qgis-mcp/archive/refs/tags/v0.16.2.zip qgis-mcp-server

   Con la ruta completa de `uvx.exe` (con winget: `%LOCALAPPDATA%\Microsoft\WinGet\Packages\astral-sh.uv_…\uvx.exe`):
   la app de Claude lee el PATH solo al arrancar, y si uv se instaló después no encuentra `uvx`.
   En Windows PowerShell 5.1 el `--` se pierde al llamar a `claude`; ahí se escribe
   `claude --% mcp add …`. `claude mcp list` debe decir `qgis … ✔ Connected`. Reiniciar la app de
   Claude para que la conversación cargue las herramientas.

## Herramientas que usa la skill (las demás no se usan: cambian el proyecto sin dejar script)

- `execute_code`: **solo** con la línea que da `mapasbio.qgis.vivo.linea_correr(script)`.
- `ping` y `diagnose`: saber si hay conexión.
- `get_project_info`, `get_layers`, `get_layer_tree`, `list_layouts`, `get_layout_info`: leer.
- `save_project`: guardar antes de comparar con la foto.
- `get_canvas_screenshot` y `render_map`: mostrar el avance antes de las aprobaciones.

Los módulos de `mapasbio` quedan cargados en la sesión de QGIS abierta (`sys.modules`): después de
actualizar el plugin, reinicia QGIS.

## Lo comprobado (2026-12-21)

- `ping` responde `{"pong": true}`. El servidor escucha solo en `127.0.0.1:9876`.
- `execute_code` corre un archivo por su ruta, con espacios, mediante
  `runpy.run_path(r"…", run_name="__main__")`. Dentro del script `qgis.utils.iface` existe y
  `QgsProject.instance()` es el proyecto abierto. Devuelve `stdout`, `stderr` y `elapsed`.
- **Sin la contraseña el servidor rechaza** la llamada: "Authentication failed: missing or invalid
  token".
- **Límite de tiempo**: el cliente espera 60 s por omisión (`timeout` lo cambia), pero el plugin
  **no interrumpe** código que bloquea: un `time.sleep(4)` con `timeout=2` terminó a los 4 s, y
  mientras corre QGIS queda congelado. Por eso lo largo (descargas, satélite, depuración con pandas)
  corre fuera de QGIS y en vivo solo se cargan resultados; un script de vivo debe tardar segundos.
- El configurador del plugin propone su propio comando de `claude mcp add` sin `--python`: no sirve
  en un equipo con Python 3.11 (ver paso 4).
