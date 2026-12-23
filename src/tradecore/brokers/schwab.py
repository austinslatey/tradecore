"""Schwab Trader API adapter scaffold.

This class implements BrokerInterface so the rest of the engine can switch
brokers without changing signal, risk, or routing code. Order placement is
intentionally unimplemented until Schwab OAuth credentials and account hashes
are supplied and a paper/sandbox path is confirmed.

Setup outline (complete later):
1. Create an app at https://developer.schwab.com and note client id/secret.
2. Set SCHWAB_CLIENT_ID, SCHWAB_CLIENT_SECRET, SCHWAB_REDIRECT_URI.
3. Complete the authorization-code flow and persist the refresh token in
   SCHWAB_REFRESH_TOKEN. Never commit tokens.
4. Call GET /trader/v1/accounts/accountNumbers to obtain SCHWAB_ACCOUNT_HASH.
5. Map Schwab order payloads onto submit_order / cancel_order.

Until those steps are done, every trading method raises SchwabNotConfigured.
Market-data helpers are stubbed the same way so accidental live use fails closed.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Iterable, Optional

import pandas as pd

from tradecore.brokers.base import BrokerInterface
from tradecore.types import AccountInfo, Order, OrderRequest, Position, Quote


class SchwabNotConfigured(RuntimeError):
    pass


class SchwabBroker(BrokerInterface):
    name = "schwab"
    paper = True

    TOKEN_URL = "https://api.schwabapi.com/v1/oauth/token"
    TRADER_BASE = "https://api.schwabapi.com/trader/v1"
    MARKETDATA_BASE = "https://api.schwabapi.com/marketdata/v1"

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        refresh_token: Optional[str] = None,
        account_hash: Optional[str] = None,
        redirect_uri: Optional[str] = None,
    ):
        self.client_id = client_id or os.getenv("SCHWAB_CLIENT_ID", "")
        self.client_secret = client_secret or os.getenv("SCHWAB_CLIENT_SECRET", "")
        self.refresh_token = refresh_token or os.getenv("SCHWAB_REFRESH_TOKEN", "")
        self.account_hash = account_hash or os.getenv("SCHWAB_ACCOUNT_HASH", "")
        self.redirect_uri = redirect_uri or os.getenv("SCHWAB_REDIRECT_URI", "https://127.0.0.1")
        self._access_token: Optional[str] = None

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret and self.refresh_token and self.account_hash)

    def _require(self) -> None:
        raise SchwabNotConfigured(
            "SchwabBroker is a scaffold. Provide OAuth credentials and implement "
            "token refresh plus account/order mapping before enabling this adapter. "
            f"configured={self.is_configured()}"
        )

    def refresh_access_token(self) -> str:
        """Exchange the refresh token for an access token.

        Left unimplemented on purpose: wiring live Schwab auth without a
        confirmed sandbox would make accidental order routing too easy.
        """
        self._require()
        return ""

    def get_account(self) -> AccountInfo:
        self._require()
        raise AssertionError("unreachable")

    def get_positions(self) -> list[Position]:
        self._require()
        raise AssertionError("unreachable")

    def get_quote(self, symbol: str) -> Quote:
        self._require()
        raise AssertionError("unreachable")

    def get_bars(
        self,
        symbols: Iterable[str],
        start: datetime | str,
        end: Optional[datetime | str] = None,
        timeframe: str = "1d",
    ) -> dict[str, pd.DataFrame]:
        self._require()
        raise AssertionError("unreachable")

    def submit_order(self, request: OrderRequest) -> Order:
        self._require()
        raise AssertionError("unreachable")

    def cancel_order(self, order_id: str) -> None:
        self._require()

    def get_order(self, order_id: str) -> Order:
        self._require()
        raise AssertionError("unreachable")
