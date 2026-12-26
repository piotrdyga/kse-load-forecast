"""Modele-kandydaci. Każdy ma interfejs scikit-learn (fit/predict), więc CV traktuje je jednakowo.

Trzy różne rodziny modeli:
- las losowy (bagging): wiele niezależnych drzew, wynik to ich średnia,
- XGBoost (boosting): drzewa budowane po kolei, każde poprawia błędy poprzednich,
- sieć neuronowa (MLP z embeddingami kalendarza, neural.py).
Punktem odniesienia jest model naiwny („tyle, co tydzień temu”) i prognoza PSE (evaluation.py).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin, clone
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBRegressor

from kse_forecast.features import ALL_FEATURES
from kse_forecast.neural import EmbeddingMLPRegressor

RANDOM_STATE = 42

# Hiperparametry dobrane strojeniem w CV (tuning.py, polecenie `python -m kse_forecast tune`).
# Zapisane w repo, żeby nie liczyć strojenia drugi raz (i żeby oba komputery miały te same).
# Wartości wpisane niżej to ręczne ustawienia startowe; strojenie nadpisuje część z nich.
TUNED_PARAMS_PATH = Path(__file__).with_name("hyperparams.json")


def tuned_params(model: str) -> dict:
    """Najlepsze parametry ze strojenia dla jednego modelu (pusty słownik, jeśli nie strojono)."""
    if not TUNED_PARAMS_PATH.exists():
        return {}
    return json.loads(TUNED_PARAMS_PATH.read_text(encoding="utf-8")).get(model, {}).get("params", {})


RF_PARAMS = {
    "n_estimators": 300,  # liczba drzew; więcej prawie nie zmienia wyniku, a wydłuża trening
    "min_samples_leaf": 3,  # min. obserwacji w liściu: chroni przed uczeniem się pojedynczych godzin
    "max_features": 0.5,  # każde drzewo przy podziale widzi losową połowę cech, więc drzewa się różnią
    "n_jobs": -1,  # wszystkie rdzenie procesora
    "random_state": RANDOM_STATE,
    **tuned_params("random_forest"),
}

XGB_PARAMS = {
    "objective": "reg:absoluteerror",  # minimalizuje błąd bezwzględny, czyli naszą metrykę (MAE)
    "n_estimators": 1000,  # liczba drzew
    "learning_rate": 0.03,  # jak mały krok robi każde kolejne drzewo
    "max_depth": 6,  # maksymalna głębokość drzewa
    "subsample": 0.8,  # każde drzewo uczy się na losowych 80% wierszy
    "colsample_bytree": 0.8,  # i na losowych 80% cech (mniej przeuczenia)
    "tree_method": "hist",  # szybki algorytm budowy drzew
    "n_jobs": -1,
    "random_state": RANDOM_STATE,
    **tuned_params("xgboost"),
}

# Sieć: ręczne ustawienia startowe są domyślnymi wartościami w neural.py.
# JSON nie zna krotek, więc listę rozmiarów warstw zamieniamy z powrotem na krotkę.
MLP_PARAMS = {
    key: tuple(value) if key == "hidden" else value for key, value in tuned_params("mlp").items()
}


class ColumnCopy(BaseEstimator, RegressorMixin):
    """Model naiwny: prognoza = wartość jednej kolumny (np. „tyle, co tydzień temu”)."""

    def __init__(self, column: str = "load_lag_168h"):
        self.column = column

    def fit(self, X: pd.DataFrame, y=None):
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return X[self.column].to_numpy()


class RatioTargetRegressor(BaseEstimator, RegressorMixin):
    """Uczy się proporcji y / X[scale_column] zamiast wartości w MW, a potem mnoży wynik z powrotem.

    Model przewiduje wtedy „o ile procent więcej lub mniej niż ostatnio”, co łagodzi problem
    drzew z wartościami spoza zakresu treningu (np. wyższy ogólny poziom zapotrzebowania).
    """

    def __init__(self, estimator=None, scale_column: str = "load_mean_7d"):
        self.estimator = estimator
        self.scale_column = scale_column

    def fit(self, X: pd.DataFrame, y: pd.Series):
        self.estimator_ = clone(self.estimator).fit(X, y / X[self.scale_column])
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return self.estimator_.predict(X) * X[self.scale_column].to_numpy()


class AveragingRegressor(BaseEstimator, RegressorMixin):
    """Ensemble: średnia prognoz kilku modeli (pomaga, gdy modele mylą się w różnych miejscach)."""

    def __init__(self, estimators=None):
        self.estimators = estimators

    def fit(self, X: pd.DataFrame, y: pd.Series):
        self.estimators_ = [clone(est).fit(X, y) for est in self.estimators]
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.mean([est.predict(X) for est in self.estimators_], axis=0)


@dataclass(frozen=True)
class Candidate:
    """Model-kandydat: nazwa, zestaw cech i funkcja tworząca świeży, nienauczony model."""

    name: str
    features: list[str]
    make_model: Callable[[], BaseEstimator]
    description: str


def make_random_forest() -> RandomForestRegressor:
    return RandomForestRegressor(**RF_PARAMS)


def make_xgboost() -> XGBRegressor:
    return XGBRegressor(**XGB_PARAMS)


def make_mlp() -> EmbeddingMLPRegressor:
    return EmbeddingMLPRegressor(**MLP_PARAMS, random_state=RANDOM_STATE)


def ratio(make: Callable[[], BaseEstimator]) -> Callable[[], RatioTargetRegressor]:
    """Ten sam model, ale z celem względnym: load / load_mean_7d."""
    return lambda: RatioTargetRegressor(make(), "load_mean_7d")


CANDIDATES = [
    Candidate(
        "naive_week",
        ["load_lag_168h"],
        lambda: ColumnCopy("load_lag_168h"),
        "Benchmark: tyle, co o tej samej godzinie tydzień temu",
    ),
    Candidate("random_forest", ALL_FEATURES, make_random_forest, "Las losowy, cel w MW"),
    Candidate(
        "random_forest_ratio", ALL_FEATURES, ratio(make_random_forest), "Las losowy, cel względny"
    ),
    Candidate("xgboost", ALL_FEATURES, make_xgboost, "XGBoost, cel w MW"),
    Candidate("xgboost_ratio", ALL_FEATURES, ratio(make_xgboost), "XGBoost, cel względny"),
    Candidate("mlp", ALL_FEATURES, make_mlp, "Sieć neuronowa z embeddingami kalendarza, cel w MW"),
    Candidate("mlp_ratio", ALL_FEATURES, ratio(make_mlp), "Sieć neuronowa z embeddingami, cel względny"),
    # Wybrany model (CV, notebook 02: MAE 438 MW wobec 468 MW najlepszego pojedynczego modelu
    # i 433 MW prognozy PSE).
    # Sieć i XGBoost mylą się w innych miejscach (np. sieć lepiej przy mrozie, XGBoost jesienią),
    # więc średnia ich prognoz częściowo znosi błędy.
    Candidate(
        "ensemble",
        ALL_FEATURES,
        lambda: AveragingRegressor([make_mlp(), ratio(make_mlp)(), ratio(make_xgboost)()]),
        "Średnia: mlp + mlp_ratio + xgboost_ratio (wybrany model)",
    ),
]
