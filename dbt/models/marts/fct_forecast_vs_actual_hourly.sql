-- Our forecast against PSE's forecast and the actual load, one row per forecast hour.
-- If a day was forecast more than once, the latest run counts.
-- Errors: actual - forecast (plus = the forecast was too low, as in the rest of the project).
-- The actual load counts only when all 4 quarters are published; until then errors are NULL.
with latest_run as (
    select *
    from {{ ref('stg_forecasts') }}
    qualify row_number() over (partition by time_utc order by created_at_utc desc) = 1
),

actual as (
    select
        time_utc,
        load_pse_forecast_mw,
        if(n_quarters_actual = 4, load_actual_mw, null) as load_actual_mw
    from {{ ref('int_load_hourly') }}
),

joined as (
    select
        f.time_utc,
        f.target_date,
        f.time_local,
        f.model,
        f.created_at_utc,
        f.trained_until_utc,
        f.forecast_mw,
        -- final PSE forecast from the load data; the value saved at run time if not there yet
        coalesce(a.load_pse_forecast_mw, f.pse_forecast_at_run_mw) as pse_forecast_mw,
        a.load_actual_mw
    from latest_run as f
    left join actual as a using (time_utc)
)

select
    *,
    load_actual_mw is not null as is_actual_available,
    load_actual_mw - forecast_mw as error_mw,
    load_actual_mw - pse_forecast_mw as pse_error_mw,
    abs(load_actual_mw - forecast_mw) as abs_error_mw,
    abs(load_actual_mw - pse_forecast_mw) as pse_abs_error_mw
from joined
