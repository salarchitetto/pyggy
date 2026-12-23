"""Where the assistant's model runs: on this computer, or a cloud provider with the person's
own key. Nothing goes through a server we run.

Local providers are other programs on this computer (Ollama, LM Studio) that Pyggy talks to as
a client; Pyggy itself never opens a server. Cloud keys live in the OS password store, like the
Plaid keys, and are never written to the database, settings, exports, backups or logs.
"""

from __future__ import annotations

from dataclasses import dataclass

from pyggy.storage.secrets import SecretStore

LOCAL = "local"
CLOUD = "cloud"


@dataclass(frozen=True)
class Provider:
    id: str
    label: str  # shown in the model picker
    where: str  # LOCAL or CLOUD
    api: str  # "anthropic" (official SDK) or "openai" (the chat-completions shape)
    base_url: str
    company: str = ""  # cloud: who the data is sent to ("Sent to Anthropic")
    default_model: str = ""

    @property
    def local(self) -> bool:
        return self.where == LOCAL

    @property
    def key_name(self) -> str:
        """The password-store entry for this provider's key ("" for local ones)."""
        return "" if self.local else f"assistant_{self.id}_key"

    @property
    def badge(self) -> str:
        """Beside the input box, always: where the words go."""
        return "On this computer" if self.local else f"Sent to {self.company}"


PROVIDERS: tuple[Provider, ...] = (
    Provider("ollama", "Ollama", LOCAL, "openai", "http://127.0.0.1:11434/v1"),
    Provider("lmstudio", "LM Studio", LOCAL, "openai", "http://127.0.0.1:1234/v1"),
    Provider(
        "anthropic",
        "Claude",
        CLOUD,
        "anthropic",
        "https://api.anthropic.com",
        "Anthropic",
        "claude-opus-5-5",
    ),
    Provider("openai", "ChatGPT", CLOUD, "openai", "https://api.openai.com/v1", "OpenAI"),
    Provider(
        "gemini",
        "Gemini",
        CLOUD,
        "openai",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "Google",
    ),
    Provider(
        "openrouter", "OpenRouter", CLOUD, "openai", "https://openrouter.ai/api/v1", "OpenRouter"
    ),
)
BY_ID = {p.id: p for p in PROVIDERS}
KEY_NAMES = frozenset(p.key_name for p in PROVIDERS if not p.local)


def provider(provider_id: str) -> Provider:
    try:
        return BY_ID[provider_id]
    except KeyError as exc:
        raise ValueError(f"Unknown assistant provider: {provider_id}") from exc


def save_key(secrets: SecretStore, provider_id: str, key: str) -> None:
    p = provider(provider_id)
    if p.local:
        raise ValueError(f"{p.label} runs on this computer and needs no key.")
    if not key.strip():
        raise ValueError("Paste the key first.")
    secrets.set(p.key_name, key.strip())


def get_key(secrets: SecretStore, provider_id: str) -> str | None:
    p = provider(provider_id)
    return None if p.local else secrets.get(p.key_name)


def remove_key(secrets: SecretStore, provider_id: str) -> None:
    p = provider(provider_id)
    if not p.local:
        secrets.delete(p.key_name)
