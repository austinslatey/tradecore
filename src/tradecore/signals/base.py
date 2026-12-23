"""Extensible signal module interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional

import pandas as pd

from tradecore.types import RegimeSnapshot, Signal


class SignalModule(ABC):
    name: str
    features = None

    @abstractmethod
    def generate(
        self,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
        regime: Optional[RegimeSnapshot] = None,
    ) -> list[Signal]:
        """Return structured signals using only bars with timestamp <= asof."""
        raise NotImplementedError

    def snapshot_regime(
        self,
        bars: dict[str, pd.DataFrame],
        asof: datetime,
    ) -> Optional[RegimeSnapshot]:
        return None
