"""Prognoza zapotrzebowania na jutro (24 wartości): od świeżych danych do pliku z wynikiem.

Kroki (python -m kse_forecast forecast):
1. dociągnięcie danych PSE i archiwalnych prognoz pogody do wczoraj,
2. nauczenie wybranego modelu (ensemble) od nowa na wszystkich danych,
3. pogoda na dziś i jutro z najnowszej prognozy Open-Meteo,
4. cechy dla jutra i prognoza; obok zapisujemy prognozę PSE (jeśli już opublikowana).

Model uczymy przy każdym uruchomieniu. Przepis (cechy, hiperparametry, 15 modeli) jest zamrożony
od testu na holdoucie, zmieniają się tylko dane, na których się uczy. Na holdoucie model uczony
raz, na danych do 31.08, zaniżał (bias +260 MW, w listopadzie +484, w grudniu +126), a w CV,
gdzie uczył się od nowa co miesiąc, bias był mniejszy (+50). Hipoteza (niesprawdzona): część tego
zaniżania to starzenie się modelu. Nie wiemy, czy codzienne douczanie je usunie, ale nic nie
kosztuje: trening trwa ok. 2 min, a prognoza korzysta wtedy z najświeższych danych.
"""

import logging
import time

import pandas as pd

from kse_forecast import config
from kse_forecast.config import BENCHMARK, LOCAL_TZ, TARGET
from kse_forecast.features import build_features, build_forecast_features, day_hours_utc, hourly_load
from kse_forecast.models import CANDIDATES
from kse_forecast.pse import fetch_day, make_session, update_load
from kse_forecast.tracking import Run, model_params, start_run
from kse_forecast.weather import fetch_weather, update_weather, weighted_average

logger = logging.getLogger(__name__)

MODEL_NAME = "ensemble"


def tomorrow() -> str:
    """Jutrzejsza data w czasie polskim, np. '2026-12-28'."""
    return (pd.Timestamp.now(tz=LOCAL_TZ).normalize() + pd.Timedelta(days=1)).strftime("%Y-%m-%d")


def forecast_weather(history: pd.DataFrame, day: str) -> pd.DataFrame:
    """Pogoda dla Polski: archiwalne prognozy (jak w treningu) + najnowsza prognoza na resztę.

    Godziny, które są w archiwum (do wczoraj), bierzemy z archiwum, czyli tak samo jak w treningu.
    Dziś i jutro uzupełnia najnowsza prognoza tego samego modelu pogodowego (Forecast API).
    Archiwalne prognozy z 48 h wyprzedzeniem dla przyszłych godzin nie mają jasnego znaczenia
    (sprawdzone: API zwraca je także dla dni, dla których takiej prognozy jeszcze nie wydano).
    Najnowsza prognoza na jutro ma wyprzedzenie ok. 16–40 h, więc jest nieco dokładniejsza niż
    ta z treningu (48 h). To bezpieczny kierunek: model dostaje pogodę nie gorszą niż przy nauce.
    """
    hours = day_hours_utc(day)
    start = (hours[0] - pd.Timedelta(days=3)).strftime("%Y-%m-%d")  # 72 h na bezwładność cieplną
    latest = weighted_average(fetch_weather(start, hours[-1].strftime("%Y-%m-%d"), source="latest"))
    latest = latest[latest.index > history.index.max()]
    return pd.concat([history, latest]).sort_index()


def pse_forecast(day: str) -> pd.Series:
    """Oficjalna prognoza PSE na tę dobę (godzinowa, MW). PSE publikuje ją dzień wcześniej
    ok. 9:00, więc przy wcześniejszym uruchomieniu wynik jest pusty (NaN)."""
    rows = fetch_day(day, make_session())
    hours = day_hours_utc(day)
    if not rows:
        logger.info("PSE nie opublikowało jeszcze prognozy na %s", day)
        return pd.Series(float("nan"), index=hours)
    df = pd.DataFrame(rows)
    df["load_actual"] = df["load_actual"].astype(float)  # dla przyszłej doby same puste wartości
    return hourly_load(df)[BENCHMARK].reindex(hours)


