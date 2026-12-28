"""Website (web/kse_web): pages and API on fake mart data, no BigQuery needed."""

import pandas as pd
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from kse_web import data, main  # noqa: E402


def fake_hourly(days: list[str], with_actual: int) -> pd.DataFrame:
    """24 hours per day; the first `with_actual` days have an actual load."""
    rows = []
    for i, day in enumerate(days):
        start = pd.Timestamp(day, tz="Europe/Warsaw").tz_convert("UTC")
        for h in range(24):
            ours = 15000 + 200 * h
            rows.append({
                "target_date": pd.Timestamp(day).date(),
                "hour_local": h,
                "time_utc": start + pd.Timedelta(hours=h),
                "forecast_mw": float(ours),
                "pse_forecast_mw": float(ours + 300),
                "load_actual_mw": float(ours + 100) if i < with_actual else None,
                "created_at_utc": start - pd.Timedelta(hours=14),
            })
    return pd.DataFrame(rows)


def daily_from(hourly: pd.DataFrame) -> pd.DataFrame:
    h = hourly.assign(
        err=lambda d: (d.load_actual_mw - d.forecast_mw),
        pse_err=lambda d: (d.load_actual_mw - d.pse_forecast_mw),
    )
    return h.groupby("target_date").agg(
        n_hours_forecast=("forecast_mw", "size"),
        n_hours_with_actual=("load_actual_mw", "count"),
        mae_mw=("err", lambda s: s.abs().mean()),
        pse_mae_mw=("pse_err", lambda s: s.abs().mean()),
        bias_mw=("err", "mean"),
        pse_bias_mw=("pse_err", "mean"),
    ).reset_index()


def client_with(hourly: pd.DataFrame, monkeypatch) -> TestClient:
    daily = daily_from(hourly)

    def runner(sql: str) -> pd.DataFrame:
        return daily if "fct_forecast_daily" in sql else hourly

    monkeypatch.setattr(main, "cache", data.MartsCache(runner=runner))
    return TestClient(main.app)


def test_pages_with_history(monkeypatch):
    hourly = fake_hourly(["2027-01-10", "2027-01-11", "2027-01-12"], with_actual=2)
    client = client_with(hourly, monkeypatch)

    page = client.get("/")
    assert page.status_code == 200
    assert "12 stycznia 2027" in page.text  # newest forecast day is shown

    res = client.get("/api/results").json()
    assert res["n_days"] == 2  # the day without actual load is not scored yet
    assert res["wins"] == 2 and res["pse_wins"] == 0  # ours misses by 100 MW, PSE by 200
    assert res["mae_ours"] == 100 and res["mae_pse"] == 200
    assert res["n_in_progress"] == 1
    assert res["last_day"]["date"] == "2027-01-11"

    fc = client.get("/api/forecast").json()
    assert fc["date"] == "2027-01-12"
    assert len(fc["series"]["ours"]) == 24
    assert fc["mean_diff_mw"] == -300

    for path in ["/wyniki", "/o-projekcie", "/health", "/docs"]:
        assert client.get(path).status_code == 200


def test_pages_without_scored_days(monkeypatch):
    client = client_with(fake_hourly(["2027-01-12"], with_actual=0), monkeypatch)
    page = client.get("/wyniki")
    assert page.status_code == 200
    assert "dopiero ruszyły" in page.text
    assert "408 MW" in page.text  # the holdout result is shown instead


def test_cache_serves_stale_data_when_bigquery_fails():
    calls = {"n": 0}
    hourly = fake_hourly(["2027-01-12"], with_actual=0)

    def runner(sql):
        calls["n"] += 1
        if calls["n"] > 2:
            raise RuntimeError("BigQuery down")
        return daily_from(hourly) if "fct_forecast_daily" in sql else hourly

    cache = data.MartsCache(runner=runner, ttl=0)
    first = cache.get()
    assert cache.get() is first  # refresh failed, old data kept


def test_holdout_daily_matches_reported_result():
    assert data.HOLDOUT["n_days"] == 116
    assert data.HOLDOUT["wins"] + data.HOLDOUT["pse_wins"] <= 116


def test_results_chart_and_table_show_the_last_30_days_tiles_all(monkeypatch):
    days = [d.date().isoformat() for d in pd.date_range("2027-01-01", periods=45)]
    hourly = fake_hourly(days, with_actual=45)
    res = data.results(hourly, daily_from(hourly))
    assert res["n_days"] == 45 and len(res["recent_days"]) == data.RECENT_DAYS
    assert res["recent_days"][0]["date"] == "2027-01-16" and res["first_date"] == "2027-01-01"
    page = client_with(hourly, monkeypatch).get("/wyniki").text
    assert "(ostatnie 30 dni)" in page and "01.01 – 14.02" in page
    assert "Bias" not in page and "Za nisko (+)" in page


def test_forecast_tiles_name_our_model_and_pse(monkeypatch):
    hourly = fake_hourly(["2027-01-12"], with_actual=0)
    page = client_with(hourly, monkeypatch).get("/").text
    assert page.count("nasz model") >= 3 and "Minimum doby" in page and "Dolina" not in page
    assert "PSE: 19\u00a0900 MW o 23:00" in page and "PSE: 15\u00a0300 MW o 00:00" in page


def test_last_finished_day_shows_with_bigquery_date_type(monkeypatch):
    """BigQuery returns target_date as the dbdate type; the section used to vanish with it."""
    db_dtypes = pytest.importorskip("db_dtypes")
    hourly = fake_hourly(["2027-01-11", "2027-01-12"], with_actual=1)
    hourly["target_date"] = hourly["target_date"].astype(db_dtypes.DateDtype())
    res = data.results(hourly, daily_from(hourly))
    assert res["last_day"]["date"] == "2027-01-11" and len(res["last_day"]["rows"]) == 24
    assert res["last_day"]["rows"][0]["err_ours"] == 100 and res["last_day"]["rows"][0]["err_pse"] == -200
