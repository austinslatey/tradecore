from __future__ import annotations

from datetime import datetime

from tradecore.router import SignalRouter
from tradecore.types import RegimeSnapshot, RegimeState, Signal


def _sig(symbol: str, score: float, direction: int = 1) -> Signal:
    return Signal(
        symbol=symbol,
        module="momentum",
        timestamp=datetime(2024, 6, 3),
        score=score,
        direction=direction,
        confidence=score,
        metadata={},
    )


def _regime(state: RegimeState, scale: float) -> RegimeSnapshot:
    return RegimeSnapshot(
        timestamp=datetime(2024, 6, 3),
        state=state,
        exposure_scale=scale,
        spy_close=100.0,
        spy_sma_trend=90.0,
        realized_vol=0.12,
        atr_pct=0.01,
    )


def test_router_ranks_and_caps_candidates(panel):
    router = SignalRouter()
    router.config.core_floor_risk_on = 0.0
    router.config.core_floor_choppy = 0.0
    router.config.max_candidates = 2
    asof = panel["SPY"].index[-1].to_pydatetime()
    signals = [_sig("NVDA", 0.9), _sig("AAPL", 0.7), _sig("QQQ", 0.4), _sig("IWM", 0.2, direction=0)]
    targets = router.route(signals, panel, asof, regime=_regime(RegimeState.RISK_ON, 1.0))
    assert [t.symbol for t in targets] == ["NVDA", "AAPL"]
    assert abs(sum(t.target_weight for t in targets) - 1.0) < 1e-9
    assert {t.symbol for t in targets} == {"NVDA", "AAPL"}


def test_router_goes_to_cash_in_risk_off(panel):
    router = SignalRouter()
    asof = panel["SPY"].index[-1].to_pydatetime()
    targets = router.route([_sig("NVDA", 0.95)], panel, asof, regime=_regime(RegimeState.RISK_OFF, 0.0))
    assert targets == []


def test_router_scales_weights_in_choppy_regime(panel):
    router = SignalRouter()
    router.config.core_floor_risk_on = 0.0
    router.config.core_floor_choppy = 0.0
    asof = panel["SPY"].index[-1].to_pydatetime()
    targets = router.route([_sig("NVDA", 0.9), _sig("AAPL", 0.8)], panel, asof, regime=_regime(RegimeState.CHOPPY, 0.5))
    assert abs(sum(t.target_weight for t in targets) - 0.5) < 1e-9


def test_core_floor_holds_index_when_regime_is_bullish(panel):
    router = SignalRouter()
    router.config.core_floor_risk_on = 0.40
    asof = panel["SPY"].index[-1].to_pydatetime()
    targets = router.route([_sig("NVDA", 0.9), _sig("AAPL", 0.8)], panel, asof, regime=_regime(RegimeState.RISK_ON, 1.0))
    by_sym = {t.symbol: t for t in targets}
    assert "SPY" in by_sym and "QQQ" in by_sym
    core_weight = by_sym["SPY"].target_weight + by_sym["QQQ"].target_weight
    assert core_weight >= 0.40 - 1e-9
    assert by_sym["SPY"].reason == "core_trend_floor"
    assert abs(sum(t.target_weight for t in targets) - 1.0) < 1e-6


def test_core_floor_does_not_override_risk_off(panel):
    router = SignalRouter()
    asof = panel["SPY"].index[-1].to_pydatetime()
    targets = router.route([_sig("NVDA", 0.95)], panel, asof, regime=_regime(RegimeState.RISK_OFF, 0.0))
    assert targets == []


def test_core_floor_deploys_full_scale_when_no_satellite_qualifies(panel):
    router = SignalRouter()
    asof = panel["SPY"].index[-1].to_pydatetime()
    targets = router.route([], panel, asof, regime=_regime(RegimeState.RISK_ON, 1.0))
    assert {t.symbol for t in targets} <= {"SPY", "QQQ"}
    assert targets
    assert abs(sum(t.target_weight for t in targets) - 1.0) < 1e-6


def test_conflict_skip_drops_disagreement():
    router = SignalRouter()
    router.config.conflict = "skip"
    chosen = router._resolve([_sig("NVDA", 0.9, 1), _sig("NVDA", 0.8, 0)])
    assert chosen is None
