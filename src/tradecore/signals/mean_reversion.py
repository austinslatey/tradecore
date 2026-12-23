"""Short-term mean-reversion sleeve.

Evidence base:
- Connors & Alvarez short-horizon RSI pullbacks inside a longer uptrend.
- Jegadeesh (1990) short-term reversal, used here only as a satellite entry
  when the intermediate trend is still up.

The module buys oversold pullbacks and does not fade established downtrends.
Signals at bar t use only information available at the close of t.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd

from tradecore.config import MeanReversionConfig
from tradecore.indicators import rsi, sma
from tradecore.signals.base import SignalModule
from tradecore.types import RegimeSnapshot, Signal


class MeanReversionModule(SignalModule):
    name = "mean_reversion"

    def __init__(self, config: Optional[MeanReversionConfig] = None):
        self.config = config or MeanReversionConfig()

    def generate(
        self,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
        regime: Optional[RegimeSnapshot] = None,
    ) -> list[Signal]:
        cfg = self.config
        cache = getattr(self, "features", None)
        if cache is not None:
            return self._generate_cached(bars, asof, cache)

        signals: list[Signal] = []
        needed = max(cfg.trend_sma, cfg.rsi_period, cfg.pullback_lookback) + 2

        for sym, raw in bars.items():
            df = raw.loc[raw.index <= pd.Timestamp(asof)]
            if len(df) < needed:
                continue
            if pd.Timestamp(df.index[-1]).normalize() != pd.Timestamp(asof).normalize():
                continue

            close = df["close"]
            last = float(close.iloc[-1])
            trend = sma(close, cfg.trend_sma).iloc[-1]
            rsi_val = rsi(close, cfg.rsi_period).iloc[-1]
            pullback = close.pct_change(cfg.pullback_lookback).iloc[-1]
            if pd.isna(trend) or pd.isna(rsi_val) or pd.isna(pullback):
                continue
            signals.append(
                self._signal_from_values(
                    sym,
                    df.index[-1],
                    last,
                    float(trend),
                    float(rsi_val),
                    float(pullback),
                )
            )
        return signals

    def _generate_cached(self, bars: dict[str, pd.DataFrame], asof: datetime, cache) -> list[Signal]:
        cfg = self.config
        signals: list[Signal] = []
        needed = max(cfg.trend_sma, cfg.rsi_period, cfg.pullback_lookback) + 2
        for sym in bars:
            if cache.history_len(sym, asof) < needed:
                continue
            row = cache.exact_row(sym, asof)
            if row is None:
                continue
            last = float(row["close"])
            trend = row.get(f"sma_{cfg.trend_sma}")
            rsi_val = row.get("rsi")
            pullback = row.get(f"mom_{cfg.pullback_lookback}")
            if pd.isna(trend) or pd.isna(rsi_val) or pd.isna(pullback):
                continue
            signals.append(self._signal_from_values(sym, row.name, last, float(trend), float(rsi_val), float(pullback)))
        return signals

    def _signal_from_values(
        self,
        sym: str,
        timestamp,
        last: float,
        trend: float,
        rsi_val: float,
        pullback: float,
    ) -> Signal:
        cfg = self.config
        uptrend = last > trend
        oversold = rsi_val <= cfg.entry_rsi and pullback < 0
        recovered = rsi_val >= cfg.exit_rsi
        entry_ok = bool(uptrend and oversold)
        hold_ok = bool(uptrend and not recovered and rsi_val < cfg.exit_rsi)
        depth = max(cfg.entry_rsi - rsi_val, 0.0) / max(cfg.entry_rsi, 1e-9)
        score = float(0.55 + 0.40 * min(depth, 1.0)) if entry_ok else float(max(0.0, 0.45 - rsi_val / 200.0))
        direction = 1 if entry_ok else 0
        return Signal(
            symbol=sym,
            module=self.name,
            timestamp=pd.Timestamp(timestamp).to_pydatetime(),
            score=score,
            direction=direction,
            confidence=float(min(max(score, 0.0), 1.0)),
            metadata={
                "rsi": float(rsi_val),
                "trend_sma": float(trend),
                "pullback": float(pullback),
                "uptrend": uptrend,
                "oversold": oversold,
                "hold_ok": hold_ok,
                "entry_ok": entry_ok,
                "close": last,
            },
        )
