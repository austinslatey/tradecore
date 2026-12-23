"""Alpaca broker adapter. Paper trading is the default and live is gated."""

from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Iterable, Optional

import pandas as pd

from tradecore.brokers.base import BrokerInterface
from tradecore.brokers.telemetry import ExecutionTelemetry, slippage_bps
from tradecore.data.alpaca_data import AlpacaDataProvider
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


LIVE_ACK_TOKEN = "I_UNDERSTAND_LIVE_TRADING"


class LiveTradingBlocked(RuntimeError):
    """Raised when a live (non-paper) Alpaca session is requested without acknowledgement."""


def resolve_paper_flag(paper: Optional[bool] = None, live_ack: Optional[str] = None) -> bool:
    env_paper = os.getenv("ALPACA_PAPER", "true").strip().lower()
    if paper is None:
        paper = env_paper not in {"0", "false", "no", "live"}
    ack = live_ack if live_ack is not None else os.getenv("ALPACA_LIVE_ACK", "")
    if not paper and ack != LIVE_ACK_TOKEN:
        raise LiveTradingBlocked(
            "Live Alpaca trading is blocked. Keep ALPACA_PAPER=true, or set "
            "ALPACA_PAPER=false and ALPACA_LIVE_ACK=I_UNDERSTAND_LIVE_TRADING "
            "only after you intend to trade real capital."
        )
    return bool(paper)


