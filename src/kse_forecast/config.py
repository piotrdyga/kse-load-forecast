"""Stałe projektu w jednym miejscu: ścieżki, strefa czasowa, podział danych.

Dzięki temu żaden moduł ani notebook nie ma wpisanych na sztywno ścieżek typu "../data/raw".
"""

import os
from pathlib import Path

import pandas as pd

# src/kse_forecast/config.py -> parents[2] to katalog główny projektu
PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"  # dane dokładnie tak, jak przyszły z API
PROCESSED_DIR = DATA_DIR / "processed"  # dane przetworzone, gotowe dla modelu

LOAD_RAW_PATH = RAW_DIR / "kse_load.parquet"
WEATHER_RAW_PATH = RAW_DIR / "weather_cities.parquet"  # pogoda faktyczna
WEATHER_FORECAST_RAW_PATH = RAW_DIR / "weather_forecast_cities.parquet"  # archiwalne prognozy pogody
# Główna tabela cech: pogoda z PROGNOZY (to wiemy w chwili prognozy). Na niej trenujemy i oceniamy.
FEATURES_PATH = PROCESSED_DIR / "features.parquet"
# Ta sama tabela z pogodą FAKTYCZNĄ: tylko do pokazania, ile kosztuje niepewność prognozy pogody.
FEATURES_ACTUAL_WEATHER_PATH = PROCESSED_DIR / "features_actual_weather.parquet"
# Prognozy na kolejne doby (python -m kse_forecast forecast), jeden plik CSV na dobę.
FORECASTS_DIR = DATA_DIR / "forecasts"

LOCAL_TZ = "Europe/Warsaw"
DATA_START = "2024-06-14"  # od tego dnia API PSE udostępnia dane kse-load

TARGET = "load_actual"  # to prognozujemy [MW]
BENCHMARK = "load_fcst"  # prognoza PSE [MW]: tylko do porównania, NIGDY jako cecha modelu

# --- Podział danych -------------------------------------------------------------------------
# Holdout: ostatni fragment danych odłożony na jedną, końcową ocenę wybranego modelu.
# Nie używamy go ani w EDA, ani przy wyborze modelu i parametrów.
HOLDOUT_START = pd.Timestamp("2026-09-01", tz=LOCAL_TZ)

# Walidacja krzyżowa (expanding window): każdy miesiąc od CV_FIRST_TEST_MONTH do holdoutu jest
# raz zbiorem testowym, a model uczy się na wszystkim, co było przed nim.
# Pierwszy fold ma ok. 12 miesięcy historii, czyli model widzi pełny cykl roczny.
CV_FIRST_TEST_MONTH = pd.Timestamp("2025-07-01", tz=LOCAL_TZ)

# --- Google Cloud: BigQuery ------------------------------------------------------------------
# Identyfikator projektu GCP nie jest tajny (logowanie idzie przez Application Default
# Credentials z gcloud, poza repo). Zmienna środowiskowa pozwala podpiąć inny projekt.
GCP_PROJECT = os.environ.get("KSE_GCP_PROJECT", "kse-load-forecast")
# Surowa warstwa: dane dokładnie jak w data/raw, pod dbt. Lokalizacji zbioru nie da się
# później zmienić; EU (multi-region) ma najwięcej funkcji BigQuery i trzyma dane w UE.
BQ_RAW_DATASET = "kse_raw"
BQ_LOCATION = "EU"
