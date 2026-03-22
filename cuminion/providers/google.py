"""Google (Gemini CLI) provider implementation."""

import json
import os
import urllib.request

from .base import Provider, ProviderInfo


class GoogleProvider(Provider):

    def info(self) -> ProviderInfo:
        return ProviderInfo(
            name="google",
            display_name="Gemini CLI",
            cli_command="gemini",
            npm_package="@anthropic-ai/claude-code@gemini",
            api_key_env_var="GEMINI_API_KEY",
            model_env_var="GEMINI_MODEL",
            default_model="gemini-2.5-pro",
            guardrails_dir=".gemini",
            guardrails_file="GEMINI.md",
        )

    def get_api_key(self) -> str:
        return os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", "")

    def get_model(self) -> str:
        return os.environ.get("GEMINI_MODEL", self.info().default_model)

    def generate_branch_slug(self, description: str) -> str:
        try:
            api_key = self.get_api_key()
            payload = json.dumps({
                "contents": [{"parts": [{"text": (
                    "Generate a concise git branch name slug for this task. "
                    "Rules: lowercase, hyphens only, 3-5 words max, no prefix. "
                    "Just output the slug, nothing else.\n\n"
                    f"Task: {description}"
                )}]}],
                "generationConfig": {"maxOutputTokens": 50},
            }).encode()

            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}",
                data=payload,
                headers={"Content-Type": "application/json"},
            )

            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
                slug = data["candidates"][0]["content"]["parts"][0]["text"].strip().lower()
                slug = self._sanitize_slug(slug)
                if slug:
                    return slug
        except Exception:
            pass

        return self._fallback_slug(description)
