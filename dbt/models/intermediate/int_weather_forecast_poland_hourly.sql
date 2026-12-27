-- Weighted "weather for Poland" from the 48 h weather FORECAST (the model's weather input).
{{ weather_poland(ref('stg_weather__forecast_cities')) }}
