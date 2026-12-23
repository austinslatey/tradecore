from __future__ import annotations

import pandas as pd

from tradecore.signals.mean_reversion import MeanReversionModule
from tradecore.signals.registry import available_modules, build_modules


def _uptrend_with_pullback() -> pd.DataFrame:
    idx = pd.bdate_range("2020-01-01", periods=160)
    close = pd.Series(100 + pd.RangeIndex(160) * 0.20, index=idx, dtype=float)
    # Sharp two-day drop at the end, still above the 100-day average.
    close.iloc[-2] = close.iloc[-3] * 0.97
    close.iloc[-1] = close.iloc[-2] * 0.96
    return pd.DataFrame(
        {
            "open": close,
            "high": close * 1.002,
            "low": close * 0.998,
            "close": close,
            "volume": 1_000_000.0,
        },
        index=idx,
    )


def test_mean_reversion_buys_oversold_pullback_in_uptrend():
    df = _uptrend_with_pullback()
    signals = MeanReversionModule().generate({"SPY": df}, df.index[-1].to_pydatetime())
    assert len(signals) == 1
    sig = signals[0]
    assert sig.module == "mean_reversion"
    assert sig.metadata["uptrend"] is True
    assert sig.metadata["rsi"] <= 10.0
    assert sig.direction == 1
    assert sig.metadata["hold_ok"] is True


def test_mean_reversion_ignores_oversold_downtrend():
    idx = pd.bdate_range("2020-01-01", periods=160)
    close = pd.Series(140 - pd.RangeIndex(160) * 0.25, index=idx, dtype=float)
    df = pd.DataFrame(
        {"open": close, "high": close * 1.002, "low": close * 0.998, "close": close, "volume": 1_000_000.0},
        index=idx,
    )
    sig = MeanReversionModule().generate({"SPY": df}, df.index[-1].to_pydatetime())[0]
    assert sig.metadata["uptrend"] is False
    assert sig.direction == 0
    assert sig.metadata["hold_ok"] is False


def test_mean_reversion_ignores_future_bars():
    df = _uptrend_with_pullback()
    asof = df.index[-5]
    base = MeanReversionModule().generate({"SPY": df}, asof.to_pydatetime())
    mutated = df.copy()
    mutated.loc[mutated.index > asof, "close"] *= 0.5
    after = MeanReversionModule().generate({"SPY": mutated}, asof.to_pydatetime())
    assert [(s.symbol, s.direction, round(s.score, 8)) for s in base] == [
        (s.symbol, s.direction, round(s.score, 8)) for s in after
    ]


def test_registry_includes_mean_reversion(cfg):
    assert "mean_reversion" in available_modules()
    cfg.signals.modules = ["momentum", "mean_reversion", "regime"]
    names = [m.name for m in build_modules(cfg)]
    assert names == ["momentum", "mean_reversion", "regime"]
