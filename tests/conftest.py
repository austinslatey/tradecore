from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tradecore.config import EngineConfig, UniverseConfig


def make_ohlcv(
    n: int = 520,
    start: str = "2020-01-01",
    seed: int = 7,
    drift: float = 0.0006,
    vol: float = 0.012,
    start_price: float = 100.0,
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=n)
    rets = drift + vol * rng.standard_normal(n)
    close = start_price * np.cumprod(1.0 + rets)
    open_ = np.concatenate([[start_price], close[:-1]])
    high = np.maximum(open_, close) * (1.0 + 0.004)
    low = np.minimum(open_, close) * (1.0 - 0.004)
    volume = rng.integers(1_000_000, 5_000_000, size=n).astype(float)
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=idx,
    )


@pytest.fixture
def panel() -> dict[str, pd.DataFrame]:
    symbols = {
        "SPY": dict(seed=1, drift=0.0009, vol=0.006, start_price=300),
        "QQQ": dict(seed=2, drift=0.0010, vol=0.008, start_price=250),
        "IWM": dict(seed=3, drift=0.0007, vol=0.009, start_price=180),
        "TLT": dict(seed=4, drift=0.0002, vol=0.006, start_price=140),
        "GLD": dict(seed=5, drift=0.0003, vol=0.007, start_price=160),
        "XLK": dict(seed=6, drift=0.0011, vol=0.008, start_price=110),
        "NVDA": dict(seed=7, drift=0.0014, vol=0.012, start_price=50),
        "AAPL": dict(seed=8, drift=0.0010, vol=0.009, start_price=80),
    }
    return {sym: make_ohlcv(**kwargs) for sym, kwargs in symbols.items()}


@pytest.fixture
def cfg() -> EngineConfig:
    c = EngineConfig()
    c.universe = UniverseConfig(
        benchmark="SPY",
        symbols=["SPY", "QQQ", "IWM", "TLT", "GLD", "XLK", "NVDA", "AAPL"],
    )
    c.signals.modules = ["momentum", "mean_reversion", "regime"]
    c.backtest.warmup_bars = 220
    c.initial_cash = 100_000.0
    return c
