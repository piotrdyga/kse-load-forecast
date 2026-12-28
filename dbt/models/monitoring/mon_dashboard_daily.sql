-- One row per forecast day for the monitoring dashboard (Looker Studio, docs/dashboard.md):
-- the day's own errors (ours and PSE's), the rolling window that decides the status, and the
-- input drift. One small table, so the dashboard needs a single data source and every refresh
-- scans only a few kB.
select
    d.target_date,
    d.n_hours_with_actual,
    d.mae_mw,
    d.pse_mae_mw,
    d.bias_mw,
    d.pse_bias_mw,
    e.n_days_window,
    e.mae_window_mw,
    e.pse_mae_window_mw,
    e.mae_ratio_to_pse,
    e.bias_window_mw,
    coalesce(e.error_status, 'insufficient_data') as error_status,
    m.temp_fcst_c,
    m.temp_z_rolling,
    m.load_z_rolling,
    m.temp_fcst_mae_rolling_c,
    coalesce(m.is_temperature_drift, false) as is_temperature_drift,
    coalesce(m.is_load_drift, false) as is_load_drift
from {{ ref('fct_forecast_daily') }} as d
left join {{ ref('mon_forecast_error_rolling') }} as e on e.target_date = d.target_date
left join {{ ref('mon_input_drift_daily') }} as m on m.date_local = d.target_date
