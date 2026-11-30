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
| [Open-Meteo Previous Runs](https://open-meteo.com/en/docs/previous-runs-api) | archived **weather forecasts** (ECMWF IFS, issued 48 h ahead): temperature, apparent temperature, solar radiation, cloud cover, wind, precipitation for the 8 largest cities | 1 h |
| [Open-Meteo archive](https://open-meteo.com/en/docs/historical-weather-api) | the same variables as *observed* weather, used only as a reference | 1 h |

Weather is aggregated into one national series, weighted by city population. Models are trained and evaluated
on **forecast** weather, because only a forecast is known when predicting tomorrow (the same information PSE
has). The weather model is pinned to ECMWF IFS, since Open-Meteo's default `best_match` blends models
differently over time.

## Method

- **Features** (one row per UTC hour): calendar in Polish local time (hour, weekday, month, public holidays,
  bridge days, Christmas period), weather and heating/cooling degrees, demand lags of **48 h or more**
  (nothing that is unknown at forecast time).
- **Time handling:** everything is computed in UTC (no DST gaps or duplicates); calendar features are
  derived in `Europe/Warsaw`.
- **Validation:** expanding-window cross-validation with 14 monthly folds (2025-07 to 2026-08); each model
  is retrained on all data before the test month. Data from 2026-09-01 is a **holdout**, excluded from EDA
  and model selection, reserved for the final evaluation.
- **Metric:** MAE [MW]; RMSE and bias reported alongside.

## Models

Three model families, all on the same 18 features, each with a target in MW and a relative target
(`load / mean load of the last 7 days`):

- **Random forest** (bagging),
- **XGBoost** (boosting, absolute-error objective),
- **Neural network** (PyTorch MLP): hour, weekday and month as learned **embeddings**, standardized numeric
  inputs, L1 loss, early stopping on the last 28 days of the training window.

The selected model is an **ensemble**: the average of the neural network (both targets) and XGBoost (relative target).

## Results (cross-validation, 14 folds, forecast weather)

| Model | MAE [MW] | Bias [MW] | Months better than PSE |
|---|---|---|---|
| PSE official forecast | 429 | −152 | – |
| **Ensemble** (neural net + XGBoost) | **458** | +40 | 8 / 14 |
| Neural network (MLP with embeddings) | 486 | +52 | 5 / 14 |
| XGBoost (relative target) | 522 | +29 | 5 / 14 |
| Random forest (relative target) | 577 | +24 | 3 / 14 |
| Naive (same hour last week) | 994 | +13 | 0 / 14 |

Key findings:
- **Outside winter the ensemble beats PSE** (MAE 409 vs 429 MW); on ordinary days it is on par (434 vs 425 MW).
- The whole gap comes from winter (639 vs 431 MW), especially frost: the 2025/26 winter was much colder than
  anything in the training history. The neural network extrapolates better than tree models (MAE below −5 °C:
  977 vs 1055 for XGBoost and 1126 for random forest), but all models still underestimate demand in frost.
- Bridge days, holidays and the Christmas period remain 1.6–2.3× harder for the model than for PSE.
- Weather-forecast uncertainty costs the ensemble only ~15 MW (443 MW with observed weather vs 458 MW with
  forecasts), so the comparison with PSE is fair.

## Project structure

```
src/kse_forecast/
    config.py        paths, time zone, holdout and CV settings
    pse.py           PSE API client, incremental update, data quality checks
    weather.py       Open-Meteo client, population-weighted national average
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