class AlpacaBroker(BrokerInterface):
    name = "alpaca"

    def __init__(
        self,
        api_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        paper: Optional[bool] = None,
        live_ack: Optional[str] = None,
        telemetry: Optional[ExecutionTelemetry] = None,
        data_feed: Optional[str] = None,
    ):
        self.api_key = api_key or os.getenv("ALPACA_API_KEY", "")
        self.secret_key = secret_key or os.getenv("ALPACA_SECRET_KEY", "")
        if not self.api_key or not self.secret_key:
            raise RuntimeError("AlpacaBroker requires ALPACA_API_KEY and ALPACA_SECRET_KEY")
        self.paper = resolve_paper_flag(paper, live_ack)
        self.telemetry = telemetry or ExecutionTelemetry()
        self.data = AlpacaDataProvider(
            api_key=self.api_key,
            secret_key=self.secret_key,
            feed=data_feed,
            paper=self.paper,
        )
        self._trading = None

    def _client(self):
        if self._trading is None:
            from alpaca.trading.client import TradingClient

            self._trading = TradingClient(self.api_key, self.secret_key, paper=self.paper)
        return self._trading

    def get_account(self) -> AccountInfo:
        acct = self._client().get_account()
        return AccountInfo(
            equity=float(acct.equity),
            cash=float(acct.cash),
            buying_power=float(acct.buying_power),
            currency=str(getattr(acct, "currency", "USD")),
            paper=self.paper,
        )

    def get_positions(self) -> list[Position]:
        out = []
        for p in self._client().get_all_positions():
            qty = float(p.qty)
            px = float(p.current_price)
            out.append(
                Position(
                    symbol=str(p.symbol),
                    qty=qty,
                    avg_entry=float(p.avg_entry_price),
                    market_value=float(p.market_value),
                    unrealized_pl=float(p.unrealized_pl),
                    current_price=px,
                )
            )
        return out

    def get_quote(self, symbol: str) -> Quote:
        from alpaca.data.historical import StockHistoricalDataClient
        from alpaca.data.requests import StockLatestQuoteRequest

        client = StockHistoricalDataClient(self.api_key, self.secret_key)
        raw = client.get_stock_latest_quote(StockLatestQuoteRequest(symbol_or_symbols=symbol))
        q = raw[symbol]
        bid = float(q.bid_price or 0.0)
        ask = float(q.ask_price or 0.0)
        last = (bid + ask) / 2.0 if bid and ask else (ask or bid)
        ts = q.timestamp.replace(tzinfo=None) if getattr(q, "timestamp", None) else datetime.utcnow()
        return Quote(symbol=symbol, bid=bid, ask=ask, last=float(last), timestamp=ts)

    def get_bars(
        self,
        symbols: Iterable[str],
        start: datetime | str,
        end: Optional[datetime | str] = None,
        timeframe: str = "1d",
    ) -> dict[str, pd.DataFrame]:
        return self.data.get_bars(symbols, start=start, end=end, timeframe=timeframe)

    def submit_order(self, request: OrderRequest) -> Order:
        from alpaca.trading.enums import OrderSide, TimeInForce
        from alpaca.trading.requests import LimitOrderRequest, MarketOrderRequest

        t0 = time.perf_counter()
        submitted_at = datetime.utcnow()
        side = OrderSide.BUY if request.side == Side.BUY else OrderSide.SELL
        if request.order_type == OrderType.LIMIT:
            if request.limit_price is None:
                raise ValueError("limit_price required for limit orders")
            payload = LimitOrderRequest(
                symbol=request.symbol,
                qty=request.qty,
                side=side,
                time_in_force=TimeInForce.DAY,
                limit_price=request.limit_price,
                client_order_id=request.client_order_id,
            )
        else:
            payload = MarketOrderRequest(
                symbol=request.symbol,
                qty=request.qty,
                side=side,
                time_in_force=TimeInForce.DAY,
                client_order_id=request.client_order_id,
            )
        raw = self._client().submit_order(payload)
        order = self._map_order(raw, decision_price=request.decision_price)
        self.telemetry.record_submit(order, submitted_at)

        # Poll briefly for a paper fill so telemetry can record slippage.
        deadline = time.time() + 5.0
        while order.status not in {OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED} and time.time() < deadline:
            time.sleep(0.25)
            order = self.get_order(order.id)
            order.decision_price = request.decision_price

        if order.status == OrderStatus.FILLED and order.filled_avg_price is not None:
            latency_ms = (time.perf_counter() - t0) * 1000.0
            decision = request.decision_price or order.filled_avg_price
            fill = Fill(
                order_id=order.id,
                symbol=order.symbol,
                side=order.side,
                qty=order.filled_qty,
                price=order.filled_avg_price,
                commission=0.0,
                timestamp=order.filled_at or datetime.utcnow(),
                decision_price=decision,
                slippage_bps=slippage_bps(order.side, decision, order.filled_avg_price),
                latency_ms=latency_ms,
            )
            self.telemetry.record_fill(fill)
        return order

    def cancel_order(self, order_id: str) -> None:
        self._client().cancel_order_by_id(order_id)

    def get_order(self, order_id: str) -> Order:
        raw = self._client().get_order_by_id(order_id)
        return self._map_order(raw)

    def _map_order(self, raw, decision_price: Optional[float] = None) -> Order:
        status_map = {
            "new": OrderStatus.NEW,
            "accepted": OrderStatus.SUBMITTED,
            "pending_new": OrderStatus.SUBMITTED,
            "partially_filled": OrderStatus.PARTIAL,
            "filled": OrderStatus.FILLED,
            "canceled": OrderStatus.CANCELED,
            "expired": OrderStatus.CANCELED,
            "rejected": OrderStatus.REJECTED,
        }
        status_val = str(getattr(raw.status, "value", raw.status)).lower()
        side_val = str(getattr(raw.side, "value", raw.side)).lower()
        type_val = str(getattr(raw.order_type, "value", getattr(raw, "type", "market"))).lower()
        submitted = raw.submitted_at.replace(tzinfo=None) if raw.submitted_at else datetime.utcnow()
        filled_at = raw.filled_at.replace(tzinfo=None) if getattr(raw, "filled_at", None) else None
        return Order(
            id=str(raw.id),
            symbol=str(raw.symbol),
            side=Side.BUY if side_val == "buy" else Side.SELL,
            qty=float(raw.qty or 0.0),
            order_type=OrderType.LIMIT if type_val == "limit" else OrderType.MARKET,
            status=status_map.get(status_val, OrderStatus.SUBMITTED),
            submitted_at=submitted,
            filled_qty=float(raw.filled_qty or 0.0),
            filled_avg_price=float(raw.filled_avg_price) if raw.filled_avg_price else None,
            limit_price=float(raw.limit_price) if getattr(raw, "limit_price", None) else None,
            decision_price=decision_price,
            filled_at=filled_at,
        )
