-- One row = one UTC hour: actual load, PSE forecast, weather forecast (model input) and actual
-- weather, with the local (Europe/Warsaw) calendar. Base table for analysis and the website.
select
    l.time_utc,
    datetime(l.time_utc, 'Europe/Warsaw') as time_local,
    date(l.time_utc, 'Europe/Warsaw') as date_local,
    extract(hour from datetime(l.time_utc, 'Europe/Warsaw')) as hour_local,
    -- 1 = Monday ... 7 = Sunday (ISO), BigQuery DAYOFWEEK is 1 = Sunday
    mod(extract(dayofweek from datetime(l.time_utc, 'Europe/Warsaw')) + 5, 7) + 1 as day_of_week,
    l.load_actual_mw,
    l.load_pse_forecast_mw,
    l.n_quarters_actual = 4 as is_load_complete,
    f.temperature_c as temperature_forecast_c,
    f.apparent_temperature_c as apparent_temperature_forecast_c,
    f.shortwave_radiation_wm2 as shortwave_radiation_forecast_wm2,
    f.cloud_cover_pct as cloud_cover_forecast_pct,
    f.wind_speed_kmh as wind_speed_forecast_kmh,
    f.precipitation_mm as precipitation_forecast_mm,
    a.temperature_c as temperature_actual_c,
    a.cloud_cover_pct as cloud_cover_actual_pct,
    a.shortwave_radiation_wm2 as shortwave_radiation_actual_wm2
from {{ ref('int_load_hourly') }} as l
left join {{ ref('int_weather_forecast_poland_hourly') }} as f using (time_utc)
left join {{ ref('int_weather_actual_poland_hourly') }} as a using (time_utc)
