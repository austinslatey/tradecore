"""Margin financing model for vol-targeted exposure above 1.0x.

Borrowing cost on the levered portion is the SHY cash-rate proxy plus a fixed
spread. The cash-rate proxy is SHY's trailing total return, floored at zero,
so a negative SHY window does not create a financing credit.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd


def shy_cash_rate(close: pd.Series, asof: datetime | pd.Timestamp, lookback: int = 63) -> float:
    hist = close.loc[close.index <= pd.Timestamp(asof)].dropna()
    if len(hist) < lookback + 1:
        return 0.0
    raw = float(hist.iloc[-1] / hist.iloc[-lookback - 1] - 1.0)
    annual = (1.0 + raw) ** (252.0 / lookback) - 1.0
    return float(max(annual, 0.0))


def annual_borrow_rate(
    close: pd.Series,
    asof: datetime | pd.Timestamp,
    spread: float = 0.015,
    lookback: int = 63,
) -> float:
    return shy_cash_rate(close, asof, lookback=lookback) + float(spread)


def daily_margin_cost(borrowed: float, annual_rate: float, periods_per_year: int = 252) -> float:
    if borrowed <= 0 or annual_rate <= 0:
        return 0.0
    return float(borrowed) * float(annual_rate) / float(periods_per_year)


def borrowed_amount(cash: float) -> float:
    """Cash-account equity accounting: negative cash is the borrowed balance."""
    return float(max(-cash, 0.0))
