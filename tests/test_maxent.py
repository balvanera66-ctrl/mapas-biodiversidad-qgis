"""Maxent: ajuste, validación por zonas y veredicto. Lo que ajusta de verdad pide elapid y si no está se omite."""
from __future__ import annotations

import builtins
import json
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from mapasbio import maxent


# --- medidas ---

def test_importar_no_carga_elapid():
    codigo = "import sys, mapasbio.maxent; print({'elapid', 'sklearn', 'scipy'} & set(sys.modules))"
    salida = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, check=True)
    assert salida.stdout.strip() == "set()"


def test_boyce_a_mano():
    fondo = np.linspace(0, 1, 1001)
    muchas_arriba = np.sqrt(np.linspace(0, 1, 501))  # densidad proporcional a la predicción
    assert maxent.boyce(fondo, muchas_arriba) > 0.9
    assert maxent.boyce(fondo, 1 - muchas_arriba) < -0.9
    assert maxent.boyce(fondo, fondo) == 0.0  # misma proporción en todas las ventanas
    assert maxent.boyce(np.full(50, 0.3), np.full(9, 0.3)) == 0.0


def test_boyce_ventana_por_ventana():
    """Contra la definición, ventana por ventana, con huecos en el fondo y presencias donde no hay fondo."""
    rng = np.random.default_rng(3)
    fondo = np.r_[rng.uniform(0, 0.3, 40), rng.uniform(0.55, 0.8, 40)]
    presencias = np.r_[rng.uniform(0.2, 0.8, 30), 0.95, 0.97]
    minimo, maximo = min(fondo.min(), presencias.min()), max(fondo.max(), presencias.max())
    ancho = (maximo - minimo) / 10
    f, x = [], []
    for i in range(101):
        a = minimo + i * (maximo - minimo - ancho) / 100
        b = a + ancho if i < 100 else maximo
        p = sum(a <= v <= b for v in presencias) / len(presencias)
        e = sum(a <= v <= b for v in fondo) / len(fondo)
        if p or e:
            f.append(round(p / e, 10) if e else np.inf)
            x.append(a)
    quedan = [i for i in range(len(f)) if i == len(f) - 1 or f[i] != f[i + 1]]
    esperado = np.corrcoef(pd.Series([f[i] for i in quedan]).rank(), pd.Series([x[i] for i in quedan]).rank())[0, 1]
    assert np.inf in f and len(f) < 101  # el caso sí ejercita los dos huecos
    assert maxent.boyce(fondo, presencias) == pytest.approx(esperado, abs=1e-12)


def test_auc_a_mano():
    # pares ganados: .9 gana a los 2; .5 empata con uno y gana al otro → (2 + 1.5) / 4
    assert maxent._auc([0.1, 0.5], [0.5, 0.9]) == pytest.approx(3.5 / 4)


def test_omision():
    corte = maxent.corte_10(np.arange(1, 101)[::-1])
    assert (np.arange(1, 101) < corte).sum() == 10
    assert maxent.omision([0.1, 0.5, 0.9], 0.4) == pytest.approx(1 / 3)
    assert maxent.omision([0.4], 0.4) == 0.0


def test_quitar_repetidas():
    rng = np.random.default_rng(1)
    a, c = rng.normal(size=500), rng.normal(size=500)
    X = pd.DataFrame({"c": c, "b": 2 * a, "a": a, "d": -0.9 * a + np.sqrt(1 - 0.81) * rng.normal(size=500)})
    assert maxent.quitar_repetidas(X, ["a", "b", "c"]) == ["a", "c"]
    assert maxent.quitar_repetidas(X, ["b", "a", "c"]) == ["b", "c"]
    assert maxent.quitar_repetidas(X, ["a", "d", "c"]) == ["a", "c"]
    assert maxent.quitar_repetidas(X, ["a", "d"], limite=0.99) == ["a", "d"]


