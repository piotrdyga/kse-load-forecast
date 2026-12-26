"""Strojenie hiperparametrów (Optuna) w tej samej walidacji krzyżowej co wybór modelu.

Jak to działa:
- Optuna proponuje zestaw hiperparametrów (próba, ang. trial), my liczymy MAE w CV i oddajemy
  wynik. Sampler TPE (tree-structured Parzen estimator, Bergstra i in. 2011) uczy się, które
  rejony przestrzeni dają niski błąd, i tam szuka gęściej, więc potrzeba dużo mniej prób niż
  przy przeszukiwaniu siatki (grid search).
- Stroimy każdy model w tej postaci, w jakiej jest najważniejszy: XGBoost i sieć z celem
  względnym (load / load_mean_7d), bo tak wchodzą do ensemble; las losowy z celem w MW, bo ten
  wariant był u niego lepszy. Wariant z drugim celem dostaje te same parametry.
- Stroimy tylko kilka parametrów o największym wpływie (3–6 na model), bo każdy dodatkowy
  wymiar wymaga więcej prób, a budżet to ok. godzina na wszystkie modele.
- Dla oszczędności czasu szukamy na co drugim foldzie (7 z 14 miesięcy, w tym zima).
  Najlepsze parametry sprawdzamy potem na wszystkich 14 foldach i na kilku ziarnach.
- Pruning: po każdym foldzie zgłaszamy dotychczasowy błąd; próba wyraźnie gorsza od mediany
  wcześniejszych prób jest przerywana, żeby nie tracić czasu na słabe ustawienia.
- Pierwsza próba to zawsze obecne, ręczne ustawienia: punkt odniesienia dla strojenia.
- Holdoutu nie dotykamy: dostajemy tylko dane sprzed HOLDOUT_START.
- Przebieg zapisuje się w bazie SQLite (data/tuning.db, poza gitem), więc przerwane strojenie
  można wznowić. Najlepsze parametry trafiają do src/kse_forecast/hyperparams.json (w gicie),
  skąd czyta je models.py.

Sieć neuronowa: architektura (2 warstwy ukryte 128 i 64, ReLU, dropout, AdamW, early stopping)
była ustalona wcześniej, ręcznie. Przestrzeń poszukiwań jest podobna do tej z modelu DNN
w benchmarku Lago, Marcjasz, De Schutter, Weron (2021), „Forecasting day-ahead electricity
prices: A review of state-of-the-art algorithms, best practices and an open-access benchmark”,
Applied Energy 293, 116983 (rozdz. 4.3). To praca o prognozie CEN energii na następny dzień
(nie zapotrzebowania), a jej sieć prognozuje 24 godziny naraz (nasza: jedną godzinę). Wspólne
są: sieć jednokierunkowa z dwiema warstwami ukrytymi, optymalizator Adam, early stopping
i dobór liczby neuronów, dropoutu, learning rate i regularyzacji algorytmem TPE.
Embeddingi kalendarza: Guo, Berkhahn (2016), „Entity Embeddings of Categorical Variables”,
arXiv:1604.06737. Autorzy benchmarku robili 1500 prób (ok. doby obliczeń), my 25 (budżet
czasu), więc nasze strojenie jest zgrubne.

Uwaga metodologiczna: wynik CV po strojeniu jest trochę zbyt optymistyczny, bo parametry
wybieramy na tych samych foldach, na których je oceniamy. Uczciwą liczbę daje dopiero holdout.
"""

import json
import logging
import time

import numpy as np
import optuna
import pandas as pd

from kse_forecast import config, models
from kse_forecast.config import TARGET
from kse_forecast.features import ALL_FEATURES
from kse_forecast.neural import EmbeddingMLPRegressor
from kse_forecast.validation import Fold, fold_data, monthly_folds, split_holdout

logger = logging.getLogger(__name__)

STORAGE = f"sqlite:///{(config.DATA_DIR / 'tuning.db').as_posix()}"
MODELS = ["random_forest", "xgboost", "mlp"]

# Dwie warstwy ukryte (tak jak dotąd i podobnie jak u Lago i in. 2021); do wyboru liczba neuronów.
MLP_HIDDEN = {"64-32": (64, 32), "128-64": (128, 64), "256-128": (256, 128), "256-64": (256, 64)}


def random_forest_params(trial: optuna.Trial) -> dict:
    """Las losowy: liczba drzew zostaje 300 (więcej drzew nie przeucza, tylko wydłuża trening)."""
    return {
        # ile cech widzi drzewo przy każdym podziale: mniej = drzewa bardziej różne
        "max_features": trial.suggest_float("max_features", 0.2, 1.0),
        # min. obserwacji w liściu: więcej = gładsze, mniej dopasowane do szumu prognozy
        "min_samples_leaf": trial.suggest_int("min_samples_leaf", 1, 30, log=True),
        # jaka część wierszy trafia do każdego drzewa (bootstrap)
        "max_samples": trial.suggest_float("max_samples", 0.3, 1.0),
    }


def xgboost_params(trial: optuna.Trial) -> dict:
    """XGBoost: parametry tempa uczenia, złożoności drzew i losowania. Zakresy logarytmiczne
    tam, gdzie liczy się rząd wielkości."""
    return {
        "n_estimators": trial.suggest_int("n_estimators", 300, 2000, step=100),
        "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.15, log=True),
        "max_depth": trial.suggest_int("max_depth", 3, 10),
        "min_child_weight": trial.suggest_float("min_child_weight", 1, 50, log=True),
        "subsample": trial.suggest_float("subsample", 0.5, 1.0),
        "colsample_bytree": trial.suggest_float("colsample_bytree", 0.4, 1.0),
    }


