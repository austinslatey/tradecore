from __future__ import annotations

from datetime import datetime

from tradecore.config import RiskConfig
from tradecore.risk import RiskEngine
from tradecore.types import TargetPosition


def _target(symbol: str, weight: float = 0.2, atr: float = 2.0) -> TargetPosition:
    return TargetPosition(
        symbol=symbol,
        target_weight=weight,
        score=0.8,
        atr=atr,
        stop_price=90.0,
        reason="test",
    )


def test_atr_position_sizing_respects_risk_budget():
    cfg = RiskConfig(risk_per_trade=0.01, atr_stop_mult=2.0, max_position_pct=0.5, max_gross_exposure=1.0)
    engine = RiskEngine(cfg, initial_equity=100_000)
    sized = engine.size_targets([_target("SPY", weight=0.5, atr=2.0)], equity=100_000, prices={"SPY": 100.0})
    assert len(sized) == 1
    # Stop distance = 4; risk dollars = 1000; qty_risk = 250. Weight cap would
    # allow 500 shares, position cap 500, so risk budget binds.
    assert abs(sized[0].target_qty - 250.0) < 1e-6


def test_core_floor_sizes_to_target_weight():
    cfg = RiskConfig(risk_per_trade=0.01, atr_stop_mult=3.0, max_position_pct=0.20, core_max_position_pct=0.35)
    engine = RiskEngine(cfg, initial_equity=100_000)
    tgt = TargetPosition(
        symbol="SPY",
        target_weight=0.30,
        score=0.0,
        atr=2.0,
        stop_price=90.0,
        reason="core_trend_floor",
        metadata={"core": True, "size_mode": "weight"},
    )
    sized = engine.size_targets([tgt], equity=100_000, prices={"SPY": 100.0})
    assert len(sized) == 1
    # Weight sizing wants 300 shares; core cap is 35%, so 350 is allowed and weight binds.
    assert abs(sized[0].target_qty - 300.0) < 1e-6


def test_hard_limits_cap_positions_and_gross():
    cfg = RiskConfig(max_positions=2, max_position_pct=0.20, max_gross_exposure=0.30, risk_per_trade=0.05, atr_stop_mult=1.0)
    engine = RiskEngine(cfg, initial_equity=100_000)
    targets = [_target("A", 0.5, atr=0.5), _target("B", 0.5, atr=0.5), _target("C", 0.5, atr=0.5)]
    prices = {"A": 100.0, "B": 100.0, "C": 100.0}
    sized = engine.size_targets(targets, equity=100_000, prices=prices)
    assert len(sized) <= 2
    gross = sum(s.target_qty * prices[s.symbol] for s in sized)
    assert gross <= 100_000 * 0.30 + 1e-6
    for s in sized:
        assert s.target_qty * prices[s.symbol] <= 100_000 * 0.20 + 1e-6


def test_kill_switch_halts_new_entries_on_drawdown():
    cfg = RiskConfig(max_drawdown_halt=0.10, daily_loss_halt=0.50)
    engine = RiskEngine(cfg, initial_equity=100_000)
    engine.update_equity(datetime(2024, 1, 2), 100_000)
    engine.update_equity(datetime(2024, 1, 3), 88_000)
    assert engine.state.halted is True
    assert engine.allow_new_entries() is False

    sized = engine.size_targets(
        [_target("NEW"), _target("HELD")],
        equity=88_000,
        prices={"NEW": 50.0, "HELD": 50.0},
        current_positions={"HELD": 10.0},
    )
    assert all(s.symbol != "NEW" for s in sized)


def test_drawdown_halt_cooldown_rebases_and_resumes():
    cfg = RiskConfig(max_drawdown_halt=0.10, daily_loss_halt=0.50, drawdown_cooldown_bars=3)
    engine = RiskEngine(cfg, initial_equity=100_000)
    engine.update_equity(datetime(2024, 1, 2), 100_000)
    engine.update_equity(datetime(2024, 1, 3), 88_000)
    assert engine.state.halted is True
    engine.update_equity(datetime(2024, 1, 4), 88_000)
    engine.update_equity(datetime(2024, 1, 5), 88_000)
    assert engine.state.halted is False
    assert engine.allow_new_entries() is True


def test_daily_loss_halt():
    cfg = RiskConfig(daily_loss_halt=0.03, max_drawdown_halt=0.90)
    engine = RiskEngine(cfg, initial_equity=100_000)
    engine.update_equity(datetime(2024, 1, 2), 100_000)
    engine.update_equity(datetime(2024, 1, 2, 15, 0), 96_000)
    assert engine.state.halted is True
    assert "daily_loss_halt" in engine.state.halt_reason


def test_trailing_stop_only_ratchets_up(panel):
    engine = RiskEngine(RiskConfig(trail_atr_mult=2.0), initial_equity=100_000)
    asof = panel["SPY"].index[-1].to_pydatetime()
    px = float(panel["SPY"]["close"].iloc[-1])
    engine.seed_stop("SPY", stop_price=px - 5, price=px)
    first = engine.update_trailing_stops(panel, asof, {"SPY": 10.0}, {"SPY": px})
    higher = engine.update_trailing_stops(panel, asof, {"SPY": 10.0}, {"SPY": px * 1.05})
    assert higher["SPY"] >= first["SPY"]


def test_gap_through_stop_fills_at_open():
    engine = RiskEngine()
    engine.state.stops["SPY"] = 95.0
    hits = engine.stops_hit({"SPY": 10.0}, lows={"SPY": 90.0}, opens={"SPY": 92.0})
    assert hits["SPY"] == 92.0
    hits2 = engine.stops_hit({"SPY": 10.0}, lows={"SPY": 94.0}, opens={"SPY": 97.0})
    assert hits2["SPY"] == 95.0
