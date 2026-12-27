-- ACTUAL weather per city and hour (only to measure the weather forecast error).
{{ stg_weather_cities(source('kse_raw', 'weather_actual_cities')) }}
