"""A small Plaid API client (only the endpoints pyggy needs).

Deliberately limited to calls with no per-request fee (decision 2): no
``/accounts/balance/get`` and no ``/…/refresh`` endpoints.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import httpx

PLAID_VERSION = "2020-09-14"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)


class Environment(StrEnum):
    SANDBOX = "sandbox"
    PRODUCTION = "production"

    @property
    def base_url(self) -> str:
        return f"https://{self.value}.plaid.com"


class PlaidError(RuntimeError):
    def __init__(
        self,
        status: int,
        error_type: str,
        error_code: str,
        message: str,
        display_message: str | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(f"{error_code}: {message}")
        self.status = status
        self.error_type = error_type
        self.error_code = error_code
        self.display_message = display_message
        self.request_id = request_id

    @property
    def needs_reauth(self) -> bool:
        return self.error_code in {
            "ITEM_LOGIN_REQUIRED",
            "PENDING_EXPIRATION",
            "ACCESS_NOT_GRANTED",
            "ITEM_LOCKED",
        }

    @property
    def user_message(self) -> str:
        return self.display_message or str(self)


@dataclass(frozen=True)
class Credentials:
    client_id: str
    secret: str
    environment: Environment


class PlaidClient:
    def __init__(self, creds: Credentials, transport: httpx.BaseTransport | None = None) -> None:
        self.creds = creds
        self._http = httpx.Client(
            base_url=creds.environment.base_url,
            timeout=TIMEOUT,
            transport=transport,
            headers={
                "Content-Type": "application/json",
                "Plaid-Version": PLAID_VERSION,
                "User-Agent": "pyggy-desktop",
            },
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> PlaidClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        payload = {"client_id": self.creds.client_id, "secret": self.creds.secret, **body}
        try:
            response = self._http.post(path, json=payload)
        except httpx.HTTPError as exc:
            raise PlaidError(
                0, "NETWORK_ERROR", "NETWORK_ERROR", f"couldn't reach Plaid: {exc}"
            ) from exc
        try:
            data: dict[str, Any] = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            raise PlaidError(
                response.status_code,
                str(data.get("error_type", "API_ERROR")),
                str(data.get("error_code", f"HTTP_{response.status_code}")),
                str(data.get("error_message", response.text[:200])),
                data.get("display_message"),
                data.get("request_id"),
            )
        return data

    # -- Link -------------------------------------------------------------------
    def create_link_token(
        self,
        user_id: str,
        *,
        access_token: str | None = None,
        days_requested: int = 730,
    ) -> dict[str, Any]:
        """A Hosted Link session for adding a bank, or for update mode with ``access_token``.

        Hosted Link is used because Plaid's Link SDKs need a webview or a local web server,
        and pyggy has neither (native-only, no localhost server).
        """
        body: dict[str, Any] = {
            "client_name": "pyggy",
            "language": "en",
            "country_codes": ["US"],
            "user": {"client_user_id": user_id},
            "hosted_link": {"url_lifetime_seconds": 1800},
        }
        if access_token:
            body["access_token"] = access_token  # update mode: no products, no new Item
        else:
            body["products"] = ["transactions"]
            body["required_if_supported_products"] = ["investments", "liabilities"]
            body["transactions"] = {"days_requested": days_requested}  # fixed once linked
        return self.post("/link/token/create", body)

    def get_link_token(self, link_token: str) -> dict[str, Any]:
        return self.post("/link/token/get", {"link_token": link_token})

    def exchange_public_token(self, public_token: str) -> dict[str, Any]:
        return self.post("/item/public_token/exchange", {"public_token": public_token})

    def sandbox_public_token(self, institution_id: str = "ins_109508") -> dict[str, Any]:
        """Sandbox only: link a test bank without a browser."""
        if self.creds.environment is not Environment.SANDBOX:
            raise PlaidError(0, "INVALID_REQUEST", "SANDBOX_ONLY", "sandbox only")
        return self.post(
            "/sandbox/public_token/create",
            {
                "institution_id": institution_id,
                "initial_products": ["transactions", "investments"],
                "options": {"transactions": {"days_requested": 730}},
            },
        )

    # -- data -----------------------------------------------------------------
    def get_item(self, access_token: str) -> dict[str, Any]:
        return self.post("/item/get", {"access_token": access_token})

    def get_accounts(self, access_token: str) -> dict[str, Any]:
        return self.post("/accounts/get", {"access_token": access_token})

    def sync_transactions(self, access_token: str, cursor: str | None) -> dict[str, Any]:
        body: dict[str, Any] = {"access_token": access_token, "count": 500}
        if cursor:
            body["cursor"] = cursor
        return self.post("/transactions/sync", body)

    def get_holdings(self, access_token: str) -> dict[str, Any]:
        return self.post("/investments/holdings/get", {"access_token": access_token})

    def get_investment_transactions(
        self,
        access_token: str,
        start: str,
        end: str,
        offset: int = 0,
    ) -> dict[str, Any]:
        return self.post(
            "/investments/transactions/get",
            {
                "access_token": access_token,
                "start_date": start,
                "end_date": end,
                "options": {"count": 500, "offset": offset},
            },
        )
