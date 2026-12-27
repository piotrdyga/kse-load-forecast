"""Opcjonalny dziennik eksperymentów w MLflow: który model, z jakimi ustawieniami i z jakim błędem.

Śledzenie włącza się tylko wtedy, gdy:
1. ustawiona jest zmienna środowiskowa MLFLOW_TRACKING_URI (w docker-compose.yml dla usługi
   `forecast`: http://mlflow:5000),
2. pakiet mlflow jest zainstalowany (jest w obrazie `forecast`, celowo nie ma go w .venv na PC),
3. serwer MLflow odpowiada.

W każdym innym przypadku wszystkie metody są pustymi operacjami, a błąd MLflow w trakcie
przebiegu (np. serwer padł) kończy się ostrzeżeniem w logu, nie przerwaniem pracy.
Uzasadnienie: dziennik jest dodatkiem. Codzienna prognoza w Cloud Run (bez MLflow) i każde
inne uruchomienie muszą działać i dawać te same liczby z dziennikiem i bez niego.
"""

import json
import logging
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

URI_ENV = "MLFLOW_TRACKING_URI"

# Klient MLflow domyślnie ponawia zapytania przez kilka minut. Jeśli serwer zniknie w trakcie,
# wolimy szybko się poddać (dziennik jest mniej ważny niż prognoza).
os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "2")
os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "20")
# W kontenerze nie ma gita: bez tego MLflow drukuje długie ostrzeżenie przy każdym przebiegu.
os.environ.setdefault("GIT_PYTHON_REFRESH", "quiet")

# Pakiety potrzebne do wczytania zapisanego modelu (zapisywane razem z nim w MLflow).
MODEL_PACKAGES = ["scikit-learn", "xgboost", "torch", "pandas", "numpy", "cloudpickle"]


def _server_ok(uri: str) -> bool:
    """Czy serwer odpowiada (krótki test zamiast długiego czekania klienta MLflow)."""
    if not uri.startswith(("http://", "https://")):
        return True  # lokalny plik lub baza: nie ma czego sprawdzać
    import requests

    try:
        return requests.get(f"{uri.rstrip('/')}/health", timeout=3).ok
    except requests.RequestException:
        return False


def mlflow_or_none():
    """Moduł mlflow albo None, gdy śledzenie jest wyłączone lub niedostępne."""
    uri = os.environ.get(URI_ENV)
    if not uri:
        return None
    try:
        import mlflow
    except ImportError:
        logger.warning("%s ustawione, ale brak pakietu mlflow: działam bez dziennika", URI_ENV)
        return None
    if not _server_ok(uri):
        logger.warning("Serwer MLflow %s nie odpowiada: działam bez dziennika", uri)
        return None
    return mlflow


class Run:
    """Jeden przebieg w MLflow. Gdy śledzenie jest wyłączone, metody nic nie robią.

    Każde wywołanie MLflow jest w try/except: pierwszy błąd wyłącza dziennik do końca przebiegu.
    """

    def __init__(self, mlflow=None):
        self._mlflow = mlflow

    @property
    def active(self) -> bool:
        return self._mlflow is not None

    def _call(self, name: str, *args, **kwargs) -> None:
        if self._mlflow is None:
            return
        try:
            getattr(self._mlflow, name)(*args, **kwargs)
        except Exception as exc:  # dziennik nie może przerwać prognozy
            logger.warning("MLflow: %s nie powiodło się (%s), dalej bez dziennika", name, exc)
            self._mlflow = None

    def log_params(self, params: dict) -> None:
        # MLflow zapisuje parametry jako tekst; listy i krotki zamieniamy na JSON.
        clean = {k: json.dumps(v) if isinstance(v, list | tuple) else v for k, v in params.items()}
        self._call("log_params", clean)

    def log_metrics(self, metrics: dict, step: int | None = None) -> None:
        clean = {k: float(v) for k, v in metrics.items() if pd.notna(v)}
        self._call("log_metrics", clean, step=step)

    def set_tags(self, tags: dict) -> None:
        self._call("set_tags", tags)

    def log_artifact(self, path: Path) -> None:
        self._call("log_artifact", str(path))

    def log_frame(self, df: pd.DataFrame, filename: str) -> None:
        """Tabela jako plik w przebiegu (CSV albo Parquet, po rozszerzeniu nazwy)."""
        if self._mlflow is None:
            return
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / filename
            df.to_parquet(path) if path.suffix == ".parquet" else df.to_csv(path)
            self.log_artifact(path)

    def log_model(self, model) -> None:
        """Nauczony model (format sklearn MLflow), do pobrania i ponownego użycia."""
        if self._mlflow is None:
            return
        try:
            from importlib.metadata import version

            import mlflow.sklearn

            # cloudpickle, bo domyślny w MLflow 3 format skops nie zna naszych klas (ensemble,
            # sieć w PyTorch). Wczytanie pliku pickle = uruchomienie kodu, więc tylko z własnego
            # serwera. Wymagania podajemy sami, żeby MLflow nie zgadywał ich, wczytując model.
            mlflow.sklearn.log_model(
                model,
                name="model",
                serialization_format="cloudpickle",
                pip_requirements=[f"{pkg}=={version(pkg)}" for pkg in MODEL_PACKAGES],
            )
        except Exception as exc:
            logger.warning("MLflow: zapis modelu nie powiódł się (%s), dalej bez dziennika", exc)
            self._mlflow = None


