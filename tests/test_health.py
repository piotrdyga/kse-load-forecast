"""Alarm o statusie modelu: wpis tylko przy zmianie statusu, stan w pliku."""

import json

from kse_forecast import health


def test_no_event_when_status_unchanged():
    assert health.status_change_event("alert", {"error_status": "alert", "reasons": []}) is None


def test_event_on_change_to_alert():
    event = health.status_change_event(
        "ok", {"error_status": "alert", "reasons": ["error alert: MAE or bias over the alert threshold"]}
    )
    assert event["kse_event"] == "model_status_change"
    assert (event["old_status"], event["new_status"]) == ("ok", "alert")
    assert event["severity"] == "WARNING"
    assert "ok -> alert" in event["message"]


def test_first_run_counts_as_change():
    event = health.status_change_event(None, {"error_status": "insufficient_data", "reasons": None})
    assert event["new_status"] == "insufficient_data"
    assert event["severity"] == "INFO"
    assert event["reasons"] == []


def test_check_status_writes_state_and_prints_once(tmp_path, monkeypatch, capsys):
    state = tmp_path / "monitoring" / "last_error_status.txt"
    monkeypatch.setattr(health, "fetch_health", lambda: {"error_status": "alert", "reasons": ["x"]})

    assert health.check_status(state)["new_status"] == "alert"
    line = capsys.readouterr().out.strip()
    assert json.loads(line)["new_status"] == "alert"  # one JSON line for Cloud Logging
    assert state.read_text(encoding="utf-8") == "alert"

    # next day, still alert: no second notification
    assert health.check_status(state) is None
    assert capsys.readouterr().out == ""


def test_weekly_summary_text_is_short_ascii():
    text = health.weekly_summary_text(
        {
            "error_status": "watch",
            "n_days_window": 28,
            "mae_window_mw": 455.4,
            "pse_mae_window_mw": 410.2,
            "mae_ratio_to_pse": 1.11,
            "bias_window_mw": 251.6,
            "is_temperature_drift": True,
            "is_load_drift": False,
            "is_weather_forecast_degraded": False,
            "days_since_last_run": 0,
        }
    )
    assert text == (
        "KSE: Cotygodniowy przeglad. Sredni blad z 28 dni: nasz 455 MW, PSE 410 MW. "
        "Prognoza za niska srednio o 252 MW. Nietypowe: temperatura. Ocena: do obserwacji."
    )
    assert text.isascii() and len(text) <= 160  # one SMS


def test_weekly_summary_without_data():
    event = health.weekly_summary_event({"error_status": "insufficient_data", "mae_window_mw": None})
    assert event["kse_event"] == "weekly_summary"
    assert event["summary"] == (
        "KSE: Cotygodniowy przeglad. Pogoda i dane w normie. Ocena: za malo danych."
    )
