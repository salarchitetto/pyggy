"""Market data with the user's own keys: Tiingo daily closes and FRED series."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

import httpx

from pyggy.connectors.http import get_json, make_client

TIINGO_URL = "https://api.tiingo.com/tiingo/daily/{ticker}/prices"
FRED_URL = "https://api.stlouisfed.org/fred/series/observations"
MORTGAGE_30Y = "MORTGAGE30US"  # Freddie Mac 30-year fixed rate, weekly, percent


class TiingoClient:
    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None) -> None:
        self._key = api_key
        self._http = make_client(transport)

    def close(self) -> None:
        self._http.close()

    def daily_closes(self, ticker: str, start: date, end: date) -> list[tuple[date, Decimal]]:
        """Unadjusted daily closes (NAV for mutual funds), oldest first."""
        return [(d, c) for d, c, _div in self.daily(ticker, start, end)]

    def daily(self, ticker: str, start: date, end: date) -> list[tuple[date, Decimal, Decimal]]:
        """(date, unadjusted close, cash dividend per share on that ex-date), oldest first."""
        data, _ = get_json(
            self._http,
            "Tiingo",
            TIINGO_URL.format(ticker=ticker.lower()),
            params={"startDate": start.isoformat(), "endDate": end.isoformat()},
            headers={"Authorization": f"Token {self._key}"},
        )
        result = []
        for row in data or []:
            close = row.get("close")
            if close is None:
                continue
            try:
                div = Decimal(str(row.get("divCash") or 0))
            except InvalidOperation:
                div = Decimal(0)
            result.append((date.fromisoformat(str(row["date"])[:10]), Decimal(str(close)), div))
        return sorted(result)


class FredClient:
    def __init__(self, api_key: str, transport: httpx.BaseTransport | None = None) -> None:
        self._key = api_key
        self._http = make_client(transport)

    def close(self) -> None:
        self._http.close()

    def observations(self, series_id: str, start: date) -> list[tuple[date, Decimal]]:
        data, _ = get_json(
            self._http,
            "FRED",
            FRED_URL,
            params={
                "series_id": series_id,
                "api_key": self._key,
                "file_type": "json",
                "observation_start": start.isoformat(),
            },
        )
        result = []
        for obs in data.get("observations", []):
            try:
                value = Decimal(str(obs.get("value")))
            except InvalidOperation:  # FRED marks missing values with "."
                continue
            if value.is_finite():
                result.append((date.fromisoformat(obs["date"]), value))
        return result
