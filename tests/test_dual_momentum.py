from __future__ import annotations

import pandas as pd

from tradecore.backtest.engine import BacktestEngine
from tradecore.config import EngineConfig, UniverseConfig
from tradecore.features import FeatureCache
from tradecore.rotation import DualMomentumRouter
from tradecore.signals.dual_momentum import DualMomentumModule, is_rebalance_session

from conftest import make_ohlcv


V3_SYMBOLS = [
    "SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU",
    "GLD", "EFA", "EEM", "SHY", "IEF", "TLT",
]


def _v3_panel() -> dict[str, pd.DataFrame]:
    specs = {
        "SPY": dict(seed=1, drift=0.0008, vol=0.008, start_price=300),
        "QQQ": dict(seed=2, drift=0.0010, vol=0.010, start_price=250),
        "IWM": dict(seed=3, drift=0.0004, vol=0.011, start_price=180),
        "DIA": dict(seed=4, drift=0.0006, vol=0.007, start_price=280),
        "XLK": dict(seed=5, drift=0.0011, vol=0.010, start_price=110),
        "XLF": dict(seed=6, drift=0.0003, vol=0.009, start_price=30),
        "XLE": dict(seed=7, drift=0.0002, vol=0.012, start_price=70),
        "XLV": dict(seed=8, drift=0.0005, vol=0.007, start_price=90),
        "XLI": dict(seed=9, drift=0.0005, vol=0.008, start_price=80),
        "XLY": dict(seed=10, drift=0.0007, vol=0.009, start_price=100),
        "XLP": dict(seed=11, drift=0.0003, vol=0.006, start_price=60),
        "XLU": dict(seed=12, drift=0.0002, vol=0.006, start_price=55),
        "GLD": dict(seed=13, drift=0.0003, vol=0.008, start_price=160),
        "EFA": dict(seed=14, drift=0.0004, vol=0.009, start_price=70),
        "EEM": dict(seed=15, drift=0.0002, vol=0.012, start_price=40),
        "SHY": dict(seed=16, drift=0.00005, vol=0.0015, start_price=82),
        "IEF": dict(seed=17, drift=0.0001, vol=0.004, start_price=100),
        "TLT": dict(seed=18, drift=0.0001, vol=0.007, start_price=120),
    }
    return {sym: make_ohlcv(n=420, **kwargs) for sym, kwargs in specs.items()}


def _v3_cfg() -> EngineConfig:
    cfg = EngineConfig()
    cfg.strategy = "v3"
    cfg.universe = UniverseConfig(benchmark="SPY", symbols=V3_SYMBOLS)
    cfg.signals.modules = ["dual_momentum"]
    cfg.risk.use_stops = False
    cfg.risk.max_positions = 6
    cfg.risk.max_position_pct = 1.0
    cfg.risk.core_max_position_pct = 1.0
    cfg.router.min_hold_bars = 0
    cfg.router.rebalance_band = 0.05
    cfg.backtest.warmup_bars = 260
    cfg.signals.dual_momentum.top_k = 4
    cfg.signals.dual_momentum.rebalance = "monthly"
    return cfg


def test_dual_momentum_scores_are_causal():
    panel = _v3_panel()
    asof = panel["SPY"].index[-15]
    mod = DualMomentumModule()
    base = {(s.symbol, round(s.score, 10), s.direction) for s in mod.generate(panel, asof.to_pydatetime())}

    mutated = {sym: df.copy() for sym, df in panel.items()}
    for df in mutated.values():
        df.loc[df.index > asof, ["open", "high", "low", "close"]] *= 2.2
    after = {(s.symbol, round(s.score, 10), s.direction) for s in mod.generate(mutated, asof.to_pydatetime())}
    assert base == after
    assert base


def test_cached_dual_momentum_matches_uncached():
    panel = _v3_panel()
    cfg = _v3_cfg()
    asof = panel["SPY"].index[-8].to_pydatetime()
    mod = DualMomentumModule(cfg.signals.dual_momentum)
    base = {(s.symbol, round(s.score, 8)) for s in mod.generate(panel, asof)}
    mod.features = FeatureCache(panel, cfg)
    cached = {(s.symbol, round(s.score, 8)) for s in mod.generate(panel, asof)}
    assert base == cached


