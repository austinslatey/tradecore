"""Vectorized technical indicators used by signal modules and risk sizing.

All rolling windows are causal: the value at index t uses only observations
through t. Breakout highs additionally shift by one bar so the current close
is compared with the prior lookback window.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def sma(series: pd.Series, window: int) -> pd.Series:
    return series.rolling(window, min_periods=window).mean()


def ema(series: pd.Series, window: int) -> pd.Series:
    return series.ewm(span=window, adjust=False, min_periods=window).mean()


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev_close = close.shift(1)
    ranges = pd.concat(
        [(high - low).abs(), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    )
    return ranges.max(axis=1)


def atr(high: pd.Series, low: pd.Series, close: pd.Series, window: int = 14) -> pd.Series:
    tr = true_range(high, low, close)
    return tr.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()


def realized_vol(close: pd.Series, window: int = 20, periods_per_year: int = 252) -> pd.Series:
    rets = close.pct_change()
    return rets.rolling(window, min_periods=window).std() * np.sqrt(periods_per_year)


def momentum(close: pd.Series, lookback: int) -> pd.Series:
    return close.pct_change(lookback)


def prior_rolling_max(series: pd.Series, window: int) -> pd.Series:
    """Max of the previous `window` bars, excluding the current bar."""
    return series.shift(1).rolling(window, min_periods=window).max()


def volume_ratio(volume: pd.Series, window: int = 20) -> pd.Series:
    avg = volume.rolling(window, min_periods=window).mean()
    return volume / avg.replace(0.0, np.nan)


def cross_section_rank(frame: pd.DataFrame) -> pd.DataFrame:
    """Percentile rank across columns at each timestamp, in [0, 1]."""
    return frame.rank(axis=1, pct=True, method="average")


def rsi(close: pd.Series, window: int = 2) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()
    avg_loss = loss.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - (100.0 / (1.0 + rs))
    out = out.where(avg_loss != 0.0, 100.0)
    return out


def periods_per_year(timeframe: str) -> int:
    mapping = {"1d": 252, "1h": 252 * 7, "1wk": 52}
    if timeframe not in mapping:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    return mapping[timeframe]
