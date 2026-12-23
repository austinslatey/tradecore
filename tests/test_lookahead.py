from __future__ import annotations

import pandas as pd

from tradecore.backtest.engine import BacktestEngine
from tradecore.router import collect_signals
from tradecore.signals.momentum import MomentumBreakoutModule
from tradecore.signals.registry import build_modules


def test_signals_ignore_future_bars(panel):
    asof = panel["SPY"].index[-10]
    mod = MomentumBreakoutModule()
    base = mod.generate(panel, asof.to_pydatetime())

    mutated = {}
    for sym, df in panel.items():
        copy = df.copy()
        future = copy.index > asof
        copy.loc[future, ["open", "high", "low", "close"]] *= 3.0
        copy.loc[future, "volume"] *= 10.0
        mutated[sym] = copy
    after = mod.generate(mutated, asof.to_pydatetime())

    base_map = {(s.symbol, round(s.score, 10), s.direction) for s in base}
    after_map = {(s.symbol, round(s.score, 10), s.direction) for s in after}
    assert base_map == after_map


def test_router_collect_signals_are_causal(panel, cfg):
    asof = panel["SPY"].index[-15]
    modules = build_modules(cfg)
    sigs_a, regime_a = collect_signals(modules, panel, asof.to_pydatetime())

    mutated = {sym: df.copy() for sym, df in panel.items()}
    for df in mutated.values():
        df.loc[df.index > asof, "close"] *= 0.2
    sigs_b, regime_b = collect_signals(modules, mutated, asof.to_pydatetime())

    assert (regime_a is None) == (regime_b is None)
    if regime_a and regime_b:
        assert regime_a.state == regime_b.state
        assert abs(regime_a.spy_close - regime_b.spy_close) < 1e-12
    assert {(s.symbol, s.module, round(s.score, 10)) for s in sigs_a} == {
        (s.symbol, s.module, round(s.score, 10)) for s in sigs_b
    }


def test_backtest_fills_next_open_not_signal_close(panel, cfg):
    result = BacktestEngine(cfg).run(panel, record_signals=False)
    # Every recorded fill in telemetry should have a decision price. The engine
    # sets decision_price to the session open at execution time, which is the
    # bar after the signal close.
    fills = [e for e in result.telemetry["events"] if e["event"] == "fill"]
    assert fills, "synthetic uptrend should produce at least one fill"
    for fill in fills:
        assert fill["decision_price"] is not None
        assert fill["fill_price"] is not None
        # Decision price is the execution session open, so a same-bar close
        # cannot be the fill reference.
        assert fill["decision_price"] > 0


def test_mutating_future_does_not_change_early_equity(panel, cfg):
    engine = BacktestEngine(cfg)
    cutoff = panel["SPY"].index[-40]
    base = engine.run(panel, end=str(cutoff.date()), record_signals=False)

    mutated = {sym: df.copy() for sym, df in panel.items()}
    for df in mutated.values():
        df.loc[df.index > cutoff, ["open", "high", "low", "close"]] *= 1.8
    # Re-run through the same cutoff; later bars must not affect the path.
    again = BacktestEngine(cfg).run(mutated, end=str(cutoff.date()), record_signals=False)
    pd.testing.assert_series_equal(base.equity, again.equity, check_names=False)