def test_absolute_gate_rotates_failed_slots_to_defensive_or_shy():
    panel = _v3_panel()
    cfg = _v3_cfg()
    asof = panel["SPY"].index[-5].to_pydatetime()
    signals = DualMomentumModule(cfg.signals.dual_momentum).generate(panel, asof)
    router = DualMomentumRouter(cfg.signals.dual_momentum)
    targets = router.route(signals, panel, asof)
    assert targets
    assert abs(sum(t.target_weight for t in targets) - 1.0) < 1e-9
    allowed = set(cfg.signals.dual_momentum.risk_on) | set(cfg.signals.dual_momentum.defensive) | {"SHY"}
    assert {t.symbol for t in targets}.issubset(allowed)
    # Inverse-vol weights stay positive and fully invested.
    assert all(t.target_weight > 0 for t in targets)
    assert all(t.metadata.get("size_mode") == "weight" for t in targets)


def test_failed_absolute_gate_uses_shy_when_defensive_lags_cash():
    panel = _v3_panel()
    cfg = _v3_cfg()
    asof = panel["SPY"].index[-3].to_pydatetime()
    signals = DualMomentumModule(cfg.signals.dual_momentum).generate(panel, asof)
    # Force every risk-on name through a failed gate, and make defensives trail SHY.
    forced = []
    for sig in signals:
        meta = dict(sig.metadata)
        if sig.symbol in cfg.signals.dual_momentum.risk_on or sig.symbol in cfg.signals.dual_momentum.defensive:
            meta["abs_gate"] = False
            forced.append(sig.__class__(**{**sig.__dict__, "score": -1.0, "direction": 0, "metadata": meta}))
        elif sig.symbol == "SHY":
            meta["abs_mom"] = 0.01
            forced.append(sig.__class__(**{**sig.__dict__, "score": 0.5, "metadata": meta}))
        else:
            forced.append(sig)
    targets = DualMomentumRouter(cfg.signals.dual_momentum).route(forced, panel, asof)
    assert [t.symbol for t in targets] == ["SHY"]
    assert abs(targets[0].target_weight - 1.0) < 1e-9


def test_monthly_rebalance_marks_period_end_only():
    idx = pd.bdate_range("2020-01-01", periods=45)
    flags = [is_rebalance_session(idx, i, "monthly") for i in range(len(idx))]
    assert flags[0] is True
    # Interior sessions that are not month-end stay quiet.
    assert flags[5] is False
    month_ends = [i for i, flag in enumerate(flags) if flag and i > 0]
    assert month_ends
    for i in month_ends:
        assert idx[i].month != idx[i + 1].month


def test_v3_backtest_has_no_atr_stop_exits_and_stays_invested():
    panel = _v3_panel()
    cfg = _v3_cfg()
    result = BacktestEngine(cfg).run(panel, record_signals=False)
    assert result.metrics["n_trades"] >= 1
    assert all(t.exit_reason != "atr_stop" for t in result.trades)
    # After the first fill, cash should not sit idle for the whole sample.
    positions = result.positions
    invested = 1.0 - (positions["cash"] / positions["equity"]).clip(lower=0)
    assert float(invested.iloc[5:].mean()) > 0.80


def test_v3_mutating_future_does_not_change_early_equity():
    panel = _v3_panel()
    cfg = _v3_cfg()
    cutoff = panel["SPY"].index[-30]
    base = BacktestEngine(cfg).run(panel, end=str(cutoff.date()), record_signals=False)
    mutated = {sym: df.copy() for sym, df in panel.items()}
    for df in mutated.values():
        df.loc[df.index > cutoff, ["open", "high", "low", "close"]] *= 1.7
    again = BacktestEngine(cfg).run(mutated, end=str(cutoff.date()), record_signals=False)
    pd.testing.assert_series_equal(base.equity, again.equity, check_names=False)
