-- City weights for the "weather for Poland" average: electricity consumption of the voivodeship
-- without the energy sector (GUS BDL P1675, 2025). Same numbers as CITIES in weather.py
-- (tests/test_dbt_seed.py checks they match).
select
    city,
    voivodeship,
    consumption_total_gwh,
    energy_sector_gwh,
    consumption_total_gwh - energy_sector_gwh as weight_gwh
from {{ ref('city_weights') }}
