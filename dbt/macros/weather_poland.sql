{# "Weather for Poland": average of the 16 cities weighted by weight_gwh, the same rule as
   weighted_average() in weather.py. Only hours with data from ALL cities are kept: with one city
   missing the average would silently change its meaning (other weights). #}
{% macro weather_poland(cities_relation) %}
{% set variables = ['temperature_c', 'apparent_temperature_c', 'shortwave_radiation_wm2',
                    'cloud_cover_pct', 'wind_speed_kmh', 'precipitation_mm'] %}
with joined as (
    select c.*, w.weight_gwh
    from {{ cities_relation }} as c
    inner join {{ ref('stg_city_weights') }} as w using (city)
)

select
    time_utc,
    {% for v in variables %}
    sum({{ v }} * weight_gwh) / sum(weight_gwh) as {{ v }},
    {% endfor %}
    count(distinct city) as n_cities
from joined
group by time_utc
having count(distinct city) = (select count(*) from {{ ref('stg_city_weights') }})
{% endmacro %}
