"""Simulated broker for backtests and dry-run paper verification."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Iterable, Optional

import pandas as pd

from tradecore.brokers.base import BrokerInterface
from tradecore.brokers.telemetry import ExecutionTelemetry, slippage_bps
from tradecore.config import CostsConfig
from tradecore.types import (
    AccountInfo,
    Fill,
    Order,
    OrderRequest,
    OrderStatus,
    OrderType,
    Position,
    Quote,
    Side,
)


class SimulatedBroker(BrokerInterface):
    name = "simulated"
    paper = True

    def __init__(
        self,
        cash: float = 100_000.0,
        costs: Optional[CostsConfig] = None,
        telemetry: Optional[ExecutionTelemetry] = None,
        bars: Optional[dict[str, pd.DataFrame]] = None,
        allow_margin: bool = False,
        max_gross: float = 1.0,
    ):
        self.cash = float(cash)
        self.costs = costs or CostsConfig()
        self.telemetry = telemetry or ExecutionTelemetry()
        self.bars = bars or {}
        self.allow_margin = bool(allow_margin)
        self.max_gross = float(max_gross)
        self.positions: dict[str, Position] = {}
        self.orders: dict[str, Order] = {}
        self.fills: list[Fill] = []
        self._marks: dict[str, float] = {}
        self._now: datetime = datetime.utcnow()
        self.margin_paid = 0.0

    def set_clock(self, ts: datetime) -> None:
        self._now = ts

    def set_marks(self, marks: dict[str, float]) -> None:
        self._marks.update(marks)
        for sym, pos in self.positions.items():
            if sym in self._marks:
                pos.current_price = self._marks[sym]
                pos.market_value = pos.qty * pos.current_price
                pos.unrealized_pl = (pos.current_price - pos.avg_entry) * pos.qty

    def load_bars(self, bars: dict[str, pd.DataFrame]) -> None:
        self.bars = bars

    def equity(self) -> float:
        mv = sum(p.qty * self._marks.get(p.symbol, p.current_price) for p in self.positions.values())
        return self.cash + mv

    def get_account(self) -> AccountInfo:
        eq = self.equity()
        if self.allow_margin:
            mv = eq - self.cash
            buying_power = max(eq * self.max_gross - mv, 0.0)
        else:
            buying_power = max(self.cash, 0.0)
        return AccountInfo(equity=eq, cash=self.cash, buying_power=buying_power, paper=True)

    def charge_financing(self, amount: float) -> float:
        """Debit overnight margin interest. Amount is in account currency."""
        debit = float(max(amount, 0.0))
        if debit <= 0:
            return 0.0
        self.cash -= debit
        self.margin_paid += debit
        return debit

    def get_positions(self) -> list[Position]:
        return [p for p in self.positions.values() if abs(p.qty) > 1e-12]

    def get_quote(self, symbol: str) -> Quote:
        px = self._marks.get(symbol)
        if px is None:
            df = self.bars.get(symbol)
            if df is None or df.empty:
                raise KeyError(f"No mark for {symbol}")
            px = float(df["close"].iloc[-1])
        return Quote(symbol=symbol, bid=px, ask=px, last=px, timestamp=self._now)

    def get_bars(
        self,
        symbols: Iterable[str],
        start: datetime | str,
        end: Optional[datetime | str] = None,
        timeframe: str = "1d",
    ) -> dict[str, pd.DataFrame]:
        start_ts = pd.Timestamp(start)
        end_ts = pd.Timestamp(end) if end is not None else pd.Timestamp(self._now)
        out = {}
        for sym in symbols:
            df = self.bars.get(sym.upper())
            if df is None:
                raise KeyError(sym)
            out[sym.upper()] = df.loc[(df.index >= start_ts) & (df.index <= end_ts)].copy()
        return out

    def submit_order(self, request: OrderRequest) -> Order:
        submitted = self._now
        order = Order(
            id=request.client_order_id or uuid.uuid4().hex,
            symbol=request.symbol.upper(),
            side=request.side,
            qty=float(request.qty),
            order_type=request.order_type,
            status=OrderStatus.SUBMITTED,
            submitted_at=submitted,
            decision_price=request.decision_price,
            limit_price=request.limit_price,
            metadata=dict(request.metadata),
        )
        self.orders[order.id] = order
        self.telemetry.record_submit(order, submitted)
        fill_px = self._fill_price(order)
        if fill_px is None:
            order.status = OrderStatus.REJECTED
            self.telemetry.record_reject(order, "no_price")
            return order
        self._apply_fill(order, fill_px)
        return order

    def cancel_order(self, order_id: str) -> None:
        order = self.orders[order_id]
        if order.status in {OrderStatus.FILLED, OrderStatus.CANCELED}:
            return
        order.status = OrderStatus.CANCELED

    def get_order(self, order_id: str) -> Order:
        return self.orders[order_id]

    def flatten(self, symbol: str, decision_price: Optional[float] = None) -> Optional[Order]:
        pos = self.positions.get(symbol)
        if pos is None or abs(pos.qty) < 1e-12:
            return None
        side = Side.SELL if pos.qty > 0 else Side.BUY
        return self.submit_order(
            OrderRequest(
                symbol=symbol,
                side=side,
                qty=abs(pos.qty),
                decision_price=decision_price or pos.current_price,
                metadata={"reason": "flatten"},
            )
        )

    def _fill_price(self, order: Order) -> Optional[float]:
        mark = self._marks.get(order.symbol)
        if mark is None:
            df = self.bars.get(order.symbol)
            if df is None or df.empty:
                return None
            mark = float(df["close"].iloc[-1])
        slip = self.costs.slippage_bps / 10_000.0
        if order.side == Side.BUY:
            px = mark * (1.0 + slip)
        else:
            px = mark * (1.0 - slip)
        if order.order_type == OrderType.LIMIT and order.limit_price is not None:
            if order.side == Side.BUY and px > order.limit_price:
                return None
            if order.side == Side.SELL and px < order.limit_price:
                return None
        return float(px)

    def _commission(self, qty: float, price: float) -> float:
        fee = abs(qty) * self.costs.commission_per_share
        fee += abs(qty) * price * (self.costs.commission_bps / 10_000.0)
        return float(max(fee, self.costs.min_commission if qty else 0.0))

    def _apply_fill(self, order: Order, price: float) -> None:
        qty = float(order.qty)
        commission = self._commission(qty, price)
        signed = qty if order.side == Side.BUY else -qty
        cost = signed * price + commission
        if order.side == Side.BUY:
            qty = self._affordable_buy_qty(qty, price)
            if qty <= 1e-8:
                order.status = OrderStatus.REJECTED
                self.telemetry.record_reject(order, "insufficient_cash")
                return
            signed = qty
            commission = self._commission(qty, price)
            cost = signed * price + commission

        self.cash -= cost
        pos = self.positions.get(order.symbol)
        if pos is None:
            self.positions[order.symbol] = Position(
                symbol=order.symbol,
                qty=signed,
                avg_entry=price,
                market_value=signed * price,
                unrealized_pl=0.0,
                current_price=price,
            )
        else:
            new_qty = pos.qty + signed
            if abs(new_qty) < 1e-10:
                self.positions.pop(order.symbol, None)
            elif pos.qty == 0 or (pos.qty > 0 and signed > 0) or (pos.qty < 0 and signed < 0):
                total_cost = pos.avg_entry * abs(pos.qty) + price * abs(signed)
                pos.qty = new_qty
                pos.avg_entry = total_cost / abs(new_qty)
                pos.current_price = price
                pos.market_value = pos.qty * price
                pos.unrealized_pl = (price - pos.avg_entry) * pos.qty
            else:
                # Reducing / flipping.
                pos.qty = new_qty
                pos.current_price = price
                pos.market_value = pos.qty * price
                if abs(pos.qty) < 1e-10:
                    self.positions.pop(order.symbol, None)
                else:
                    pos.avg_entry = price if (pos.qty > 0 > signed) or (pos.qty < 0 < signed) else pos.avg_entry
                    pos.unrealized_pl = (price - pos.avg_entry) * pos.qty

        filled_at = self._now
        latency = max((filled_at - order.submitted_at).total_seconds() * 1000.0, 0.0)
        decision = order.decision_price if order.decision_price else price
        slip = slippage_bps(order.side, decision, price)
        order.status = OrderStatus.FILLED
        order.filled_qty = qty
        order.filled_avg_price = price
        order.filled_at = filled_at
        order.commission = commission
        fill = Fill(
            order_id=order.id,
            symbol=order.symbol,
            side=order.side,
            qty=qty,
            price=price,
            commission=commission,
            timestamp=filled_at,
            decision_price=decision,
            slippage_bps=slip,
            latency_ms=latency,
        )
        self.fills.append(fill)
        self.telemetry.record_fill(fill)

    def _affordable_buy_qty(self, qty: float, price: float) -> float:
        if price <= 0 or qty <= 0:
            return 0.0
        commission = self._commission(qty, price)
        cost = qty * price + commission
        if not self.allow_margin:
            if cost <= self.cash + 1e-8:
                return float(qty)
            # Scale down to available cash. Commission is recomputed after the scale.
            affordable = max(self.cash, 0.0) / price
            if affordable <= 1e-8:
                return 0.0
            # Leave room for commission on the scaled quantity.
            for _ in range(3):
                fee = self._commission(affordable, price)
                affordable = max(self.cash - fee, 0.0) / price
            return float(max(affordable, 0.0))

        equity = self.equity()
        if equity <= 0:
            return 0.0
        mv = equity - self.cash
        fee_rate = self.costs.commission_per_share + price * (self.costs.commission_bps / 10_000.0)
        # Post-trade gross must stay within max_gross of equity after commission.
        room = equity * self.max_gross - mv
        denom = price + fee_rate * self.max_gross
        max_qty = room / denom if denom > 0 else 0.0
        return float(max(min(qty, max_qty), 0.0))