def run_forecast(day: str | None = None, update: bool = True) -> pd.DataFrame:
    """Cała ścieżka prognozy na jedną dobę. Zwraca tabelę i zapisuje ją do data/forecasts/."""
    day = day or tomorrow()
    if update:
        update_load(config.LOAD_RAW_PATH)
        update_weather(config.WEATHER_FORECAST_RAW_PATH, source="forecast")

    load = pd.read_parquet(config.LOAD_RAW_PATH)
    history = weighted_average(pd.read_parquet(config.WEATHER_FORECAST_RAW_PATH))
    train = build_features(load, history)

    candidate = next(c for c in CANDIDATES if c.name == MODEL_NAME)
    with start_run("daily_forecast", f"forecast_{day}", tags={"kind": "forecast", "day": day}) as run:
        result, model, minutes = _train_and_predict(candidate, load, history, train, day)
        try:  # dziennik jest dodatkiem: żaden jego błąd nie może zatrzymać prognozy
            _log_forecast(run, candidate, model, result, train, day, minutes)
        except Exception as exc:
            logger.warning("MLflow: dziennik prognozy nie powiódł się (%s)", exc)
    return result


def _train_and_predict(candidate, load, history, train, day):
    logger.info("Trening %s na %d h (%s – %s)", MODEL_NAME, len(train), train.index.min(), train.index.max())
    started = time.perf_counter()
    model = candidate.make_model().fit(train[candidate.features], train[TARGET])
    minutes = (time.perf_counter() - started) / 60
    logger.info("Trening zajął %.1f min", minutes)

    features = build_forecast_features(load, forecast_weather(history, day), day)
    result = pd.DataFrame(
        {
            "time_local": features.index.tz_convert(LOCAL_TZ),
            "forecast_mw": model.predict(features[candidate.features]).round(0),
            "pse_forecast_mw": pse_forecast(day).to_numpy(),
            "temperature_c": features["temperature_2m"].round(1).to_numpy(),
        },
        index=features.index.rename("time_utc"),
    )
    result["model"] = MODEL_NAME
    result["trained_until_utc"] = train.index.max()
    result["created_at_utc"] = pd.Timestamp.now(tz="UTC").floor("s")

    config.FORECASTS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.FORECASTS_DIR / f"forecast_{day}.csv"
    result.to_csv(path)
    logger.info("Zapisano %s", path)
    return result, model, minutes


def _log_forecast(run: Run, candidate, model, result: pd.DataFrame, train: pd.DataFrame, day, minutes):
    """Dziennik MLflow (jeśli włączony): ustawienia, okres treningu, prognoza i nauczony model.
    Wywoływane po zapisaniu prognozy, więc nie może zmienić jej liczb."""
    if not run.active:
        return
    run.log_params(
        model_params(candidate)
        | {
            "day": day,
            "train_start_utc": str(train.index.min()),
            "train_end_utc": str(train.index.max()),
            "train_hours": len(train),
        }
    )
    forecast, pse = result["forecast_mw"], result["pse_forecast_mw"]
    run.log_metrics(
        {
            "train_minutes": minutes,
            "forecast_mean_mw": forecast.mean(),
            "forecast_min_mw": forecast.min(),
            "forecast_max_mw": forecast.max(),
            "pse_forecast_mean_mw": pse.mean(),
            # różnica nasza − PSE (średnia bezwzględna z 24 h); pusta, gdy PSE jeszcze nie opublikowało
            "mean_abs_diff_vs_pse_mw": (forecast - pse).abs().mean(),
        }
    )
    run.log_artifact(config.FORECASTS_DIR / f"forecast_{day}.csv")
    run.log_model(model)
