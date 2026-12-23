"""Momentum / breakout module.

Evidence base:
- Jegadeesh & Titman (1993) cross-sectional momentum.
- Moskowitz, Ooi & Pedersen (2012) time-series momentum.
- George & Hwang (2004) 52-week high / breakout proximity.
- Volume confirmation as a participation filter (Lee & Swaminathan, 2000).

Signals at bar t use only information available at the close of t.
Breakout confirmation compares close_t with the prior N-bar high, excluding t.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import numpy as np
import pandas as pd

from tradecore.config import MomentumConfig
from tradecore.indicators import momentum, prior_rolling_max, sma, volume_ratio
from tradecore.signals.base import SignalModule
from tradecore.types import RegimeSnapshot, Signal


def _slice_asof(df: pd.DataFrame, asof: datetime) -> pd.DataFrame:
    ts = pd.Timestamp(asof)
    return df.loc[df.index <= ts]


class MomentumBreakoutModule(SignalModule):
    name = "momentum"

    def __init__(self, config: Optional[MomentumConfig] = None, benchmark: str = "SPY"):
        self.config = config or MomentumConfig()
        self.benchmark = benchmark.upper()
        if len(self.config.horizons) != len(self.config.weights):
            raise ValueError("momentum horizons and weights must be the same length")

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

        sliced = {sym: _slice_asof(df, asof) for sym, df in bars.items()}
        if self.benchmark not in sliced or sliced[self.benchmark].empty:
            return []

        spy = sliced[self.benchmark]["close"]
        spy_rs = momentum(spy, cfg.rs_lookback)

        rows: list[dict] = []
        for sym, df in sliced.items():
            min_needed = max(cfg.horizons + [cfg.breakout_lookback, cfg.rs_lookback, cfg.sma_fast, cfg.volume_lookback]) + 2
            if len(df) < min_needed:
                continue
            close = df["close"]
            high = df["high"]
            volume = df["volume"]
            # Require the asof session to be the latest available bar.
            if pd.Timestamp(df.index[-1]).normalize() != pd.Timestamp(asof).normalize():
                continue

            horizon_rets = []
            valid = True
            for h in cfg.horizons:
                val = momentum(close, h).iloc[-1]
                if pd.isna(val):
                    valid = False
                    break
                horizon_rets.append(float(val))
            if not valid:
                continue

            prior_high = prior_rolling_max(high, cfg.breakout_lookback).iloc[-1]
            last_close = float(close.iloc[-1])
            breakout = bool(pd.notna(prior_high) and last_close > float(prior_high))
            fast = sma(close, cfg.sma_fast).iloc[-1]
            trend_ok = bool(pd.notna(fast) and last_close > float(fast))
            vol_r = volume_ratio(volume, cfg.volume_lookback).iloc[-1]
            volume_ok = bool(pd.notna(vol_r) and float(vol_r) >= 1.0)
            abs_mom = horizon_rets[1] if len(horizon_rets) > 1 else horizon_rets[0]
            rs = float(momentum(close, cfg.rs_lookback).iloc[-1] - spy_rs.iloc[-1]) if pd.notna(spy_rs.iloc[-1]) else 0.0

            rows.append(
                {
                    "symbol": sym,
                    "timestamp": pd.Timestamp(df.index[-1]).to_pydatetime(),
                    "horizon_rets": horizon_rets,
                    "breakout": breakout,
                    "trend_ok": trend_ok,
                    "volume_ok": volume_ok,
                    "volume_ratio": float(vol_r) if pd.notna(vol_r) else 0.0,
                    "abs_mom": float(abs_mom),
                    "rs": rs,
                    "close": last_close,
                    "prior_high": float(prior_high) if pd.notna(prior_high) else np.nan,
                }
            )

        return self._score_rows(rows)

    def _generate_cached(self, bars: dict[str, pd.DataFrame], asof: datetime, cache) -> list[Signal]:
        cfg = self.config
        spy_row = cache.row(self.benchmark, asof)
        if spy_row is None:
            return []
        spy_rs = spy_row.get(f"mom_{cfg.rs_lookback}")
        rows: list[dict] = []
        min_needed = max(cfg.horizons + [cfg.breakout_lookback, cfg.rs_lookback, cfg.sma_fast, cfg.volume_lookback]) + 2
        for sym in bars:
            if cache.history_len(sym, asof) < min_needed:
                continue
            row = cache.row(sym, asof)
            if row is None:
                continue
            if pd.Timestamp(row.name).normalize() != pd.Timestamp(asof).normalize():
                continue
            horizon_rets = []
            valid = True
            for h in cfg.horizons:
                val = row.get(f"mom_{h}")
                if pd.isna(val):
                    valid = False
                    break
                horizon_rets.append(float(val))
            if not valid:
                continue
            prior_high = row.get(f"prior_high_{cfg.breakout_lookback}")
            last_close = float(row["close"])
            breakout = bool(pd.notna(prior_high) and last_close > float(prior_high))
            fast = row.get(f"sma_{cfg.sma_fast}")
            trend_ok = bool(pd.notna(fast) and last_close > float(fast))
            vol_r = row.get("vol_ratio")
            volume_ok = bool(pd.notna(vol_r) and float(vol_r) >= 1.0)
            abs_mom = horizon_rets[1] if len(horizon_rets) > 1 else horizon_rets[0]
            own_rs = row.get(f"mom_{cfg.rs_lookback}")
            rs = float(own_rs - spy_rs) if pd.notna(own_rs) and pd.notna(spy_rs) else 0.0
            rows.append(
                {
                    "symbol": sym,
                    "timestamp": pd.Timestamp(row.name).to_pydatetime(),
                    "horizon_rets": horizon_rets,
                    "breakout": breakout,
                    "trend_ok": trend_ok,
                    "volume_ok": volume_ok,
                    "volume_ratio": float(vol_r) if pd.notna(vol_r) else 0.0,
                    "abs_mom": float(abs_mom),
                    "rs": rs,
                    "close": last_close,
                    "prior_high": float(prior_high) if pd.notna(prior_high) else np.nan,
                }
            )
        return self._score_rows(rows)

    def _score_rows(self, rows: list[dict]) -> list[Signal]:
        cfg = self.config
        if not rows:
            return []
        n = len(rows)
        for i, h in enumerate(cfg.horizons):
            vals = np.array([r["horizon_rets"][i] for r in rows], dtype=float)
            order = pd.Series(vals).rank(pct=True, method="average").to_numpy()
            for j, r in enumerate(rows):
                r[f"rank_h{h}"] = float(order[j])
        rs_vals = np.array([r["rs"] for r in rows], dtype=float)
        rs_rank = pd.Series(rs_vals).rank(pct=True, method="average").to_numpy()
        for j, r in enumerate(rows):
            r["rs_rank"] = float(rs_rank[j])

        signals: list[Signal] = []
        for r in rows:
            weighted = 0.0
            for w, h in zip(cfg.weights, cfg.horizons):
                weighted += w * r[f"rank_h{h}"]
            score = 0.70 * weighted + 0.20 * r["rs_rank"]
            if r["breakout"]:
                score += 0.06
            if r["volume_ok"]:
                score += 0.04
            if r["trend_ok"]:
                score += 0.03
            score = float(score)

            direction = 0
            eligible = score >= cfg.min_score
            if cfg.require_positive_abs_mom and r["abs_mom"] <= 0:
                eligible = False
            if cfg.require_breakout_or_trend and not (r["breakout"] or r["trend_ok"]):
                eligible = False
            if eligible:
                direction = 1

            confidence = float(np.clip(score, 0.0, 1.0))
            hold_ok = bool(r["abs_mom"] > 0 and score >= 0.05)
            signals.append(
                Signal(
                    symbol=r["symbol"],
                    module=self.name,
                    timestamp=r["timestamp"],
                    score=score,
                    direction=direction,
                    confidence=confidence,
                    metadata={
                        "horizon_rets": r["horizon_rets"],
                        "breakout": r["breakout"],
                        "trend_ok": r["trend_ok"],
                        "volume_ok": r["volume_ok"],
                        "volume_ratio": r["volume_ratio"],
                        "abs_mom": r["abs_mom"],
                        "relative_strength": r["rs"],
                        "rs_rank": r["rs_rank"],
                        "close": r["close"],
                        "prior_high": r["prior_high"],
                        "universe_size": n,
                        "hold_ok": hold_ok,
                        "entry_ok": bool(direction == 1),
                    },
                )
            )
        return signals
