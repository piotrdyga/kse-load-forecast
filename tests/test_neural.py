import numpy as np
import pandas as pd

from kse_forecast.neural import EmbeddingMLPRegressor


def hourly_data(days: int = 60) -> tuple[pd.DataFrame, pd.Series]:
    """Sztuczne dane: profil dobowy (zależny od godziny) plus efekt temperatury."""
    index = pd.date_range("2025-01-01", periods=days * 24, freq="h", tz="UTC")
    rng = np.random.default_rng(0)
    X = pd.DataFrame(
        {
            "hour": index.hour,
            "dayofweek": index.day_of_week,
            "month": index.month,
            "temperature_2m": rng.normal(5, 5, len(index)),
        },
        index=index,
    )
    y = 20_000 + 3_000 * np.sin(2 * np.pi * X["hour"] / 24) - 200 * X["temperature_2m"]
    return X, y


def test_mlp_learns_daily_profile_and_is_reproducible():
    X, y = hourly_data()
    train, test = X.index < "2025-02-20", X.index >= "2025-02-20"
    model = EmbeddingMLPRegressor(max_epochs=60, validation_days=7)

    pred = model.fit(X[train], y[train]).predict(X[test])
    mae_model = np.mean(np.abs(y[test] - pred))
    mae_mean = np.mean(np.abs(y[test] - y[train].mean()))

    assert mae_model < 0.3 * mae_mean  # wyraźnie lepiej niż „zawsze średnia”
    again = EmbeddingMLPRegressor(max_epochs=60, validation_days=7).fit(X[train], y[train]).predict(X[test])
    np.testing.assert_allclose(pred, again)  # ten sam random_state -> te same prognozy
