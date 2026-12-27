"""Dziennik MLflow (tracking.py) jest opcjonalny: bez serwera i przy błędach nie może nic zepsuć.

Zamiast prawdziwego mlflow podstawiamy prosty moduł, który zapisuje wywołania, więc testy
działają bez pakietu mlflow (na PC go nie instalujemy).
"""

import sys
import types

import pandas as pd
import pytest

from kse_forecast import tracking
from kse_forecast.models import CANDIDATES


class FakeMlflow(types.ModuleType):
    def __init__(self, fail_on: str | None = None):
        super().__init__("mlflow")
        self.calls: list[tuple] = []
        self.fail_on = fail_on

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def record(*args, **kwargs):
            if name == self.fail_on:
                raise RuntimeError("serwer padł")
            self.calls.append((name, args, kwargs))

        return record


@pytest.fixture
def fake(monkeypatch):
    module = FakeMlflow()
    monkeypatch.setitem(sys.modules, "mlflow", module)
    monkeypatch.setenv(tracking.URI_ENV, "sqlite:///nie-uzywane.db")  # nie http: bez testu serwera
    return module


def test_disabled_without_env(monkeypatch):
    monkeypatch.delenv(tracking.URI_ENV, raising=False)
    with tracking.start_run("cv", "x") as run:
        assert not run.active
        run.log_params({"a": 1})  # nic nie robi i nie rzuca
        run.log_metrics({"mae": 1.0})


def test_disabled_when_server_down(monkeypatch):
    monkeypatch.setenv(tracking.URI_ENV, "http://127.0.0.1:9")  # nikt tu nie słucha
    with tracking.start_run("cv", "x") as run:
        assert not run.active


def test_logs_when_enabled(fake):
    with tracking.start_run("cv", "x", tags={"kind": "cv"}) as run:
        assert run.active
        run.log_params({"features": ["a", "b"], "n": 2})
        run.log_metrics({"mae": 400, "pse": float("nan")})
    names = [c[0] for c in fake.calls]
    assert names == ["set_experiment", "start_run", "log_params", "log_metrics", "end_run"]
    assert fake.calls[2][1][0] == {"features": '["a", "b"]', "n": 2}
    assert fake.calls[3][1][0] == {"mae": 400.0}  # NaN pomijamy
    assert fake.calls[-1][2] == {"status": "FINISHED"}


def test_error_in_mlflow_does_not_raise(fake):
    fake.fail_on = "log_params"
    with tracking.start_run("cv", "x") as run:
        run.log_params({"a": 1})
        assert not run.active  # po pierwszym błędzie dziennik się wyłącza
        run.log_metrics({"mae": 1.0})
    assert "log_metrics" not in [c[0] for c in fake.calls]


def test_error_in_body_propagates_and_marks_failed(fake):
    with pytest.raises(ValueError), tracking.start_run("cv", "x"):
        raise ValueError("błąd treningu")
    assert fake.calls[-1] == ("end_run", (), {"status": "FAILED"})


def test_model_params_ensemble():
    params = tracking.model_params(next(c for c in CANDIDATES if c.name == "ensemble"))
    assert params["n_seeds"] == 5
    assert "xgb.n_estimators" in params and "mlp.hidden" in params
    assert not any(k.startswith("rf.") for k in params)


def test_log_cv_one_run_per_candidate(fake):
    index = pd.date_range("2025-07-01", periods=4, freq="h", tz="UTC")
    rows = []
    for model, pred in [("pse", 90.0), ("naive_week", 110.0)]:
        for fold in ["2025-07", "2025-08"]:
            part = {"model": model, "fold": fold, "y_true": 100.0, "y_pred": pred}
            rows.append(pd.DataFrame(part, index=index))
    predictions = pd.concat(rows)
    candidate = next(c for c in CANDIDATES if c.name == "naive_week")
    tracking.log_cv(predictions, [candidate], pd.DataFrame(index=index))
    metrics = [c[1][0] for c in fake.calls if c[0] == "log_metrics"]
    assert metrics[0]["mae"] == 10.0 and metrics[0]["pse_mae"] == 10.0
    assert len(metrics) == 3  # podsumowanie + 2 foldy
