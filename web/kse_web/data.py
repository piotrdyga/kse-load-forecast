"""Data for the website: two small queries on the BigQuery marts, cached in memory.

Why a cache: the marts change once a day (Cloud Run job at 10:00 Warsaw time), so there is no
point asking BigQuery on every page view. With a TTL of 10 minutes and at most one Cloud Run
instance the page sends at most ~12 queries an hour, whatever the traffic, so a burst of visitors
(or a bot) cannot run up BigQuery cost. If BigQuery fails, the last good answer is served.
"""

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

GCP_PROJECT = os.environ.get("KSE_GCP_PROJECT", "kse-load-forecast")
MARTS_DATASET = os.environ.get("KSE_MARTS_DATASET", "kse_marts")
BQ_LOCATION = "EU"
CACHE_TTL_SECONDS = int(os.environ.get("KSE_CACHE_TTL_SECONDS", "600"))
HISTORY_DAYS = 30  # how many recent forecast days the page shows

# One-off final test on held-out data (1.09-25.12.2026, model frozen before it was run).
# Fixed numbers from the project's evaluation, not from BigQuery.
HOLDOUT = {
    "period": "1 września – 25 grudnia 2026",
    "hours": 2785,
    "mae_ours": 408,
    "mae_pse": 403,
    "months": [
        {"month": "wrzesień", "ours": 301, "pse": 370},
        {"month": "październik", "ours": 340, "pse": 300},
        {"month": "listopad", "ours": 593, "pse": 398},
        {"month": "grudzień (do 25.12)", "ours": 401, "pse": 574},
    ],
}
# Daily MAE of the same test (made once by web/make_holdout_json.py from the saved predictions).
_holdout_daily = json.loads((Path(__file__).parent / "holdout_daily.json").read_text(encoding="utf-8"))
HOLDOUT["days"] = _holdout_daily["days"]
HOLDOUT["n_days"] = len(HOLDOUT["days"])
HOLDOUT["wins"] = sum(d["ours"] < d["pse"] for d in HOLDOUT["days"])
HOLDOUT["pse_wins"] = sum(d["pse"] < d["ours"] for d in HOLDOUT["days"])
assert (_holdout_daily["mae_ours"], _holdout_daily["mae_pse"]) == (HOLDOUT["mae_ours"], HOLDOUT["mae_pse"])


def hourly_query() -> str:
    """Hourly forecasts (ours, PSE, actual) for the last HISTORY_DAYS forecast days."""
    return f"""
        select
            target_date,
            extract(hour from datetime(time_utc, 'Europe/Warsaw')) as hour_local,
            time_utc,
            forecast_mw,
            pse_forecast_mw,
            load_actual_mw,
            created_at_utc
        from `{GCP_PROJECT}.{MARTS_DATASET}.fct_forecast_vs_actual_hourly`
        where target_date > (
            select date_sub(max(target_date), interval {HISTORY_DAYS} day)
            from `{GCP_PROJECT}.{MARTS_DATASET}.fct_forecast_vs_actual_hourly`
        )
        order by time_utc
    """


def daily_query() -> str:
    """Daily MAE and bias, ours and PSE's (the whole history: one row per day)."""
    return f"""
        select target_date, n_hours_forecast, n_hours_with_actual,
               mae_mw, pse_mae_mw, bias_mw, pse_bias_mw
        from `{GCP_PROJECT}.{MARTS_DATASET}.fct_forecast_daily`
        order by target_date
    """


def run_bigquery(sql: str) -> pd.DataFrame:
    """Runs a query as the service's identity (Application Default Credentials, no key file)."""
    from google.cloud import bigquery  # imported here so tests run without the library

    client = bigquery.Client(project=GCP_PROJECT, location=BQ_LOCATION)
    # A hard cap on bytes billed: a query that would scan more than 100 MB fails instead of
    # costing money (the marts are a few MB; BigQuery bills at least 10 MB per query).
    job_config = bigquery.QueryJobConfig(maximum_bytes_billed=100 * 1024**2)
    return client.query(sql, job_config=job_config).to_dataframe(create_bqstorage_client=False)


@dataclass
class Snapshot:
    """What the page needs, fetched together."""

    hourly: pd.DataFrame
    daily: pd.DataFrame
    fetched_at: float


class MartsCache:
    """Thread-safe TTL cache around the two queries."""

    def __init__(self, runner: Callable[[str], pd.DataFrame] = run_bigquery,
                 ttl: int = CACHE_TTL_SECONDS):
        self._runner = runner
        self._ttl = ttl
        self._lock = threading.Lock()
        self._snapshot: Snapshot | None = None

    def get(self) -> Snapshot:
        with self._lock:
            fresh = self._snapshot and time.time() - self._snapshot.fetched_at < self._ttl
            if fresh:
                return self._snapshot
            try:
                self._snapshot = Snapshot(
                    hourly=self._runner(hourly_query()),
                    daily=self._runner(daily_query()),
                    fetched_at=time.time(),
                )
            except Exception:
                if self._snapshot is None:
                    raise
                logger.exception("BigQuery failed, serving the cached data")
            return self._snapshot


