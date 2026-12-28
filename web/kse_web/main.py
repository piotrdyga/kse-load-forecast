"""Website: tomorrow's hourly load forecast next to PSE's, and how both did day by day.

FastAPI serves HTML pages (Jinja2 templates, charts drawn in the browser by Chart.js) and the
same data as JSON (/api/..., documented at /docs). Data comes from the BigQuery marts built by
dbt (see data.py). Run locally: docker compose --profile web up web  ->  http://localhost:8000
"""

import logging
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from kse_web import assistant, data, limits, panel, panel_auth, tools

logging.basicConfig(level=logging.INFO)

HERE = Path(__file__).parent
REPO_URL = "https://github.com/piotrdyga/kse-load-forecast"

app = FastAPI(
    title="KSE load forecast",
    description="Day-ahead hourly electricity demand forecast for Poland, compared with PSE.",
    version="1.0",
)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
cache = data.MartsCache()

MAX_QUESTION_CHARS = 300
helper = assistant.Assistant(tools.Toolbox(lambda: cache.get()), client=assistant.make_client())
assistant.startup_alert_if_off(helper.client)
limiter = limits.Limiter()
panel_cache = tools.QueryCache(panel.QUERIES)  # only fetched when someone opens /nadzor
panel_guard = panel_auth.Guard()

MONTHS = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
          "września", "października", "listopada", "grudnia"]
WEEKDAYS = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]


def pl_date(d: date | str, weekday: bool = False) -> str:
    """2026-12-28 -> '28 grudnia 2026' (optionally with the day of the week)."""
    d = date.fromisoformat(d) if isinstance(d, str) else d
    text = f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    return f"{WEEKDAYS[d.weekday()]}, {text}" if weekday else text


def mw(value) -> str:
    """12345.0 -> '12 345' (Polish thousands separator), None -> '–'."""
    if value is None:
        return "–"
    # No-break space: the web font has no glyph for the narrow one (U+202F), and Intl pl-PL in the
    # charts uses U+00A0 too.
    return f"{value:,.0f}".replace(",", "\u00a0")


def today_warsaw() -> str:
    """Today's date in Poland (Cloud Run runs in UTC)."""
    return datetime.now(ZoneInfo("Europe/Warsaw")).date().isoformat()


def dec(value, digits: int = 1, sign: bool = False) -> str:
    """1.5 -> '1,5' (Polish decimal comma), None -> '–'."""
    if value is None:
        return "–"
    return f"{value:{'+' if sign else ''}.{digits}f}".replace(".", ",").replace("-", "−")


templates.env.filters["pl_date"] = pl_date
templates.env.filters["dec"] = dec
templates.env.filters["mw"] = mw
templates.env.filters["short_date"] = lambda d: date.fromisoformat(d).strftime("%d.%m.%Y")
templates.env.filters["day_month"] = lambda d: date.fromisoformat(d).strftime("%d.%m")


def _page(request: Request, name: str, **context) -> HTMLResponse:
    response = templates.TemplateResponse(request, name, {"repo_url": REPO_URL, **context})
    # Browsers and the Cloud Run front end may cache the page briefly too.
    response.headers["Cache-Control"] = "public, max-age=300"
    return response


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def forecast_page(request: Request):
    snap = cache.get()
    return _page(request, "forecast.html", active="forecast",
                 forecast=data.latest_forecast(snap.hourly), today=today_warsaw())


@app.get("/wyniki", response_class=HTMLResponse, include_in_schema=False)
def results_page(request: Request):
    snap = cache.get()
    return _page(request, "results.html", active="results",
                 res=data.results(snap.hourly, snap.daily), holdout=data.HOLDOUT)


@app.get("/o-projekcie", response_class=HTMLResponse, include_in_schema=False)
def about_page(request: Request):
    return _page(request, "about.html", active="about")


def _private(response):
    """The panel is never cached (not by the browser, not by Google's front end) nor indexed."""
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Robots-Tag"] = "noindex"
    return response


def _login_page(request: Request, error: str | None = None, status_code: int = 200):
    response = _page(request, "login.html", active="monitoring", error=error,
                     enabled=panel_auth.password() is not None)
    response.status_code = status_code
    return _private(response)


@app.get("/nadzor", response_class=HTMLResponse, include_in_schema=False)
def monitoring_page(request: Request):
    """Analyst panel ("Panel" in the menu), read-only, behind a simple password (panel_auth.py)."""
    if not panel_auth.is_logged_in(request.cookies.get(panel_auth.COOKIE)):
        return _login_page(request)
    p = panel.build(panel_cache.get("dashboard"), panel_cache.get("drift"), panel_cache.get("health"))
    return _private(_page(request, "monitoring.html", active="monitoring", p=p))


