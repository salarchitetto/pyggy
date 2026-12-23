"""A fake Plaid that only accepts made-up keys for the right environment: secrets starting
"prod-" on Production, "sbx-" on Sandbox (fictional; nothing real)."""

from __future__ import annotations

import json

import httpx

from .fake_plaid import FakePlaid


class KeyedPlaid(FakePlaid):
    def __init__(self) -> None:
        super().__init__()
        self.items = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        secret = str(body.get("secret", ""))
        host = request.url.host
        ok = (host.startswith("production") and secret.startswith("prod-")) or (
            host.startswith("sandbox") and secret.startswith("sbx-")
        )
        if not ok:
            return httpx.Response(
                400,
                json={
                    "error_type": "INVALID_INPUT",
                    "error_code": "INVALID_API_KEYS",
                    "error_message": "invalid client_id or secret provided",
                },
            )
        return super().handler(request)

    def r_item_public_token_exchange(self, body):
        self.items += 1
        return {
            "access_token": f"access-production-{self.items}",
            "item_id": f"item{self.items}",
        }  # pyggy: allow-secret-scan

    def finish_link(self, bank: str = "Fernhollow Bank") -> None:
        self.link_sessions = [
            {
                "results": {
                    "item_add_results": [
                        {
                            "public_token": "public-production-x",
                            "institution": {"institution_id": "ins_1", "name": bank},
                        }
                    ]
                }
            }
        ]
