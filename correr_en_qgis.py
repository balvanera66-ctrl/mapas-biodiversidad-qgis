"""Corre un script de mapasbio (o ``-m modulo``) con el Python de QGIS.

El ``.bat`` de QGIS borra ``PYTHONPATH`` (``etc/ini/python3.bat`` hace ``SET PYTHONPATH=``), así
que el plugin no puede llegar a QGIS por esa variable. Este archivo vive en la raíz del plugin:
agrega esa raíz y ``.venv-qgis/Lib/site-packages`` (pytest y lo que falte) al inicio de
``sys.path`` y luego corre el script. Uso desde Git Bash, en una sola línea:

    "<QGIS>/bin/python-qgis-ltr.bat" "<RAIZ_PLUGIN>/correr_en_qgis.py" "<proyecto>/scripts/NN.py"
    "<QGIS>/bin/python-qgis-ltr.bat" "<RAIZ_PLUGIN>/correr_en_qgis.py" -m pytest tests/qgis -q
    "<QGIS>/bin/python-qgis-ltr.bat" "<RAIZ_PLUGIN>/correr_en_qgis.py" -c "import mapasbio, pandas, yaml"

``<QGIS>`` va en forma corta, sin espacios (``cygpath -m -s "/c/Program Files/QGIS 3.44.16"``).
"""
import runpy
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path[:0] = [str(RAIZ), str(RAIZ / ".venv-qgis" / "Lib" / "site-packages")]

if __name__ == "__main__":
    args = sys.argv[1:]
    if not args or (args[0] in ("-m", "-c") and len(args) < 2):
        sys.exit(__doc__)
    if args[0] == "-c":
        sys.argv = ["-c", *args[2:]]
        exec(compile(args[1], "<string>", "exec"), {"__name__": "__main__"})
    elif args[0] == "-m":
        sys.argv = args[1:]
        runpy.run_module(args[1], run_name="__main__", alter_sys=True)
    else:
        sys.argv = args
        sys.path.insert(0, str(Path(args[0]).resolve().parent))
        runpy.run_path(args[0], run_name="__main__")
