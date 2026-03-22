"""AI provider abstraction layer.

Supports multiple AI coding agent backends:
- anthropic: Claude Code CLI
- openai: Codex CLI
- google: Gemini CLI
"""

import os

from .base import Provider, ProviderInfo
from .anthropic import AnthropicProvider
from .openai import OpenAIProvider
from .google import GoogleProvider

_PROVIDERS: dict[str, type[Provider]] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "google": GoogleProvider,
}

_instance_cache: dict[str, Provider] = {}


def get_provider(name: str | None = None) -> Provider:
    """Get a provider instance by name. Defaults to AI_PROVIDER env var or 'anthropic'."""
    name = name or os.environ.get("AI_PROVIDER", "anthropic")
    if name not in _instance_cache:
        cls = _PROVIDERS.get(name)
        if not cls:
            available = ", ".join(sorted(_PROVIDERS.keys()))
            raise ValueError(f"Unknown AI provider: '{name}'. Available: {available}")
        _instance_cache[name] = cls()
    return _instance_cache[name]


def list_providers() -> list[str]:
    """Return list of available provider names."""
    return sorted(_PROVIDERS.keys())


__all__ = ["Provider", "ProviderInfo", "get_provider", "list_providers"]