def test_fuera_de_lo_observado():
    fondo = pd.DataFrame({"a": [0, 1], "b": [10, 20]})
    X = pd.DataFrame({"b": [10, 20, 21, 15, 15], "a": [0, 1, 0.5, -0.1, np.nan]})  # otro orden de columnas
    assert maxent.fuera_de_lo_observado(X, fondo).tolist() == [False, False, True, True, True]


# --- zonas ---

GRUPOS = np.array([[-100, 20], [-98, 20], [-100, 23], [-98, 23]], float)


def puntos(por_grupo=15, grupos=GRUPOS):
    rng = np.random.default_rng(1)
    return (np.repeat(grupos, por_grupo, axis=0) + rng.normal(0, 0.05, (len(grupos) * por_grupo, 2))).T


def test_zonas_chicas_se_unen():
    pytest.importorskip("scipy")
    lon, lat = puntos()
    lon, lat = np.r_[lon, -90, -90.1], np.r_[lat, 21, 21]
    zona, centros = maxent.zonas(lon, lat)
    assert len(zona) == 62 and len(centros) == 4
    assert sorted(np.bincount(zona)) == [15, 15, 15, 17]
    assert (maxent.asignar(lon, lat, centros) == zona).all()  # presencias y fondo se reparten igual
    otra, _ = maxent.zonas(lon, lat)
    assert (otra == zona).all()


def test_asignar_corrige_la_longitud():
    # a 60° de latitud un grado de longitud mide la mitad: 1.5° al oeste está más cerca que 1° al norte
    assert maxent.asignar([0], [60], [[1.5, 60], [0, 61], [0, 59]]).tolist() == [0]


def test_una_sola_zona():
    pytest.importorskip("scipy")
    with pytest.raises(ValueError, match="no se puede validar por zonas"):
        maxent.zonas(np.full(30, -100.0), np.full(30, 20.0))
    with pytest.raises(ValueError, match="no se puede validar por zonas"):
        maxent.zonas(*puntos(6, GRUPOS[:2]), n=2)
    X, y, zona = tabla()
    with pytest.raises(ValueError, match="no se puede validar por zonas"):
        maxent.validar(X, y, np.minimum(zona, 1))


# --- validación con un modelo falso: corre sin elapid ---

def tabla(presencias=10, fondo=40, zonas=4):
    """`id` dice de qué fila es cada dato y `a` separa presencias de fondo."""
    zona = np.r_[np.repeat(range(zonas), presencias), np.repeat(range(zonas), fondo)]
    y = np.r_[np.ones(zonas * presencias, int), np.zeros(zonas * fondo, int)]
    a = np.random.default_rng(1).uniform(size=len(y)) + y
    return pd.DataFrame({"id": np.arange(len(y)), "a": a}), y, zona


def espiar(monkeypatch, predecir=lambda funciones, suavizado, X: X["a"].to_numpy()):
    ajustes = []

    class Falso:
        def __init__(self, funciones, suavizado, semilla=1):
            self.config = funciones, suavizado

        def fit(self, X, y):
            self.X, self.y = X, y
            ajustes.append(self)
            return self

        def predict(self, X):
            return predecir(*self.config, X)

    monkeypatch.setattr(maxent, "nuevo", Falso)
    return ajustes


def test_prueba_fuera_del_entrenamiento(monkeypatch):
    ajustes = espiar(monkeypatch)
    X, y, zona = tabla()
    X.index = np.zeros(len(X), int)  # el índice de quien llama no debe importar
    r = maxent.validar(X, y, zona)
    assert len(ajustes) == 9 * 4
    for i, m in enumerate(ajustes):
        filas = m.X["id"].to_numpy(int)
        assert sorted(filas) == np.flatnonzero(zona != i % 4).tolist()
        assert (m.y == y[filas]).all()
    assert [m.config[0] for m in r["modelos_por_zona"]] == [["linear"]] * 4
    assert r["auc"]["promedio"] == 1.0


