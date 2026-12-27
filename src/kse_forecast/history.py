"""Wcześniejsze wyniki (sprzed MLflow) przepisane do dziennika jako przebiegi IMPORTOWANE.

python -m kse_forecast import-history

To nie są nowe obliczenia: liczby pochodzą z CLAUDE.md (notebook 02 z 2026-12-02, eksperymenty
i test na holdoucie z 2026-12-26). Trafiają do osobnego eksperymentu `imported_history`
z tagiem imported=true i nazwą zaczynającą się od "[import]", żeby nikt nie wziął ich za
przebiegi policzone w MLflow. Holdoutu nie liczymy ponownie (ocena była jedna i zostaje jedna).
"""

import logging

logger = logging.getLogger(__name__)

EXPERIMENT = "imported_history"

# (nazwa, opis źródła, parametry, metryki)
CV_2026_12_02 = "CV 14 foldów (2025-07 … 2026-08), notebook 02 z 2026-12-02, ręczne parametry, ziarno 42"
RESULTS = [
    *[
        (name, CV_2026_12_02, {"stage": "cv", "seed": 42, "hyperparams": "manual"}, metrics)
        for name, metrics in [
            ("pse", {"mae": 433, "bias": -157}),
            ("ensemble", {"mae": 438, "bias": 57, "folds_better_than_pse": 8}),
            ("mlp_ratio", {"mae": 468, "bias": 73, "folds_better_than_pse": 7}),
            ("mlp", {"mae": 477, "bias": 60, "folds_better_than_pse": 7}),
            ("xgboost_ratio", {"mae": 509, "bias": 37, "folds_better_than_pse": 6}),
            ("xgboost", {"mae": 520, "bias": 113, "folds_better_than_pse": 2}),
            ("random_forest", {"mae": 564, "bias": 86, "folds_better_than_pse": 3}),
            ("random_forest_ratio", {"mae": 572, "bias": 23, "folds_better_than_pse": 3}),
            ("naive_week", {"mae": 990, "bias": 5, "folds_better_than_pse": 0}),
        ]
    ],
    (
        "ensemble",
        "CV 14 foldów, 2026-12-26: parametry strojone (Optuna), 1 ziarno, średnia z 3 ziaren (42, 1, 2)",
        {"stage": "cv", "hyperparams": "tuned", "n_seeds": 1},
        {"mae": 431.6, "mae_seed_std": 9.3, "bias": 58},
    ),
    (
        "ensemble",
        "CV 14 foldów, 2026-12-26: parametry strojone, każdy składnik na 5 ziarnach (wybrany model), "
        "średnia z 3 powtórzeń",
        {"stage": "cv", "hyperparams": "tuned", "n_seeds": 5},
        {"mae": 419.1, "mae_seed_std": 1.7, "bias": 50, "mae_winter": 502, "mae_not_winter": 397},
    ),
    (
        "ensemble",
        "Holdout 1.09–25.12.2026 (2785 h), jedyna końcowa ocena z 2026-12-26, model z commitu 9fb4fac",
        {"stage": "holdout", "hyperparams": "tuned", "n_seeds": 5},
        {"mae": 408, "bias": 260, "pse_mae": 403, "pse_bias": -186, "mae_ordinary_days": 399},
    ),
]


def import_history() -> int:
    """Zapisuje RESULTS do MLflow (raz: jeśli eksperyment ma już przebiegi, nic nie robi)."""
    import mlflow

    experiment = mlflow.set_experiment(EXPERIMENT)
    if not mlflow.search_runs([experiment.experiment_id], max_results=1).empty:
        logger.info("Eksperyment %s ma już przebiegi, pomijam import", EXPERIMENT)
        return 0
    for name, source, params, metrics in RESULTS:
        stage = params["stage"]
        tags = {"imported": "true", "source": source, "mlflow.note.content": f"IMPORT z CLAUDE.md: {source}"}
        with mlflow.start_run(run_name=f"[import] {stage} {name}", tags=tags):
            mlflow.log_params({"model": name, **params})
            mlflow.log_metrics({k: float(v) for k, v in metrics.items()})
    return len(RESULTS)
