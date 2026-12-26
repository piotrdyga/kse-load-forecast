"""Wiersz poleceń projektu.

python -m kse_forecast update-data     # dociąga nowe dane z PSE i Open-Meteo
python -m kse_forecast build-features  # buduje tabelę cech
python -m kse_forecast cv              # walidacja krzyżowa wszystkich kandydatów
python -m kse_forecast tune            # strojenie hiperparametrów w CV (Optuna), ok. 1 h
"""

import argparse
import logging

import pandas as pd

from kse_forecast import config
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
    dev, _ = split_holdout(pd.read_parquet(config.FEATURES_PATH))  # holdoutu nie dotykamy
    predictions = cross_validate(dev, CANDIDATES, monthly_folds())
    print(summarize(predictions).to_string())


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


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="kse_forecast", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)

    update = sub.add_parser("update-data", help="dociąga dane z PSE i Open-Meteo")
    update.add_argument("--end", help="ostatni dzień do pobrania (YYYY-MM-DD), domyślnie wczoraj")
    update.set_defaults(func=cmd_update_data)

    sub.add_parser("build-features", help="buduje tabelę cech").set_defaults(func=cmd_build_features)
    sub.add_parser("cv", help="walidacja krzyżowa kandydatów").set_defaults(func=cmd_cv)

    tune_parser = sub.add_parser("tune", help="strojenie hiperparametrów w CV (Optuna)")
    tune_parser.add_argument("--model", choices=["all", "random_forest", "xgboost", "mlp"], default="all")
    tune_parser.add_argument("--trials", type=int, help="liczba prób na model (domyślnie 25–40)")
    tune_parser.add_argument("--study", help="nazwa badania testowego (nie zapisuje parametrów)")
    tune_parser.set_defaults(func=cmd_tune)

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    args.func(args)


if __name__ == "__main__":
    main()
