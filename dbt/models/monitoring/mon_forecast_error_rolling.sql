-- Rolling error of our live forecast against PSE, one row per forecast day with a complete
-- actual load. Comparing with PSE on the SAME hours makes the check fair across seasons: winter
-- is harder for both forecasts, so a high MAE in January alone is no reason to touch the model,
-- but a MAE much higher than PSE's is.
-- Errors: actual - forecast, so a plus bias means the forecast is too low.
with hourly as (
    select *
    from {{ ref('fct_forecast_vs_actual_hourly') }}
),

daily as (
    select
        target_date,
        count(*) as n_hours_forecast,
        countif(is_actual_available and pse_error_mw is not null) as n_hours,
        sum(if(pse_error_mw is not null, abs_error_mw, null)) as sum_abs_error_mw,
        sum(pse_abs_error_mw) as pse_sum_abs_error_mw,
        sum(if(pse_error_mw is not null, error_mw, null)) as sum_error_mw,
        sum(pse_error_mw) as pse_sum_error_mw
    from hourly
    group by target_date
),

-- only finished days: a day in progress would make the window look better or worse at random
complete_days as (
    select *
    from daily
    where n_hours = n_hours_forecast and n_hours > 0
),

rolling as (
    select
        target_date,
        n_hours,
        sum_abs_error_mw / n_hours as mae_mw,
        pse_sum_abs_error_mw / n_hours as pse_mae_mw,
        sum_error_mw / n_hours as bias_mw,
        count(*) over w7 as n_days_7d,
        sum(sum_abs_error_mw) over w7 / sum(n_hours) over w7 as mae_7d_mw,
        sum(pse_sum_abs_error_mw) over w7 / sum(n_hours) over w7 as pse_mae_7d_mw,
        count(*) over wn as n_days_window,
        sum(sum_abs_error_mw) over wn / sum(n_hours) over wn as mae_window_mw,
        sum(pse_sum_abs_error_mw) over wn / sum(n_hours) over wn as pse_mae_window_mw,
        sum(sum_error_mw) over wn / sum(n_hours) over wn as bias_window_mw,
        sum(pse_sum_error_mw) over wn / sum(n_hours) over wn as pse_bias_window_mw
    from complete_days
    window
        w7 as (order by unix_date(target_date) range between 6 preceding and current row),
        wn as (
            order by unix_date(target_date)
            range between {{ var('mon_error_window_days') - 1 }} preceding and current row
        )
),

with_ratio as (
    select
        *,
        safe_divide(mae_window_mw, pse_mae_window_mw) as mae_ratio_to_pse
    from rolling
)

select
    *,
    case
        when n_days_window < {{ var('mon_error_min_days') }} then 'insufficient_data'
        when mae_ratio_to_pse > {{ var('mon_alert_mae_ratio') }}
            or abs(bias_window_mw) > {{ var('mon_alert_abs_bias_mw') }} then 'alert'
        when mae_ratio_to_pse > {{ var('mon_watch_mae_ratio') }}
            or abs(bias_window_mw) > {{ var('mon_watch_abs_bias_mw') }} then 'watch'
        else 'ok'
    end as error_status
from with_ratio