def mlp_params(trial: optuna.Trial) -> dict:
    """Sieć neuronowa: przestrzeń podobna do DNN z Lago i in. (2021), bez parametrów, których
    nasza sieć nie ma (funkcja aktywacji zostaje ReLU, bez batch normalization)."""
    return {
        "hidden": MLP_HIDDEN[trial.suggest_categorical("hidden", list(MLP_HIDDEN))],
        "dropout": trial.suggest_float("dropout", 0.0, 0.4),
        "learning_rate": trial.suggest_float("learning_rate", 3e-4, 3e-3, log=True),
        # regularyzacja wag (u Lago i in. L1, w AdamW naturalna jest L2 przez weight decay)
        "weight_decay": trial.suggest_float("weight_decay", 1e-6, 1e-2, log=True),
        "batch_size": trial.suggest_categorical("batch_size", [128, 256, 512]),
    }


SEARCH_SPACES = {"random_forest": random_forest_params, "xgboost": xgboost_params, "mlp": mlp_params}


def make_model(model: str, params: dict):
    """Model w wariancie, który stroimy, z podanymi parametrami."""
    if model == "random_forest":
        return models.RandomForestRegressor(**{**models.RF_PARAMS, **params})
    if model == "xgboost":
        base = models.XGBRegressor(**{**models.XGB_PARAMS, **params})
    elif model == "mlp":
        base = EmbeddingMLPRegressor(**params, random_state=models.RANDOM_STATE)
    else:
        raise ValueError(f"Nieznany model: {model}")
    return models.RatioTargetRegressor(base, "load_mean_7d")


def objective(model: str, df: pd.DataFrame, folds: list[Fold]):
    """Funkcja celu dla Optuny: MAE na wybranych foldach (ze wszystkich godzin łącznie)."""

    def run(trial: optuna.Trial) -> float:
        params = SEARCH_SPACES[model](trial)
        errors = []
        for step, fold in enumerate(folds):
            train, test = fold_data(df, fold)
            estimator = make_model(model, params).fit(train[ALL_FEATURES], train[TARGET])
            errors.append(np.abs(test[TARGET].to_numpy() - estimator.predict(test[ALL_FEATURES])))
            mae = float(np.concatenate(errors).mean())
            trial.report(mae, step)
            if trial.should_prune():
                raise optuna.TrialPruned()
        return mae

    return run


def tune(model: str, n_trials: int, fold_step: int = 2, study_name: str | None = None) -> optuna.Study:
    """Uruchamia (albo wznawia) strojenie jednego modelu. Zwraca obiekt Study z wynikami."""
    dev, _ = split_holdout(pd.read_parquet(config.FEATURES_PATH))  # holdoutu nie dotykamy
    folds = monthly_folds()[::fold_step]
    logger.info("Strojenie %s: %d prób na foldach %s", model, n_trials, [f.name for f in folds])

    study = optuna.create_study(
        study_name=study_name or model,
        storage=STORAGE,
        load_if_exists=True,  # ta sama nazwa = wznowienie wcześniejszego strojenia
        direction="minimize",
        sampler=optuna.samplers.TPESampler(seed=models.RANDOM_STATE),
        # Nie przerywamy pierwszych 5 prób (brak punktu odniesienia) ani przed 3. foldem.
        pruner=optuna.pruners.MedianPruner(n_startup_trials=5, n_warmup_steps=2),
    )
    if not study.trials:
        study.enqueue_trial(MANUAL_PARAMS[model])  # pierwsza próba = ręczne ustawienia

    start = time.perf_counter()
    study.optimize(objective(model, dev, folds), n_trials=n_trials)
    minutes = (time.perf_counter() - start) / 60
    logger.info("Koniec po %.1f min. Najlepsze MAE %.1f MW", minutes, study.best_value)
    return study


def save_best(study: optuna.Study, model: str) -> None:
    """Zapisuje najlepsze parametry do hyperparams.json (pozostałe modele zostają bez zmian)."""
    path = models.TUNED_PARAMS_PATH
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    params = dict(study.best_params)
    if model == "mlp":
        params["hidden"] = list(MLP_HIDDEN[params["hidden"]])
    finished = [t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE]
    data[model] = {
        "params": params,
        "tuning_mae": round(study.best_value, 1),  # MAE na co drugim foldzie (7 miesięcy)
        "manual_mae": round(study.trials[0].value, 1) if study.trials[0].value else None,
        "n_trials": len(study.trials),
        "n_complete": len(finished),
        "date": pd.Timestamp.now().strftime("%Y-%m-%d"),
    }
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    logger.info("Zapisano parametry %s do %s", model, path.name)


# Ręczne ustawienia sprzed strojenia (z models.py i neural.py), w formacie przestrzeni poszukiwań.
# Zapisane na stałe, bo po strojeniu models.py ma już parametry z hyperparams.json.
MANUAL_PARAMS = {
    "random_forest": {"max_features": 0.5, "min_samples_leaf": 3, "max_samples": 1.0},
    "xgboost": {
        "n_estimators": 1000,
        "learning_rate": 0.03,
        "max_depth": 6,
        "min_child_weight": 1.0,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
    },
    "mlp": {
        "hidden": "128-64",
        "dropout": 0.1,
        "learning_rate": 1e-3,
        "weight_decay": 1e-5,
        "batch_size": 256,
    },
}