@app.post("/nadzor", response_class=HTMLResponse, include_in_schema=False)
async def monitoring_login(request: Request):
    ip = limits.client_ip(request.headers, request.client.host if request.client else "?")
    if panel_auth.password() is None:
        return _login_page(request, status_code=403)
    if panel_guard.blocked(ip):
        return _login_page(request, "Za dużo prób. Spróbuj ponownie za kwadrans.", 429)
    body = (await request.body())[:1000].decode("utf-8", "replace")
    given = parse_qs(body).get("haslo", [""])[0]
    token = panel_guard.check(ip, given)
    if token is None:
        return _login_page(request, "Złe hasło.", 401)
    response = RedirectResponse("/nadzor", status_code=303)
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    response.set_cookie(panel_auth.COOKIE, token, max_age=panel_auth.COOKIE_MAX_AGE, path="/nadzor",
                        httponly=True, samesite="strict", secure=secure)
    return _private(response)


@app.get("/nadzor/wyloguj", include_in_schema=False)
def monitoring_logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(panel_auth.COOKIE, path="/nadzor")
    return _private(response)


@app.get("/asystent", response_class=HTMLResponse, include_in_schema=False)
def assistant_page(request: Request):
    return _page(request, "assistant.html", active="assistant", available=helper.available,
                 max_chars=MAX_QUESTION_CHARS, per_visitor=limiter.per_visitor)


class Turn(BaseModel):
    role: str
    text: str


class Question(BaseModel):
    question: str
    # Earlier turns of the conversation, kept only in the visitor's browser (never on the server).
    # Untrusted: assistant.clean_history cuts each message and the total to a fixed length.
    history: list[Turn] = Field(default_factory=list, max_length=100)
    summary: str = Field(default="", max_length=5000)  # running summary of older turns (untrusted)


@app.post("/api/assistant", tags=["assistant"])
def api_assistant(q: Question, request: Request):
    """Ask the AI assistant a question about the forecast or the project (limited per day)."""
    question = " ".join(q.question.split())  # one line, no stray whitespace
    if not question:
        return JSONResponse({"answer": "Proszę wpisać pytanie.", "ok": False}, status_code=400)
    if len(question) > MAX_QUESTION_CHARS:
        return JSONResponse({"answer": f"Pytanie może mieć najwyżej {MAX_QUESTION_CHARS} znaków.",
                             "ok": False}, status_code=400)
    if not helper.available:
        return JSONResponse({"answer": assistant.UNAVAILABLE, "ok": False}, status_code=503)

    ip = limits.client_ip(request.headers, request.client.host if request.client else "?")
    decision = limiter.check_and_count(limiter.visitor_id(ip))
    if not decision.allowed:
        return JSONResponse({"answer": decision.reason, "ok": False,
                             "remaining_today": decision.remaining_today}, status_code=429)
    if not limiter.try_slot():
        return JSONResponse({"answer": "Asystent odpowiada teraz komuś innemu. Spróbuj za chwilę.",
                             "ok": False, "remaining_today": decision.remaining_today},
                            status_code=503)
    try:
        ans = helper.ask(question, [h.model_dump() for h in q.history], q.summary)
    finally:
        limiter.release_slot()
    limiter.add_cost(ans.cost_usd)
    return {"answer": ans.text, "ok": ans.ok, "tools_used": ans.tools_used,
            "sources": ans.sources, "remaining_today": decision.remaining_today,
            "summary": ans.summary, "summarized": ans.summarized}


@app.get("/api/assistant/limit", tags=["assistant"])
def api_assistant_limit(request: Request):
    """How many questions this visitor has left today (counts nothing)."""
    ip = limits.client_ip(request.headers, request.client.host if request.client else "?")
    return {"remaining_today": limiter.remaining(limiter.visitor_id(ip)),
            "per_visitor": limiter.per_visitor}


@app.get("/api/forecast", tags=["data"])
def api_forecast():
    """The newest forecast day: hourly forecast (ours and PSE's) in MW, Polish local time."""
    return data.latest_forecast(cache.get().hourly)


@app.get("/api/results", tags=["data"])
def api_results():
    """Daily MAE and bias of our forecast and PSE's, on finished days only."""
    snap = cache.get()
    return data.results(snap.hourly, snap.daily)


@app.get("/health", include_in_schema=False)
def health():
    return {"status": "ok"}
