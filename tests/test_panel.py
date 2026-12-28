"""Monitoring panel (/nadzor): the same thresholds as dbt, the final-test status, the page."""

import re
from pathlib import Path

import pandas as pd
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from kse_web import data, main, panel, panel_auth, tools  # noqa: E402

DBT_PROJECT = Path(__file__).resolve().parents[1] / "dbt" / "dbt_project.yml"


def test_rules_match_the_dbt_vars():
    text = DBT_PROJECT.read_text(encoding="utf-8")
    v = {k: float(x) for k, x in re.findall(r"^\s+(mon_\w+):\s*([\d.]+)", text, flags=re.M)}
    assert panel.RULES == {
        "window_days": v["mon_error_window_days"],
        "min_days": v["mon_error_min_days"],
        "watch_ratio": v["mon_watch_mae_ratio"],
        "alert_ratio": v["mon_alert_mae_ratio"],
        "watch_bias_mw": v["mon_watch_abs_bias_mw"],
        "alert_bias_mw": v["mon_alert_abs_bias_mw"],
        "drift_abs_z": v["mon_drift_abs_z"],
    }


def test_status_rule():
    assert panel.status_of(13, 2.0, 900) == "insufficient_data"
    assert panel.status_of(28, 1.0, 100) == "ok"
    assert panel.status_of(28, 1.15, 100) == "watch"
    assert panel.status_of(28, 1.0, -350) == "watch"
    assert panel.status_of(28, 1.30, 0) == "alert"
    assert panel.status_of(28, 1.0, 450) == "alert"


def test_final_test_status_has_the_november_alert():
    rows = panel.holdout_rolling(data.HOLDOUT["days"])
    assert len(rows) == data.HOLDOUT["n_days"]
    by_date = {r["date"]: r["status"] for r in rows}
    assert by_date["2026-09-05"] == "insufficient_data"
    assert by_date["2026-09-30"] == "ok"
    assert by_date["2026-11-30"] == "alert"


def test_page_with_one_live_day_and_gaps(monkeypatch):
    frames = {
        "dashboard": pd.DataFrame([{
            "target_date": pd.Timestamp("2027-01-10").date(), "n_hours_with_actual": 24,
            "mae_mw": 400.0, "pse_mae_mw": 380.0, "bias_mw": 120.0, "pse_bias_mw": -50.0,
            "n_days_window": 1, "mae_window_mw": 400.0, "pse_mae_window_mw": 380.0,
            "mae_ratio_to_pse": 1.05, "bias_window_mw": 120.0, "error_status": "insufficient_data"}]),
        "drift": pd.DataFrame([
            {"date_local": pd.Timestamp("2027-01-09").date(), "temp_z_rolling": 0.5,
             "load_z_rolling": None, "has_reference": True},
            {"date_local": pd.Timestamp("2027-01-10").date(), "temp_z_rolling": 0.4,
             "load_z_rolling": 0.1, "has_reference": False}]),
        "health": pd.DataFrame([{
            "error_as_of_date": pd.Timestamp("2027-01-10").date(), "error_status": "insufficient_data",
            "n_days_window": 1, "mae_window_mw": 400.0, "pse_mae_window_mw": 380.0,
            "mae_ratio_to_pse": 1.05, "bias_window_mw": 120.0, "temp_z_rolling": 0.4,
            "load_z_rolling": 0.1, "temp_fcst_mae_rolling_c": 0.5, "days_since_last_run": 0,
            "last_target_date": pd.Timestamp("2027-01-11").date(),
            "reasons": ["temperature unlike this season in previous years"]}]),
    }
    monkeypatch.setattr(main, "panel_cache", tools.QueryCache(
        {k: (lambda k=k: k) for k in frames}, runner=lambda name: frames[name]))
    monkeypatch.setenv("KSE_PANEL_PASSWORD", "test-only-password")
    client = TestClient(main.app)
    login = client.post("/nadzor", data={"haslo": "test-only-password"}, follow_redirects=False)
    assert login.status_code == 303
    page = client.get("/nadzor")
    assert page.status_code == 200
    assert "noindex" in page.text and page.headers["X-Robots-Tag"] == "noindex"
    assert "Za mało danych" in page.text
    assert "Temperatura nietypowa dla tej pory roku" in page.text
    assert "1,05× PSE" in page.text
    drift = panel.drift_rows(frames["drift"])
    assert drift[0]["load"] is None  # missing value stays a gap, not 0
    assert drift[1]["temp"] is None  # no reference years: no verdict


def test_panel_is_closed_without_a_password(monkeypatch):
    monkeypatch.delenv("KSE_PANEL_PASSWORD", raising=False)
    client = TestClient(main.app)
    page = client.get("/nadzor")
    assert "Panel jest wyłączony" in page.text and "Stan modelu" not in page.text
    assert client.post("/nadzor", data={"haslo": ""}).status_code == 403
    assert not panel_auth.is_logged_in("anything")


def test_login_wrong_password_rate_limit_and_logout(monkeypatch):
    monkeypatch.setenv("KSE_PANEL_PASSWORD", "test-only-password")
    monkeypatch.setattr(main, "panel_guard", panel_auth.Guard())
    client = TestClient(main.app)
    page = client.get("/nadzor")
    assert 'type="password"' in page.text and page.headers["Cache-Control"] == "private, no-store"
    for _ in range(panel_auth.PER_IP_FAILS):
        assert client.post("/nadzor", data={"haslo": "wrong"}).status_code == 401
    # blocked now, even with the right password
    assert client.post("/nadzor", data={"haslo": "test-only-password"}).status_code == 429
    assert "kse_panel" not in client.cookies

    monkeypatch.setattr(main, "panel_guard", panel_auth.Guard())
    ok = client.post("/nadzor", data={"haslo": "test-only-password"}, follow_redirects=False)
    cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/nadzor" in cookie
    client.get("/nadzor/wyloguj", follow_redirects=False)
    assert "Wejście do panelu" in client.get("/nadzor").text


def test_changing_the_password_logs_out(monkeypatch):
    monkeypatch.setenv("KSE_PANEL_PASSWORD", "first-test-password")
    token = panel_auth.Guard().check("1.2.3.4", "first-test-password")
    assert panel_auth.is_logged_in(token)
    monkeypatch.setenv("KSE_PANEL_PASSWORD", "second-test-password")
    assert not panel_auth.is_logged_in(token)
