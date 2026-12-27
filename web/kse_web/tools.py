"""The assistant's tools: a small, fixed set of read-only lookups in our data.

Why fixed tools and not SQL written by the language model: the model never touches the database.
It can only pick one of these functions and fill in its parameters (dates, a search phrase), which
are checked here before use. The functions read data the page has already fetched from BigQuery
(cached, see data.py), so a question costs no extra BigQuery query, cannot change anything and
cannot see anything beyond the public marts. Numbers in answers come from here, not from the
model's memory.
"""

import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import date

import pandas as pd

from kse_web import data, knowledge

logger = logging.getLogger(__name__)

MONITORING_DATASET = os.environ.get("KSE_MONITORING_DATASET", "kse_monitoring")
MAX_RANGE_DAYS = 92  # longest period one call may ask for (keeps answers small and cheap)


def load_history_query() -> str:
    """Actual load per day since the start of the data (~1 row per day, a few hundred rows)."""
    return f"""
        select
            date_local,
            count(*) as n_hours,
            max(load_actual_mw) as load_max_mw,
            array_agg(hour_local order by load_actual_mw desc limit 1)[offset(0)] as hour_of_max,
            min(load_actual_mw) as load_min_mw,
            avg(load_actual_mw) as load_mean_mw,
            sum(load_actual_mw) / 1000 as energy_gwh,
            avg(temperature_actual_c) as temp_mean_c,
            min(temperature_actual_c) as temp_min_c
        from `{data.GCP_PROJECT}.{data.MARTS_DATASET}.fct_load_weather_hourly`
        where is_load_complete
        group by date_local
        order by date_local
    """


def model_health_query() -> str:
    return f"""
        select * except (checked_at_utc)
        from `{data.GCP_PROJECT}.{MONITORING_DATASET}.mon_model_health`
    """


class QueryCache:
    """Like data.MartsCache, for the extra queries only the assistant needs (fetched lazily)."""

    def __init__(self, queries: dict[str, Callable[[], str]],
                 runner: Callable[[str], pd.DataFrame] = data.run_bigquery,
                 ttl: int = data.CACHE_TTL_SECONDS):
        self._queries, self._runner, self._ttl = queries, runner, ttl
        self._lock = threading.Lock()
        self._frames: dict[str, tuple[float, pd.DataFrame]] = {}

    def get(self, name: str) -> pd.DataFrame:
        with self._lock:
            cached = self._frames.get(name)
            if cached and time.time() - cached[0] < self._ttl:
                return cached[1]
            try:
                frame = self._runner(self._queries[name]())
                self._frames[name] = (time.time(), frame)
                return frame
            except Exception:
                if cached is None:
                    raise
                logger.exception("BigQuery failed, serving cached %s", name)
                return cached[1]


class ToolError(ValueError):
    """A wrong parameter: the message goes back to the model, which can correct itself."""