# --- Shaping the data for the page ----------------------------------------------------------


def _num(value) -> float | None:
    """NaN/None -> None (JSON null), otherwise a float rounded to whole MW."""
    if value is None or pd.isna(value):
        return None
    return round(float(value), 0)


def _day_series(day: pd.DataFrame) -> dict:
    day = day.sort_values("time_utc")
    return {
        "hours": [f"{int(h):02d}:00" for h in day["hour_local"]],
        "ours": [_num(v) for v in day["forecast_mw"]],
        "pse": [_num(v) for v in day["pse_forecast_mw"]],
        "actual": [_num(v) for v in day["load_actual_mw"]],
    }


def latest_forecast(hourly: pd.DataFrame) -> dict | None:
    """The newest forecast day (normally tomorrow) with a few headline numbers."""
    if hourly.empty:
        return None
    target = max(hourly["target_date"])
    day = hourly[hourly["target_date"] == target]
    ours, pse = day["forecast_mw"], day["pse_forecast_mw"]
    peak_idx, min_idx = ours.idxmax(), ours.idxmin()
    diff = (ours - pse).dropna()
    has_pse = bool(pse.notna().any())
    return {
        "date": _as_date(target),
        "series": _day_series(day),
        "created_at": pd.Timestamp(day["created_at_utc"].max())
        .tz_convert("Europe/Warsaw").strftime("%d.%m.%Y, %H:%M"),
        "peak_mw": _num(ours.max()),
        "peak_hour": int(day.loc[peak_idx, "hour_local"]),
        "min_mw": _num(ours.min()),
        "min_hour": int(day.loc[min_idx, "hour_local"]),
        "energy_gwh": round(float(ours.sum()) / 1000, 1),
        "pse_available": has_pse,
        "pse_peak_mw": _num(pse.max()),
        "pse_peak_hour": int(day.loc[pse.idxmax(), "hour_local"]) if has_pse else None,
        "pse_min_mw": _num(pse.min()),
        "pse_min_hour": int(day.loc[pse.idxmin(), "hour_local"]) if has_pse else None,
        "pse_energy_gwh": round(float(pse.sum()) / 1000, 1) if pse.notna().all() else None,
        "mean_diff_mw": _num(diff.mean()) if not diff.empty else None,
    }


RECENT_DAYS = 30  # the chart and the table show at most this many latest days


def results(hourly: pd.DataFrame, daily: pd.DataFrame) -> dict:
    """'How are we doing': finished days only (all hours with an actual load). The summary
    (wins, MAE) covers the whole live history; recent_days, for the chart and the table, only the
    latest RECENT_DAYS of it."""
    done = daily[(daily["n_hours_with_actual"] > 0)
                 & (daily["n_hours_with_actual"] == daily["n_hours_forecast"])].copy()
    days = [
        {
            "date": _as_date(r.target_date),
            "mae_ours": _num(r.mae_mw),
            "mae_pse": _num(r.pse_mae_mw),
            "bias_ours": _num(r.bias_mw),
            "bias_pse": _num(r.pse_bias_mw),
            "winner": _winner(r.mae_mw, r.pse_mae_mw),
        }
        for r in done.itertuples()
    ]
    wins = sum(d["winner"] == "ours" for d in days)
    pse_wins = sum(d["winner"] == "pse" for d in days)
    in_progress = daily[(daily["n_hours_with_actual"] < daily["n_hours_forecast"])]

    # Hourly detail of the last finished day, to see where the errors were.
    last_day = None
    if days:
        last = days[-1]["date"]
        # astype(str), not map(_as_date): BigQuery's dbdate column maps back to dates, so the
        # comparison with a string never matched and the section silently disappeared.
        hours = hourly[hourly["target_date"].astype(str) == last]
        if not hours.empty:
            series = _day_series(hours)
            rows = [
                {"hour": h, "actual": a, "ours": o, "pse": p,
                 "err_ours": _num(a - o) if a is not None and o is not None else None,
                 "err_pse": _num(a - p) if a is not None and p is not None else None}
                for h, a, o, p in zip(series["hours"], series["actual"], series["ours"],
                                      series["pse"], strict=True)
            ]
            last_day = {"date": last, "series": series, "rows": rows}

    return {
        "days": days,
        "recent_days": days[-RECENT_DAYS:],
        "first_date": days[0]["date"] if days else None,
        "last_date": days[-1]["date"] if days else None,
        "n_days": len(days),
        "wins": wins,
        "pse_wins": pse_wins,
        "mae_ours": _num(done["mae_mw"].mean()) if days else None,
        "mae_pse": _num(done["pse_mae_mw"].mean()) if days else None,
        "n_in_progress": len(in_progress),
        "last_day": last_day,
    }


def _winner(ours, pse) -> str | None:
    if pd.isna(ours) or pd.isna(pse):
        return None
    return "ours" if ours < pse else "pse" if pse < ours else "tie"


def _as_date(value) -> str:
    """Any date-like value -> 'YYYY-MM-DD' (JSON-friendly)."""
    return pd.Timestamp(value).date().isoformat()