def test_empate_elige_el_mas_sencillo(monkeypatch):
    espiar(monkeypatch)  # los nueve ajustes predicen lo mismo
    r = maxent.validar(*tabla())
    assert r["elegido"] == {"funciones": ["linear"], "suavizado": 4.0}


def test_elige_el_mejor_boyce(monkeypatch):
    # al revés salvo con cuadráticas: solo esas dan un Boyce alto; de las tres, la más suavizada
    espiar(monkeypatch, lambda f, s, X: X["a"].to_numpy() * (1 if len(f) == 2 else -1))
    r = maxent.validar(*tabla())
    assert r["elegido"] == {"funciones": ["linear", "quadratic"], "suavizado": 4.0}
    assert r["boyce"]["promedio"] == max(a["boyce"]["promedio"] for a in r["ajustes"]) > 0
    assert [m.config for m in r["modelos_por_zona"]] == [(["linear", "quadratic"], 4.0)] * 4


def test_un_error_estandar(monkeypatch):
    """Dentro de un error estándar gana el sencillo; por poco que se pase, no."""
    espiar(monkeypatch)
    error = np.std([0.4, 0.6, 0.8, 1.0], ddof=1) / 2
    for lineal, esperado in ((0.7 - error + 0.001, ["linear"]), (0.7 - error - 0.001, ["linear", "quadratic"])):
        por_ajuste = [[-1.0] * 4 for _ in range(9)]
        por_ajuste[2] = [lineal] * 4  # lineal con suavizado 4
        por_ajuste[5] = [0.4, 0.6, 0.8, 1.0]  # cuadrática con suavizado 4
        valores = iter(np.ravel(por_ajuste))
        monkeypatch.setattr(maxent, "boyce", lambda fondo, presencias: next(valores))
        assert maxent.validar(*tabla())["elegido"] == {"funciones": esperado, "suavizado": 4.0}


def test_zona_con_fondo_escaso(monkeypatch):
    """Sin fondo suficiente la zona no da medidas, pero se dice y sus datos sí entrenan a las demás."""
    ajustes = espiar(monkeypatch)
    X, y, zona = tabla()
    quedan = (y == 1) | (zona != 0) | (np.cumsum((y == 0) & (zona == 0)) <= 3)
    r = maxent.validar(X[quedan], y[quedan], zona[quedan])
    assert r["zonas"][0] == {"zona": 0, "presencias": 10, "fondo": 3, "evaluada": False}
    assert [z["evaluada"] for z in r["zonas"]] == [False, True, True, True]
    assert len(r["modelos_por_zona"]) == 3
    assert all(set(range(10)) <= set(m.X["id"]) for m in ajustes)


def test_validar_se_guarda_en_json(monkeypatch):
    espiar(monkeypatch)
    r = maxent.validar(*tabla())
    r.pop("modelos_por_zona")
    assert json.loads(json.dumps(r, allow_nan=False)) == r
    assert set(r["auc"]) == {"promedio", "min", "max"}
    json.dumps(maxent.veredicto(60, r), allow_nan=False)


@pytest.mark.parametrize("malo", [np.nan, np.inf])
def test_sin_dato(monkeypatch, malo):
    espiar(monkeypatch)
    X, y, zona = tabla()
    X.loc[3, "a"] = malo
    with pytest.raises(ValueError, match="sin dato en las variables: a"):
        maxent.validar(X, y, zona)


# --- veredicto ---

def medidas(auc=0.7, boyce=0.5, omision=0.25):
    return {k: {"promedio": v, "min": v, "max": v} for k, v in (("auc", auc), ("boyce", boyce), ("omision", omision))}


