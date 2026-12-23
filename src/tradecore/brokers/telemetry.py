"""Structured execution telemetry: latency, slippage, fees, trade logs."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from tradecore.types import Fill, Order, Side


@dataclass
class TelemetryEvent:
    timestamp: str
    event: str
    symbol: str
    order_id: str
    side: str
    qty: float
    decision_price: Optional[float]
    fill_price: Optional[float]
    slippage_bps: Optional[float]
    commission: float
    latency_ms: Optional[float]
    extra: dict[str, Any] = field(default_factory=dict)


class ExecutionTelemetry:
    def __init__(self, path: Optional[str | Path] = None):
        self.path = Path(path) if path else None
        self.events: list[TelemetryEvent] = []
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def record_submit(self, order: Order, submitted_at: datetime) -> None:
        self._append(
            TelemetryEvent(
                timestamp=submitted_at.isoformat(),
                event="submit",
                symbol=order.symbol,
                order_id=order.id,
                side=order.side.value,
                qty=order.qty,
                decision_price=order.decision_price,
                fill_price=None,
                slippage_bps=None,
                commission=0.0,
                latency_ms=None,
            )
        )

    def record_fill(self, fill: Fill) -> None:
        self._append(
            TelemetryEvent(
                timestamp=fill.timestamp.isoformat(),
                event="fill",
                symbol=fill.symbol,
                order_id=fill.order_id,
                side=fill.side.value,
                qty=fill.qty,
                decision_price=fill.decision_price,
                fill_price=fill.price,
                slippage_bps=fill.slippage_bps,
                commission=fill.commission,
                latency_ms=fill.latency_ms,
            )
        )

    def record_reject(self, order: Order, reason: str) -> None:
        self._append(
            TelemetryEvent(
                timestamp=datetime.utcnow().isoformat(),
                event="reject",
                symbol=order.symbol,
                order_id=order.id,
                side=order.side.value,
                qty=order.qty,
                decision_price=order.decision_price,
                fill_price=None,
                slippage_bps=None,
                commission=0.0,
                latency_ms=None,
                extra={"reason": reason},
            )
        )

    def summary(self) -> dict[str, Any]:
        fills = [e for e in self.events if e.event == "fill"]
        slips = [e.slippage_bps for e in fills if e.slippage_bps is not None]
        fees = sum(e.commission for e in fills)
        latency = [e.latency_ms for e in fills if e.latency_ms is not None]
        return {
            "n_submits": sum(1 for e in self.events if e.event == "submit"),
            "n_fills": len(fills),
            "n_rejects": sum(1 for e in self.events if e.event == "reject"),
            "avg_slippage_bps": float(sum(slips) / len(slips)) if slips else 0.0,
            "total_commission": float(fees),
            "avg_latency_ms": float(sum(latency) / len(latency)) if latency else 0.0,
        }

    def to_records(self) -> list[dict[str, Any]]:
        return [asdict(e) for e in self.events]

    def _append(self, event: TelemetryEvent) -> None:
        self.events.append(event)
        if self.path:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(asdict(event)) + "\n")


def slippage_bps(side: Side, decision_price: float, fill_price: float) -> float:
    if decision_price <= 0:
        return 0.0
    raw = (fill_price - decision_price) / decision_price * 10_000.0
    # Positive slippage means a worse fill for the trader.
    return float(raw if side == Side.BUY else -raw)
