from __future__ import annotations

import pandas as pd

from tradecore.backtest.engine import BacktestEngine
from tradecore.backtest.parallel import make_job, map_backtests
from tradecore.features import FeatureCache, attach_features
from tradecore.risk import RiskEngine
from tradecore.router import build_router, collect_signals
from tradecore.signals.mean_reversion import MeanReversionModule
from tradecore.signals.momentum import MomentumBreakoutModule
from tradecore.signals.regime import VolatilityRegimeModule
from tradecore.signals.registry import build_modules


def _signal_key(signals):
    return {(s.symbol, s.module, round(s.score, 10), s.direction) for s in signals}


def test_feature_cache_matches_uncached_signals(panel, cfg):
    asof = panel["SPY"].index[-12].to_pydatetime()
    cache = FeatureCache(panel, cfg)

    mom = MomentumBreakoutModule(cfg.signals.momentum)
    mr = MeanReversionModule(cfg.signals.mean_reversion)
    regime = VolatilityRegimeModule(cfg.signals.regime)

    base_mom = mom.generate(panel, asof)
    base_mr = mr.generate(panel, asof)
    base_reg = regime.snapshot_regime(panel, asof)

    mom.features = cache
    mr.features = cache
    regime.features = cache
    cached_mom = mom.generate(panel, asof)
    cached_mr = mr.generate(panel, asof)
    cached_reg = regime.snapshot_regime(panel, asof)

    assert _signal_key(base_mom) == _signal_key(cached_mom)
    assert _signal_key(base_mr) == _signal_key(cached_mr)
    assert base_reg is not None and cached_reg is not None
    assert base_reg.state == cached_reg.state
    assert abs(base_reg.spy_close - cached_reg.spy_close) < 1e-12
    assert abs(base_reg.realized_vol - cached_reg.realized_vol) < 1e-12


def test_feature_cache_ignores_future_bars(panel, cfg):
    asof = panel["SPY"].index[-20]
    cache = FeatureCache(panel, cfg)
    row = cache.exact_row("SPY", asof)
    assert row is not None

    mutated = {sym: df.copy() for sym, df in panel.items()}
    for df in mutated.values():
        df.loc[df.index > asof, ["open", "high", "low", "close"]] *= 2.5
    mutated_cache = FeatureCache(mutated, cfg)
    mutated_row = mutated_cache.exact_row("SPY", asof)
    assert mutated_row is not None
    for col in ("close", "mom_60", "sma_50", "atr", "rsi", "vol"):
        assert abs(float(row[col]) - float(mutated_row[col])) < 1e-12


def test_cached_backtest_matches_uncached_equity(panel, cfg):
    cached = BacktestEngine(cfg).run(panel, record_signals=False, use_feature_cache=True)
    uncached = BacktestEngine(cfg).run(panel, record_signals=False, use_feature_cache=False)
    pd.testing.assert_series_equal(cached.equity, uncached.equity, check_names=False, rtol=1e-10, atol=1e-8)
    assert cached.metrics["n_trades"] == uncached.metrics["n_trades"]


def test_parallel_jobs_match_sequential(panel, cfg):
    jobs = [
        make_job(cfg, panel, job_id=0, return_path=True),
        make_job(cfg, panel, job_id=1, start=str(panel["SPY"].index[250].date()), return_path=True),
    ]
    sequential = map_backtests(jobs, workers=1)
    parallel = map_backtests(jobs, workers=2)
    assert [row["id"] for row in sequential] == [row["id"] for row in parallel]
    for left, right in zip(sequential, parallel):
        assert abs(left["metrics"]["total_return"] - right["metrics"]["total_return"]) < 1e-12
        pd.testing.assert_series_equal(left["equity"], right["equity"], check_names=False)


def test_cached_collect_signals_matches_router_path(panel, cfg):
    asof = panel["SPY"].index[-8].to_pydatetime()
    modules = build_modules(cfg)
    router = build_router(cfg)
    risk = RiskEngine(cfg.risk)
    base, base_regime = collect_signals(modules, panel, asof)

    modules_c = build_modules(cfg)
    router_c = build_router(cfg)
    risk_c = RiskEngine(cfg.risk)
    attach_features(modules_c, router_c, risk_c, FeatureCache(panel, cfg))
    cached, cached_regime = collect_signals(modules_c, panel, asof)
    assert _signal_key(base) == _signal_key(cached)
    assert (base_regime is None) == (cached_regime is None)
    if base_regime and cached_regime:
        assert base_regime.state == cached_regime.state
