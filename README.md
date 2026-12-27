# kse-load-forecast

[![CI](https://github.com/piotrdyga/kse-load-forecast/actions/workflows/ci.yml/badge.svg)](https://github.com/piotrdyga/kse-load-forecast/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Every morning, a forecast of tomorrow's hourly electricity demand in Poland, made automatically in
Google Cloud and compared with the official forecast of the grid operator (PSE).**

An end-to-end data project: public APIs → Cloud Storage and BigQuery → dbt models with tests → a
retrained ML ensemble → a FastAPI website, scheduled daily in Cloud Run, with Docker, MLflow and CI.

**Live website:** [kse-web-1085077385747.europe-west1.run.app](https://kse-web-1085077385747.europe-west1.run.app) (in Polish; the first visit after a quiet
period takes a few seconds while Cloud Run starts).

## At a glance

| | Our model | PSE (official) |
|---|---|---|
| **Final test on unseen data** (1 Sep – 25 Dec 2026, 2,785 hours, run once) | **408 MW** MAE | **403 MW** MAE |
| Cross-validation (14 monthly folds, Jul 2025 – Aug 2026) | **419 MW** MAE | 433 MW MAE |

Average demand is about 18,000 MW, so both forecasts miss by a little over 2% per hour. On unseen data the
model is **on par with PSE** (a tie on ordinary days), better in September and December, worse in
November. Its weak spots: it underestimates demand in cold spells and on holidays
([details](#final-holdout-test-1-sep--25-dec-2026)).

![Website: tomorrow's forecast next to PSE's](docs/images/website_forecast.png)

*[The website](https://kse-web-1085077385747.europe-west1.run.app) (FastAPI, page in Polish): tomorrow's 24 hourly values from the model and from PSE.*

## Architecture

```mermaid
flowchart LR
    subgraph sources["Public data"]
        PSE["PSE API<br/>demand + PSE forecast"]
        OM["Open-Meteo<br/>weather forecasts, 16 cities"]
    end

    subgraph gcp["Google Cloud (daily, 10:00 Warsaw time)"]
        SCH["Cloud Scheduler"] --> JOB
        JOB["Cloud Run job<br/>1. update data<br/>2. retrain ensemble, forecast tomorrow<br/>3. load to BigQuery<br/>4. dbt build"]
        JOB <--> GCS[("Cloud Storage<br/>raw data, forecast history")]
        JOB --> RAW[("BigQuery<br/>kse_raw")]
        RAW --> DBT["dbt<br/>staging → intermediate → marts<br/>+ data tests"]
        DBT --> MARTS[("BigQuery<br/>kse_marts")]
        BUD["Budget alert<br/>→ billing cut-off"]
    end

    PSE --> JOB
    OM --> JOB
    MARTS --> WEB["FastAPI website<br/>forecast, results, JSON API"]

    subgraph local["Local (Docker Compose)"]
        AF["Airflow DAG<br/>(same 4 steps, paused)"]
        ML["MLflow<br/>experiment log"]
    end

    GH["GitHub Actions CI<br/>ruff + pytest"]
```

| Layer | Tools |
|---|---|
| Ingestion | Python clients for the PSE OData API and Open-Meteo (retries, incremental updates, data quality checks) |
| Storage and warehouse | Google Cloud Storage, BigQuery (raw layer loaded from Python) |
| Transformations | dbt (staging views, intermediate views, mart tables; uniqueness, ranges, gaps, freshness tests) |
| Modelling | pandas, scikit-learn, XGBoost, PyTorch, Optuna; time-series cross-validation, one-time holdout |
| Orchestration | Cloud Scheduler + Cloud Run job in production; Airflow 3 locally (paused, same steps) |
| Serving | FastAPI with Jinja2 pages and Chart.js, JSON API documented at `/docs` |
| Ops | Docker / Docker Compose, MLflow tracking, GitHub Actions CI, keyless service accounts, budget cut-off |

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
Each component is trained with 5 random seeds and averaged (15 models in total), which removes most of the
seed-to-seed variation of a single network.

**Hyperparameters** are tuned with [Optuna](https://optuna.org/) (TPE sampler, median pruning) inside the
same cross-validation, on every second fold (7 of 14 months), with the original hand-set values as the first
trial. The best values are stored in `src/kse_forecast/hyperparams.json`, so tuning runs once
(`python -m kse_forecast tune`, about 50 minutes on a desktop CPU). The holdout is not used.

### Why a simple neural network (literature)

Reasons specific to this project:

- About 2.5 years of hourly data (~20,000 rows) is little for a large network, so a small MLP is less likely
  to overfit.
- History already enters as lag features (48 h, 168 h, 7-day mean), so a recurrent network (LSTM) is less
  needed to "remember" the past.
- Hour, weekday and month are categories, not quantities, so they get embeddings.
- The network and XGBoost make errors in different places (the network extrapolates better in frost), so
  averaging them helps: the ensemble is about 30 MW better than its best component.
- It trains in seconds per fold on a desktop CPU, which makes 14-fold cross-validation on several seeds
  practical.

The network is not a copy of a model from a single paper, but its main choices follow published work:

- **A plain MLP is a strong baseline for day-ahead national load.** Pelekis et al. (2023) compared five deep
  learning models on hourly day-ahead forecasts of Portugal's national load (test year 2021). The ensemble of
  MLPs (2 hidden layers of 256 units) had a MAPE of 2.02%, second only to N-BEATS (1.90%) and ahead of TFT
  (2.17%), TCN (2.22%) and LSTM (2.23%). Tuning and training it took 262 minutes, compared with 2,300–6,700
  minutes for the other networks.
- **Calendar variables as embeddings.** Guo & Berkhahn (2016) showed that learned entity embeddings of
  categorical variables let a network place similar categories close to each other. Here hour, weekday and
  month are embedded instead of one-hot encoded.
- **Two hidden layers, automatic tuning with TPE, averaging several networks.** Lago et al. (2021) used the
  same recipe in their open benchmark DNN: a feed-forward network with two hidden layers, Adam and early
  stopping, with hyperparameters tuned by the tree-structured Parzen estimator, and a final forecast averaged
  over four networks. That paper forecasts electricity **prices**, not load, and its network predicts all 24
  hours at once.

Differences and limits: the Portuguese MLP mainly used past load (192 hourly lags), while this one also gets
weather and calendar features. It has layers of 128 and 64 units, chosen before tuning and kept by it. MAPE
figures from those papers cannot be compared directly with MAE in MW. This project did not test LSTM,
transformer or N-BEATS models itself. Pelekis et al. trained each network 30 times with different random
initialisations and took the median, and the combined forecast was always more accurate than the individual
runs. This is a candidate fix for this project's seed-to-seed spread.

References:
- S. Pelekis et al. (2023), *A comparative assessment of deep learning models for day-ahead load forecasting:
  Investigating key accuracy drivers*, Sustainable Energy, Grids and Networks,
  doi:[10.1016/j.segan.2023.101171](https://doi.org/10.1016/j.segan.2023.101171),
  [arXiv:2302.12168](https://arxiv.org/abs/2302.12168).
- C. Guo, F. Berkhahn (2016), *Entity Embeddings of Categorical Variables*,
  [arXiv:1604.06737](https://arxiv.org/abs/1604.06737).
- J. Lago, G. Marcjasz, B. De Schutter, R. Weron (2021), *Forecasting day-ahead electricity prices: A review of
  state-of-the-art algorithms, best practices and an open-access benchmark*, Applied Energy 293, 116983,
  [arXiv:2008.08004](https://arxiv.org/abs/2008.08004).

## Results (cross-validation, 14 folds, forecast weather)

The final model (tuned ensemble, 5 seeds per component) reaches **419 MW** against PSE's 433 MW; see
the tuning and seed-averaging notes below. The table compares the candidates before tuning (seed 42).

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
- **Hyperparameter tuning** (Optuna, December 2026) lowered the ensemble's MAE from 439.4 ± 1.1 to
  431.6 ± 9.3 MW (mean ± SD over random seeds 42, 1 and 2; per seed 427.2 / 425.2 / 442.3). That is on par
  with PSE (433 MW) on average, but seed 2 got worse and the spread between seeds grew. The table above is
  still from before tuning (seed 42).
- **Seed averaging** (each component trained on 5 seeds) lowered the tuned ensemble further to
  **419.1 ± 1.7 MW** (3 repeats with disjoint seed sets), below PSE's 433 MW, with outside-winter MAE of
  397 MW. Keeping only one network (relative target) plus XGBoost gives 428.3 MW, so both networks stay.
  Winter is still the weak spot (502 MW vs PSE's 431 MW).
- Results carry a few MW of noise (random seed, tiny data revisions; winter figures move by 10–20 MW), so
  variants differing by 2–3 MW are treated as a tie and compared over several seeds.

## Final holdout test (1 Sep – 25 Dec 2026)

Run once, after freezing the model: the ensemble is trained a single time on all data up to 31 August 2026
and forecasts every hour of the holdout (2,785 hours), with no retraining in between.

| Period | Ensemble MAE [MW] | PSE MAE [MW] |
|---|---|---|
| **Whole holdout** | **408** | **403** |
| Ordinary days | 399 | 398 |
| Holidays, bridge days, Christmas | 663 | 518 |
| September | 301 | 370 |
| October | 340 | 300 |
| November | 593 | 398 |
| December (to 25th) | 401 | 574 |

On unseen data the model is on par with the official PSE forecast (408 vs 403 MW, a tie on ordinary days),
better in September and December and clearly worse in November. It systematically underestimates demand
(bias +260 MW, +484 MW in November), while PSE overestimates; special days remain its weak spot.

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
    tuning.py        hyperparameter search (Optuna) inside the same CV
    forecast.py      day-ahead forecast: fresh data, retrain the ensemble, forecast tomorrow
    bq.py            raw layer in BigQuery
    tracking.py      optional MLflow experiment log (cv, daily forecast)
    history.py       earlier results imported into MLflow
    __main__.py      command line interface
tests/               pytest: DST handling, no leakage in lags and folds, data contracts, neural net
notebooks/
    01_eda.ipynb              exploratory analysis (development data only)
    02_model_selection.ipynb  cross-validation and model choice
airflow/             Airflow image (Dockerfile) and the daily DAG (dags/kse_daily_forecast.py)
dbt/                 dbt project: BigQuery staging, intermediate and mart layers
cloud/               Cloud Run job image, Cloud Build config, setup scripts, billing cut-off function
web/                 FastAPI website reading the BigQuery marts
docs/images/         screenshots for this README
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

## Daily pipeline (Docker + Airflow)

```bash
docker compose up -d --build   # Postgres + Airflow 3.4 (LocalExecutor); UI at http://localhost:8080
docker compose down            # stop (data, run history and logs stay)
```

The DAG `airflow/dags/kse_daily_forecast.py` runs every day at 10:00 Polish time, after PSE has
published the complete previous day and its own forecast for tomorrow:

`update_data` → `forecast` (retrain the frozen ensemble, forecast tomorrow) → `load_bq` (raw layer
in BigQuery) → `dbt_build` (staging, intermediate and mart models + tests). Each task retries twice,
15 minutes apart. Missed days are not backfilled (`catchup=False`): if the computer was off at
10:00, Airflow runs once as soon as it starts again, forecasting tomorrow from that moment; a
forecast for a day that has already begun would use information that was not known the day before.

The Airflow image keeps the forecast package and dbt in two separate virtual environments, so
Airflow never needs access to the Docker socket. Google credentials (gcloud application default
credentials) are mounted read-only at run time and never stored in an image or in the repository.
One-off runs without Airflow: `docker compose run --rm forecast` and `docker compose run --rm dbt build`.

## Website (FastAPI)

`web/` is a small FastAPI app that reads only the BigQuery marts built by dbt and shows, in Polish,
tomorrow's forecast next to PSE's, a "how are we doing" page comparing both forecasts with actual
demand day by day, and a page about the project. The same data is available as JSON (`/api/forecast`,
`/api/results`, documented at `/docs`).

```bash
docker compose --profile web up --build web    # http://localhost:8000
```

![Website: model vs PSE on the holdout](docs/images/website_results.png)

The page runs as a public Cloud Run service at **https://kse-web-1085077385747.europe-west1.run.app**, with at most one small
instance and no instance when nobody visits (`cloud/setup_web.sh`).

### AI assistant (`/asystent`)

Visitors can ask questions in plain Polish or English, such as "when will demand peak tomorrow?" or
"why is the model worse in frosty weather?". Claude Haiku answers, but it never writes SQL and never
guesses numbers:

- **Numbers come from tools:** six fixed, read-only functions over the dbt marts (tomorrow's forecast,
  accuracy for a date range, daily load history, model health from monitoring, the final holdout result).
  The model only chooses a tool and its arguments; the answer quotes what the tool returned.
- **Explanations come from RAG:** a small BM25 search over selected sections of this README, the
  monitoring notes and the project notes (`web/make_knowledge.py` builds `web/kse_web/knowledge.json`).
- **A conversation, not single questions:** follow-ups such as "and at 8:00?" work because the browser
  sends back the last ten questions and answers word for word plus a short summary of older ones
  (written by the model in a small extra call; kept only in the open tab, never on the server; treated
  as untrusted, cut to a fixed length, and numbers are always fetched again with the tools).
- **Limits:** 300 characters per question, 40 questions per visitor and 300 in total per day, an
  estimated daily budget, and a prepaid Claude credit as the hard ceiling.
- **No API key in the cloud:** the Cloud Run service signs in to the Claude API with Workload Identity
  Federation (a short-lived Google identity token exchanged for a short-lived Anthropic token).

Test questions with answers computed from the data: `python -m kse_web.eval_questions` (12/12 on Haiku
and on Sonnet; Haiku chosen, about $0.0007 per question).

## Experiment tracking (MLflow)

`docker compose up -d` also starts an MLflow 3.19 tracking server with its web UI at
http://localhost:5000 (SQLite for runs, files for artifacts, both in the Docker volume `mlflow-data`).
Runs made in the `forecast` container are logged there:

```bash
docker compose run --rm forecast cv --model ensemble --model mlp_ratio   # experiment "cv"
docker compose run --rm forecast                                         # experiment "daily_forecast"
docker compose run --rm forecast import-history                          # earlier results, as imports
```

- **cv**: one run per candidate with its features and hyperparameters, MAE / RMSE / bias over the whole
  cross-validation and per fold (next to PSE on the same hours), and the predictions as a file.
- **daily_forecast**: the training period, training time, the 24-hour forecast (CSV) and the trained
  ensemble itself (MLflow sklearn format, cloudpickle).
- **imported_history**: results computed before MLflow (cross-validation and the single holdout test),
  copied from the project notes and tagged `imported=true`; they are not new runs.

Tracking is optional (`src/kse_forecast/tracking.py`): it is on only when `MLFLOW_TRACKING_URI` is set,
the `mlflow-skinny` client is installed and the server answers. Otherwise, or if MLflow fails mid-run,
the code logs a warning and carries on, so the daily Cloud Run job (no MLflow) is unaffected. Logging
happens after the forecast is written; a forecast made with and without MLflow is identical.

## Daily pipeline in Google Cloud (Cloud Run)

Since 2026-12-27 the same four steps run every day in Google Cloud, so forecasts are made even
when the PC is off (the Airflow DAG is kept, paused, as the local alternative):

- **Cloud Scheduler** starts a **Cloud Run job** at 10:00 Europe/Warsaw; the job runs
  `cloud/run_pipeline.sh` in the image from `cloud/Dockerfile` (built by Cloud Build) and retries the
  whole pipeline up to twice. A run takes about 4 minutes.
- The `data/` folder lives in a private **Cloud Storage** bucket mounted at `/app/data`, so the code is
  the same as on the PC and the history of forecasts is kept.
- Dedicated **service accounts** with only the permissions they need and **no key files**.
- **Cost guard:** a budget for the whole billing account (50 PLN a month, cost before free credits)
  e-mails at 10 and 50 PLN, and at 50 PLN a small function (`cloud/billing_cutoff`) unlinks every
  project from billing, following Google's
  [guide](https://docs.cloud.google.com/billing/docs/how-to/disable-billing-with-notifications).
  Expected cost: about 1 PLN a month, almost all of it image storage.

Details and the one-off setup: [cloud/README.md](cloud/README.md).
