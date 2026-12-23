from __future__ import annotations

import pandas as pd

from tradecore.signals.momentum import MomentumBreakoutModule
from tradecore.signals.regime import VolatilityRegimeModule
from tradecore.types import RegimeState


def test_momentum_emits_structured_signals(panel):
    mod = MomentumBreakoutModule()
    asof = panel["SPY"].index[-1].to_pydatetime()
    signals = mod.generate(panel, asof)
    assert signals
    symbols = {s.symbol for s in signals}
    assert "SPY" in symbols
    for s in signals:
        assert s.module == "momentum"
        assert 0.0 <= s.confidence <= 1.0
        assert "breakout" in s.metadata
        assert "relative_strength" in s.metadata
        assert s.direction in (0, 1)


def test_momentum_breakout_uses_prior_high_only(panel):
    df = panel["NVDA"].copy()
    asof = df.index[-1]
    prior_high = df["high"].iloc[-21:-1].max()
    # Force a close that is below the prior high: breakout must be false.
    df.loc[asof, "close"] = prior_high * 0.99
    df.loc[asof, "high"] = max(df.loc[asof, "high"], df.loc[asof, "close"])
    panel = dict(panel)
    panel["NVDA"] = df
    signals = MomentumBreakoutModule().generate(panel, asof.to_pydatetime())
    nvda = next(s for s in signals if s.symbol == "NVDA")
    assert nvda.metadata["breakout"] is False


def test_regime_classifies_risk_off_when_below_trend(panel):
    spy = panel["SPY"].copy()
    # Drop only the recent window so the last close sits below the 200-day average
    # while the long average itself stays high.
    spy.iloc[-30:, spy.columns.get_indexer(["open", "high", "low", "close"])] *= 0.7
    bars = dict(panel)
    bars["SPY"] = spy
    snap = VolatilityRegimeModule().snapshot_regime(bars, spy.index[-1].to_pydatetime())
    assert snap is not None
    assert snap.spy_close < snap.spy_sma_trend
    assert snap.state == RegimeState.RISK_OFF
    assert snap.exposure_scale == 0.0


def test_regime_risk_on_in_calm_uptrend():
    idx = pd.bdate_range("2020-01-01", periods=260)
    close = pd.Series(100 + pd.RangeIndex(260) * 0.15, index=idx, dtype=float)
    df = pd.DataFrame(
        {
            "open": close,
            "high": close * 1.002,
            "low": close * 0.998,
            "close": close,
            "volume": 1_000_000.0,
        },
        index=idx,
    )
    snap = VolatilityRegimeModule().snapshot_regime({"SPY": df}, idx[-1].to_pydatetime())
    assert snap is not None
    assert snap.state == RegimeState.RISK_ON
    assert snap.exposure_scale == 1.0
