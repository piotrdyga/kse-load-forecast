"""Wiersz poleceń projektu.

python -m kse_forecast update-data     # dociąga nowe dane z PSE i Open-Meteo
python -m kse_forecast build-features  # buduje tabelę cech
python -m kse_forecast cv              # walidacja krzyżowa wszystkich kandydatów
python -m kse_forecast tune            # strojenie hiperparametrów w CV (Optuna), ok. 1 h
python -m kse_forecast holdout         # JEDNA końcowa ocena wybranego modelu na holdoucie
python -m kse_forecast forecast        # świeże dane, trening i prognoza na jutro (24 h)
python -m kse_forecast load-bq         # surowe dane do BigQuery (pełne odświeżenie)
python -m kse_forecast import-history  # dawne wyniki (CLAUDE.md) do MLflow, jako import
python -m kse_forecast health-check    # status modelu z BigQuery, wpis do alarmu przy zmianie
"""

import argparse
import logging

import pandas as pd

from kse_forecast import config
from kse_forecast.bq import RAW_TABLES
from kse_forecast.evaluation import cross_validate, summarize
from kse_forecast.features import build_features
from kse_forecast.models import CANDIDATES
from kse_forecast.pse import update_load
from kse_forecast.validation import monthly_folds, split_holdout
from kse_forecast.weather import update_weather, weighted_average

logger = logging.getLogger("kse_forecast")


def cmd_update_data(args: argparse.Namespace) -> None:
    update_load(config.LOAD_RAW_PATH, end=args.end)
    update_weather(config.WEATHER_FORECAST_RAW_PATH, end=args.end, source="forecast")
    update_weather(config.WEATHER_RAW_PATH, end=args.end, source="actual")


def cmd_build_features(args: argparse.Namespace) -> None:
    load = pd.read_parquet(config.LOAD_RAW_PATH)
    config.PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    for weather_path, features_path in [
        (config.WEATHER_FORECAST_RAW_PATH, config.FEATURES_PATH),
        (config.WEATHER_RAW_PATH, config.FEATURES_ACTUAL_WEATHER_PATH),
    ]:
        weather = weighted_average(pd.read_parquet(weather_path))
        features = build_features(load, weather)
        features.to_parquet(features_path)
        logger.info(
            "%s: %d wierszy, %s -> %s",
            features_path.name,
            len(features),
            features.index.min(),
            features.index.max(),
        )


def cmd_cv(args: argparse.Namespace) -> None:
    from kse_forecast.tracking import log_cv

    dev, _ = split_holdout(pd.read_parquet(config.FEATURES_PATH))  # holdoutu nie dotykamy
    candidates = [c for c in CANDIDATES if not args.model or c.name in args.model]
    predictions = cross_validate(dev, candidates, monthly_folds())
    print(summarize(predictions).to_string())
    log_cv(predictions, candidates, dev)  # dziennik MLflow, jeśli włączony (tracking.py)


def cmd_tune(args: argparse.Namespace) -> None:
    from kse_forecast import tuning  # import tutaj: optuna potrzebna tylko do strojenia

    # Liczba prób na model dobrana tak, żeby całość trwała ok. godziny (sieć jest najwolniejsza).
    default_trials = {"random_forest": 30, "xgboost": 40, "mlp": 25}
    for model in tuning.MODELS if args.model == "all" else [args.model]:
        study = tuning.tune(model, args.trials or default_trials[model], study_name=args.study)
        print(study.trials_dataframe().sort_values("value").head(5).to_string())
        print(f"{model}: najlepsze parametry {study.best_params}, MAE {study.best_value:.1f} MW")
        if not args.study:  # badania testowe (z własną nazwą) nie nadpisują hyperparams.json
            tuning.save_best(study, model)


def cmd_holdout(args: argparse.Namespace) -> None:
    """Końcowa ocena: model uczy się raz na całym zbiorze deweloperskim (do HOLDOUT_START)
    i prognozuje cały holdout. Robimy to raz, po zamrożeniu modelu; wyniku nie używamy
    do żadnych dalszych zmian modelu."""
    from kse_forecast.config import BENCHMARK, LOCAL_TZ, TARGET
    from kse_forecast.evaluation import PSE_NAME, metrics

    dev, holdout = split_holdout(pd.read_parquet(config.FEATURES_PATH))
    candidate = next(c for c in CANDIDATES if c.name == args.model)
    logger.info(
        "Holdout %s: trening %s – %s, test %s – %s (%d h)",
        candidate.name,
        dev.index.min(),
        dev.index.max(),
        holdout.index.min(),
        holdout.index.max(),
        len(holdout),
    )
    model = candidate.make_model().fit(dev[candidate.features], dev[TARGET])
    pred = pd.DataFrame(
        {
            "y_true": holdout[TARGET],
            candidate.name: model.predict(holdout[candidate.features]),
            PSE_NAME: holdout[BENCHMARK],
        }
    )
    pred.to_parquet(config.PROCESSED_DIR / "holdout_predictions.parquet")

    local = holdout.index.tz_convert(LOCAL_TZ)
    special = (holdout[["is_holiday", "is_bridge_day", "is_christmas_period"]].sum(axis=1) > 0).to_numpy()
    groups = {"all": slice(None), "atypical days": special, "ordinary days": ~special}
    groups |= {month: (local.strftime("%Y-%m") == month) for month in sorted(set(local.strftime("%Y-%m")))}
    rows = {}
    for group, mask in groups.items():
        part = pred[mask]
        for name in [candidate.name, PSE_NAME]:
            m = metrics(part["y_true"], part[name])
            rows[(group, name)] = {**m.to_dict(), "hours": len(part)}
    print(pd.DataFrame(rows).T.round(1).to_string())