@pytest.mark.parametrize("cuadros, m, esperado", [
    (19, medidas(), "no se modela"), (19, {}, "no se modela"), (20, medidas(), "débil"), (49, medidas(), "débil"),
    (50, medidas(), "útil"), (50, medidas(auc=0.69), "débil"), (50, medidas(boyce=0.49), "débil"),
    (50, medidas(omision=0.26), "débil"), (50, medidas(auc=0.6), "débil"), (50, medidas(auc=0.59), "no usar"),
    (50, medidas(boyce=0), "no usar"), (20, medidas(boyce=-0.2), "no usar"), (50, medidas(auc=np.nan), "no usar"),
    (50, medidas(omision=np.nan), "débil")])
def test_veredicto(cuadros, m, esperado):
    cual, motivos = maxent.veredicto(cuadros, m)
    assert cual == esperado
    assert bool(motivos) == (cual != "útil")


def test_motivos_no_se_contradicen():
    """El número redondeado no puede cumplir el corte que el motivo dice que no cumple."""
    motivos = maxent.veredicto(60, medidas(auc=0.698, boyce=0.498, omision=0.252))[1]
    assert motivos == ["AUC de 0.698, menor de 0.700", "Boyce de 0.498, menor de 0.500", "omisión de 25.2 %, mayor de 25 %"]
    assert maxent.veredicto(60, medidas(auc=0.598))[1] == ["AUC de 0.598, menor de 0.600"]


def test_sin_elapid(monkeypatch):
    real = builtins.__import__

    def bloqueado(nombre, *a, **k):
        if nombre.split(".")[0] in ("elapid", "scipy"):
            raise ImportError(nombre)
        return real(nombre, *a, **k)

    monkeypatch.setattr(builtins, "__import__", bloqueado)
    for f in (lambda: maxent.nuevo(["linear"], 1.0), lambda: maxent.zonas(*puntos())):
        with pytest.raises(RuntimeError, match=r'pip install "mapasbio\[modelos\]".*3\.11'):
            f()


# --- con elapid: especie virtual ---

LADO = 200


def virtual(semilla, presencias, fondo=4000, relacion=True):
    """Clima suave, especie que responde a dos variables y observadores alrededor de 12 ciudades."""
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(semilla)

    def capa(suave):
        a = gaussian_filter(rng.normal(size=(LADO, LADO)), suave, mode="wrap")
        return ((a - a.mean()) / a.std()).ravel()

    X = pd.DataFrame({f"bio{i:02d}": capa(s) for i, s in enumerate((17, 14, 10, 8, 6), 1)})
    verdad = np.exp(-((X["bio01"] - 0.7) ** 2) / 0.5 - (X["bio02"] + 0.3) ** 2).to_numpy()
    ciudades = np.zeros((LADO, LADO))
    ciudades[tuple(rng.integers(0, LADO, (2, 12)))] = 1
    esfuerzo = gaussian_filter(ciudades, 8, mode="wrap").ravel()
    esfuerzo = esfuerzo / esfuerzo.max() + 0.002
    p = verdad * esfuerzo if relacion else esfuerzo
    especie = rng.choice(LADO ** 2, presencias, replace=False, p=p / p.sum())
    grupo = rng.choice(LADO ** 2, fondo, replace=False, p=esfuerzo / esfuerzo.sum())
    uniforme = rng.choice(LADO ** 2, fondo, replace=False)
    fila, columna = np.divmod(np.arange(LADO ** 2), LADO)
    return X, verdad, especie, grupo, uniforme, -100 + columna / 120, 20 - fila / 120


def datos(X, especie, fondo):
    return X.iloc[np.r_[especie, fondo]], np.r_[np.ones(len(especie), int), np.zeros(len(fondo), int)]


@pytest.fixture
def elapid():
    return pytest.importorskip("elapid")


CUADRATICAS = ["linear", "quadratic"]
TODAS = ["linear", "quadratic", "hinge"]


