# Monitoring dashboard (Looker Studio)

A free Looker Studio report on two small tables in BigQuery (dataset `kse_monitoring`, built by
dbt every day): `mon_dashboard_daily` (one row per forecast day) and `mon_model_health` (one
row, the current status). What the columns mean: `docs/monitoring.md`.

## Layout (one page, top to bottom)

1. **Status now** (table on `mon_model_health`, no header row): `error_status`,
   `mae_window_mw`, `pse_mae_window_mw`, `mae_ratio_to_pse`, `bias_window_mw`,
   `days_since_last_run`, `reasons`. Conditional formatting on `error_status`: green `ok`,
   amber `watch`, red `alert`, grey `insufficient_data`.
2. **Errors, ours and PSE's** (time series on `mon_dashboard_daily`, dimension `target_date`):
   `mae_window_mw` and `pse_mae_window_mw` (the 28-day window that decides the status), thin
   `mae_mw` and `pse_mae_mw` (single days, noisy) as a second chart or hidden by default.
3. **Bias** (time series): `bias_mw` and `pse_bias_mw`, reference lines at +400 and -400 MW
   (the alert threshold). Plus means the forecast is too low.
4. **Drift** (time series): `temp_z_rolling` and `load_z_rolling`, reference lines at +1.5 and
   -1.5 (drift threshold).
5. **Last 14 days** (table): `target_date`, `mae_mw`, `pse_mae_mw`, `bias_mw`, `error_status`,
   sorted by `target_date` descending.

Date range control at the top, default "last 90 days".

## Steps (once, in the browser, on the project owner's Google account)

1. Open https://lookerstudio.google.com, **Create > Report**.
2. Connector **BigQuery** > **My projects** > `kse-load-forecast` > `kse_monitoring` >
   `mon_dashboard_daily` > **Add**. Confirm **Add to report**.
3. **Resource > Manage added data sources > Add a data source**, the same way
   `mon_model_health`.
4. Build the charts as above (**Insert > Time series chart / Table**, fields on the right).
5. Rename the report, e.g. "KSE: nadzór nad modelem".

## Cost and access

- Both tables are a few kB, a refresh scans almost nothing against the 1 TB of free BigQuery
  queries per month, and Looker Studio caches results (12 h by default). No paid feature is used.
- The report is **private** by default. A data source uses the **owner's credentials**, so a
  viewer of a shared report sees only the fields of these two tables in the charts and cannot
  query anything else in BigQuery. Sharing ("anyone with the link can view") only on the
  owner's decision; then also switch off **File > Report settings > Allow viewers to download
  data** if not needed (it is only numbers that the website shows anyway).
