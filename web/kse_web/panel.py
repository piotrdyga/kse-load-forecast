"""Monitoring panel for the analyst (/nadzor): model status, errors against PSE, bias and drift.

Live numbers come from the dbt monitoring tables (dataset kse_monitoring, docs/monitoring.md);
the final test (1.09-25.12.2026) from holdout_daily.json, with the same 28-day rules computed
here, so both parts read the same way. Missing days stay None (a gap in the chart, never 0).
"""

import os

import pandas as pd

from kse_web import data

MONITORING_DATASET = os.environ.get("KSE_MONITORING_DATASET", "kse_monitoring")
DRIFT_DAYS = 365  # drift chart: the last year of daily inputs

# The same thresholds as the dbt vars mon_* in dbt/dbt_project.yml (tests/test_web.py checks it).
RULES = {
    "window_days": 28,
    "min_days": 14,
    "watch_ratio": 1.10,
    "alert_ratio": 1.25,
    "watch_bias_mw": 300,
    "alert_bias_mw": 400,
    "drift_abs_z": 1.5,
}

STATUS = {
    "ok": ("W normie", "ok"),
    "watch": ("Do obserwacji", "watch"),
    "alert": ("Alarm", "alert"),
    "insufficient_data": ("Za mało danych", "none"),
}

# reasons in mon_model_health (dbt) -> plain Polish
REASONS = {
    "error alert": "Błąd z 28 dni powyżej progu alarmu",
    "error watch": "Błąd z 28 dni powyżej progu obserwacji",
    "temperature unlike": "Temperatura nietypowa dla tej pory roku",
    "load level unlike": "Zapotrzebowanie nietypowe dla tej pory roku",
    "weather forecast less accurate": "Prognoza pogody mniej dokładna niż zwykle",
    "no new forecast run": "Brak nowej prognozy: sprawdź codzienne zadanie",
    "next day colder": "Jutro zimniej niż kiedykolwiek w danych: model wychodzi poza to, co zna",
}


def dashboard_query() -> str:
    return f"""
        select target_date, n_hours_with_actual, mae_mw, pse_mae_mw, bias_mw, pse_bias_mw,
               n_days_window, mae_window_mw, pse_mae_window_mw, mae_ratio_to_pse,
               bias_window_mw, error_status
        from `{data.GCP_PROJECT}.{MONITORING_DATASET}.mon_dashboard_daily`
        where n_days_window is not null  -- finished days only
        order by target_date
    """


def drift_query() -> str:
    return f"""
        select date_local, temp_z_rolling, load_z_rolling, has_reference
        from `{data.GCP_PROJECT}.{MONITORING_DATASET}.mon_input_drift_daily`
        where date_local > date_sub(current_date('Europe/Warsaw'), interval {DRIFT_DAYS} day)
        order by date_local
    """


def health_query() -> str:
    return f"""
        select * except (checked_at_utc)
        from `{data.GCP_PROJECT}.{MONITORING_DATASET}.mon_model_health`
    """


QUERIES = {"dashboard": dashboard_query, "drift": drift_query, "health": health_query}


def _num(value, digits: int = 0):
    if value is None or pd.isna(value):
        return None
    return round(float(value), digits) if digits else round(float(value))


def status_of(n_days: int, ratio, bias) -> str:
    """The rule of mon_forecast_error_rolling (dbt), for the final test."""
    if n_days < RULES["min_days"]:
        return "insufficient_data"
    ratio = 0.0 if ratio is None else ratio
    bias = 0.0 if bias is None else abs(bias)
    if ratio > RULES["alert_ratio"] or bias > RULES["alert_bias_mw"]:
        return "alert"
    if ratio > RULES["watch_ratio"] or bias > RULES["watch_bias_mw"]:
        return "watch"
    return "ok"


