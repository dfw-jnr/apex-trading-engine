import numpy as np
import pandas as pd
import pytest

from apex.data import generate_sample


@pytest.fixture(scope="session")
def sample() -> pd.DataFrame:
    return generate_sample(bars=3000, seed=1)


@pytest.fixture
def trending() -> pd.DataFrame:
    """A clean, steadily rising market."""
    idx = pd.date_range("2025-01-01", periods=1500, freq="15min", tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.Series(100 + 0.05 * np.arange(1500) + rng.normal(0, 0.03, 1500), index=idx)
    return pd.DataFrame(
        {
            "open": close.shift().fillna(close.iloc[0]),
            "high": close + 0.06,
            "low": close - 0.06,
            "close": close,
            "volume": 1000.0,
        },
        index=idx,
    )


@pytest.fixture(autouse=True)
def own_secrets_file(tmp_path, monkeypatch):
    """Tests never touch the laptop's real password file."""
    monkeypatch.setenv("APEX_SECRETS_FILE", str(tmp_path / "secrets.json"))


@pytest.fixture(autouse=True)
def no_network_news(monkeypatch):
    """Tests never fetch the live economic calendar."""
    from apex import news

    monkeypatch.setattr(news.GUARD, "events", lambda: [])
