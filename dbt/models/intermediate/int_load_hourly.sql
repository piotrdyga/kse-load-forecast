-- PSE quarter-hours -> UTC hours (mean of 4 quarters), as hourly_load() in features.py.
-- The UTC clock does not change with daylight saving time, so every hour has exactly 4 quarters.
select
    timestamp_trunc(interval_start_utc, hour) as time_utc,
    avg(load_actual_mw) as load_actual_mw,
    avg(load_pse_forecast_mw) as load_pse_forecast_mw,
    count(*) as n_quarters,
    countif(load_actual_mw is not null) as n_quarters_actual
from {{ ref('stg_pse__load_15min') }}
group by time_utc
