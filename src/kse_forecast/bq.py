"""Ładowanie surowych danych do BigQuery (warstwa `kse_raw` pod dbt).

Każda tabela to jeden plik z data/raw (albo wszystkie prognozy z data/forecasts) przepisany
1:1, plus kolumna `_loaded_at` (kiedy załadowano). Transformacje (średnia pogody, cechy)
robi dbt w kolejnych warstwach, nie ten moduł.

Ograniczenia BigQuery sandbox (bez płatności), które kształtują kod:
- brak DML (INSERT/UPDATE/MERGE), więc nie dopisujemy przyrostowo: każde ładowanie to pełne
  odświeżenie tabeli zadaniem typu load (load jobs są w sandboxie dozwolone i darmowe);
- tabele wygasają po 60 dniach od utworzenia, więc tabelę najpierw usuwamy i tworzymy od
  nowa: każde ładowanie daje jej kolejne 60 dni (samo nadpisanie nie przesuwa terminu);
- partycje starsze niż 60 dni też by wygasały, więc tabele NIE są partycjonowane
  (to ok. 800 tys. wierszy, kilkadziesiąt MB, partycje nie są tu potrzebne).

Logowanie: Application Default Credentials (`gcloud auth application-default login`),
żadnych kluczy w repo.
"""

import logging
from collections.abc import Callable
from pathlib import Path

import pandas as pd

from kse_forecast import config

logger = logging.getLogger(__name__)

# Kolumny prognoz zapisane jako czas UTC; time_local zostaje tekstem (zmienny offset +01/+02).
FORECAST_UTC_COLUMNS = ["time_utc", "trained_until_utc", "created_at_utc"]


def read_forecasts(forecasts_dir: Path = config.FORECASTS_DIR) -> pd.DataFrame:
    """Wszystkie pliki forecast_YYYY-MM-DD.csv w jednej tabeli (z nazwą pliku źródłowego)."""
    files = sorted(forecasts_dir.glob("forecast_*.csv"))
    if not files:
        raise FileNotFoundError(f"Brak prognoz w {forecasts_dir}")
    frames = [pd.read_csv(f).assign(source_file=f.name) for f in files]
    df = pd.concat(frames, ignore_index=True)
    for col in FORECAST_UTC_COLUMNS:
        df[col] = pd.to_datetime(df[col], utc=True)
    return df


def _read_parquet(path: Path) -> Callable[[], pd.DataFrame]:
    return lambda: pd.read_parquet(path)


# Nazwa tabeli w BigQuery -> funkcja, która czyta dane z dysku.
RAW_TABLES: dict[str, Callable[[], pd.DataFrame]] = {
    "pse_load": _read_parquet(config.LOAD_RAW_PATH),
    "weather_forecast_cities": _read_parquet(config.WEATHER_FORECAST_RAW_PATH),
    "weather_actual_cities": _read_parquet(config.WEATHER_RAW_PATH),
    "forecasts": read_forecasts,
}


def with_load_time(df: pd.DataFrame, loaded_at: pd.Timestamp) -> pd.DataFrame:
    """Kopia danych z kolumną _loaded_at (ta sama chwila dla wszystkich tabel jednego ładowania)."""
    return df.reset_index(drop=True).assign(_loaded_at=loaded_at)


def load_raw(
    project: str = config.GCP_PROJECT,
    dataset: str = config.BQ_RAW_DATASET,
    location: str = config.BQ_LOCATION,
    tables: list[str] | None = None,
) -> dict[str, int]:
    """Pełne odświeżenie surowych tabel w BigQuery. Zwraca liczbę wierszy na tabelę."""
    from google.cloud import bigquery  # import tutaj: biblioteka potrzebna tylko do tej komendy

    client = bigquery.Client(project=project, location=location)
    dataset_ref = bigquery.Dataset(f"{project}.{dataset}")
    dataset_ref.location = location
    dataset_ref.description = "Raw KSE load (PSE) and weather (Open-Meteo) data, 1:1 copies of data/raw."
    client.create_dataset(dataset_ref, exists_ok=True)

    loaded_at = pd.Timestamp.now(tz="UTC").floor("s")
    counts = {}
    for name in tables or list(RAW_TABLES):
        df = with_load_time(RAW_TABLES[name](), loaded_at)
        table_id = f"{project}.{dataset}.{name}"
        client.delete_table(table_id, not_found_ok=True)  # nowa tabela = nowe 60 dni w sandboxie
        job = client.load_table_from_dataframe(
            df, table_id, job_config=bigquery.LoadJobConfig(write_disposition="WRITE_EMPTY")
        )
        job.result()  # czeka na koniec zadania i rzuca wyjątek, jeśli się nie udało
        table = client.get_table(table_id)
        if table.num_rows != len(df):
            raise RuntimeError(f"{table_id}: w BigQuery {table.num_rows} wierszy, lokalnie {len(df)}")
        size_mb = table.num_bytes / 1e6
        logger.info("%s: %d wierszy, %.1f MB, wygasa %s", table_id, table.num_rows, size_mb, table.expires)
        counts[name] = table.num_rows
    return counts
