"""Cross-asset dual momentum scores for tactical rotation.

Relative momentum ranks the risk-on sleeve. Absolute momentum compares each
name with the SHY T-bill proxy. Scores at bar t use only closes through t.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd

from tradecore.config import DualMomentumConfig
from tradecore.indicators import momentum, realized_vol
from tradecore.signals.base import SignalModule
from tradecore.types import RegimeSnapshot, Signal


class DualMomentumModule(SignalModule):
    name = "dual_momentum"

    def __init__(self, config: Optional[DualMomentumConfig] = None):
        self.config = config or DualMomentumConfig()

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
        # Rank with risk-adjusted momentum. The absolute gate uses raw excess
        # return over SHY so the T-bill proxy's tiny volatility cannot dominate.
        cash_abs = float(cash["abs_mom"]) if cash is not None else 0.0
        signals: list[Signal] = []
        for row in rows:
            excess = float(row["abs_mom"] - cash_abs)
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
                        "abs_mom": row["abs_mom"],
                        "cash_abs_mom": cash_abs,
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
            score = float(np.mean([ret / float(vol) for ret in horizon_rets]))
            rows.append(
                {
                    "symbol": sym,
                    "timestamp": pd.Timestamp(df.index[-1]).to_pydatetime(),
                    "horizon_rets": horizon_rets,
                    "vol": float(vol),
                    "score": score,
                    "abs_mom": float(np.mean(horizon_rets)),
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
            score = float(np.mean([ret / float(vol) for ret in horizon_rets]))
            rows.append(
                {
                    "symbol": sym,
                    "timestamp": pd.Timestamp(row.name).to_pydatetime(),
                    "horizon_rets": horizon_rets,
                    "vol": float(vol),
                    "score": score,
                    "abs_mom": float(np.mean(horizon_rets)),
                    "close": float(row["close"]),
                }
            )
        return rows


def is_rebalance_session(index: pd.DatetimeIndex, i: int, frequency: str) -> bool:
    """True when session i is the last bar of its week or month.

    The first session is also a rebalance so the book is deployed instead of
    waiting in cash until the next calendar boundary.
    """
    if i <= 0:
        return True
    if i >= len(index) - 1:
        return False
    ts = pd.Timestamp(index[i])
    nxt = pd.Timestamp(index[i + 1])
    freq = frequency.lower()
    if freq == "weekly":
        return ts.isocalendar().week != nxt.isocalendar().week or ts.year != nxt.year
    if freq == "daily":
        return True
    return ts.month != nxt.month or ts.year != nxt.year


def latest_bar_is_rebalance(index: pd.DatetimeIndex, frequency: str) -> bool:
    """Paper-run helper: rebalance when the latest completed session ends a period.

    A live session cannot see the next bar, so Friday and calendar month-end
    sessions count as rebalance dates. The first paper cycle always rebalances
    if the caller has no positions; that check stays in the paper loop.
    """
    if len(index) == 0:
        return False
    ts = pd.Timestamp(index[-1])
    freq = frequency.lower()
    if freq == "daily":
        return True
    if freq == "weekly":
        return int(ts.dayofweek) == 4
    # Month-end: next weekday falls in a new month.
    nxt = ts + pd.offsets.BDay(1)
    return int(nxt.month) != int(ts.month)
