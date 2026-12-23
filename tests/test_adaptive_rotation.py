from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from tradecore.adaptive_rotation import AdaptiveRotationRouter
from tradecore.backtest.engine import BacktestEngine
from tradecore.brokers.simulated import SimulatedBroker
from tradecore.config import CostsConfig, EngineConfig, UniverseConfig, load_config, project_root
from tradecore.features import FeatureCache
from tradecore.margin import annual_borrow_rate, borrowed_amount, daily_margin_cost, shy_cash_rate
from tradecore.signals.adaptive import AdaptiveMomentumModule, canary_breadth, weighted_momentum
from tradecore.types import OrderRequest, OrderStatus, Side

from conftest import make_ohlcv


V4_SYMBOLS = [
    "SPY", "QQQ", "IWM", "XLK", "SMH", "XLF", "XLE", "XLY", "XLI", "XLV",
    "GLD", "EFA", "EEM", "SHY", "IEF", "TLT",
]


def _v4_panel(n: int = 420) -> dict[str, pd.DataFrame]:
    specs = {
        "SPY": dict(seed=1, drift=0.0008, vol=0.008, start_price=300),
        "QQQ": dict(seed=2, drift=0.0011, vol=0.010, start_price=250),
        "IWM": dict(seed=3, drift=0.0004, vol=0.011, start_price=180),
        "XLK": dict(seed=5, drift=0.0012, vol=0.010, start_price=110),
        "SMH": dict(seed=19, drift=0.0013, vol=0.012, start_price=90),
        "XLF": dict(seed=6, drift=0.0003, vol=0.009, start_price=30),
        "XLE": dict(seed=7, drift=0.0002, vol=0.012, start_price=70),
        "XLY": dict(seed=10, drift=0.0007, vol=0.009, start_price=100),
        "XLI": dict(seed=9, drift=0.0005, vol=0.008, start_price=80),
        "XLV": dict(seed=8, drift=0.0005, vol=0.007, start_price=90),
        "GLD": dict(seed=13, drift=0.0003, vol=0.008, start_price=160),
        "EFA": dict(seed=14, drift=0.0004, vol=0.009, start_price=70),
        "EEM": dict(seed=15, drift=0.0002, vol=0.012, start_price=40),
        "SHY": dict(seed=16, drift=0.00005, vol=0.0015, start_price=82),
        "IEF": dict(seed=17, drift=0.0001, vol=0.004, start_price=100),
        "TLT": dict(seed=18, drift=0.0001, vol=0.007, start_price=120),
    }
    return {sym: make_ohlcv(n=n, **kwargs) for sym, kwargs in specs.items()}


def _v4_cfg(*, vol_target: bool = False) -> EngineConfig:
    cfg = EngineConfig()
    cfg.strategy = "v4-vol" if vol_target else "v4"
    cfg.universe = UniverseConfig(benchmark="SPY", symbols=V4_SYMBOLS)
    cfg.signals.modules = ["adaptive_momentum"]
    cfg.signals.adaptive.vol_target = vol_target
    cfg.signals.adaptive.top_k = 3
    cfg.signals.adaptive.rebalance = "monthly"
    cfg.risk.use_stops = False
    cfg.risk.allow_margin = vol_target
    cfg.risk.max_positions = 4
    cfg.risk.max_position_pct = 1.50 if vol_target else 1.0
    cfg.risk.core_max_position_pct = 1.50 if vol_target else 1.0
    cfg.risk.max_gross_exposure = 1.50 if vol_target else 1.0
    cfg.risk.max_drawdown_halt = 0.99
    cfg.router.min_hold_bars = 0
    cfg.router.rebalance_band = 0.05
    cfg.backtest.warmup_bars = 260
    return cfg


def test_13612w_weights_match_classic_keller_sum():
    assert weighted_momentum([0.01, 0.02, 0.03, 0.04], [12, 4, 2, 1]) == pytest.approx(
        12 * 0.01 + 4 * 0.02 + 2 * 0.03 + 1 * 0.04
    )


def test_adaptive_scores_are_causal():
    panel = _v4_panel()
    asof = panel["SPY"].index[-15]
    mod = AdaptiveMomentumModule()
    base = {(s.symbol, round(s.score, 10), s.direction) for s in mod.generate(panel, asof.to_pydatetime())}

    mutated = {sym: df.copy() for sym, df in panel.items()}
    for df in mutated.values():
        df.loc[df.index > asof, ["open", "high", "low", "close"]] *= 2.2
    after = {(s.symbol, round(s.score, 10), s.direction) for s in mod.generate(mutated, asof.to_pydatetime())}
    assert base == after
    assert base


