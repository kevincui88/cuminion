"""Abstract base class for AI provider implementations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ProviderInfo:
    """Static metadata about an AI provider."""
    name: str                    # "anthropic", "openai", "google"
    display_name: str            # "Claude Code", "Codex", "Gemini CLI"
    cli_command: str             # "claude", "codex", "gemini"
    npm_package: str             # "@anthropic-ai/claude-code", etc.
    api_key_env_var: str         # "ANTHROPIC_API_KEY", "OPENAI_API_KEY", etc.
    model_env_var: str           # "CLAUDE_MODEL", "CODEX_MODEL", etc.
    default_model: str           # Default model identifier
    guardrails_dir: str          # ".claude", ".codex", ".gemini"
    guardrails_file: str         # "CLAUDE.md", "AGENTS.md", "GEMINI.md"


class Provider(ABC):
    """Abstract base for AI coding agent providers."""

    @abstractmethod
    def info(self) -> ProviderInfo:
        """Return static metadata about this provider."""

    @abstractmethod
    def get_api_key(self) -> str:
        """Return the API key from environment/config."""

    @abstractmethod
    def get_model(self) -> str:
        """Return the model to use (from env or default)."""

    def validate_config(self) -> list[str]:
        """Return list of error messages, empty if config is valid."""
        errors = []
        if not self.get_api_key():
            info = self.info()
            errors.append(f"{info.api_key_env_var} environment variable is required.")
        return errors

    @abstractmethod
    def generate_branch_slug(self, description: str) -> str:
        """Use the provider's API to generate a branch name slug."""

    def get_docker_env_vars(self) -> dict[str, str]:
        """Return provider-specific env vars to pass to Docker containers."""
        info = self.info()
        return {
            "AI_PROVIDER": info.name,
            info.api_key_env_var: self.get_api_key(),
            info.model_env_var: self.get_model(),
        }

    @staticmethod
    def _fallback_slug(description: str) -> str:
        """Generate a branch slug from stop-word filtering (shared fallback)."""
        stop_words = {"a", "an", "the", "is", "are", "to", "of", "in", "for", "on",
                      "with", "at", "by", "from", "that", "this", "it", "we", "you",
                      "and", "or", "but", "not", "if", "have", "has", "do", "does"}
        words = [w for w in description.lower().split() if w.isalnum() and w not in stop_words]
        return "-".join(words[:5])

    @staticmethod
    def _sanitize_slug(slug: str) -> str:
        """Sanitize a slug: lowercase, alphanumeric + hyphens only."""
        slug = slug.strip().lower()
        slug = "".join(c if c.isalnum() or c == "-" else "-" for c in slug).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        return slug