def holdout_rolling(days: list[dict]) -> list[dict]:
    """28-day MAE, PSE MAE and bias for the final test, weighted by hours like in dbt."""
    df = pd.DataFrame(days)
    df["date"] = pd.to_datetime(df["date"])
    hours = df["hours"]
    out = []
    for _, row in df.iterrows():
        w = df[(df["date"] > row["date"] - pd.Timedelta(days=RULES["window_days"]))
               & (df["date"] <= row["date"])]
        h = hours[w.index].sum()
        mae = (w["ours"] * w["hours"]).sum() / h
        pse = (w["pse"] * w["hours"]).sum() / h
        bias = (w["bias_ours"] * w["hours"]).sum() / h
        ratio = mae / pse if pse else None
        out.append({
            "date": row["date"].date().isoformat(),
            "mae": _num(row["ours"]), "pse": _num(row["pse"]),
            "bias": _num(row["bias_ours"]), "pse_bias": _num(row["bias_pse"]),
            "mae_w": _num(mae), "pse_w": _num(pse), "bias_w": _num(bias),
            "ratio": _num(ratio, 2), "status": status_of(len(w), ratio, bias),
        })
    return out


def live_rows(dashboard: pd.DataFrame) -> list[dict]:
    return [
        {
            "date": data._as_date(r.target_date),
            "mae": _num(r.mae_mw), "pse": _num(r.pse_mae_mw),
            "bias": _num(r.bias_mw), "pse_bias": _num(r.pse_bias_mw),
            "mae_w": _num(r.mae_window_mw), "pse_w": _num(r.pse_mae_window_mw),
            "bias_w": _num(r.bias_window_mw), "ratio": _num(r.mae_ratio_to_pse, 2),
            "status": r.error_status,
        }
        for r in dashboard.itertuples()
    ]


def drift_rows(drift: pd.DataFrame) -> list[dict]:
    return [
        {
            "date": data._as_date(r.date_local),
            # without enough reference days in earlier years the z-score means nothing: a gap
            "temp": _num(r.temp_z_rolling, 2) if r.has_reference else None,
            "load": _num(r.load_z_rolling, 2) if r.has_reference else None,
        }
        for r in drift.itertuples()
    ]


def health_card(health: pd.DataFrame) -> dict | None:
    if health.empty:
        return None
    h = health.iloc[0]
    label, css = STATUS.get(h["error_status"], (h["error_status"], "none"))
    reasons = []
    for reason in list(h["reasons"]) if h["reasons"] is not None else []:
        reasons.append(next((pl for key, pl in REASONS.items() if reason.startswith(key)), reason))
    return {
        "status": h["error_status"], "label": label, "css": css, "reasons": reasons,
        "n_days": _num(h["n_days_window"]) or 0,
        "mae_w": _num(h["mae_window_mw"]), "pse_w": _num(h["pse_mae_window_mw"]),
        "ratio": _num(h["mae_ratio_to_pse"], 2), "bias_w": _num(h["bias_window_mw"]),
        "temp_z": _num(h["temp_z_rolling"], 2), "load_z": _num(h["load_z_rolling"], 2),
        "temp_fcst_mae": _num(h["temp_fcst_mae_rolling_c"], 2),
        "days_since_last_run": _num(h["days_since_last_run"]),
        "error_as_of": data._as_date(h["error_as_of_date"]) if pd.notna(h["error_as_of_date"]) else None,
        "last_target_date": data._as_date(h["last_target_date"]),
    }


def build(dashboard: pd.DataFrame, drift: pd.DataFrame, health: pd.DataFrame) -> dict:
    live = live_rows(dashboard)
    return {
        "health": health_card(health),
        "live": live,
        "live_recent": live[-14:],
        "test": holdout_rolling(data.HOLDOUT["days"]),
        "test_period": data.HOLDOUT["period"],
        "drift": drift_rows(drift),
        "rules": RULES,
        "status_labels": {k: v[0] for k, v in STATUS.items()},
    }
