"""Free historical data via yfinance with local parquet/CSV caching."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, Optional

import pandas as pd
import yfinance as yf

from tradecore.data.base import DataProvider, normalize_ohlcv
from tradecore.data.cache import BarCache


_YF_INTERVAL = {"1d": "1d", "1h": "1h", "1wk": "1wk"}


def _as_date_str(value: datetime | str | None) -> str:
    if value is None:
        return datetime.utcnow().strftime("%Y-%m-%d")
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    return str(value)[:10]


class YahooDataProvider(DataProvider):
    def __init__(self, cache_dir: str = "data/cache", auto_adjust: bool = True):
        self.cache = BarCache(cache_dir)
        self.auto_adjust = auto_adjust

    def get_bars(
        self,
        symbols: Iterable[str],
        start: datetime | str,
        end: Optional[datetime | str] = None,
        timeframe: str = "1d",
    ) -> dict[str, pd.DataFrame]:
        if timeframe not in _YF_INTERVAL:
            raise ValueError(f"Yahoo provider does not support timeframe {timeframe}")

        symbols = [s.upper() for s in symbols]
        start_s = _as_date_str(start)
        end_s = _as_date_str(end)
        interval = _YF_INTERVAL[timeframe]

        cached: dict[str, pd.DataFrame] = {}
        missing: list[str] = []
        for sym in symbols:
            hit = self.cache.load(sym, timeframe, start_s, end_s, self.auto_adjust)
            if hit is not None and not hit.empty:
                cached[sym] = normalize_ohlcv(hit, sym)
            else:
                missing.append(sym)

        if missing:
            downloaded = self._download(missing, start_s, end_s, interval)
            for sym, df in downloaded.items():
                norm = normalize_ohlcv(df, sym)
                if norm.empty:
                    raise RuntimeError(f"No Yahoo bars returned for {sym}")
                self.cache.save(sym, timeframe, start_s, end_s, norm, self.auto_adjust)
                cached[sym] = norm

        absent = [s for s in symbols if s not in cached]
        if absent:
            raise RuntimeError(f"Failed to load bars for: {absent}")
        return {s: cached[s] for s in symbols}

    def _download(
        self,
        symbols: list[str],
        start: str,
        end: str,
        interval: str,
    ) -> dict[str, pd.DataFrame]:
        # yfinance end is exclusive for daily data; pad one day so the requested
        # end date is included when the session exists.
        end_exclusive = (pd.Timestamp(end) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        raw = yf.download(
            tickers=symbols,
            start=start,
            end=end_exclusive,
            interval=interval,
            auto_adjust=self.auto_adjust,
            group_by="ticker",
            threads=True,
            progress=False,
        )
        if raw is None or raw.empty:
            raise RuntimeError(f"yfinance returned no data for {symbols}")

        out: dict[str, pd.DataFrame] = {}
        if len(symbols) == 1:
            piece = raw.copy()
            # Recent yfinance builds return a MultiIndex even for one ticker.
            if isinstance(piece.columns, pd.MultiIndex):
                level0 = [str(v) for v in piece.columns.get_level_values(0)]
                if symbols[0] in level0 or symbols[0].upper() in {v.upper() for v in level0}:
                    piece = piece[symbols[0]].copy()
                else:
                    piece.columns = piece.columns.get_level_values(-1)
            out[symbols[0]] = piece
            return out

        # Multi-ticker frames are either MultiIndex columns (ticker, field) or
        # (field, ticker) depending on yfinance version / group_by.
        if isinstance(raw.columns, pd.MultiIndex):
            level0 = set(map(str, raw.columns.get_level_values(0)))
            if symbols[0] in level0 or symbols[0].upper() in {s.upper() for s in level0}:
                for sym in symbols:
                    try:
                        out[sym] = raw[sym].copy()
                    except KeyError:
                        # Try case-insensitive match.
                        match = next((c for c in raw.columns.levels[0] if str(c).upper() == sym), None)
                        if match is None:
                            raise RuntimeError(f"yfinance missing ticker {sym}")
                        out[sym] = raw[match].copy()
            else:
                for sym in symbols:
                    piece = pd.DataFrame(index=raw.index)
                    for field in ("Open", "High", "Low", "Close", "Volume", "Adj Close"):
                        if (field, sym) in raw.columns:
                            piece[field] = raw[(field, sym)]
                    out[sym] = piece
        else:
            raise RuntimeError("Unexpected yfinance column layout for multi-ticker download")
        return out
