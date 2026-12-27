"""Przygotowanie danych do BigQuery (bez połączenia z Google Cloud)."""

import pandas as pd
import pytest

from kse_forecast import bq

CSV = (
    "time_utc,time_local,forecast_mw,pse_forecast_mw,temperature_c,model,trained_until_utc,created_at_utc\n"
    "2026-12-27 23:00:00+00:00,2026-12-28 00:00:00+01:00,13490.0,,2.7,ensemble,"
    "2026-12-26 22:00:00+00:00,2026-12-27 00:10:12+00:00\n"
)


def test_read_forecasts_concatenates_files_and_parses_utc(tmp_path):
    (tmp_path / "forecast_2026-12-28.csv").write_text(CSV, encoding="utf-8")
    (tmp_path / "forecast_2026-12-27.csv").write_text(CSV, encoding="utf-8")
    (tmp_path / "notes.csv").write_text("x\n1\n", encoding="utf-8")  # nie jest prognozą

    df = bq.read_forecasts(tmp_path)

    assert list(df["source_file"]) == ["forecast_2026-12-27.csv", "forecast_2026-12-28.csv"]
    for col in bq.FORECAST_UTC_COLUMNS:
        assert str(df[col].dt.tz) == "UTC"
    assert df["time_local"].iloc[0] == "2026-12-28 00:00:00+01:00"  # czas lokalny zostaje tekstem
    assert df["pse_forecast_mw"].isna().all()


def test_read_forecasts_fails_without_files(tmp_path):
    with pytest.raises(FileNotFoundError):
        bq.read_forecasts(tmp_path)


def test_with_load_time_adds_column_and_keeps_input():
    df = pd.DataFrame({"a": [1, 2]}, index=pd.Index([10, 20], name="time"))
    loaded_at = pd.Timestamp("2026-12-27 01:00", tz="UTC")

    out = bq.with_load_time(df, loaded_at)

    assert list(out.columns) == ["a", "_loaded_at"]
    assert (out["_loaded_at"] == loaded_at).all()
    assert list(out.index) == [0, 1]  # indeks nie trafia do BigQuery jako dziwna kolumna
    assert "_loaded_at" not in df.columns  # oryginał bez zmian


def test_raw_tables_names_are_valid_bigquery_identifiers():
    for name in bq.RAW_TABLES:
        assert name.replace("_", "").isalnum() and name.islower()
