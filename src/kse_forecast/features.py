"""Budowa tabeli cech: 1 wiersz = 1 godzina (UTC).

Zasada: każda cecha musi być znana w chwili robienia prognozy na jutro (brak data leakage).
Dlatego pogoda w głównej tabeli cech to PROGNOZA pogody z wyprzedzeniem 48 h (weather.py).
Funkcje tutaj nie zależą od źródła pogody: dostają już uśrednioną tabelę z tymi samymi kolumnami.
"""

import holidays
import pandas as pd

from kse_forecast.config import BENCHMARK, LOCAL_TZ, TARGET

CALENDAR_FEATURES = ["hour", "dayofweek", "month", "is_weekend", "is_holiday"]
SPECIAL_DAY_FEATURES = ["is_bridge_day", "is_christmas_period"]
WEATHER_FEATURES = [
    "temperature_2m",
    "apparent_temperature",
    "shortwave_radiation",
    "cloud_cover",
    "wind_speed_10m",
    "precipitation",
    "heating_degrees",
    "cooling_degrees",
]
LAG_FEATURES = ["load_lag_48h", "load_lag_168h", "load_mean_7d"]
# Bezwładność cieplna: budynki wychładzają się powoli, więc po kilku dniach mrozu zapotrzebowanie
# jest wyższe niż w pierwszym mroźnym dniu przy tej samej temperaturze godzinowej.
# CV 2026-12-01 (ensemble): 455 -> 444 MW, zima 626 -> 551, mróz < -5 °C 888 -> 674 MW.
# Odrzucone: średnie temperatury z 24 h i 72 h (459 MW): pomagały zimą, ale szkodziły w reszcie
# roku. Stopnie grzania są latem równe 0, więc działają tylko wtedy, gdy jest zimno.
THERMAL_FEATURES = ["heating_degrees_mean_72h"]

# Zestaw cech z pierwszej wersji modelu oraz zestaw rozszerzony o dni nietypowe (wnioski z EDA)
# i bezwładność cieplną.
BASE_FEATURES = CALENDAR_FEATURES + WEATHER_FEATURES + LAG_FEATURES
ALL_FEATURES = BASE_FEATURES + SPECIAL_DAY_FEATURES + THERMAL_FEATURES

# Progi z Eurostatu (metodologia stopniodni grzania i chłodzenia, HDD/CDD):
# https://ec.europa.eu/eurostat/cache/metadata/en/nrg_chdd_esms.htm
# Eurostat ma osobny próg (od kiedy liczymy) i bazę (od czego mierzymy różnicę): grzanie próg 15 °C,
# baza 18 °C; chłodzenie próg 24 °C, baza 21 °C. Ta wersja ma skok przy progu, więc w ML używamy
# ciągłej formuły max(0, ...) z jedną wartością: 15 °C dla grzania, 21 °C (baza) dla chłodzenia.
# Progów nie dopasowujemy do naszych danych: standard ma uznane źródło, a dane są krótkie.
# EDA (notebook 01, sekcja 4) mierzy z tymi progami ok. +230 MW na stopień zimna poniżej 15 °C.
HEATING_THRESHOLD_C = 15.0
COOLING_THRESHOLD_C = 21.0


def hourly_load(load: pd.DataFrame) -> pd.DataFrame:
    """Kwadranse PSE -> godziny UTC.

    dtime_utc to KONIEC kwadransa, więc cofamy o 15 minut, żeby mieć jego początek.
    Pracujemy na zegarze UTC, który się nie przestawia, więc każda godzina ma dokładnie
    4 kwadranse, także w dni zmiany czasu.
    """
    df = load.copy()
    df["time"] = pd.to_datetime(df["dtime_utc"], utc=True) - pd.Timedelta(minutes=15)
    return df.set_index("time")[[TARGET, BENCHMARK]].resample("h").mean()


def _polish_holidays(years: range) -> set:
    return set(holidays.Poland(years=years).keys())


def add_calendar(df: pd.DataFrame) -> pd.DataFrame:
    """Cechy kalendarzowe liczone w czasie polskim, bo ludzie żyją według lokalnego zegara."""
    local = df.index.tz_convert(LOCAL_TZ)
    dates = pd.DatetimeIndex(local.date)
    # Rok wcześniej i rok później: dni mostowe na przełomie roku patrzą na sąsiednie dni.
    pl_holidays = _polish_holidays(range(dates.year.min() - 1, dates.year.max() + 2))

    df["hour"] = local.hour
    df["dayofweek"] = local.day_of_week  # 0 = poniedziałek, 6 = niedziela
    df["month"] = local.month
    df["is_weekend"] = (local.day_of_week >= 5).astype(int)
    df["is_holiday"] = dates.map(lambda d: d.date() in pl_holidays).astype(int)
    df["is_bridge_day"] = dates.map(lambda d: _is_bridge_day(d, pl_holidays)).astype(int)
    df["is_christmas_period"] = (
        ((dates.month == 12) & (dates.day >= 24)) | ((dates.month == 1) & (dates.day <= 6))
    ).astype(int)
    return df


def _is_bridge_day(day: pd.Timestamp, pl_holidays: set) -> bool:
    """Dzień mostowy: dzień roboczy, który ma dzień wolny zarówno przed, jak i po sobie.

    Przykłady: piątek po Bożym Ciele (czwartek), poniedziałek przed świętem we wtorek.
    """

    def is_day_off(d: pd.Timestamp) -> bool:
        return d.day_of_week >= 5 or d.date() in pl_holidays

    one_day = pd.Timedelta(days=1)
    return (not is_day_off(day)) and is_day_off(day - one_day) and is_day_off(day + one_day)