def test_cached_adaptive_matches_uncached():
    panel = _v4_panel()
    cfg = _v4_cfg()
    asof = panel["SPY"].index[-8].to_pydatetime()
    mod = AdaptiveMomentumModule(cfg.signals.adaptive)
    base = {(s.symbol, round(s.score, 8)) for s in mod.generate(panel, asof)}
    cache = FeatureCache(panel, cfg)
    assert "mom_21" in cache.frames["SPY"].columns
    mod.features = cache
    cached = {(s.symbol, round(s.score, 8)) for s in mod.generate(panel, asof)}
    assert base == cached


def test_unlevered_rotation_stays_fully_invested_and_concentrated():
    panel = _v4_panel()
    cfg = _v4_cfg()
    asof = panel["SPY"].index[-5].to_pydatetime()
    signals = AdaptiveMomentumModule(cfg.signals.adaptive).generate(panel, asof)
    targets = AdaptiveRotationRouter(cfg.signals.adaptive).route(signals, panel, asof)
    assert targets
    assert abs(sum(t.target_weight for t in targets) - 1.0) < 1e-9
    assert len(targets) <= 4
    allowed = set(cfg.signals.adaptive.offensive) | set(cfg.signals.adaptive.defensive)
    assert {t.symbol for t in targets}.issubset(allowed)
    assert "XLP" not in {t.symbol for t in targets}
    assert "XLU" not in {t.symbol for t in targets}
    assert all(t.metadata.get("size_mode") == "weight" for t in targets)
    assert all(t.metadata.get("leverage") == pytest.approx(1.0) for t in targets)


def test_failed_canaries_rotate_the_book_to_defensive():
    panel = _v4_panel()
    cfg = _v4_cfg()
    asof = panel["SPY"].index[-3].to_pydatetime()
    signals = AdaptiveMomentumModule(cfg.signals.adaptive).generate(panel, asof)
    forced = []
    for sig in signals:
        meta = dict(sig.metadata)
        if sig.symbol in cfg.signals.adaptive.canaries or sig.symbol in cfg.signals.adaptive.offensive:
            meta["abs_gate"] = False
            meta["excess_momentum"] = -0.05
            forced.append(sig.__class__(**{**sig.__dict__, "direction": 0, "metadata": meta}))
        else:
            forced.append(sig)
    assert canary_breadth(forced, cfg.signals.adaptive.canaries) == pytest.approx(0.0)
    targets = AdaptiveRotationRouter(cfg.signals.adaptive).route(forced, panel, asof)
    assert targets
    assert abs(sum(t.target_weight for t in targets) - 1.0) < 1e-9
    assert {t.symbol for t in targets}.issubset(set(cfg.signals.adaptive.defensive))
    assert all(t.reason == "defensive_canary" for t in targets)


def test_vol_target_can_raise_gross_above_one():
    panel = _v4_panel()
    cfg = _v4_cfg(vol_target=True)
    # Quiet tape so realized portfolio vol sits below the 15.5% target.
    quiet = {}
    for i, sym in enumerate(V4_SYMBOLS):
        drift = 0.00005 if sym == "SHY" else 0.0009
        vol = 0.0015 if sym == "SHY" else 0.004
        quiet[sym] = make_ohlcv(n=420, seed=30 + i, drift=drift, vol=vol, start_price=100 + i)
    asof = quiet["SPY"].index[-4].to_pydatetime()
    signals = AdaptiveMomentumModule(cfg.signals.adaptive).generate(quiet, asof)
    targets = AdaptiveRotationRouter(cfg.signals.adaptive).route(signals, quiet, asof)
    gross = sum(t.target_weight for t in targets)
    assert gross > 1.0
    assert gross <= cfg.signals.adaptive.max_leverage + 1e-9
    assert all(t.metadata.get("leverage", 1.0) > 1.0 for t in targets)


def test_v4_backtest_has_no_lookahead_and_no_atr_stops():
    panel = _v4_panel()
    cfg = _v4_cfg()
    result = BacktestEngine(cfg).run(panel, record_signals=False)
    assert result.metrics["n_trades"] >= 1
    assert all(t.exit_reason != "atr_stop" for t in result.trades)
    positions = result.positions
    invested = 1.0 - (positions["cash"] / positions["equity"]).clip(lower=0)
    assert float(invested.iloc[5:].mean()) > 0.80

    cutoff = panel["SPY"].index[-30]
    base = BacktestEngine(cfg).run(panel, end=str(cutoff.date()), record_signals=False)
    mutated = {sym: df.copy() for sym, df in panel.items()}
    for df in mutated.values():
        df.loc[df.index > cutoff, ["open", "high", "low", "close"]] *= 1.7
    again = BacktestEngine(cfg).run(mutated, end=str(cutoff.date()), record_signals=False)
    pd.testing.assert_series_equal(base.equity, again.equity, check_names=False)


