"""Pogoda godzinowa z Open-Meteo dla 8 dużych miast i jej średnia ważona dla Polski.

Dwa źródła:
- "actual": pogoda faktyczna (archiwum Open-Meteo), tylko do porównania,
- "forecast": archiwalne PROGNOZY pogody (Previous Runs API), czyli to, co model pogodowy
  przewidywał z wyprzedzeniem FORECAST_LEAD_DAYS dób. Na nich trenujemy i oceniamy model,
  bo tylko prognozę pogody znamy w chwili robienia prognozy zapotrzebowania na jutro.
"""

import logging
from pathlib import Path
from typing import Literal

import pandas as pd
import requests

from kse_forecast.config import DATA_START, LOCAL_TZ
from kse_forecast.pse import make_session

logger = logging.getLogger(__name__)

WeatherSource = Literal["actual", "forecast"]

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
PREVIOUS_RUNS_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
TIMEOUT = 120

# Przypięty model pogodowy: domyślny "best_match" sam wybiera i miesza modele, a jego wynik
# zmienia się w czasie (sprawdzone: w 2024 r. = ECMWF, w 2025 r. już nie). ECMWF IFS ma archiwum
# prognoz od początku danych PSE i jest dostępny także w zwykłym Forecast API (produkcja).
FORECAST_MODEL = "ecmwf_ifs025"

# Model zapasowy: ten sam ECMWF IFS w wyższej rozdzielczości (9 km), z tym samym wyprzedzeniem.
# Uzupełnia tylko wartości, których brakuje w modelu głównym (np. w archiwum brak zachmurzenia
# 17-22.04.2026). Sprawdzone na Warszawie (II-IV 2026): korelacja zachmurzenia z modelem głównym 0,76,
# błąd wobec pogody faktycznej MAE 21,7 pp (model główny 24,0 pp). Prognoza ECMWF sprzed 4 dni była
# wyraźnie gorsza (korelacja 0,45). To nadal prognoza sprzed 48 h, więc bez data leakage.
# W produkcji chroni to przed sytuacją, w której jedna zmienna nie przyjdzie z modelu głównego.
FALLBACK_MODEL = "ecmwf_ifs"

# Wyprzedzenie prognozy: wartość przewidziana 48 h przed daną godziną. Prognozę na jutro robimy
# dziś rano, więc dla późnych godzin jutra prawdziwe wyprzedzenie to ok. 40 h. 24 h (previous_day1)
# dawałoby modelowi lepszą pogodę, niż będzie znał w rzeczywistości. 48 h to wariant ostrożny,
# spójny z najkrótszym lagiem zapotrzebowania (też 48 h).
FORECAST_LEAD_DAYS = 2

# Archiwum Open-Meteo uzupełnia ostatnie dni z opóźnieniem, więc przy aktualizacji
# pobieramy ponownie cały ostatni tydzień.
REFETCH_DAYS = 7

# miasto: (szerokość, długość, ludność w tys.). Ludność (przybliżona) służy jako waga.
CITIES = {
    "Warszawa": (52.23, 21.01, 1860),
    "Krakow": (50.06, 19.94, 800),
    "Wroclaw": (51.11, 17.03, 670),
    "Lodz": (51.76, 19.46, 650),
    "Poznan": (52.41, 16.93, 540),
    "Gdansk": (54.35, 18.65, 490),
    "Szczecin": (53.43, 14.55, 390),
    "Katowice": (50.26, 19.02, 280),
}

VARIABLES = [
    "temperature_2m",  # temperatura [°C]
    "apparent_temperature",  # temperatura odczuwalna [°C]
    "shortwave_radiation",  # nasłonecznienie [W/m²], ważne przez fotowoltaikę
    "cloud_cover",  # zachmurzenie [%]
    "wind_speed_10m",  # wiatr [km/h]
    "precipitation",  # opad [mm]
]


def _forecast_name(variable: str) -> str:
    """Nazwa zmiennej w Previous Runs API, np. temperature_2m -> temperature_2m_previous_day2."""
    return f"{variable}_previous_day{FORECAST_LEAD_DAYS}"


