{# Same cleaning for both weather sources (forecast and actual have identical columns). #}
{% macro stg_weather_cities(relation) %}
select
    time as time_utc,
    city,
    temperature_2m as temperature_c,
    apparent_temperature as apparent_temperature_c,
    shortwave_radiation as shortwave_radiation_wm2,
    cast(cloud_cover as float64) as cloud_cover_pct,  -- INTEGER in the actual-weather table
    wind_speed_10m as wind_speed_kmh,
    precipitation as precipitation_mm,
    _loaded_at as loaded_at
from {{ relation }}
{% endmacro %}
