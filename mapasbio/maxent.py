"""Maxent: ajuste con la regularización de Maxent, validación por zonas geográficas y veredicto.

La salida es idoneidad climática relativa, de 0 a 1; no es probabilidad de presencia.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

_FUNCIONES = (["linear"], ["linear", "quadratic"], ["linear", "quadratic", "hinge"])
_SUAVIZADOS = (1.0, 2.0, 4.0)
_ZONAS_MINIMAS = 3
_PRESENCIAS_POR_ZONA = 5
_FONDO_POR_ZONA = 30  # con menos, el AUC y el Boyce de la zona varían demasiado por azar
_VUELTAS = 100  # suelen bastar 10
_SIN_ZONAS = (f"no se puede validar por zonas: hacen falta al menos {_ZONAS_MINIMAS} con {_PRESENCIAS_POR_ZONA} "
              f"cuadros de la especie y {_FONDO_POR_ZONA} de comparación")
_FALTA = ('Falta lo necesario para los modelos: instala con pip install "mapasbio[modelos]" '
          "en un Python 3.11 o más reciente (no en el de QGIS).")


def _numeros(X: pd.DataFrame) -> pd.DataFrame:
    X = X.astype(float)  # con enteros cortos, elevar al cuadrado se desborda sin avisar
    malas = [str(c) for c in X.columns if not np.isfinite(X[c]).all()]
    if malas:
        raise ValueError(f"hay celdas sin dato en las variables: {', '.join(malas)}")
    return X


def _minimizar(f, y, w, r) -> np.ndarray:
    """Coeficientes b que minimizan suma(w·pérdida logística) + presencias·suma(r_j·|b_j|).

    Es el método de `glmnet`: mínimos cuadrados con penalización L1, repetidos. No se usa `liblinear` porque se detiene
    antes del mínimo sin avisar (cambia la predicción en décimas) y además penaliza el intercepto.
    """
    from sklearn.exceptions import ConvergenceWarning
    from sklearn.linear_model import Lasso

    def objetivo(b, t):
        return (w * (np.logaddexp(0, t) - y * t)).sum() / n + np.abs(b).sum()

    n = y.sum()
    g = f / r  # con esta escala todas las funciones tienen penalización 1
    b, b0 = np.zeros(g.shape[1]), np.log(n / w[y == 0].sum())
    t = np.full(len(y), b0)
    lasso = Lasso(precompute=True, warm_start=True, tol=1e-9, max_iter=10_000)
    for _ in range(_VUELTAS):
        p = 1 / (1 + np.exp(-np.clip(t, -600, 600)))  # sin más recorte: movería el gradiente y no convergería
        falta = w * (p - y) / n
        gradiente = g.T @ falta
        # en el mínimo el gradiente vale -signo(b_j) donde b_j != 0 y está entre -1 y 1 en lo demás
        if max(np.where(b != 0, np.abs(gradiente + np.sign(b)), np.abs(gradiente) - 1).max(), abs(falta.sum())) < 1e-3:
            return b / r
        curva = np.maximum(p * (1 - p), 1e-16)  # solo cambia el paso, no el mínimo al que se llega
        h = w * curva
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ConvergenceWarning)  # quien decide es la condición de arriba
            lasso.set_params(alpha=n / h.sum()).fit(g, t + (y - p) / curva, sample_weight=h)
        antes, paso = objetivo(b, t), 1.0
        while True:
            b_, b0_ = b + paso * (lasso.coef_ - b), b0 + paso * (lasso.intercept_ - b0)
            t_ = g @ b_ + b0_
            if objetivo(b_, t_) <= antes + 1e-12 or paso < 1e-6:
                break
            paso /= 2
        b, b0, t = b_, b0_, t_
    raise RuntimeError("el modelo no convergió")


def nuevo(funciones: list[str], suavizado: float, semilla: int = 1):
    """Estimador con `.fit(X, y)` y `.predict(X)` (cloglog, de 0 a 1).

    elapid sin glmnet cambia la regularización de Maxent por un valor único; aquí se aplica la de Maxent, con un
    peso por función, como `maxnet` de R.
    """
    try:
        from elapid import MaxentModel
        from elapid.features import compute_regularization
    except ImportError as e:
        raise RuntimeError(_FALTA) from e

    class _Regresion:
        def __init__(self, modelo):
            self.modelo = modelo

        def fit(self, f, y, sample_weight):
            m = self.modelo
            r = compute_regularization(y, f, feature_labels=m.transformer.feature_names_,
                                       beta_multiplier=m.beta_multiplier)
            r = np.maximum(r, 1e-6)  # una función constante tiene peso 0
            self.coef_ = _minimizar(f, y.astype(float), sample_weight.astype(float), r)[None]

    class _Maxent(MaxentModel):
        def initialize_sklearn_model(self, C, fit_intercept=True):
            self.estimator = _Regresion(self)

        def fit(self, x, y, **otros):
            x = _numeros(x)
            with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
                super().fit(x, y, **otros)
            # elapid hace exp y luego log: si la idoneidad del fondo baja a 0, da NaN. Aquí 0·log(0) = 0
            e = self.transformer.transform(x[np.asarray(y) == 0]) @ self.beta_scores_
            q = np.exp(e - e.max())
            self.alpha_ = -(e.max() + np.log(q.sum()))
            q = q[q > 0] / q.sum()
            self.entropy_ = -(q * np.log(q)).sum()
            return self

        def predict(self, x):
            with np.errstate(over="ignore"):  # exp muy grande es infinito y la idoneidad, 1
                return super().predict(_numeros(x))

    return _Maxent(feature_types=list(funciones), beta_multiplier=float(suavizado), random_state=semilla,
                   transform="cloglog", clamp=True, class_weights=100, use_sklearn=True)


def _spearman(a, b) -> float:
    a, b = pd.Series(a).rank(), pd.Series(b).rank()
    return float(np.corrcoef(a, b)[0, 1])


def _auc(pred_fondo, pred_presencias) -> float:
    n, m = len(pred_presencias), len(pred_fondo)
    rangos = pd.Series(np.concatenate([pred_presencias, pred_fondo])).rank().to_numpy()
    return float((rangos[:n].sum() - n * (n + 1) / 2) / (n * m))


def boyce(pred_fondo, pred_presencias) -> float:
    """Índice de Boyce continuo (Hirzel et al. 2006), 101 ventanas de un décimo del rango; 0.0 si no hay variación."""
    fondo, presencias = np.sort(pred_fondo), np.sort(pred_presencias)
    minimo, maximo = min(fondo[0], presencias[0]), max(fondo[-1], presencias[-1])
    ancho = (maximo - minimo) / 10
    if ancho < 1e-9:
        return 0.0
    desde = np.linspace(minimo, maximo - ancho, 101)
    hasta = desde + ancho
    hasta[-1] = maximo  # que el redondeo no deje fuera el valor más alto

    def parte(v):
        return (np.searchsorted(v, hasta, "right") - np.searchsorted(v, desde, "left")) / len(v)

    p, e = parte(presencias), parte(fondo)
    hay = (p > 0) | (e > 0)
    # una ventana con presencias y sin fondo vale infinito, el rango más alto
    razon = np.divide(p[hay], e[hay], out=np.full(hay.sum(), np.inf), where=e[hay] > 0).round(10)
    distinto = np.append(razon[1:] != razon[:-1], True)
    if distinto.sum() < 2:
        return 0.0
    return _spearman(razon[distinto], desde[hay][distinto])


def corte_10(pred_entrenamiento) -> float:
    """Valor que deja por debajo al 10 % más bajo de las presencias de entrenamiento."""
    p = np.sort(pred_entrenamiento)
    return float(p[len(p) // 10])


def omision(pred_prueba, corte: float) -> float:
    return float(np.mean(np.asarray(pred_prueba) < corte))


def asignar(lon, lat, centros) -> np.ndarray:
    """Zona (número de fila de `centros`, en lon y lat) del centro más cercano a cada punto."""
    centros = np.asarray(centros, float)
    escala = np.array([np.cos(np.radians(centros[:, 1].mean())), 1.0])
    puntos = np.column_stack([lon, lat]) * escala
    return ((puntos[:, None] - centros * escala) ** 2).sum(axis=2).argmin(axis=1)


def zonas(lon, lat, n: int = 5, semilla: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Parte las presencias en hasta `n` zonas; las de menos de 5 se unen a la más cercana."""
    try:
        from scipy.cluster.vq import kmeans
    except ImportError as e:
        raise RuntimeError(_FALTA) from e
    escala = np.array([np.cos(np.radians(np.mean(lat))), 1.0])
    puntos = np.column_stack([lon, lat]) * escala
    centros = kmeans(puntos, min(n, len(puntos)), rng=np.random.default_rng(semilla))[0] / escala
    while True:
        # la misma regla que el fondo: así cada zona es el mismo territorio para las dos cosas
        zona = asignar(lon, lat, centros)
        cuantos = np.bincount(zona, minlength=len(centros))
        if len(centros) < _ZONAS_MINIMAS:
            raise ValueError(_SIN_ZONAS)
        if cuantos.min() >= _PRESENCIAS_POR_ZONA:
            return zona, centros
        centros = np.delete(centros, cuantos.argmin(), axis=0)