def fetch_city(
    name: str,
    lat: float,
    lon: float,
    start: str,
    end: str,
    session: requests.Session,
    source: WeatherSource = "actual",
) -> pd.DataFrame:
    """Pogoda godzinowa (UTC) dla jednego miasta. Kolumny mają te same nazwy dla obu źródeł.

    Dla prognozy braki w modelu głównym uzupełniamy tą samą zmienną z modelu zapasowego.
    """
    params = {"latitude": lat, "longitude": lon, "start_date": start, "end_date": end, "timezone": "UTC"}
    if source == "actual":
        df = _request(ARCHIVE_URL, {**params, "hourly": ",".join(VARIABLES)}, session)
    else:
        params["hourly"] = ",".join(_forecast_name(v) for v in VARIABLES)
        df = _request(PREVIOUS_RUNS_URL, {**params, "models": FORECAST_MODEL}, session)
        missing = int(df[VARIABLES].isna().sum().sum())
        if missing:
            fallback = _request(PREVIOUS_RUNS_URL, {**params, "models": FALLBACK_MODEL}, session)
            df[VARIABLES] = df[VARIABLES].fillna(fallback[VARIABLES])
            filled = missing - int(df[VARIABLES].isna().sum().sum())
            logger.info("%s: %d wartości z %s uzupełniono z %s", name, filled, FORECAST_MODEL, FALLBACK_MODEL)

    df = df.reset_index()
    df["city"] = name
    return df


def _request(url: str, params: dict, session: requests.Session) -> pd.DataFrame:
    """Jedno zapytanie do Open-Meteo -> tabela z indeksem czasu (UTC)."""
    response = session.get(url, params=params, timeout=TIMEOUT)
    response.raise_for_status()
    df = pd.DataFrame(response.json()["hourly"])
    # Zmienne prognozy dostają zwykłe nazwy, żeby dalsza część pipeline'u (średnia ważona,
    # cechy, modele) działała bez zmian niezależnie od źródła.
    df = df.rename(columns={_forecast_name(v): v for v in VARIABLES})
    df["time"] = pd.to_datetime(df["time"], utc=True)
    return df.set_index("time")


def fetch_weather(
    start: str, end: str, session: requests.Session | None = None, source: WeatherSource = "actual"
) -> pd.DataFrame:
    """Pogoda dla wszystkich miast w jednej długiej tabeli (wiersz = miasto + godzina)."""
    session = session or make_session()
    frames = [
        fetch_city(name, lat, lon, start, end, session, source) for name, (lat, lon, _) in CITIES.items()
    ]
    # Ostatnie godziny archiwum bywają jeszcze puste, więc ich nie zapisujemy.
    return pd.concat(frames, ignore_index=True).dropna(subset=VARIABLES, how="all")


def weighted_average(df: pd.DataFrame) -> pd.DataFrame:
    """Jedna „pogoda dla Polski”: średnia z miast ważona liczbą ludności.

    Bierzemy tylko godziny, w których są dane ze WSZYSTKICH miast. Gdyby brakowało np. Warszawy,
    średnia z pozostałych miast po cichu zmieniłaby znaczenie (inne wagi), więc lepiej taką
    godzinę pominąć.
    """
    complete = df.dropna(subset=VARIABLES)
    cities_per_hour = complete.groupby("time")["city"].transform("nunique")
    complete = complete[cities_per_hour == len(CITIES)]

    weights = complete["city"].map({name: pop for name, (_, _, pop) in CITIES.items()})
    weighted = complete[VARIABLES].mul(weights, axis=0)
    weighted["weight"] = weights
    sums = weighted.groupby(complete["time"]).sum()
    return sums[VARIABLES].div(sums["weight"], axis=0)


def update_weather(path: Path, end: str | None = None, source: WeatherSource = "actual") -> pd.DataFrame:
    """Dociąga brakujące dni pogody do pliku parquet (albo pobiera całość, jeśli pliku nie ma)."""
    end = end or (pd.Timestamp.now(tz=LOCAL_TZ).normalize() - pd.Timedelta(days=1)).strftime("%Y-%m-%d")

    if path.exists():
        existing = pd.read_parquet(path)
        start_ts = existing["time"].max().normalize() - pd.Timedelta(days=REFETCH_DAYS)
        start = start_ts.strftime("%Y-%m-%d")
        existing = existing[existing["time"] < start_ts]
    else:
        existing, start = None, DATA_START

    logger.info("Open-Meteo (%s): pobieram %s -> %s", source, start, end)
    new = fetch_weather(start, end, source=source)
    df = pd.concat([existing, new], ignore_index=True) if existing is not None else new
    df = df.drop_duplicates(subset=["time", "city"], keep="last").sort_values(["city", "time"])

    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    logger.info("Open-Meteo (%s): zapisano %d wierszy (do %s)", source, len(df), df["time"].max())
    return df
