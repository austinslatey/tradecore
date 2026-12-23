"""Alpaca Market Data provider for live paper-trading loops."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Iterable, Optional

import pandas as pd

from tradecore.data.base import DataProvider, normalize_ohlcv
from tradecore.data.cache import BarCache


class AlpacaDataProvider(DataProvider):
    def __init__(
        self,
        api_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        feed: Optional[str] = None,
        cache_dir: str = "data/cache",
        paper: bool = True,
    ):
        self.api_key = api_key or os.getenv("ALPACA_API_KEY", "")
        self.secret_key = secret_key or os.getenv("ALPACA_SECRET_KEY", "")
        self.feed = (feed or os.getenv("ALPACA_DATA_FEED", "iex")).lower()
        self.paper = paper
        self.cache = BarCache(cache_dir)
        if not self.api_key or not self.secret_key:
            raise RuntimeError(
                "Alpaca market data requires ALPACA_API_KEY and ALPACA_SECRET_KEY. "
                "Use YahooDataProvider for offline backtests."
            )

    def _client(self):
        from alpaca.data.historical import StockHistoricalDataClient

        return StockHistoricalDataClient(self.api_key, self.secret_key)

    def get_bars(
        self,
        symbols: Iterable[str],
        start: datetime | str,
        end: Optional[datetime | str] = None,
        timeframe: str = "1d",
    ) -> dict[str, pd.DataFrame]:
        from alpaca.data.enums import DataFeed
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

        symbols = [s.upper() for s in symbols]
        start_ts = pd.Timestamp(start).to_pydatetime()
        end_ts = pd.Timestamp(end).to_pydatetime() if end is not None else datetime.utcnow()

        tf_map = {
            "1d": TimeFrame.Day,
            "1h": TimeFrame(1, TimeFrameUnit.Hour),
            "1wk": TimeFrame.Week,
        }
        if timeframe not in tf_map:
            raise ValueError(f"Alpaca provider does not support timeframe {timeframe}")

        feed = DataFeed.IEX if self.feed == "iex" else DataFeed.SIP
        request = StockBarsRequest(
            symbol_or_symbols=symbols,
            timeframe=tf_map[timeframe],
            start=start_ts,
            end=end_ts,
            feed=feed,
        )
        barset = self._client().get_stock_bars(request)
        df = barset.df
        if df is None or df.empty:
            raise RuntimeError("Alpaca returned no bars")

        out: dict[str, pd.DataFrame] = {}
        if isinstance(df.index, pd.MultiIndex):
            for sym in symbols:
                if sym not in df.index.get_level_values(0):
                    raise RuntimeError(f"Alpaca missing bars for {sym}")
                piece = df.xs(sym, level=0).copy()
                out[sym] = normalize_ohlcv(piece, sym)
        else:
            if len(symbols) != 1:
                raise RuntimeError("Unexpected Alpaca bar index for multiple symbols")
            out[symbols[0]] = normalize_ohlcv(df, symbols[0])
        return out
