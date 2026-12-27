-- Our forecasts. One CSV per target day; the same hour can appear more than once if the
-- forecast was re-run, so the key is (time_utc, created_at_utc).
select
    time_utc,
    date(time_utc, 'Europe/Warsaw') as target_date,
    time_local,
    forecast_mw,
    pse_forecast_mw as pse_forecast_at_run_mw,  -- PSE forecast as published when we ran
    temperature_c as temperature_forecast_c,
    model,
    trained_until_utc,
    created_at_utc,
    source_file,
    _loaded_at as loaded_at
from {{ source('kse_raw', 'forecasts') }}
