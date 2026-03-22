"""Anthropic (Claude Code) provider implementation."""

import json
import os
import urllib.request

from .base import Provider, ProviderInfo


class AnthropicProvider(Provider):

    def info(self) -> ProviderInfo:
        return ProviderInfo(
            name="anthropic",
            display_name="Claude Code",
            cli_command="claude",
            npm_package="@anthropic-ai/claude-code",
            api_key_env_var="ANTHROPIC_API_KEY",
            model_env_var="CLAUDE_MODEL",
            default_model="claude-sonnet-4-5-20250929",
            guardrails_dir=".claude",
            guardrails_file="CLAUDE.md",
        )

    def get_api_key(self) -> str:
        return os.environ.get("ANTHROPIC_API_KEY", "")

    def get_model(self) -> str:
        return os.environ.get("CLAUDE_MODEL", self.info().default_model)

    def generate_branch_slug(self, description: str) -> str:
        try:
            payload = json.dumps({
                "model": "claude-haiku-4-5-20251001",
                "max_tokens": 50,
                "messages": [{"role": "user", "content": (
                    "Generate a concise git branch name slug for this task. "
                    "Rules: lowercase, hyphens only, 3-5 words max, no prefix. "
                    "Just output the slug, nothing else.\n\n"
                    f"Task: {description}"
                )}],
            }).encode()

            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Api-Key": self.get_api_key(),
                    "Anthropic-Version": "2023-06-01",
                },
            )

            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
                slug = data["content"][0]["text"].strip().lower()
                slug = self._sanitize_slug(slug)
                if slug:
                    return slug
        except Exception:
            pass

        return self._fallback_slug(description)
