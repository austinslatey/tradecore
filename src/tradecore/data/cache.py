"""Local parquet/CSV cache for historical bars."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pandas as pd


class BarCache:
    def __init__(self, cache_dir: str | Path):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _stem(self, symbol: str, timeframe: str, start: str, end: str, adjusted: bool) -> str:
        adj = "adj" if adjusted else "raw"
        safe_start = start.replace(":", "").replace(" ", "_")
        safe_end = end.replace(":", "").replace(" ", "_")
        return f"{symbol.upper()}_{timeframe}_{safe_start}_{safe_end}_{adj}"

    def path_for(
        self,
        symbol: str,
        timeframe: str,
        start: str,
        end: str,
        adjusted: bool = True,
    ) -> Path:
        return self.cache_dir / f"{self._stem(symbol, timeframe, start, end, adjusted)}.parquet"

    def load(
        self,
        symbol: str,
        timeframe: str,
        start: str,
        end: str,
        adjusted: bool = True,
    ) -> Optional[pd.DataFrame]:
        parquet = self.path_for(symbol, timeframe, start, end, adjusted)
        csv = parquet.with_suffix(".csv")
        if parquet.exists():
            df = pd.read_parquet(parquet)
            df.index = pd.to_datetime(df.index)
            return df
        if csv.exists():
            df = pd.read_csv(csv, index_col=0, parse_dates=True)
            return df
        return None

    def save(
        self,
        symbol: str,
        timeframe: str,
        start: str,
        end: str,
        df: pd.DataFrame,
        adjusted: bool = True,
    ) -> Path:
        path = self.path_for(symbol, timeframe, start, end, adjusted)
        try:
            df.to_parquet(path)
        except Exception:
            csv = path.with_suffix(".csv")
            df.to_csv(csv)
            return csv
        return path
