-- One row: the model's current health, for a quick look, the website or an alert later.
-- Combines the latest rolling error, the latest input drift and whether the pipeline still
-- produces forecasts. "reasons" lists in plain words what needs attention (empty = all fine).
with latest_error as (
    select *
    from {{ ref('mon_forecast_error_rolling') }}
    qualify row_number() over (order by target_date desc) = 1
),

latest_drift as (
    select *
    from {{ ref('mon_input_drift_daily') }}
    qualify row_number() over (order by date_local desc) = 1
),

runs as (
    select
        max(created_at_utc) as last_run_utc,
        max(target_date) as last_target_date
    from {{ ref('stg_forecasts') }}
),

-- the newest forecast day: is its weather colder than anything in the history?
next_day as (
    select
        target_date,
        min(temperature_forecast_c) as next_day_temp_min_c
    from {{ ref('stg_forecasts') }}
    where target_date = (select max(target_date) from {{ ref('stg_forecasts') }})
    group by target_date
),

history as (
    select min(temperature_forecast_c) as history_temp_min_c
    from {{ ref('fct_load_weather_hourly') }}
),

combined as (
    select
        current_timestamp() as checked_at_utc,
        e.target_date as error_as_of_date,
        coalesce(e.error_status, 'insufficient_data') as error_status,
        e.n_days_window,
        e.mae_window_mw,
        e.pse_mae_window_mw,
        e.mae_ratio_to_pse,
        e.bias_window_mw,
        d.date_local as drift_as_of_date,
        d.temp_z_rolling,
        d.load_z_rolling,
        d.temp_fcst_mae_rolling_c,
        coalesce(d.is_temperature_drift, false) as is_temperature_drift,
        coalesce(d.is_load_drift, false) as is_load_drift,
        coalesce(d.is_weather_forecast_degraded, false) as is_weather_forecast_degraded,
        r.last_run_utc,
        r.last_target_date,
        date_diff(current_date('Europe/Warsaw'), date(r.last_run_utc, 'Europe/Warsaw'), day)
            as days_since_last_run,
        n.next_day_temp_min_c,
        h.history_temp_min_c,
        coalesce(n.next_day_temp_min_c < h.history_temp_min_c, false)
            as is_next_day_colder_than_history
    from runs as r
    cross join history as h
    left join latest_error as e on true
    left join latest_drift as d on true
    left join next_day as n on true
)

select
    *,
    array_concat(
        if(error_status = 'alert', ['error alert: MAE or bias over the alert threshold'], []),
        if(error_status = 'watch', ['error watch: MAE or bias over the watch threshold'], []),
        if(is_temperature_drift, ['temperature unlike this season in previous years'], []),
        if(is_load_drift, ['load level unlike this season in previous years'], []),
        if(is_weather_forecast_degraded, ['weather forecast less accurate than usual'], []),
        if(days_since_last_run >= {{ var('mon_stale_forecast_days') }},
            ['no new forecast run: check the daily job'], []),
        if(is_next_day_colder_than_history,
            ['next day colder than any hour in the history: model extrapolates'], [])
    ) as reasons
from combined
