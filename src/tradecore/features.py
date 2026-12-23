"""Precomputed indicator matrices so backtests do not recompute rolling windows every bar."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pandas as pd

from tradecore.config import EngineConfig
from tradecore.indicators import atr, momentum, prior_rolling_max, realized_vol, rsi, sma, volume_ratio


class FeatureCache:
    """Causal indicator panels keyed by symbol.

    Every column at timestamp t uses only observations through t. Breakout highs
    exclude the current bar, matching the live signal modules.
    """

    def __init__(self, bars: dict[str, pd.DataFrame], cfg: EngineConfig):
        self.cfg = cfg
        self.frames: dict[str, pd.DataFrame] = {}
        breakouts = sorted(
            set(cfg.sensitivity.breakout_lookback + [cfg.signals.momentum.breakout_lookback, 15, 20, 30])
        )
        horizons = sorted(
            set(
                cfg.signals.momentum.horizons
                + list(cfg.signals.adaptive.horizons)
                + [
                    cfg.signals.momentum.rs_lookback,
                    cfg.signals.mean_reversion.pullback_lookback,
                    5,
                    20,
                    21,
                    60,
                    63,
                    120,
                    126,
                    252,
                ]
            )
        )
        sma_windows = sorted(
            {
                cfg.signals.momentum.sma_fast,
                cfg.signals.mean_reversion.trend_sma,
                cfg.signals.regime.sma_fast,
                cfg.signals.regime.sma_trend,
                cfg.router.core_trend_sma,
                50,
                100,
                200,
            }
        )
        atr_windows = sorted({cfg.risk.atr_lookback, cfg.signals.regime.atr_lookback, 14})
        vol_windows = sorted(
            {
                cfg.signals.regime.vol_lookback,
                cfg.signals.dual_momentum.vol_lookback,
                cfg.signals.adaptive.vol_lookback,
                20,
                63,
            }
        )
        for sym, df in bars.items():
            self.frames[sym] = self._compute(df, cfg, horizons, breakouts, sma_windows, atr_windows, vol_windows)

    def _compute(
        self,
        df: pd.DataFrame,
        cfg: EngineConfig,
        horizons: list[int],
        breakouts: list[int],
        sma_windows: list[int],
        atr_windows: list[int],
        vol_windows: list[int],
    ) -> pd.DataFrame:
        out = df.copy()
        close = out["close"]
        for h in horizons:
            out[f"mom_{h}"] = momentum(close, h)
        for window in sma_windows:
            out[f"sma_{window}"] = sma(close, window)
        for lookback in breakouts:
            out[f"prior_high_{lookback}"] = prior_rolling_max(out["high"], lookback)
        for window in atr_windows:
            out[f"atr_{window}"] = atr(out["high"], out["low"], close, window)
        out["atr"] = out[f"atr_{cfg.risk.atr_lookback}"]
        out["rsi"] = rsi(close, cfg.signals.mean_reversion.rsi_period)
        for window in vol_windows:
            out[f"vol_{window}"] = realized_vol(close, window)
        out["vol"] = out[f"vol_{cfg.signals.regime.vol_lookback}"]
        out["vol_ratio"] = volume_ratio(out["volume"], cfg.signals.momentum.volume_lookback)
        return out

    def row(self, symbol: str, asof: datetime | pd.Timestamp) -> Optional[pd.Series]:
        frame = self.frames.get(symbol)
        if frame is None or frame.empty:
            return None
        ts = pd.Timestamp(asof)
        pos = int(frame.index.searchsorted(ts, side="right") - 1)
        if pos < 0:
            return None
        return frame.iloc[pos]

    def exact_row(self, symbol: str, asof: datetime | pd.Timestamp) -> Optional[pd.Series]:
        row = self.row(symbol, asof)
        if row is None:
            return None
        if pd.Timestamp(row.name).normalize() != pd.Timestamp(asof).normalize():
            return None
        return row

    def history_len(self, symbol: str, asof: datetime | pd.Timestamp) -> int:
        frame = self.frames.get(symbol)
        if frame is None:
            return 0
        return int(frame.index.searchsorted(pd.Timestamp(asof), side="right"))

    def value(self, symbol: str, asof: datetime | pd.Timestamp, column: str):
        row = self.row(symbol, asof)
        if row is None or column not in row.index:
            return None
        return row[column]


def attach_features(modules, router, risk, cache: FeatureCache) -> None:
    for module in modules:
        module.features = cache
    if router is not None:
        router.features = cache
    if risk is not None:
        risk.features = cache
