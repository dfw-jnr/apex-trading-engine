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


@pytest.fixture(autouse=True)
def no_real_dotenv(monkeypatch):
    """The CLI reads .env from the current folder. Run from the live APEX folder, that put the real
    settings (APEX_DATA_SOURCE=mt5, tokens) into every later test. Tests never read it, and each test's
    environment changes are undone afterwards."""
    import os

    from apex import cli

    real = cli.load_dotenv
    monkeypatch.setattr(cli, "load_dotenv", lambda path=".env": None if path == ".env" else real(path))
    saved = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(saved)
