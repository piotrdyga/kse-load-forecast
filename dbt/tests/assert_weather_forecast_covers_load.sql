-- The weather forecast (all 16 cities) covers every load hour from its first hour on, as in the
-- Python feature table (0 missing hours). Fails if a hole appears, e.g. a gap in the main
-- weather model that the fallback model did not fill. (PSE data starts 2 hours earlier, at
-- 2024-06-14 00:00 Warsaw time = 2024-06-13 22:00 UTC; the weather starts at 00:00 UTC.)
select time_utc
from {{ ref('fct_load_weather_hourly') }}
where (temperature_forecast_c is null or cloud_cover_forecast_pct is null)
  and time_utc >= (select min(time_utc) from {{ ref('int_weather_forecast_poland_hourly') }})