def test_suavizado_actua(elapid):
    X, _, especie, grupo, *_ = virtual(1, 200, 2000)
    usadas = []
    for suavizado in (1, 4, 16):
        m = maxent.nuevo(TODAS, suavizado).fit(*datos(X, especie, grupo))
        usadas.append((m.beta_scores_ != 0).sum())
    assert usadas[0] > usadas[1] > usadas[2]


@pytest.mark.parametrize("funciones", [["linear"], CUADRATICAS, TODAS])
def test_llega_al_minimo_de_maxent(elapid, funciones):
    """Condiciones de óptimo de suma(w·pérdida) + presencias·suma(r_j·|b_j|), con intercepto libre."""
    from elapid.features import compute_regularization
    X, _, especie, grupo, *_ = virtual(1, 200, 2000)
    X, y = datos(X, especie, grupo)
    m = maxent.nuevo(funciones, 2).fit(X, y)
    f, b, w = m.transformer.transform(X), m.beta_scores_, np.where(y == 1, 1, 100)
    r = compute_regularization(y, f, m.transformer.feature_names_, beta_multiplier=2)
    bajo, alto = -50.0, 50.0
    for _ in range(80):  # intercepto óptimo por bisección
        medio = (bajo + alto) / 2
        p = 1 / (1 + np.exp(-(f @ b + medio)))
        bajo, alto = (medio, alto) if (w * (p - y)).sum() < 0 else (bajo, medio)
    g = f.T @ (w * (p - y)) / (y.sum() * r)  # en el óptimo: -signo(b_j) si b_j != 0, y si no, entre -1 y 1
    falta = np.where(b != 0, np.abs(g + np.sign(b)), np.abs(g) - 1)
    assert falta.max() < 0.002


def test_converge(elapid):
    X, verdad, especie, grupo, *_ = virtual(1, 2000)
    m = maxent.nuevo(CUADRATICAS, 1).fit(*datos(X, especie, grupo))
    p = m.predict(X)
    assert 0 <= p.min() and p.max() <= 1
    assert maxent._spearman(p, verdad) > 0.95


def test_no_converge_es_error(elapid, monkeypatch):
    monkeypatch.setattr(maxent, "_VUELTAS", 2)
    X, _, especie, grupo, *_ = virtual(1, 100, 1000)
    with pytest.raises(RuntimeError, match="no convergió"):
        maxent.nuevo(CUADRATICAS, 1).fit(*datos(X, especie, grupo))


@pytest.mark.parametrize("semilla", [1, 2, 3, 4])
def test_corrige_sesgo(elapid, semilla):
    X, verdad, especie, grupo, uniforme, *_ = virtual(semilla, 600)
    con, sin = (maxent._spearman(maxent.nuevo(CUADRATICAS, 1).fit(*datos(X, especie, f)).predict(X), verdad)
                for f in (grupo, uniforme))
    assert con > sin


def test_repetible(elapid):
    X, _, especie, grupo, *_ = virtual(1, 200, 2000)
    a, b = (maxent.nuevo(TODAS, 1).fit(*datos(X, especie, grupo)).predict(X) for _ in range(2))
    assert (a == b).all()


def montana(semilla, ancho, presencias=60, fondo=5000):
    """Doce variables correlacionadas y una especie que solo vive en un rango angosto de dos de ellas."""
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(semilla)

    def capa(suave):
        a = gaussian_filter(rng.normal(size=(LADO, LADO)), suave, mode="wrap")
        return ((a - a.mean()) / a.std()).ravel()

    altitud, humedad = capa(12), capa(15)
    X = pd.DataFrame({f"bio{i:02d}": (-1) ** i * altitud * rng.uniform(0.5, 1) + humedad * rng.uniform(0, 0.8)
                      + 0.3 * capa(6) for i in range(1, 13)})
    X = (X - X.mean()) / X.std()
    p = np.exp(-((X["bio01"] - 1.8) ** 2) / (2 * ancho ** 2) - (X["bio02"] + 1) ** 2 / (32 * ancho ** 2)).to_numpy()
    especie = rng.choice(LADO ** 2, presencias, replace=False, p=p / p.sum())
    return X, especie, rng.choice(LADO ** 2, fondo, replace=False)