@contextmanager
def start_run(experiment: str, run_name: str, tags: dict | None = None) -> Iterator[Run]:
    """Przebieg w eksperymencie `experiment`. Wyjątek z wnętrza bloku przechodzi dalej bez zmian,
    a przebieg w MLflow dostaje status FAILED."""
    mlflow = mlflow_or_none()
    run = Run()
    if mlflow is not None:
        try:
            mlflow.set_experiment(experiment)
            mlflow.start_run(run_name=run_name, tags=tags or {})
            run = Run(mlflow)
        except Exception as exc:
            logger.warning("MLflow: nie udało się rozpocząć przebiegu (%s), działam bez dziennika", exc)
    status = "FINISHED"
    try:
        yield run
    except BaseException:
        status = "FAILED"
        raise
    finally:
        if run.active:
            run._call("end_run", status=status)


def model_params(candidate) -> dict:
    """Ustawienia modelu-kandydata do dziennika: cechy i hiperparametry jego składników."""
    from kse_forecast import models

    name = candidate.name
    params = {"model": name, "n_features": len(candidate.features), "features": candidate.features}
    if name == "ensemble":
        params |= {"components": ["mlp", "mlp_ratio", "xgboost_ratio"], "n_seeds": models.N_SEEDS}
    if name.startswith("random_forest"):
        params |= {f"rf.{k}": v for k, v in models.RF_PARAMS.items()}
    if name.startswith("xgboost") or name == "ensemble":
        params |= {f"xgb.{k}": v for k, v in models.XGB_PARAMS.items()}
    if name.startswith("mlp") or name == "ensemble":
        params |= {f"mlp.{k}": v for k, v in models.make_mlp().get_params().items()}
    if name.endswith("_ratio"):
        params["target"] = "load / load_mean_7d"
    return params


def log_cv(predictions: pd.DataFrame, candidates: list, dev: pd.DataFrame) -> None:
    """Wyniki walidacji krzyżowej: jeden przebieg na kandydata w eksperymencie `cv`.

    Metryki na całym okresie CV (mae, rmse, bias) i MAE prognozy PSE na tych samych godzinach,
    MAE w każdym foldzie (wykres w UI: krok = numer foldu), a jako pliki tabela MAE per fold
    i prognozy kandydata.
    """
    from kse_forecast.evaluation import PSE_NAME, fold_mae, metrics, summarize

    summary = summarize(predictions)
    per_fold = fold_mae(predictions)
    pse = predictions[predictions["model"] == PSE_NAME]
    pse_metrics = metrics(pse["y_true"], pse["y_pred"])
    batch = pd.Timestamp.now(tz="UTC").strftime("%Y%m%dT%H%M%SZ")  # łączy przebiegi jednego `cv`
    for candidate in candidates:
        with start_run("cv", candidate.name, tags={"cv_batch": batch, "kind": "cv"}) as run:
            if not run.active:
                return
            run.log_params(
                model_params(candidate)
                | {
                    "cv_folds": len(per_fold),
                    "cv_first_test_month": per_fold.index.min(),
                    "cv_last_test_month": per_fold.index.max(),
                    "data_start_utc": str(dev.index.min()),
                    "data_end_utc": str(dev.index.max()),
                }
            )
            row = summary.loc[candidate.name]
            run.log_metrics(
                {
                    "mae": row["mae"],
                    "rmse": row["rmse"],
                    "bias": row["bias"],
                    "mae_fold_std": row["mae_fold_std"],
                    "folds_better_than_pse": row["folds_better_than_pse"],
                    "pse_mae": pse_metrics["mae"],
                    "pse_bias": pse_metrics["bias"],
                    "mae_minus_pse": row["mae"] - pse_metrics["mae"],
                }
            )
            for step, (fold, value) in enumerate(per_fold[candidate.name].items()):
                run.log_metrics({"fold_mae": value, "fold_mae_pse": per_fold.loc[fold, PSE_NAME]}, step=step)
            run.log_frame(per_fold[[candidate.name, PSE_NAME]], "fold_mae.csv")
            run.log_frame(predictions[predictions["model"] == candidate.name], "cv_predictions.parquet")
