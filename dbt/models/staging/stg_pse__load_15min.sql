-- PSE quarter-hours with clear names and types.
-- dtime_utc is the END of the quarter, so the start is 15 minutes earlier (same as features.py).
select
    timestamp_sub(dtime_utc, interval 15 minute) as interval_start_utc,
    dtime_utc as interval_end_utc,
    cast(business_date as date) as business_date,
    load_actual as load_actual_mw,
    load_fcst as load_pse_forecast_mw,
    timestamp(publication_ts_utc) as published_at_utc,
    _loaded_at as loaded_at
from {{ source('kse_raw', 'pse_load') }}
