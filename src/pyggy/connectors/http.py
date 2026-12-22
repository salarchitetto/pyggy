"""Shared HTTP helpers for simple key-based APIs."""

from __future__ import annotations

from typing import Any

import httpx

TIMEOUT = httpx.Timeout(30.0, connect=10.0)
USER_AGENT = "pyggy-desktop"


class ApiError(RuntimeError):
    def __init__(self, service: str, status: int, message: str) -> None:
        from pyggy.redact import redact

        message = redact(message)
        super().__init__(
            f"{service}: {message}"
            if status == 0
            else f"{service} returned HTTP {status}: {message}"
        )
        self.service = service
        self.status = status

    @property
    def bad_key(self) -> bool:
        return self.status in (401, 403)


def get_json(
    client: httpx.Client,
    service: str,
    url: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[Any, httpx.Headers]:
    try:
        response = client.get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise ApiError(service, 0, f"couldn't connect ({type(exc).__name__})") from exc
    if response.status_code >= 400:
        raise ApiError(service, response.status_code, response.text[:200])
    try:
        return response.json(), response.headers
    except ValueError as exc:
        raise ApiError(service, response.status_code, "response was not JSON") from exc


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        timeout=TIMEOUT,
        transport=transport,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    )
