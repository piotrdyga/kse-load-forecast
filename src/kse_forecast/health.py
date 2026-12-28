"""Status modelu z BigQuery i komunikat do alarmu, tylko gdy status się zmienia.

Po `dbt build` codzienny pipeline czyta jeden wiersz `kse_monitoring.mon_model_health`
(ok / watch / alert / insufficient_data) i porównuje go z poprzednim statusem zapisanym
w `data/monitoring/last_error_status.txt` (w chmurze to plik w buckecie). Przy zmianie
wypisuje na standardowe wyjście jedną linię JSON z polem `kse_event`. Cloud Run zamienia
taką linię w ustrukturyzowany wpis w Cloud Logging, a alarm w Cloud Monitoring
(`cloud/alerts/`) reaguje na wpis z `new_status = "alert"`.

Dlaczego tylko przy zmianie: status `alert` potrafi trwać tygodniami, a SMS codziennie
o tym samym szybko przestałby być czytany. Powiadomienie przychodzi raz, gdy model
wchodzi w alert, a powrót do `ok` widać w logu i na dashboardzie.
"""

import json
import logging
from pathlib import Path

from kse_forecast import config

logger = logging.getLogger(__name__)

STATE_FILE = config.DATA_DIR / "monitoring" / "last_error_status.txt"
EVENT = "model_status_change"
WEEKLY_EVENT = "weekly_summary"
HEALTH_QUERY = """
select error_status, n_days_window, mae_window_mw, pse_mae_window_mw, mae_ratio_to_pse,
    bias_window_mw, is_temperature_drift, is_load_drift, is_weather_forecast_degraded,
    days_since_last_run, reasons
from `{project}.kse_monitoring.mon_model_health`
"""


def read_previous_status(path: Path = STATE_FILE) -> str | None:
    """Poprzedni status albo None, gdy pliku jeszcze nie ma (pierwsze uruchomienie)."""
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except FileNotFoundError:
        return None


def status_change_event(previous: str | None, health: dict) -> dict | None:
    """Wpis do logu przy zmianie statusu, None gdy status ten sam.

    Pierwsze uruchomienie (brak poprzedniego statusu) też jest zmianą: jeśli model jest
    od razu w alercie, chcemy o tym wiedzieć.
    """
    current = health["error_status"]
    if current == previous:
        return None
    reasons = list(health.get("reasons") or [])
    return {
        "severity": "WARNING" if current == "alert" else "INFO",
        "message": f"KSE model status: {previous or 'none'} -> {current}"
        + (f" ({'; '.join(reasons)})" if reasons else ""),
        "kse_event": EVENT,
        "old_status": previous,
        "new_status": current,
        "mae_ratio_to_pse": health.get("mae_ratio_to_pse"),
        "bias_window_mw": health.get("bias_window_mw"),
        "reasons": reasons,
    }


STATUS_WORDS = {
    "ok": "w normie",
    "watch": "do obserwacji",
    "alert": "alarm",
    "insufficient_data": "za malo danych",
}


def _days(n: int) -> str:
    return "1 dnia" if n == 1 else f"{n} dni"


def weekly_summary_text(health: dict) -> str:
    """Krótki stan modelu do SMS-a (środa), zwykłymi słowami. Bez polskich znaków, bo SMS
    z nimi mieści o ponad połowę mniej tekstu (kodowanie UCS-2 zamiast GSM-7)."""
    status = health["error_status"]
    parts = ["KSE: Cotygodniowy przeglad."]
    if health.get("mae_window_mw") is not None and health.get("pse_mae_window_mw") is not None:
        parts.append(
            f"Sredni blad z {_days(health.get('n_days_window') or 0)}: nasz {health['mae_window_mw']:.0f} MW,"
            f" PSE {health['pse_mae_window_mw']:.0f} MW."
        )
    bias = health.get("bias_window_mw")
    if bias is not None and abs(bias) >= 50:
        parts.append(f"Prognoza za {'niska' if bias > 0 else 'wysoka'} srednio o {abs(bias):.0f} MW.")
    unusual = [
        name
        for key, name in [
            ("is_temperature_drift", "temperatura"),
            ("is_load_drift", "zapotrzebowanie"),
            ("is_weather_forecast_degraded", "prognoza pogody"),
        ]
        if health.get(key)
    ]
    parts.append(f"Nietypowe: {', '.join(unusual)}." if unusual else "Pogoda i dane w normie.")
    if health.get("days_since_last_run"):
        parts.append(f"Ostatnia prognoza {health['days_since_last_run']} dni temu!")
    parts.append(f"Ocena: {STATUS_WORDS.get(status, status)}.")
    return " ".join(parts)


def weekly_summary_event(health: dict) -> dict:
    """Wpis do logu na cotygodniowe przypomnienie (zawsze, niezależnie od zmiany statusu)."""
    text = weekly_summary_text(health)
    return {"severity": "NOTICE", "message": text, "summary": text, "kse_event": WEEKLY_EVENT,
            "status": health["error_status"]}


def fetch_health(project: str = config.GCP_PROJECT) -> dict:
    """Jedyny wiersz mon_model_health jako słownik (zapytanie skanuje kilka kB)."""
    from google.cloud import bigquery

    client = bigquery.Client(project=project, location=config.BQ_LOCATION)
    rows = list(client.query(HEALTH_QUERY.format(project=project)).result())
    if len(rows) != 1:
        raise RuntimeError(f"mon_model_health: oczekiwany 1 wiersz, jest {len(rows)}")
    return dict(rows[0].items())


def weekly_summary() -> dict:
    """Cotygodniowy stan modelu: jedna linia JSON na stdout (alarm w cloud/alerts/ wysyła SMS)."""
    event = weekly_summary_event(fetch_health())
    print(json.dumps(event, ensure_ascii=False, default=str), flush=True)
    return event


def check_status(path: Path = STATE_FILE) -> dict | None:
    """Sprawdza status, przy zmianie wypisuje wpis JSON i zapisuje nowy status."""
    health = fetch_health()
    event = status_change_event(read_previous_status(path), health)
    if event is None:
        logger.info("Status modelu bez zmian: %s", health["error_status"])
        return None
    # JSON w jednej linii na stdout: Cloud Run zapisuje go jako jsonPayload.
    print(json.dumps(event, ensure_ascii=False, default=str), flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(health["error_status"], encoding="utf-8")
    return event
