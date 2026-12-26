import pandas as pd
import pytest

from kse_forecast.pse import fetch_day, validate_load
from kse_forecast.weather import (
    CITIES,
    FALLBACK_MODEL,
    FORECAST_LEAD_DAYS,
    FORECAST_MODEL,
    FORECAST_URL,
    PREVIOUS_RUNS_URL,
    VARIABLES,
    VOIVODESHIP_CAPITALS,
    fetch_city,
    weighted_average,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class FakeSession:
    """Udaje API PSE, które dzieli wynik na dwie strony."""

    def __init__(self):
        self.pages = [{"value": [{"a": 1}], "nextLink": "https://next"}, {"value": [{"a": 2}]}]

    def get(self, url, params=None, timeout=None):
        return FakeResponse(self.pages.pop(0))


def test_fetch_day_follows_pagination():
    assert fetch_day("2025-01-01", FakeSession()) == [{"a": 1}, {"a": 2}]


def pse_day(day: str, n: int = 96) -> pd.DataFrame:
    start = pd.Timestamp(day, tz="Europe/Warsaw").tz_convert("UTC")
    ends = pd.date_range(start, periods=n, freq="15min") + pd.Timedelta(minutes=15)
    return pd.DataFrame({"dtime_utc": ends, "business_date": day, "load_actual": 1.0, "load_fcst": 1.0})


def test_validate_load_accepts_good_data():
    validate_load(pd.concat([pse_day("2025-01-01"), pse_day("2025-01-02")]))


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (lambda: pd.concat([pse_day("2025-01-01"), pse_day("2025-01-01")]), "zduplikowanych"),
        (lambda: pd.concat([pse_day("2025-01-01"), pse_day("2025-01-03")]), "brakujące dni"),
        (lambda: pd.concat([pse_day("2025-01-01"), pse_day("2025-01-02", n=95)]), "kwadransów"),
    ],
)
def test_validate_load_rejects_bad_data(data, message):
    with pytest.raises(ValueError, match=message):
        validate_load(data())


class RecordingSession:
    """Udaje Previous Runs API i zapamiętuje, o co zostało zapytane."""

    def get(self, url, params=None, timeout=None):
        self.url, self.params = url, params
        names = params["hourly"].split(",")
        return FakeResponse({"hourly": {"time": ["2025-01-01T00:00"], **{n: [1.0] for n in names}}})


def test_forecast_weather_has_same_columns_as_actual():
    session = RecordingSession()
    df = fetch_city("Warszawa", 52.23, 21.01, "2025-01-01", "2025-01-01", session, source="forecast")

    assert session.url == PREVIOUS_RUNS_URL
    assert session.params["models"] == FORECAST_MODEL  # przypięty model, nie "best_match"
    assert all(n.endswith(f"_previous_day{FORECAST_LEAD_DAYS}") for n in session.params["hourly"].split(","))
    assert set(VARIABLES) <= set(df.columns)  # dalszy pipeline widzi zwykłe nazwy zmiennych



def test_latest_forecast_uses_forecast_api_with_plain_variable_names():
    """Produkcja (dziś i jutro): zwykłe Forecast API, ten sam przypięty model pogodowy."""
    session = RecordingSession()
    df = fetch_city("Warszawa", 52.23, 21.01, "2025-01-01", "2025-01-01", session, source="latest")

    assert session.url == FORECAST_URL
    assert session.params["models"] == FORECAST_MODEL
    assert session.params["hourly"].split(",") == VARIABLES
    assert set(VARIABLES) <= set(df.columns)

class GapSession:
    """Udaje Previous Runs API: model główny nie ma zachmurzenia w drugiej godzinie, zapasowy ma."""

    def __init__(self):
        self.models = []

    def get(self, url, params=None, timeout=None):
        self.models.append(params["models"])
        names = params["hourly"].split(",")
        values = {n: [1.0, 1.0] for n in names}
        if params["models"] == FORECAST_MODEL:
            values[f"cloud_cover_previous_day{FORECAST_LEAD_DAYS}"] = [1.0, None]
        else:
            values = {n: [2.0, 2.0] for n in names}
        return FakeResponse({"hourly": {"time": ["2025-01-01T00:00", "2025-01-01T01:00"], **values}})


def test_forecast_gaps_are_filled_from_fallback_model_only():
    session = GapSession()
    df = fetch_city("Warszawa", 52.23, 21.01, "2025-01-01", "2025-01-01", session, source="forecast")

    assert session.models == [FORECAST_MODEL, FALLBACK_MODEL]
    assert df["cloud_cover"].tolist() == [1.0, 2.0]  # uzupełniona tylko brakująca wartość
    assert df["temperature_2m"].tolist() == [1.0, 1.0]  # reszta zostaje z modelu głównego


def test_complete_forecast_does_not_query_fallback():
    session = GapSession()
    session.get = RecordingSession().get  # model główny bez braków
    fetch_city("Warszawa", 52.23, 21.01, "2025-01-01", "2025-01-01", session, source="forecast")
    assert session.models == []


def weather_rows(time: str, cities: dict[str, float]) -> pd.DataFrame:
    rows = [
        {"time": pd.Timestamp(time, tz="UTC"), "city": c, **dict.fromkeys(VARIABLES, v)}
        for c, v in cities.items()
    ]
    return pd.DataFrame(rows)


def test_weighted_average_uses_city_weights():
    values = {city: 0.0 for city in CITIES} | {"Warszawa": 10.0}
    result = weighted_average(weather_rows("2025-01-01 00:00", values))
    total = sum(weight for _, _, weight in CITIES.values())
    assert result["temperature_2m"].iloc[0] == pytest.approx(10.0 * CITIES["Warszawa"][2] / total)


def test_city_weights_exclude_energy_sector():
    """16 stolic województw; waga = zużycie prądu ogółem minus sektor energetyczny (GUS)."""
    assert len(CITIES) == len(VOIVODESHIP_CAPITALS) == 16
    lat, lon, total, energy_sector = VOIVODESHIP_CAPITALS["Katowice"]
    assert CITIES["Katowice"] == (lat, lon, total - energy_sector)
    assert all(weight > 0 for _, _, weight in CITIES.values())


def test_weighted_average_skips_hours_with_missing_city():
    complete = weather_rows("2025-01-01 00:00", dict.fromkeys(CITIES, 1.0))
    partial = weather_rows("2025-01-01 01:00", {c: 1.0 for c in CITIES if c != "Warszawa"})
    result = weighted_average(pd.concat([complete, partial]))
    assert list(result.index) == [pd.Timestamp("2025-01-01 00:00", tz="UTC")]
