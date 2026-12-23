"""Data provider abstraction for historical and live bars."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Iterable, Optional

import pandas as pd


OHLCV_COLUMNS = ("open", "high", "low", "close", "volume")


class DataProvider(ABC):
    """Fetch OHLCV bars keyed by symbol.

    Returned frames are indexed by timezone-naive timestamps (session date for
    daily bars) and contain columns: open, high, low, close, volume.
    """

    @abstractmethod
    def get_bars(
        self,
        symbols: Iterable[str],
        start: datetime | str,
        end: Optional[datetime | str] = None,
        timeframe: str = "1d",
    ) -> dict[str, pd.DataFrame]:
        raise NotImplementedError

    def get_latest_bars(
        self,
        symbols: Iterable[str],
        timeframe: str = "1d",
        lookback_bars: int = 300,
    ) -> dict[str, pd.DataFrame]:
        end = datetime.utcnow()
        # Daily lookback uses calendar days with a buffer for weekends/holidays.
        days = lookback_bars * 2 if timeframe == "1d" else max(lookback_bars // 5, 10)
        start = pd.Timestamp(end) - pd.Timedelta(days=days)
        bars = self.get_bars(symbols, start=start.to_pydatetime(), end=end, timeframe=timeframe)
        return {sym: df.tail(lookback_bars) for sym, df in bars.items()}


def normalize_ohlcv(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=list(OHLCV_COLUMNS))

    out = df.copy()
    out.columns = [str(c).lower() for c in out.columns]
    rename = {
        "adj close": "close",
        "adj_close": "close",
    }
    out = out.rename(columns=rename)
    missing = [c for c in OHLCV_COLUMNS if c not in out.columns]
    if missing:
        raise ValueError(f"{symbol}: missing columns {missing}")

    out = out.loc[:, list(OHLCV_COLUMNS)].astype(float)
    idx = pd.to_datetime(out.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert("America/New_York").tz_localize(None)
    out.index = idx
    out = out[~out.index.duplicated(keep="last")].sort_index()
    out = out.dropna(subset=["open", "high", "low", "close"])
    out.index.name = "timestamp"
    return out


def align_panel(bars: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Inner-join symbols on the intersection of available timestamps."""
    if not bars:
        return {}
    common = None
    for df in bars.values():
        common = df.index if common is None else common.intersection(df.index)
    if common is None or len(common) == 0:
        raise ValueError("No overlapping timestamps across symbols")
    common = common.sort_values()
    return {sym: df.loc[common].copy() for sym, df in bars.items()}
