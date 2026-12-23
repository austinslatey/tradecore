from __future__ import annotations

from datetime import datetime

import pytest

from tradecore.brokers.alpaca import LiveTradingBlocked, resolve_paper_flag
from tradecore.brokers.schwab import SchwabBroker, SchwabNotConfigured
from tradecore.brokers.simulated import SimulatedBroker
from tradecore.config import CostsConfig
from tradecore.types import OrderRequest, OrderStatus, Side


def test_simulated_buy_and_sell_updates_cash_and_position():
    broker = SimulatedBroker(cash=10_000, costs=CostsConfig(slippage_bps=0.0, commission_bps=0.0))
    broker.set_clock(datetime(2024, 1, 3))
    broker.set_marks({"SPY": 100.0})
    buy = broker.submit_order(OrderRequest(symbol="SPY", side=Side.BUY, qty=10, decision_price=100.0))
    assert buy.status == OrderStatus.FILLED
    assert broker.get_positions()[0].qty == 10
    assert broker.cash == pytest.approx(9_000.0)
    sell = broker.submit_order(OrderRequest(symbol="SPY", side=Side.SELL, qty=10, decision_price=110.0))
    broker.set_marks({"SPY": 110.0})
    # The sell used the mark at submit time (100) because marks were not updated
    # before the second order; flatten path is tested separately.
    assert sell.status == OrderStatus.FILLED
    assert broker.get_positions() == []


def test_slippage_worsens_buy_fill():
    broker = SimulatedBroker(cash=10_000, costs=CostsConfig(slippage_bps=10.0, commission_bps=0.0))
    broker.set_marks({"SPY": 100.0})
    order = broker.submit_order(OrderRequest(symbol="SPY", side=Side.BUY, qty=1, decision_price=100.0))
    assert order.filled_avg_price == pytest.approx(100.10)
    fill = broker.fills[-1]
    assert fill.slippage_bps == pytest.approx(10.0)


def test_insufficient_cash_scales_or_rejects():
    broker = SimulatedBroker(cash=50.0, costs=CostsConfig(slippage_bps=0.0, commission_bps=0.0))
    broker.set_marks({"SPY": 100.0})
    order = broker.submit_order(OrderRequest(symbol="SPY", side=Side.BUY, qty=10, decision_price=100.0))
    assert order.status == OrderStatus.FILLED
    assert order.filled_qty == pytest.approx(0.5)
    assert broker.cash == pytest.approx(0.0)


def test_live_trading_blocked_without_ack(monkeypatch):
    monkeypatch.setenv("ALPACA_PAPER", "false")
    monkeypatch.delenv("ALPACA_LIVE_ACK", raising=False)
    with pytest.raises(LiveTradingBlocked):
        resolve_paper_flag(paper=False, live_ack="")


def test_paper_is_default(monkeypatch):
    monkeypatch.delenv("ALPACA_PAPER", raising=False)
    assert resolve_paper_flag() is True


def test_schwab_scaffold_fails_closed():
    broker = SchwabBroker()
    with pytest.raises(SchwabNotConfigured):
        broker.get_account()
    with pytest.raises(SchwabNotConfigured):
        broker.submit_order(OrderRequest(symbol="SPY", side=Side.BUY, qty=1))