def cmd_forecast(args: argparse.Namespace) -> None:
    from kse_forecast.forecast import run_forecast

    result = run_forecast(day=args.day, update=not args.no_update)
    table = result[["time_local", "forecast_mw", "pse_forecast_mw", "temperature_c"]]
    print(table.assign(time_local=table["time_local"].dt.strftime("%Y-%m-%d %H:%M")).to_string(index=False))


def _use_system_certificates() -> None:
    """Opcjonalnie: certyfikaty z magazynu systemu (np. gdy antywirus podmienia certyfikaty
    HTTPS). Weryfikacja zostaje włączona; bez pakietu działa zwykły certifi."""
    try:
        import truststore

        truststore.inject_into_ssl()
    except ImportError:
        pass


def cmd_load_bq(args: argparse.Namespace) -> None:
    from google.auth.exceptions import DefaultCredentialsError

    from kse_forecast.bq import load_raw

    _use_system_certificates()
    try:
        counts = load_raw(tables=args.table)
    except DefaultCredentialsError:
        raise SystemExit(
            "Brak logowania do Google Cloud. Uruchom raz: gcloud auth application-default login"
        ) from None
    for name, rows in counts.items():
        print(f"{config.GCP_PROJECT}.{config.BQ_RAW_DATASET}.{name}: {rows} wierszy")


def cmd_import_history(args: argparse.Namespace) -> None:
    from kse_forecast.history import EXPERIMENT, import_history
    from kse_forecast.tracking import mlflow_or_none

    if mlflow_or_none() is None:
        raise SystemExit("MLflow niedostępne: uruchom w kontenerze (docker compose run --rm forecast ...)")
    print(f"{EXPERIMENT}: zaimportowano {import_history()} przebiegów")


def cmd_health_check(args: argparse.Namespace) -> None:
    from kse_forecast.health import check_status, weekly_summary

    _use_system_certificates()
    # Sam alarm nie może zatrzymać prognozy: błąd tylko w logu (poziom ERROR), kod wyjścia 0.
    try:
        weekly_summary() if args.weekly else check_status()
    except Exception:
        logger.exception("health-check nie powiódł się (prognoza i tabele są już gotowe)")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="kse_forecast", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    update = sub.add_parser("update-data", help="dociąga dane z PSE i Open-Meteo")
    update.add_argument("--end", help="ostatni dzień do pobrania (YYYY-MM-DD), domyślnie wczoraj")
    update.set_defaults(func=cmd_update_data)

    sub.add_parser("build-features", help="buduje tabelę cech").set_defaults(func=cmd_build_features)
    cv_parser = sub.add_parser("cv", help="walidacja krzyżowa kandydatów")
    cv_parser.add_argument(
        "--model",
        action="append",
        choices=[c.name for c in CANDIDATES],
        help="tylko wybrany kandydat (można powtórzyć), domyślnie wszyscy",
    )
    cv_parser.set_defaults(func=cmd_cv)

    tune_parser = sub.add_parser("tune", help="strojenie hiperparametrów w CV (Optuna)")
    tune_parser.add_argument("--model", choices=["all", "random_forest", "xgboost", "mlp"], default="all")
    tune_parser.add_argument("--trials", type=int, help="liczba prób na model (domyślnie 25–40)")
    tune_parser.add_argument("--study", help="nazwa badania testowego (nie zapisuje parametrów)")
    tune_parser.set_defaults(func=cmd_tune)

    holdout_parser = sub.add_parser("holdout", help="jedna końcowa ocena na holdoucie")
    holdout_parser.add_argument("--model", default="ensemble", help="nazwa kandydata (domyślnie ensemble)")
    holdout_parser.set_defaults(func=cmd_holdout)

    forecast_parser = sub.add_parser("forecast", help="świeże dane, trening i prognoza na jutro")
    forecast_parser.add_argument("--day", help="doba do prognozy (YYYY-MM-DD), domyślnie jutro")
    forecast_parser.add_argument("--no-update", action="store_true", help="bez pobierania nowych danych")
    forecast_parser.set_defaults(func=cmd_forecast)

    bq_parser = sub.add_parser("load-bq", help="surowe dane do BigQuery (pełne odświeżenie)")
    bq_parser.add_argument(
        "--table", action="append", choices=list(RAW_TABLES), help="tylko wybrana tabela (można powtórzyć)"
    )
    bq_parser.set_defaults(func=cmd_load_bq)

    sub.add_parser("import-history", help="dawne wyniki z CLAUDE.md do MLflow (jako import)").set_defaults(
        func=cmd_import_history
    )

    health_parser = sub.add_parser("health-check", help="status modelu, wpis do alarmu przy zmianie")
    health_parser.add_argument("--weekly", action="store_true", help="zawsze krótki stan (cotygodniowy SMS)")
    health_parser.set_defaults(func=cmd_health_check)

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args.func(args)


if __name__ == "__main__":
    main()
