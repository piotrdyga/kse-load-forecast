"""Website: tomorrow's hourly load forecast next to PSE's, and how both did day by day.

FastAPI serves HTML pages (Jinja2 templates, charts drawn in the browser by Chart.js) and the
same data as JSON (/api/..., documented at /docs). Data comes from the BigQuery marts built by
dbt (see data.py). Run locally: docker compose --profile web up web  ->  http://localhost:8000
"""

import logging
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from kse_web import data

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
    return f"{value:,.0f}".replace(",", "\u202f")


def today_warsaw() -> str:
    """Today's date in Poland (Cloud Run runs in UTC)."""
    return datetime.now(ZoneInfo("Europe/Warsaw")).date().isoformat()


templates.env.filters["pl_date"] = pl_date
templates.env.filters["mw"] = mw
templates.env.filters["short_date"] = lambda d: date.fromisoformat(d).strftime("%d.%m.%Y")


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
