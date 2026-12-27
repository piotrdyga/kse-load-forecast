"""AI assistant (web/kse_web): tools, search, limits and the tool-use loop, with a fake Claude.

No API calls and no cost: the fake client plays back scripted responses."""

from types import SimpleNamespace

import pandas as pd
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402
from kse_web import assistant, data, knowledge, limits, main, tools  # noqa: E402
from test_web import daily_from, fake_hourly  # noqa: E402

DAYS = ["2027-01-10", "2027-01-11", "2027-01-12"]


def fake_toolbox() -> tools.Toolbox:
    hourly = fake_hourly(DAYS, with_actual=2)
    snap = data.Snapshot(hourly=hourly, daily=daily_from(hourly), fetched_at=0)
    history = pd.DataFrame({
        "date_local": pd.to_datetime(["2027-01-08", "2027-01-09"]).date,
        "n_hours": [24, 24], "load_max_mw": [24000.0, 25500.0], "hour_of_max": [17, 18],
        "load_min_mw": [15000.0, 14000.0], "load_mean_mw": [19000.0, 19500.0],
        "energy_gwh": [456.0, 468.0], "temp_mean_c": [-3.0, -7.5], "temp_min_c": [-8.0, -12.0],
    })
    health = pd.DataFrame([{"error_status": "ok", "mae_window_mw": 400.0,
                            "reasons": [], "last_target_date": pd.Timestamp("2027-01-12").date()}])

    def runner(sql: str) -> pd.DataFrame:
        return history if "fct_load_weather_hourly" in sql else health

    extra = tools.QueryCache({"load_history": tools.load_history_query,
                              "model_health": tools.model_health_query}, runner=runner)
    return tools.Toolbox(lambda: snap, extra)


# --- tools ---------------------------------------------------------------------------------


def test_forecast_day_latest_and_unknown_day():
    tb = fake_toolbox()
    latest = tb.run("get_forecast_day", {"day": "latest"})
    assert latest["date"] == "2027-01-12"
    assert latest["ours"]["peak_mw"] == 15000 + 200 * 23
    assert latest["ours"]["peak_hour"] == "23:00"
    assert latest["pse"]["peak_mw"] == latest["ours"]["peak_mw"] + 300
    assert "actual" not in latest  # no actual load yet

    done = tb.run("get_forecast_day", {"day": "2027-01-10"})
    assert done["mae_ours_mw"] == 100 and done["mae_pse_mw"] == 200

    missing = tb.run("get_forecast_day", {"day": "2026-01-01"})
    assert "error" in missing and missing["available_from"] == "2027-01-10"
    assert "error" in tb.run("get_forecast_day", {"day": "DROP TABLE"})


def test_accuracy_history_health_and_limits_of_ranges():
    tb = fake_toolbox()
    acc = tb.run("get_forecast_accuracy", {"start_date": "2027-01-01", "end_date": "2027-01-31"})
    assert acc["n_days"] == 2 and acc["days_ours_better"] == 2
    too_long = tb.run("get_forecast_accuracy", {"start_date": "2026-01-01",
                                                "end_date": "2027-01-31"})
    assert "error" in too_long

    hist = tb.run("get_load_history", {"start_date": "2027-01-01", "end_date": "2027-01-31"})
    assert hist["highest_hour"] == {"date": "2027-01-09", "hour": 18, "mw": 25500}

    health = tb.run("get_model_health", {})
    assert health["error_status"] == "ok" and health["reasons"] == []
    assert tb.run("get_final_test_results", {})["mae_ours"] == 408
    assert "error" in tb.run("no_such_tool", {})


def test_docs_search_finds_relevant_passages():
    hits = knowledge.index().search("pogoda weather forecast Open-Meteo", k=4)
    assert hits and any("Open-Meteo" in h["text"] for h in hits)
    corpus = " ".join(c["text"] for c in knowledge.index().chunks)
    assert "Avast" not in corpus and "CLAUDE.local" not in corpus  # internal notes stay out


# --- the loop with a fake Claude -------------------------------------------------------------


def block(**kw):
    return SimpleNamespace(**kw)


def response(stop, *content, tin=1000, tout=100):
    return SimpleNamespace(stop_reason=stop, content=list(content),
                           usage=SimpleNamespace(input_tokens=tin, output_tokens=tout))


class FakeClient:
    def __init__(self, script):
        self.script, self.calls = list(script), []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return self.script.pop(0)


