"""The dbt seed with city weights must match VOIVODESHIP_CAPITALS in weather.py.

The same GUS numbers live in two places (Python for the model, CSV for dbt in BigQuery);
this test fails if someone updates the weights in only one of them.
"""

from pathlib import Path

import pandas as pd

from kse_forecast.weather import VOIVODESHIP_CAPITALS

SEED = Path(__file__).resolve().parents[1] / "dbt" / "seeds" / "city_weights.csv"


def test_city_weights_seed_matches_weather_py():
    seed = pd.read_csv(SEED).set_index("city")
    expected = {name: (total, energy) for name, (_, _, total, energy) in VOIVODESHIP_CAPITALS.items()}
    assert set(seed.index) == set(expected)
    for city, (total, energy) in expected.items():
        assert seed.loc[city, "consumption_total_gwh"] == total, city
        assert seed.loc[city, "energy_sector_gwh"] == energy, city
