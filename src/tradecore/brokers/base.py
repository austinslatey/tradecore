"""Abstract broker interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Iterable, Optional

import pandas as pd

from tradecore.types import AccountInfo, Bar, Order, OrderRequest, Position, Quote


class BrokerInterface(ABC):
    name: str = "base"
    paper: bool = True

    @abstractmethod
    def get_account(self) -> AccountInfo:
        raise NotImplementedError

    @abstractmethod
    def get_positions(self) -> list[Position]:
        raise NotImplementedError

    @abstractmethod
    def get_quote(self, symbol: str) -> Quote:
        raise NotImplementedError

    @abstractmethod
    def get_bars(
        self,
        symbols: Iterable[str],
        start: datetime | str,
        end: Optional[datetime | str] = None,
        timeframe: str = "1d",
    ) -> dict[str, pd.DataFrame]:
        raise NotImplementedError

    @abstractmethod
    def submit_order(self, request: OrderRequest) -> Order:
        raise NotImplementedError

    @abstractmethod
    def cancel_order(self, order_id: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_order(self, order_id: str) -> Order:
        raise NotImplementedError

    def get_latest_bar(self, symbol: str, timeframe: str = "1d") -> Optional[Bar]:
        bars = self.get_bars([symbol], start=pd.Timestamp.utcnow() - pd.Timedelta(days=10), timeframe=timeframe)
        df = bars.get(symbol)
        if df is None or df.empty:
            return None
        row = df.iloc[-1]
        ts = df.index[-1].to_pydatetime()
        return Bar(symbol, ts, float(row.open), float(row.high), float(row.low), float(row.close), float(row.volume))
