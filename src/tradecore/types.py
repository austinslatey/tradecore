"""Shared domain types used across data, signals, risk, brokers, and backtests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"


class OrderStatus(str, Enum):
    NEW = "new"
    SUBMITTED = "submitted"
    FILLED = "filled"
    PARTIAL = "partial"
    CANCELED = "canceled"
    REJECTED = "rejected"


class RegimeState(str, Enum):
    RISK_ON = "risk_on"
    CHOPPY = "choppy"
    RISK_OFF = "risk_off"


@dataclass(frozen=True)
class Bar:
    symbol: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass
class Signal:
    symbol: str
    module: str
    timestamp: datetime
    score: float
    direction: int
    confidence: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RegimeSnapshot:
    timestamp: datetime
    state: RegimeState
    exposure_scale: float
    spy_close: float
    spy_sma_trend: float
    realized_vol: float
    atr_pct: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TargetPosition:
    symbol: str
    target_weight: float
    score: float
    atr: float
    stop_price: Optional[float]
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class AccountInfo:
    equity: float
    cash: float
    buying_power: float
    currency: str = "USD"
    paper: bool = True


@dataclass
class Position:
    symbol: str
    qty: float
    avg_entry: float
    market_value: float
    unrealized_pl: float
    current_price: float


@dataclass
class Quote:
    symbol: str
    bid: float
    ask: float
    last: float
    timestamp: datetime


@dataclass
class OrderRequest:
    symbol: str
    side: Side
    qty: float
    order_type: OrderType = OrderType.MARKET
    limit_price: Optional[float] = None
    decision_price: Optional[float] = None
    client_order_id: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Order:
    id: str
    symbol: str
    side: Side
    qty: float
    order_type: OrderType
    status: OrderStatus
    submitted_at: datetime
    filled_qty: float = 0.0
    filled_avg_price: Optional[float] = None
    limit_price: Optional[float] = None
    decision_price: Optional[float] = None
    filled_at: Optional[datetime] = None
    commission: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Fill:
    order_id: str
    symbol: str
    side: Side
    qty: float
    price: float
    commission: float
    timestamp: datetime
    decision_price: Optional[float] = None
    slippage_bps: Optional[float] = None
    latency_ms: Optional[float] = None


@dataclass
class TradeRecord:
    symbol: str
    entry_time: datetime
    exit_time: datetime
    qty: float
    entry_price: float
    exit_price: float
    pnl: float
    return_pct: float
    bars_held: int
    exit_reason: str
    commission: float = 0.0
    slippage_cost: float = 0.0