def _parse_date(value: str, name: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ToolError(f"{name} must be a date YYYY-MM-DD, got {value!r}") from None


def _range(start: str, end: str) -> tuple[date, date]:
    a, b = _parse_date(start, "start_date"), _parse_date(end, "end_date")
    if b < a:
        a, b = b, a
    if (b - a).days + 1 > MAX_RANGE_DAYS:
        raise ToolError(f"at most {MAX_RANGE_DAYS} days per call; split the period")
    return a, b


def _num(v, digits: int = 0):
    if v is None or pd.isna(v):
        return None
    return round(float(v), digits) if digits else int(round(float(v)))


class Toolbox:
    """Runs the tools on the cached data. `snapshot` gives the page's hourly and daily marts."""

    def __init__(self, snapshot: Callable[[], data.Snapshot], extra: QueryCache | None = None):
        self._snapshot = snapshot
        self._extra = extra or QueryCache({"load_history": load_history_query,
                                           "model_health": model_health_query})

    # --- the tools -------------------------------------------------------------------------

    def get_forecast_day(self, day: str) -> dict:
        hourly = self._snapshot().hourly
        if hourly.empty:
            return {"error": "no forecasts yet"}
        dates = sorted({data._as_date(d) for d in hourly["target_date"]})
        target = dates[-1] if day == "latest" else _parse_date(day, "day").isoformat()
        if target not in dates:
            return {"error": f"no forecast for {target}",
                    "available_from": dates[0], "available_to": dates[-1]}
        # a plain list comparison: BigQuery's date type does not compare to strings reliably
        d = hourly[[data._as_date(v) == target for v in hourly["target_date"]]]
        d = d.sort_values("time_utc")
        hours = [
            {"hour": f"{int(r.hour_local):02d}:00", "ours_mw": _num(r.forecast_mw),
             "pse_mw": _num(r.pse_forecast_mw), "actual_mw": _num(r.load_actual_mw)}
            for r in d.itertuples()
        ]
        out = {
            "date": target,
            "hours_local_time": hours,
            "made_at_warsaw": pd.Timestamp(d["created_at_utc"].max())
            .tz_convert("Europe/Warsaw").strftime("%Y-%m-%d %H:%M"),
            "ours": _summary(d, "forecast_mw"),
            "pse": _summary(d, "pse_forecast_mw"),
        }
        if d["load_actual_mw"].notna().any():
            out["actual"] = _summary(d, "load_actual_mw")
            done = d.dropna(subset=["load_actual_mw"])
            out["mae_ours_mw"] = _num((done.load_actual_mw - done.forecast_mw).abs().mean())
            out["mae_pse_mw"] = _num((done.load_actual_mw - done.pse_forecast_mw).abs().mean())
            out["hours_with_actual"] = len(done)
        return out

    def get_forecast_accuracy(self, start_date: str, end_date: str) -> dict:
        a, b = _range(start_date, end_date)
        daily = self._snapshot().daily
        in_period = pd.Series([a <= pd.Timestamp(v).date() <= b for v in daily["target_date"]],
                              index=daily.index, dtype=bool)
        days = daily[in_period
                     & (daily["n_hours_with_actual"] == daily["n_hours_forecast"])
                     & (daily["n_hours_with_actual"] > 0)]
        all_days = sorted(data._as_date(v) for v in daily["target_date"])
        if days.empty:
            return {"error": "no finished forecast days in this period",
                    "live_forecasts_from": all_days[0] if all_days else None}
        rows = [{"date": data._as_date(r.target_date), "mae_ours_mw": _num(r.mae_mw),
                 "mae_pse_mw": _num(r.pse_mae_mw), "bias_ours_mw": _num(r.bias_mw),
                 "bias_pse_mw": _num(r.pse_bias_mw)} for r in days.itertuples()]
        return {
            "period": [a.isoformat(), b.isoformat()],
            "n_days": len(rows),
            "mean_mae_ours_mw": _num(days["mae_mw"].mean()),
            "mean_mae_pse_mw": _num(days["pse_mae_mw"].mean()),
            "days_ours_better": int((days["mae_mw"] < days["pse_mae_mw"]).sum()),
            "days_pse_better": int((days["pse_mae_mw"] < days["mae_mw"]).sum()),
            "days": rows,
        }

    def get_load_history(self, start_date: str, end_date: str) -> dict:
        a, b = _range(start_date, end_date)
        hist = self._extra.get("load_history")
        dates = pd.Series([pd.Timestamp(v).date() for v in hist["date_local"]], index=hist.index)
        part = hist[(dates >= a) & (dates <= b)]
        if part.empty:
            return {"error": "no actual load data in this period",
                    "available_from": data._as_date(dates.min()),
                    "available_to": data._as_date(dates.max())}
        top = part.loc[part["load_max_mw"].idxmax()]
        low = part.loc[part["load_min_mw"].idxmin()]
        days = [{"date": data._as_date(r.date_local), "max_mw": _num(r.load_max_mw),
                 "hour_of_max": int(r.hour_of_max), "min_mw": _num(r.load_min_mw),
                 "mean_mw": _num(r.load_mean_mw), "energy_gwh": _num(r.energy_gwh, 1),
                 "temp_mean_c": _num(r.temp_mean_c, 1)} for r in part.itertuples()]
        return {
            "period": [a.isoformat(), b.isoformat()],
            "n_days": len(days),
            "highest_hour": {"date": data._as_date(top.date_local), "hour": int(top.hour_of_max),
                             "mw": _num(top.load_max_mw)},
            "lowest_day_min": {"date": data._as_date(low.date_local), "mw": _num(low.load_min_mw)},
            "mean_mw": _num(part["load_mean_mw"].mean()),
            "days": days if len(days) <= 31 else "omitted (more than 31 days): ask a shorter period",
        }

    def get_model_health(self) -> dict:
        health = self._extra.get("model_health")
        if health.empty:
            return {"error": "no monitoring data"}
        row = health.iloc[0].to_dict()
        out = {}
        for k, v in row.items():
            if hasattr(v, "tolist"):  # arrays (the list of reasons)
                out[k] = v.tolist()
            elif isinstance(v, (list, str, bool)):
                out[k] = v
            elif v is None or pd.isna(v):  # NULL, NaN, NaT
                out[k] = None
            elif isinstance(v, float):
                out[k] = round(v, 2)
            elif hasattr(v, "isoformat"):
                out[k] = v.isoformat()
            else:
                out[k] = v
        return out

    def get_final_test_results(self) -> dict:
        h = data.HOLDOUT
        return {k: h[k] for k in ("period", "hours", "mae_ours", "mae_pse", "months",
                                  "n_days", "wins", "pse_wins")} | {
            "note": "one-off test on data the model never saw; model frozen before it was run",
            "bias_ours_mw": 260, "bias_pse_mw": -186,
        }

    def search_project_docs(self, query: str) -> dict:
        query = str(query)[:200]
        hits = knowledge.index().search(query, k=4)
        if not hits:
            return {"results": [], "note": "nothing found; try other keywords (Polish and English)"}
        return {"results": [{"source": f"{h['source']}: {h['title']}", "text": h["text"]}
                            for h in hits]}

    # --- dispatch ---------------------------------------------------------------------------

    def run(self, name: str, args: dict) -> dict:
        try:
            if name == "get_forecast_day":
                return self.get_forecast_day(str(args.get("day", "latest")))
            if name == "get_forecast_accuracy":
                return self.get_forecast_accuracy(args.get("start_date"), args.get("end_date"))
            if name == "get_load_history":
                return self.get_load_history(args.get("start_date"), args.get("end_date"))
            if name == "get_model_health":
                return self.get_model_health()
            if name == "get_final_test_results":
                return self.get_final_test_results()
            if name == "search_project_docs":
                return self.search_project_docs(args.get("query", ""))
            return {"error": f"unknown tool {name}"}
        except ToolError as e:
            return {"error": str(e)}


def _summary(d: pd.DataFrame, col: str) -> dict | None:
    s = d[col]
    if s.notna().sum() == 0:
        return None
    i = s.idxmax()
    j = s.idxmin()
    return {"peak_mw": _num(s.max()), "peak_hour": f"{int(d.loc[i, 'hour_local']):02d}:00",
            "min_mw": _num(s.min()), "min_hour": f"{int(d.loc[j, 'hour_local']):02d}:00",
            "mean_mw": _num(s.mean()), "energy_gwh": _num(s.sum() / 1000, 1)}


_DATE = {"type": "string", "description": "Date YYYY-MM-DD (Polish calendar day)."}

# Tool definitions sent to the model. strict: the model's arguments always match the schema.
TOOL_DEFINITIONS = [
    {
        "name": "get_forecast_day",
        "description": (
            "Hourly forecast for one day: our model's and PSE's (the grid operator), plus the "
            "actual load where already known, with peak, minimum, mean and daily energy. "
            "Hours are Polish local time; the value at 'HH:00' is the hour starting then. "
            "Use day='latest' for the newest forecast (normally tomorrow). Only days of the "
            "last ~30 days of live forecasts are available."),
        "input_schema": {"type": "object", "properties": {
            "day": {"type": "string", "description": "'latest' or a date YYYY-MM-DD."}},
            "required": ["day"], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_forecast_accuracy",
        "description": (
            "How accurate our live daily forecasts and PSE's were on finished days in a period: "
            "daily MAE (mean absolute error, MW) and bias (actual minus forecast: plus = the "
            "forecast was too low), averages and how many days each was better. Live forecasts "
            "only started in late December 2026; for the earlier one-off test use "
            "get_final_test_results. At most 92 days per call."),
        "input_schema": {"type": "object", "properties": {
            "start_date": _DATE, "end_date": _DATE},
            "required": ["start_date", "end_date"], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_load_history",
        "description": (
            "Actual electricity demand in Poland (KSE) per day from 14 June 2024: daily maximum "
            "(with its hour), minimum, mean, energy in GWh and mean actual temperature, plus "
            "the highest hour in the period. At most 92 days per call; daily rows only for "
            "periods up to 31 days."),
        "input_schema": {"type": "object", "properties": {
            "start_date": _DATE, "end_date": _DATE},
            "required": ["start_date", "end_date"], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_model_health",
        "description": (
            "Current monitoring status of the model: rolling 28-day error against PSE "
            "(status ok / watch / alert / insufficient_data), input drift (temperature or load "
            "unlike this season in earlier years), date of the last forecast run, and a list "
            "of reasons that need attention (empty = all fine)."),
        "input_schema": {"type": "object", "properties": {}, "required": [],
                         "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_final_test_results",
        "description": (
            "Results of the one-off final test on held-out data (1 Sep - 25 Dec 2026): MAE of "
            "our model and PSE's overall and per month, number of days each was better."),
        "input_schema": {"type": "object", "properties": {}, "required": [],
                         "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "search_project_docs",
        "description": (
            "Search the project documentation (method, data sources, features, models, "
            "validation, cross-validation and test results, EDA findings, monitoring, "
            "architecture). Returns the 4 best matching passages. The docs are partly in "
            "English and partly in Polish: put keywords in both languages in the query, "
            "e.g. 'temperatura temperature mróz cold winter zima'."),
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "Keywords, Polish and English."}},
            "required": ["query"], "additionalProperties": False},
        "strict": True,
    },
]