def test_margin_rate_uses_shy_plus_spread_and_floors_at_zero():
    idx = pd.bdate_range("2020-01-01", periods=80)
    rising = pd.Series([100.0 * (1.0002 ** i) for i in range(80)], index=idx)
    falling = pd.Series([100.0 * (0.999 ** i) for i in range(80)], index=idx)
    asof = idx[-1]
    cash_rate = shy_cash_rate(rising, asof, lookback=63)
    assert cash_rate > 0
    assert annual_borrow_rate(rising, asof, spread=0.015, lookback=63) == pytest.approx(cash_rate + 0.015)
    assert shy_cash_rate(falling, asof, lookback=63) == pytest.approx(0.0)
    assert annual_borrow_rate(falling, asof, spread=0.015, lookback=63) == pytest.approx(0.015)
    # Future SHY prints must not change the rate at asof.
    mutated = rising.copy()
    mutated.iloc[-1] = rising.iloc[-1]
    later = rising.copy()
    later.loc[later.index > asof] = later.loc[later.index > asof] * 3.0
    assert annual_borrow_rate(later, asof, spread=0.015, lookback=63) == pytest.approx(
        annual_borrow_rate(rising, asof, spread=0.015, lookback=63)
    )


def test_daily_margin_cost_charges_only_the_borrowed_balance():
    assert borrowed_amount(1_000.0) == 0.0
    assert borrowed_amount(-25_000.0) == pytest.approx(25_000.0)
    annual = 0.05
    daily = daily_margin_cost(25_000.0, annual, periods_per_year=252)
    assert daily == pytest.approx(25_000.0 * 0.05 / 252.0)
    assert daily_margin_cost(0.0, annual) == 0.0
    assert daily_margin_cost(-10.0, annual) == 0.0


def test_cash_account_cannot_borrow_but_margin_account_can():
    cash_broker = SimulatedBroker(cash=10_000, costs=CostsConfig(slippage_bps=0.0, commission_bps=0.0))
    cash_broker.set_clock(datetime(2024, 1, 3))
    cash_broker.set_marks({"SPY": 100.0})
    scaled = cash_broker.submit_order(OrderRequest(symbol="SPY", side=Side.BUY, qty=150, decision_price=100.0))
    assert scaled.status == OrderStatus.FILLED
    assert scaled.filled_qty == pytest.approx(100.0)
    assert cash_broker.cash == pytest.approx(0.0)

    margin = SimulatedBroker(
        cash=10_000,
        costs=CostsConfig(slippage_bps=0.0, commission_bps=0.0),
        allow_margin=True,
        max_gross=1.5,
    )
    margin.set_clock(datetime(2024, 1, 3))
    margin.set_marks({"SPY": 100.0})
    levered = margin.submit_order(OrderRequest(symbol="SPY", side=Side.BUY, qty=150, decision_price=100.0))
    assert levered.status == OrderStatus.FILLED
    assert levered.filled_qty == pytest.approx(150.0)
    assert margin.cash == pytest.approx(-5_000.0)
    assert margin.equity() == pytest.approx(10_000.0)
    # A further buy that would push gross through 1.5x is rejected.
    extra = margin.submit_order(OrderRequest(symbol="SPY", side=Side.BUY, qty=20, decision_price=100.0))
    assert extra.status == OrderStatus.REJECTED
    assert margin.get_positions()[0].qty == pytest.approx(150.0)
    assert margin.get_positions()[0].market_value <= 15_000.0 + 1e-6


def test_vol_targeted_backtest_charges_margin_when_levered():
    panel = {}
    for i, sym in enumerate(V4_SYMBOLS):
        drift = 0.00004 if sym == "SHY" else 0.0010
        vol = 0.0012 if sym == "SHY" else 0.0035
        panel[sym] = make_ohlcv(n=420, seed=50 + i, drift=drift, vol=vol, start_price=100 + i)
    cfg = _v4_cfg(vol_target=True)
    result = BacktestEngine(cfg).run(panel, record_signals=False)
    assert result.metrics["margin_paid"] > 0
    # Cash went negative on at least one session while the book was levered.
    assert float(result.positions["cash"].min()) < 0


def test_v4_configs_load_unlevered_and_vol_targeted_modes():
    uni = load_config(project_root() / "config" / "v4.yaml")
    assert uni.strategy == "v4"
    assert uni.signals.modules == ["adaptive_momentum"]
    assert uni.signals.adaptive.vol_target is False
    assert uni.risk.allow_margin is False
    assert uni.risk.max_gross_exposure == pytest.approx(1.0)
    assert "SMH" in uni.universe.symbols
    assert "SHY" in uni.universe.symbols
    assert "XLP" not in uni.universe.symbols
    assert "XLU" not in uni.universe.symbols

    vol = load_config(project_root() / "config" / "v4_vol.yaml")
    assert vol.strategy == "v4-vol"
    assert vol.signals.adaptive.vol_target is True
    assert vol.risk.allow_margin is True
    assert vol.risk.max_gross_exposure == pytest.approx(1.5)
    assert vol.signals.adaptive.target_vol == pytest.approx(0.155)
