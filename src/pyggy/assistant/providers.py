"""Where the assistant's model runs: always on this computer.

There are no cloud models. The assistant talks only to programs on this computer (Ollama,
LM Studio, or the built-in model), and refuses any address that isn't this computer, so a
question never causes network traffic. Pyggy itself never opens a server.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class NotLocalError(ValueError):
    """An address that isn't this computer: the assistant never sends anything off it."""


def check_local(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host not in LOOPBACK:
        raise NotLocalError(f"The assistant only talks to this computer, not {host or url}.")
    return url


@dataclass(frozen=True)
class Provider:
    id: str
    label: str  # shown in the model picker
    base_url: str = ""  # chat-completions server on this computer ("" for the built-in model)

    def __post_init__(self) -> None:
        if self.base_url:
            check_local(self.base_url)

    @property
    def badge(self) -> str:
        return "On this computer"


BUILTIN = Provider("builtin", "Built in")
PROVIDERS: tuple[Provider, ...] = (
    BUILTIN,
    Provider("ollama", "Ollama", "http://127.0.0.1:11434/v1"),
    Provider("lmstudio", "LM Studio", "http://127.0.0.1:1234/v1"),
)
BY_ID = {p.id: p for p in PROVIDERS}


def provider(provider_id: str) -> Provider:
    try:
        return BY_ID[provider_id]
    except KeyError as exc:
        raise ValueError(f"Unknown place to run the assistant: {provider_id}") from exc