def add_weather_features(df: pd.DataFrame) -> pd.DataFrame:
    """Zależność od temperatury ma kształt U: ogrzewanie przy zimnie, klimatyzacja przy upale."""
    df["heating_degrees"] = (HEATING_THRESHOLD_C - df["temperature_2m"]).clip(lower=0)
    df["cooling_degrees"] = (df["temperature_2m"] - COOLING_THRESHOLD_C).clip(lower=0)
    return add_thermal_inertia(df)


def add_thermal_inertia(df: pd.DataFrame) -> pd.DataFrame:
    """Średnie stopnie grzania z ostatnich 72 h (okno kończy się na bieżącej godzinie).

    Bez data leakage: każda wartość pogody w tabeli to prognoza wydana 48 h przed swoją godziną,
    a okno sięga tylko wstecz, więc wszystkie użyte prognozy były znane w chwili prognozy.
    Okno liczone po czasie ("72h"), a nie po liczbie wierszy, bo w tabeli pogody może pojawić się
    dziura (godziny bez kompletu pogody są pomijane). Przy zbyt dużej dziurze (mniej niż połowa godzin
    w oknie) cecha = NaN, a nie zgadywana wartość.
    """
    df = df.sort_index()
    df["heating_degrees_mean_72h"] = df["heating_degrees"].rolling("72h", min_periods=36).mean()
    return df


def add_lags(df: pd.DataFrame) -> pd.DataFrame:
    """Zapotrzebowanie z przeszłości. Najkrótszy lag to 48 h.

    Prognozę na jutro robimy dziś rano, więc dla każdej godziny jutra pewne są tylko dane
    sprzed ok. 2 dób. Krótszy lag oznaczałby data leakage.
    Wymaga ciągłego indeksu godzinowego (sprawdzane w build_features).
    """
    y = df[TARGET]
    df["load_lag_48h"] = y.shift(48)  # ta sama godzina 2 dni temu
    df["load_lag_168h"] = y.shift(168)  # ta sama godzina tydzień temu
    df["load_mean_7d"] = y.shift(48).rolling(168).mean()  # średnia z 7 dni kończąca się 48 h temu
    return df


def _continuous_hourly_load(load: pd.DataFrame) -> pd.DataFrame:
    hourly = hourly_load(load)
    full_range = pd.date_range(hourly.index.min(), hourly.index.max(), freq="h")
    if len(hourly) != len(full_range) or hourly[TARGET].isna().any():
        raise ValueError("Godzinowe dane PSE mają dziury, a lagi przesuwane o N wierszy byłyby błędne")
    return hourly


def _add_features(hourly: pd.DataFrame, weather: pd.DataFrame) -> pd.DataFrame:
    df = add_lags(hourly)  # lagi liczymy PRZED złączeniem z pogodą, póki indeks jest ciągły
    df = df.join(weather, how="inner")
    df = add_calendar(df)
    return add_weather_features(df)


def build_features(load: pd.DataFrame, weather: pd.DataFrame) -> pd.DataFrame:
    """Surowe dane PSE + pogoda dla Polski -> tabela cech gotowa dla modelu."""
    df = _add_features(_continuous_hourly_load(load), weather)
    return df.dropna()  # pierwsze ~9 dni nie ma pełnych lagów, więc je odcinamy


def day_hours_utc(day: str) -> pd.DatetimeIndex:
    """Godziny UTC jednej doby w czasie polskim (23, 24 albo 25 godzin)."""
    start = pd.Timestamp(day, tz=LOCAL_TZ)
    end = start + pd.DateOffset(days=1)  # DateOffset liczy kalendarzowo, więc zna zmianę czasu
    hours = pd.date_range(start, end, freq="h", inclusive="left").tz_convert("UTC")
    return hours.rename("time")  # ta sama nazwa indeksu co w tabeli cech z treningu


def build_forecast_features(load: pd.DataFrame, weather: pd.DataFrame, day: str) -> pd.DataFrame:
    """Cechy dla doby, której jeszcze nie było (np. jutra): 1 wiersz = 1 godzina, kolumny ALL_FEATURES.

    Te same funkcje co w build_features, więc cechy w produkcji liczą się dokładnie tak jak
    w treningu. Różnica: zapotrzebowania tej doby jeszcze nie znamy, więc dokładamy puste wiersze
    aż do jej końca. Najkrótszy lag to 48 h, więc potrzebne są dane PSE do końca doby sprzed dwóch
    dni (dla jutra: do końca wczoraj). Pogoda musi obejmować tę dobę i 72 h przed nią (bezwładność
    cieplna).
    """
    hours = day_hours_utc(day)
    hourly = _continuous_hourly_load(load)
    if hourly.index.max() >= hours[0]:
        raise ValueError(f"Dane PSE sięgają już doby {day}: to nie jest prognoza na przyszłość")
    hourly = hourly.reindex(pd.date_range(hourly.index.min(), hours[-1], freq="h"))

    df = _add_features(hourly, weather).reindex(hours)[ALL_FEATURES]
    missing = df.columns[df.isna().any()].tolist()
    if missing:
        raise ValueError(
            f"Brak danych do cech dla {day}: {missing}. Sprawdź, czy dane PSE sięgają "
            "końca doby sprzed 2 dni, "
            "a pogoda obejmuje tę dobę i 3 dni przed nią."
        )
    return df
