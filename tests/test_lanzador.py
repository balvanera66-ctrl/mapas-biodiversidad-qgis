import subprocess
import sys
from pathlib import Path

LANZADOR = Path(__file__).resolve().parents[1] / "correr_en_qgis.py"


def _correr(tmp_path, *args):
    # desde otra carpeta y sin PYTHONPATH, como lo deja el .bat de QGIS
    entorno = {k: v for k, v in __import__("os").environ.items() if k != "PYTHONPATH"}
    return subprocess.run([sys.executable, str(LANZADOR), *args], cwd=tmp_path, env=entorno,
                          capture_output=True, text=True, timeout=60)


def test_script_encuentra_mapasbio(tmp_path):
    script = tmp_path / "carpeta con espacios" / "s.py"
    script.parent.mkdir()
    script.write_text("import sys, mapasbio\nprint('ok', sys.argv[1:])\n", encoding="utf-8")
    r = _correr(tmp_path, str(script), "x")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ok ['x']"


def test_menos_c_y_menos_m(tmp_path):
    assert _correr(tmp_path, "-c", "import mapasbio").returncode == 0
    r = _correr(tmp_path, "-m", "mapasbio.src")
    assert r.returncode == 0, r.stderr


def test_error_del_script_se_propaga(tmp_path):
    script = tmp_path / "falla.py"
    script.write_text("raise SystemExit(3)\n", encoding="utf-8")
    assert _correr(tmp_path, str(script)).returncode == 3
    assert _correr(tmp_path).returncode != 0
