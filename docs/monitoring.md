# Model monitoring: errors and drift

The model is frozen (features and hyperparameters as in commit 9fb4fac). It is retrained every
day on the newest data, but the recipe does not change. Monitoring answers two questions:

1. **Is the model still good enough?** (errors against PSE)
2. **If not, why?** (input drift: inputs unlike what the model learned from)

A change to the model (version 2) is decided from these numbers after a few months, never from
a single bad day.

Everything is built by dbt in the dataset `kse_monitoring`, in the same `dbt build` as the
marts. Thresholds are dbt vars in `dbt/dbt_project.yml` (`mon_*`).

## 1. Errors: `mon_forecast_error_rolling`

One row per forecast day with a complete actual load (unfinished days are left out).

| Column | Meaning |
|---|---|
| `mae_7d_mw`, `mae_window_mw` | our MAE over the last 7 and 28 days |
| `pse_mae_window_mw` | PSE's MAE on the **same hours** |
| `mae_ratio_to_pse` | our MAE / PSE's MAE |
| `bias_window_mw` | mean of actual − forecast (plus = we forecast too low) |
| `error_status` | `insufficient_data` / `ok` / `watch` / `alert` |

**Why compare with PSE and not with a fixed number:** winter is harder for every forecast. A MAE
of 550 MW in January says little; a MAE 25% above PSE's on the same hours says a lot.

| Status | Rule (28 days) |
|---|---|
| `insufficient_data` | fewer than 14 complete days in the window |
| `alert` | MAE > 1.25 × PSE's, or \|bias\| > 400 MW |
| `watch` | MAE > 1.10 × PSE's, or \|bias\| > 300 MW |
| `ok` | otherwise |

Reference points: holdout (1.09–25.12.2026, model trained once, never retrained) MAE 408 MW
against 403 for PSE (ratio 1.01), bias +260 MW. The bias thresholds sit above the holdout's
average so the known under-forecast alone does not raise an alarm.

**Thresholds checked on the holdout** (the same SQL on the holdout predictions, before any live
data): 46 days `ok`, 26 `watch`, 31 `alert`, 13 `insufficient_data`. `watch` from late October,
`alert` from 24 November to mid-December (November: MAE 593 against 398 for PSE, bias +484),
back to `watch` when PSE had a bad December. So the alert fires on the one month that was really
bad and stays quiet in the good ones. The holdout model was never retrained, so live numbers
should be better.

**Noise:** 28 days × 24 h = 672 hours. Even then a winter cold spell can move the MAE by tens of
MW, which is why one `alert` day is a reason to look, not to change the model.

## 2. Input drift: `mon_input_drift_daily`

**Drift** means the data the model sees now is different from the data it learned from. A
model is only reliable in conditions similar to its training data.

Measured per day, against the **same time of year in previous years** (±15 days, at least 300
days back), so the season is taken into account (a cold January is compared with earlier
Januaries):

| Column | Meaning |
|---|---|
| `temp_z`, `temp_z_rolling` | forecast temperature (the model's input) as a z-score: how many standard deviations from the usual value for this time of year; rolling = mean over 14 days |
| `load_z`, `load_z_rolling` | daily mean load, against days of the same type (Mon–Fri or weekend) |
| `temp_fcst_mae_rolling_c` | 14-day MAE of the temperature forecast against actual weather |
| `is_temperature_drift`, `is_load_drift` | \|rolling z\| > 1.5 (and at least 20 reference days) |
| `is_weather_forecast_degraded` | temperature forecast MAE > 1.0 °C (usual 0.53, in frost 0.9) |
| `is_colder_than_history` | an hour colder than any hour before it: the model extrapolates |

How to read it:

- **Temperature drift** (an unusually cold or warm season) is expected now and then. It explains
  errors; the model was weakest in frost (CV: MAE 655 MW below −5 °C).
- **Load drift together with temperature drift** is normal: cold means more heating.
- **Load drift without temperature drift** is the interesting case: the level of demand changed
  for a reason the model does not know (economy, more rooftop PV, new large consumers). The
  weekly lag adapts slowly; a lasting shift points to a missing feature or a bias.
- **Weather forecast degraded**: our errors may come from the input, not from the model.

What the history shows (all days since 2025-06, the first with a previous-year reference):
temperature drift in January–February 2026 (26 and 12 days, the hard winter where the model was
weakest), load drift in January–February 2026 together with the cold, and **load drift without
temperature drift in December 2026** (17 days, load z about +1.2 with temperature z −0.4). That
fits the holdout's under-forecast in November–December, but it is only a hint, not a proven
cause.

## 3. Current status: `mon_model_health`

One row: the latest error status, the latest drift flags, the date of the last forecast run,
tomorrow's lowest forecast temperature against the coldest hour in the history, and `reasons`,
a list of what needs attention in plain words (empty = all fine).

The test `dbt/tests/assert_model_health_ok.sql` turns three of them into a **WARN** in the
`dbt build` log (never an error, so the daily job does not stop):

- error status `alert`,
- no new forecast run for 2 days (the daily job is broken),
- tomorrow is colder than any hour the model has seen.

Drift alone is no warning: it explains errors, it does not measure them.

## 4. Rule for deciding on version 2

Decide **after at least 90 complete live days** (the end of March 2027 at the earliest), then
every quarter. Earlier only if the status is `alert` for 14 days in a row.

Start work on version 2 if at least one holds over the whole live period:

1. MAE more than 5% above PSE's on the same hours, or
2. `alert` on 30 or more days, or
3. \|bias\| above 200 MW (the cheapest fix: a bias correction, tested in the CV first).

Otherwise version 1 stays, and the numbers are looked at again in a quarter.

Use the drift columns to choose **what** to change: frost errors → more cold history or features
for cold; load drift without temperature drift → level/trend feature or bias correction; weather
forecast degraded → the input, not the model.

How version 2 is checked (so the live data does not leak into the decision):

- every change goes through the same CV protocol as before, on several random seeds (differences
  of 2–3 MW are noise),
- the new model runs **in parallel** with version 1 for at least 4 weeks (shadow mode: both
  forecasts saved, only version 1 shown), and replaces it only if it is better on those new
  weeks, which neither model has seen when the decision was made.

## Possible next steps

- Show `mon_model_health` and the 28-day MAE against PSE on the website ("jak nam idzie" tab).
- Send an e-mail when the warning appears (for example a Cloud Monitoring alert on the WARN line
  in the Cloud Run job log).
- Log the daily status to MLflow next to each forecast.

## Testing without touching production

The raw source dataset is a dbt var (`raw_dataset`, default `kse_raw`). The monitoring was
tested with a separate profile (dataset `kse_montest`, so `kse_montest_staging`, `_marts`,
`_monitoring`, ...) and a raw copy `kse_montest_raw` (views on `kse_raw` plus the holdout
predictions as fake live forecasts), then the test datasets were deleted.
