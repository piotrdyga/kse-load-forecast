-- Weather FORECAST per city and hour (what the model trains and predicts on).
{{ stg_weather_cities(source('kse_raw', 'weather_forecast_cities')) }}
