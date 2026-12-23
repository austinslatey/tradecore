"""Volatility / market-regime module.

Uses SPY trend (price vs 50/200-day averages) and realized volatility / ATR
state to classify risk-on, choppy, and risk-off conditions. The router scales
gross exposure from this snapshot and can move the book to cash in risk-off.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd

from tradecore.config import RegimeConfig
from tradecore.indicators import atr, realized_vol, sma
from tradecore.signals.base import SignalModule
from tradecore.types import RegimeSnapshot, RegimeState, Signal


class VolatilityRegimeModule(SignalModule):
    name = "regime"

    def __init__(self, config: Optional[RegimeConfig] = None):
        self.config = config or RegimeConfig()

    def snapshot_regime(
        self,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
    ) -> Optional[RegimeSnapshot]:
        cfg = self.config
        bench = cfg.benchmark.upper()
        if bench not in bars:
            return None
        needed = max(cfg.sma_trend, cfg.sma_fast, cfg.vol_lookback, cfg.atr_lookback) + 2
        cache = getattr(self, "features", None)
        if cache is not None:
            if cache.history_len(bench, asof) < needed:
                return None
            row = cache.exact_row(bench, asof)
            if row is None:
                return None
            last_close = float(row["close"])
            sma_trend = float(row[f"sma_{cfg.sma_trend}"])
            sma_fast = float(row[f"sma_{cfg.sma_fast}"])
            vol = float(row[f"vol_{cfg.vol_lookback}"])
            atr_val = float(row[f"atr_{cfg.atr_lookback}"])
            ts = pd.Timestamp(row.name).to_pydatetime()
        else:
            df = bars[bench].loc[bars[bench].index <= pd.Timestamp(asof)]
            if len(df) < needed:
                return None
            close = df["close"]
            last_close = float(close.iloc[-1])
            sma_trend = float(sma(close, cfg.sma_trend).iloc[-1])
            sma_fast = float(sma(close, cfg.sma_fast).iloc[-1])
            vol = float(realized_vol(close, cfg.vol_lookback).iloc[-1])
            atr_val = float(atr(df["high"], df["low"], close, cfg.atr_lookback).iloc[-1])
            ts = pd.Timestamp(df.index[-1]).to_pydatetime()
        atr_pct = atr_val / last_close if last_close else 0.0

        above_trend = last_close > sma_trend
        above_fast = last_close > sma_fast
        fast_above_trend = sma_fast > sma_trend

        if (not above_trend) or vol >= cfg.vol_risk_off:
            state = RegimeState.RISK_OFF
            scale = cfg.risk_off_scale
        elif (not above_fast) or (not fast_above_trend) or vol >= cfg.vol_choppy:
            state = RegimeState.CHOPPY
            scale = cfg.choppy_scale
        else:
            state = RegimeState.RISK_ON
            scale = cfg.risk_on_scale

        return RegimeSnapshot(
            timestamp=ts,
            state=state,
            exposure_scale=float(scale),
            spy_close=last_close,
            spy_sma_trend=sma_trend,
            realized_vol=vol,
            atr_pct=float(atr_pct),
            metadata={
                "sma_fast": sma_fast,
                "above_trend": above_trend,
                "above_fast": above_fast,
                "fast_above_trend": fast_above_trend,
            },
        )

    def generate(
        self,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
        regime: Optional[RegimeSnapshot] = None,
    ) -> list[Signal]:
        snap = regime or self.snapshot_regime(bars, asof)
        if snap is None:
            return []
        # Regime is a portfolio-level overlay. Emit one benchmark signal so the
        # router and dashboard can persist the state alongside name-level scores.
        direction = 1 if snap.state == RegimeState.RISK_ON else 0
        return [
            Signal(
                symbol=self.config.benchmark.upper(),
                module=self.name,
                timestamp=snap.timestamp,
                score=float(snap.exposure_scale),
                direction=direction,
                confidence=1.0 if snap.state != RegimeState.CHOPPY else 0.5,
                metadata={
                    "state": snap.state.value,
                    "exposure_scale": snap.exposure_scale,
                    "realized_vol": snap.realized_vol,
                    "atr_pct": snap.atr_pct,
                    "spy_close": snap.spy_close,
                    "spy_sma_trend": snap.spy_sma_trend,
                    **snap.metadata,
                },
            )
        ]