def quitar_repetidas(X: pd.DataFrame, orden: list[str], limite: float = 0.7) -> list[str]:
    """Recorre `orden` y deja cada variable solo si no se parece (|r| > limite) a una ya elegida."""
    r = X[orden].corr().abs()
    elegidas = []
    for v in orden:
        if not (r.loc[v, elegidas] > limite).any():
            elegidas.append(v)
    return elegidas


def _resumen(valores) -> dict:
    return {"promedio": float(np.mean(valores)), "min": float(min(valores)), "max": float(max(valores))}


def validar(X: pd.DataFrame, y, zona) -> dict:
    """Entrena sin cada zona, prueba en ella y elige entre 9 ajustes.

    `zonas` dice cuántas presencias y puntos de fondo hay en cada una y si se evaluó: las que tienen muy pocos no
    dan medidas y solo se usan para entrenar. Todo se puede guardar en JSON, menos `modelos_por_zona`.
    """
    X, y, zona = _numeros(X), np.asarray(y), np.asarray(zona)
    if not len(X) == len(y) == len(zona):
        raise ValueError("X, y y zona deben tener el mismo número de filas")
    informe = []
    for k in np.unique(zona):
        presencias, fondo = int(((zona == k) & (y == 1)).sum()), int(((zona == k) & (y == 0)).sum())
        informe.append({"zona": int(k), "presencias": presencias, "fondo": fondo,
                        "evaluada": presencias >= _PRESENCIAS_POR_ZONA and fondo >= _FONDO_POR_ZONA})
    evaluadas = [i["zona"] for i in informe if i["evaluada"]]
    if len(evaluadas) < _ZONAS_MINIMAS:
        raise ValueError(_SIN_ZONAS)

    ajustes, modelos = [], []
    for funciones in _FUNCIONES:
        for suavizado in _SUAVIZADOS:
            medidas, por_zona = [], []
            for k in evaluadas:
                dentro = zona != k
                modelo = nuevo(funciones, suavizado)
                modelo.fit(X[dentro], y[dentro])
                corte = corte_10(modelo.predict(X[dentro & (y == 1)]))
                presencias = modelo.predict(X[~dentro & (y == 1)])
                fondo = modelo.predict(X[~dentro & (y == 0)])
                medidas.append((_auc(fondo, presencias), boyce(fondo, presencias), omision(presencias, corte)))
                por_zona.append(modelo)
            auc, b, o = zip(*medidas)
            ajustes.append({"funciones": list(funciones), "suavizado": suavizado, "auc": _resumen(auc),
                            "boyce": {**_resumen(b), "error_estandar": float(np.std(b, ddof=1) / len(b) ** 0.5)},
                            "omision": _resumen(o)})
            modelos.append(por_zona)

    # del más sencillo al más complejo: menos funciones y, a igual número, más suavizado
    orden = sorted(range(len(ajustes)), key=lambda i: (len(ajustes[i]["funciones"]), -ajustes[i]["suavizado"]))
    mejor = ajustes[max(orden, key=lambda i: ajustes[i]["boyce"]["promedio"])]["boyce"]
    minimo = mejor["promedio"] - mejor["error_estandar"] - 1e-12
    i = next(i for i in orden if ajustes[i]["boyce"]["promedio"] >= minimo)
    elegido = ajustes[i]
    return {"ajustes": ajustes, "elegido": {"funciones": elegido["funciones"], "suavizado": elegido["suavizado"]},
            **{m: elegido[m] for m in ("auc", "boyce", "omision")}, "zonas": informe,
            "modelos_por_zona": modelos[i]}


