"""Responsive 13612W momentum for v4 adaptive rotation.

The score at bar t uses only closes through t. 13612W is the Keller weighted
sum of 1-, 3-, 6-, and 12-month returns (21/63/126/252 sessions). Ranking and
the absolute gate both use excess momentum versus the SHY cash proxy.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd

from tradecore.config import AdaptiveConfig
from tradecore.indicators import momentum, realized_vol
from tradecore.signals.base import SignalModule
from tradecore.types import RegimeSnapshot, Signal


def weighted_momentum(horizon_rets: list[float], weights: list[float]) -> float:
    return float(sum(w * r for w, r in zip(weights, horizon_rets)))


class AdaptiveMomentumModule(SignalModule):
    name = "adaptive_momentum"

    def __init__(self, config: Optional[AdaptiveConfig] = None):
        self.config = config or AdaptiveConfig()
        if len(self.config.horizons) != len(self.config.weights):
            raise ValueError("adaptive horizons and weights must be the same length")

    def generate(
        self,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
        regime: Optional[RegimeSnapshot] = None,
    ) -> list[Signal]:
        cfg = self.config
        cache = getattr(self, "features", None)
        rows = self._rows_from_cache(bars, asof, cache) if cache is not None else self._rows_from_bars(bars, asof)
        if not rows:
            return []
        cash = next((r for r in rows if r["symbol"] == cfg.cash_proxy.upper()), None)
        cash_score = float(cash["score"]) if cash is not None else 0.0
        signals: list[Signal] = []
        for row in rows:
            excess = float(row["score"] - cash_score)
            signals.append(
                Signal(
                    symbol=row["symbol"],
                    module=self.name,
                    timestamp=row["timestamp"],
                    score=float(row["score"]),
                    direction=1 if excess > 0 else 0,
                    confidence=float(np.clip(0.5 + excess, 0.0, 1.0)),
                    metadata={
                        "horizon_rets": row["horizon_rets"],
                        "realized_vol": row["vol"],
                        "cash_score": cash_score,
                        "excess_momentum": excess,
                        "abs_gate": bool(excess > 0),
                        "close": row["close"],
                        "hold_ok": True,
                        "entry_ok": bool(excess > 0),
                    },
                )
            )
        return signals

    def _rows_from_bars(self, bars: dict[str, pd.DataFrame], asof: datetime) -> list[dict]:
        cfg = self.config
        needed = max(cfg.horizons + [cfg.vol_lookback]) + 2
        rows: list[dict] = []
        for sym, raw in bars.items():
            df = raw.loc[raw.index <= pd.Timestamp(asof)]
            if len(df) < needed:
                continue
            if pd.Timestamp(df.index[-1]).normalize() != pd.Timestamp(asof).normalize():
                continue
            close = df["close"]
            vol = realized_vol(close, cfg.vol_lookback).iloc[-1]
            horizon_rets = []
            valid = pd.notna(vol) and float(vol) > 0
            for h in cfg.horizons:
                val = momentum(close, h).iloc[-1]
                if pd.isna(val):
                    valid = False
                    break
                horizon_rets.append(float(val))
            if not valid:
                continue
            rows.append(
                {
                    "symbol": sym,
                    "timestamp": pd.Timestamp(df.index[-1]).to_pydatetime(),
                    "horizon_rets": horizon_rets,
                    "vol": float(vol),
                    "score": weighted_momentum(horizon_rets, cfg.weights),
                    "close": float(close.iloc[-1]),
                }
            )
        return rows

    def _rows_from_cache(self, bars: dict[str, pd.DataFrame], asof: datetime, cache) -> list[dict]:
        cfg = self.config
        needed = max(cfg.horizons + [cfg.vol_lookback]) + 2
        rows: list[dict] = []
        for sym in bars:
            if cache.history_len(sym, asof) < needed:
                continue
            row = cache.exact_row(sym, asof)
            if row is None:
                continue
            vol = row.get(f"vol_{cfg.vol_lookback}")
            horizon_rets = []
            valid = pd.notna(vol) and float(vol) > 0
            for h in cfg.horizons:
                val = row.get(f"mom_{h}")
                if pd.isna(val):
                    valid = False
                    break
                horizon_rets.append(float(val))
            if not valid:
                continue
            rows.append(
                {
                    "symbol": sym,
                    "timestamp": pd.Timestamp(row.name).to_pydatetime(),
                    "horizon_rets": horizon_rets,
                    "vol": float(vol),
                    "score": weighted_momentum(horizon_rets, cfg.weights),
                    "close": float(row["close"]),
                }
            )
        return rows


def canary_breadth(signals: list[Signal], canaries: list[str]) -> float:
    """Fraction of bellwether canaries with positive excess momentum versus SHY."""
    by_sym = {s.symbol: s for s in signals if s.module == "adaptive_momentum"}
    flags = []
    for sym in canaries:
        sig = by_sym.get(sym.upper())
        if sig is None:
            flags.append(False)
        else:
            flags.append(bool(sig.metadata.get("abs_gate")))
    if not flags:
        return 0.0
    return float(sum(flags) / len(flags))
