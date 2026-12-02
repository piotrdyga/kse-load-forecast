# kse-load-forecast

Day-ahead hourly electricity demand forecasting for the Polish power system (KSE), benchmarked against
the official forecast published by the transmission system operator (PSE).

**Status:** data pipeline (including archived weather forecasts), exploratory analysis and model selection
with time-series cross-validation. Planned: feature selection, experiment tracking (MLflow), orchestration
(Airflow), serving (FastAPI), GCP (GCS + BigQuery), Docker.

## Problem

Every day, predict the hourly national demand [MW] for the next day (24 values; 23/25 on DST change days)
and compare against PSE's own day-ahead forecast (`load_fcst`).

## Data

| Source | What | Resolution |
|---|---|---|
| [PSE API](https://api.raporty.pse.pl/api/kse-load) (`kse-load`) | actual demand (target) and PSE forecast (benchmark), since 2024-06-14 | 15 min |
| [Open-Meteo Previous Runs](https://open-meteo.com/en/docs/previous-runs-api) | archived **weather forecasts** (ECMWF IFS, issued 48 h ahead): temperature, apparent temperature, solar radiation, cloud cover, wind, precipitation for the 16 voivodeship capitals | 1 h |
| [GUS Local Data Bank](https://bdl.stat.gov.pl) (Statistics Poland) | electricity consumption by voivodeship, 2025 (variables [8863](https://bdl.stat.gov.pl/api/v1/data/by-variable/8863?unit-level=2&year=2025&format=json) total and [8865](https://bdl.stat.gov.pl/api/v1/data/by-variable/8865?unit-level=2&year=2025&format=json) energy sector), used as regional weights | yearly |
| [Open-Meteo archive](https://open-meteo.com/en/docs/historical-weather-api) | the same variables as *observed* weather, used only as a reference | 1 h |

Weather is aggregated into one national series: each of the 16 voivodeships is represented by its capital and
weighted by its electricity consumption **excluding the energy sector** (power plants' own use and mining), because
that consumption runs around the clock and follows national demand rather than the local weather. In
cross-validation this beat both the previous 8-city population weighting and weighting by population or total
consumption of the voivodeship. Models are trained and evaluated
on **forecast** weather, because only a forecast is known when predicting tomorrow (the same information PSE
has). The weather model is pinned to ECMWF IFS 0.25°, since Open-Meteo's default `best_match` blends models
differently over time. Values missing from that archive (e.g. cloud cover on 17–22 April 2026) are filled
from ECMWF IFS 9 km, also issued 48 h ahead, so gaps are covered by another real forecast and never by
observed weather.

## Method

- **Features** (one row per UTC hour): calendar in Polish local time (hour, weekday, month, public holidays,
  bridge days, Christmas period), weather, heating/cooling degrees with
  [Eurostat](https://ec.europa.eu/eurostat/cache/metadata/en/nrg_chdd_esms.htm) thresholds (15 °C / 21 °C),
  **thermal inertia** (mean heating degrees over the last 72 h, because buildings cool down slowly), and demand
  lags of **48 h or more** (nothing that is unknown at forecast time).
- **Time handling:** everything is computed in UTC (no DST gaps or duplicates); calendar features are
  derived in `Europe/Warsaw`.
- **Validation:** expanding-window cross-validation with 14 monthly folds (2025-07 to 2026-08); each model
  is retrained on all data before the test month. Data from 2026-09-01 is a **holdout**, excluded from EDA
  and model selection, reserved for the final evaluation.
- **Metric:** MAE [MW]; RMSE and bias reported alongside.

## Models

Three model families, all on the same 19 features, each with a target in MW and a relative target
(`load / mean load of the last 7 days`):

- **Random forest** (bagging),
- **XGBoost** (boosting, absolute-error objective),
- **Neural network** (PyTorch MLP): hour, weekday and month as learned **embeddings**, standardized numeric
  inputs, L1 loss, early stopping on the last 28 days of the training window.

The selected model is an **ensemble**: the average of the neural network (both targets) and XGBoost (relative target).

## Results (cross-validation, 14 folds, forecast weather)

| Model | MAE [MW] | Bias [MW] | Months better than PSE |
|---|---|---|---|
| PSE official forecast | 433 | −157 | – |
| **Ensemble** (neural net + XGBoost) | **438** | +57 | 8 / 14 |
| Neural network (relative target) | 468 | +73 | 7 / 14 |
| XGBoost (relative target) | 509 | +37 | 6 / 14 |
| Random forest | 564 | +86 | 3 / 14 |
| Naive (same hour last week) | 990 | +5 | 0 / 14 |

Key findings:
- **Outside winter the ensemble beats PSE** (MAE 409 vs 434 MW); on ordinary days it is slightly better
  (418 vs 429 MW).
- The gap comes from winter (546 vs 431 MW), especially frost: the 2025/26 winter was much colder than
  anything in the training history. The neural network extrapolates far better than tree models (MAE below
  −5 °C: 673–747 vs 1014 for XGBoost and 1149 for random forest), but all models still underestimate demand
  in frost.
- The thermal inertia feature cut the ensemble's frost error from about 890 to about 670 MW.
- Weighting weather by regional electricity use (16 voivodeship capitals instead of the 8 largest cities by
  population) lowered MAE by ~5 MW on average over 3 random seeds (445 → 439 MW), entirely outside winter.
- Bridge days, holidays and the Christmas period remain 1.4–2.1× harder for the model than for PSE.
- Weather-forecast uncertainty costs the ensemble only ~5 MW (434 MW with observed weather vs 438 MW with
  forecasts), so the comparison with PSE is fair.
- Results carry a few MW of noise (random seed, tiny data revisions; winter figures move by 10–20 MW), so
  variants differing by 2–3 MW are treated as a tie and compared over several seeds.

## Project structure

```
src/kse_forecast/
    config.py        paths, time zone, holdout and CV settings
    pse.py           PSE API client, incremental update, data quality checks
    weather.py       Open-Meteo client, national average weighted by regional electricity use (GUS)
    features.py      feature table (1 row = 1 hour)
    validation.py    holdout split and monthly expanding-window CV folds
    models.py        candidate models (sklearn-compatible): random forest, XGBoost, neural net, ensemble
    neural.py        PyTorch MLP with calendar embeddings, wrapped in a sklearn interface
    evaluation.py    metrics and cross-validation runner
    __main__.py      command line interface
tests/               pytest: DST handling, no leakage in lags and folds, data contracts, neural net
notebooks/
    01_eda.ipynb              exploratory analysis (development data only)
    02_model_selection.ipynb  cross-validation and model choice
data/                not in git; recreated by the pipeline
```

## How to run

```bash
python -m venv .venv
.venv\Scripts\Activate.ps1          # Windows PowerShell (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
pip install -e .

python -m kse_forecast update-data     # download / incrementally update PSE and weather data
python -m kse_forecast build-features  # build feature tables (forecast weather + observed weather)
python -m kse_forecast cv              # cross-validate all candidate models
pytest                                 # run tests
ruff check .                           # lint
```

The first `update-data` downloads the full history (around 900 API calls, several minutes);
later runs only fetch the missing days.