def test_loop_runs_tool_then_answers():
    fake = FakeClient([
        response("tool_use", block(type="tool_use", id="t1", name="get_forecast_day",
                                   input={"day": "latest"})),
        response("end_turn", block(type="text", text="Szczyt jutro o 23:00: 19 600 MW.")),
    ])
    ans = assistant.Assistant(fake_toolbox(), client=fake, model="claude-haiku-5-5").ask("szczyt?")
    assert ans.ok and "19 600" in ans.text
    assert ans.tools_used == ["get_forecast_day"]
    # the tool result went back to the model as JSON with the real numbers
    result = fake.calls[1]["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "t1" and "19600" in result["content"]
    assert ans.input_tokens == 2000 and ans.cost_usd == pytest.approx(0.0003)


def test_loop_stops_after_max_rounds_and_hides_cut_off_answers():
    endless = [response("tool_use", block(type="tool_use", id=f"t{i}", name="get_model_health",
                                          input={})) for i in range(10)]
    fake = FakeClient(endless)
    ans = assistant.Assistant(fake_toolbox(), client=fake).ask("?")
    assert not ans.ok and len(fake.calls) == assistant.MAX_TOOL_ROUNDS + 1
    assert fake.calls[-1]["tool_choice"] == {"type": "none"}  # last call may not use tools

    cut = FakeClient([response("max_tokens", block(type="text", text="Szczyt jutro o"))])
    assert assistant.Assistant(fake_toolbox(), client=cut).ask("?").text == assistant.UNAVAILABLE


def test_no_credentials_means_assistant_off():
    a = assistant.Assistant(fake_toolbox(), client=None)
    assert not a.available and a.ask("?").text == assistant.UNAVAILABLE


# --- limits ----------------------------------------------------------------------------------


def test_limiter_per_visitor_global_budget_and_pause():
    now = {"t": 1000.0}
    lim = limits.Limiter(per_visitor=2, min_seconds=10, global_per_day=3, budget_usd=1.0,
                         clock=lambda: now["t"])
    a, b = lim.visitor_id("1.1.1.1"), lim.visitor_id("2.2.2.2")
    assert lim.check_and_count(a).allowed
    assert not lim.check_and_count(a).allowed  # too soon
    now["t"] += 11
    assert lim.check_and_count(a).allowed
    now["t"] += 11
    assert not lim.check_and_count(a).allowed  # daily limit per visitor
    assert lim.check_and_count(b).allowed  # 3rd question of the day overall
    assert not lim.check_and_count(lim.visitor_id("3.3.3.3")).allowed  # global limit

    broke = limits.Limiter(budget_usd=0.01)
    broke.add_cost(0.02)
    assert not broke.check_and_count(broke.visitor_id("x")).allowed


def test_client_ip_takes_the_entry_added_by_google():
    assert limits.client_ip({"x-forwarded-for": "6.6.6.6, 1.2.3.4"}, "?") == "1.2.3.4"
    assert limits.client_ip({}, "9.9.9.9") == "9.9.9.9"


# --- the endpoint ----------------------------------------------------------------------------


def test_endpoint_validates_and_limits(monkeypatch):
    fake = FakeClient([response("end_turn", block(type="text", text="Odpowiedź."))] * 5)
    monkeypatch.setattr(main, "helper", assistant.Assistant(fake_toolbox(), client=fake))
    monkeypatch.setattr(main, "limiter", limits.Limiter(per_visitor=1, min_seconds=0))
    client = TestClient(main.app)

    assert client.get("/asystent").status_code == 200
    assert client.post("/api/assistant", json={"question": "x" * 301}).status_code == 400
    assert client.post("/api/assistant", json={"question": "   "}).status_code == 400
    ok = client.post("/api/assistant", json={"question": "Jaki szczyt jutro?"})
    assert ok.status_code == 200 and ok.json()["answer"] == "Odpowiedź."
    assert client.post("/api/assistant", json={"question": "I jeszcze?"}).status_code == 429


def test_endpoint_when_assistant_off(monkeypatch):
    monkeypatch.setattr(main, "helper", assistant.Assistant(fake_toolbox(), client=None))
    client = TestClient(main.app)
    assert "wyłączony" in client.get("/asystent").text
    assert client.post("/api/assistant", json={"question": "?"}).status_code == 503


def test_markdown_bold_is_removed():
    assert assistant.plain("**Brak danych** o __mrozach__, 2 * 3") == "Brak danych o mrozach, 2 * 3"