def veredicto(cuadros: int, medidas: dict) -> tuple[str, list[str]]:
    """«no se modela», «no usar», «débil» o «útil», con los motivos. `medidas` es lo que da `validar`."""
    if cuadros < 20:
        return "no se modela", [f"hay {cuadros} cuadros con registros y hacen falta 20"]
    auc, b, o = (medidas[m]["promedio"] for m in ("auc", "boyce", "omision"))
    # «not >=» y no «<»: así un valor que falte (NaN) nunca pasa por bueno
    motivos = []
    if not auc >= 0.6:
        motivos.append(f"AUC de {auc:.3f}, menor de 0.600")
    if not b > 0:
        motivos.append(f"Boyce de {b:.3f}, no mayor de 0")
    if motivos:
        return "no usar", motivos
    if cuadros < 50:
        motivos.append(f"solo hay {cuadros} cuadros con registros, menos de 50")
    if not auc >= 0.7:
        motivos.append(f"AUC de {auc:.3f}, menor de 0.700")
    if not b >= 0.5:
        motivos.append(f"Boyce de {b:.3f}, menor de 0.500")
    if not o <= 0.25:
        motivos.append(f"omisión de {o * 100:.1f} %, mayor de 25 %")
    return ("débil" if motivos else "útil"), motivos


def fuera_de_lo_observado(X: pd.DataFrame, X_fondo: pd.DataFrame) -> np.ndarray:
    """Verdadero donde alguna variable sale del mínimo–máximo del fondo (o no tiene dato)."""
    v, f = X[X_fondo.columns].to_numpy(float), X_fondo.to_numpy(float)
    return ~((v >= f.min(axis=0)) & (v <= f.max(axis=0))).all(axis=1)