@pytest.mark.parametrize("semilla", range(1, 7))
def test_nicho_angosto(elapid, semilla):
    """Una microendémica se separa casi por completo del fondo; el ajuste debe llegar igual al mínimo."""
    X, especie, fondo = montana(semilla, 0.15)
    p = maxent.nuevo(CUADRATICAS, 1).fit(*datos(X, especie, fondo)).predict(X)
    assert np.isfinite(p).all() and maxent._auc(p[fondo], p[especie]) > 0.95


@pytest.mark.parametrize("b", [-2000.0, 2000.0])
def test_idoneidad_casi_cero_en_el_fondo(elapid, monkeypatch, b):
    """exp(-2000) baja a 0 y exp(2000) no cabe: el límite de x·log(x) es 0, no NaN."""
    monkeypatch.setattr(maxent, "_minimizar", lambda *a: np.array([b]))
    X = pd.DataFrame({"bio01": np.r_[0.0, 1.0, np.linspace(0, 1, 11)]})
    m = maxent.nuevo(["linear"], 1).fit(X, np.r_[1, 1, np.zeros(11, int)])
    # todo el peso queda en un punto del fondo: entropía 0 y ahí 1 - exp(-1)
    esperado = np.zeros(11)
    esperado[0 if b < 0 else -1] = 1 - np.exp(-1)
    assert m.predict(X)[2:] == pytest.approx(esperado, abs=1e-12)


def test_variable_constante(elapid):
    """Una variable sin variación al entrenar no aporta nada, aunque cambie en la zona de prueba."""
    X, _, especie, grupo, *_ = virtual(1, 200, 2000)
    x, y = datos(X, especie, grupo)
    esperado = maxent.nuevo(TODAS, 2).fit(x, y).predict(X)
    m = maxent.nuevo(TODAS, 2).fit(x.assign(bio12=700), y)
    p = m.predict(X.assign(bio12=np.linspace(0, 3000, len(X))))
    assert np.abs(p - esperado).max() < 0.001


def test_enteros_cortos_no_se_desbordan(elapid):
    X, _, especie, grupo, *_ = virtual(1, 200, 2000)
    X = (X * 500 + 3000).round()
    a, b = (maxent.nuevo(CUADRATICAS, 1).fit(*datos(X.astype(t), especie, grupo)).predict(X.astype(t))
            for t in ("int16", "float64"))
    assert (a == b).all()


def test_sin_dato_al_ajustar(elapid):
    X, _, especie, grupo, *_ = virtual(1, 50, 500)
    x, y = datos(X, especie, grupo)
    m = maxent.nuevo(["linear"], 1).fit(x, y)
    x = x.assign(bio03=np.nan)
    with pytest.raises(ValueError, match="bio03"):
        maxent.nuevo(["linear"], 1).fit(x, y)
    with pytest.raises(ValueError, match="bio03"):
        m.predict(x)


def evaluar(semilla, relacion):
    X, _, especie, grupo, _, lon, lat = virtual(semilla, 120, 1500, relacion)
    zona, centros = maxent.zonas(lon[especie], lat[especie])
    x, y = datos(X, especie, grupo)
    r = maxent.validar(x, y, np.r_[zona, maxent.asignar(lon[grupo], lat[grupo], centros)])
    return maxent.veredicto(len(especie), r)[0], r


def test_sin_relacion_no_es_util(elapid):
    cual, r = evaluar(1, relacion=False)
    assert cual != "útil", r["ajustes"]


def test_con_relacion_se_puede_usar(elapid):
    cual, r = evaluar(1, relacion=True)
    assert cual in ("útil", "débil"), r["ajustes"]
