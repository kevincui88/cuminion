"""OpenAI (Codex CLI) provider implementation."""

import json
import os
import urllib.request

from .base import Provider, ProviderInfo


class OpenAIProvider(Provider):

    def info(self) -> ProviderInfo:
        return ProviderInfo(
            name="openai",
            display_name="Codex",
            cli_command="codex",
            npm_package="@openai/codex",
            api_key_env_var="OPENAI_API_KEY",
            model_env_var="CODEX_MODEL",
            default_model="o3",
            guardrails_dir=".codex",
            guardrails_file="AGENTS.md",
        )

    def get_api_key(self) -> str:
        return os.environ.get("OPENAI_API_KEY", "")

    def get_model(self) -> str:
        return os.environ.get("CODEX_MODEL", self.info().default_model)

    def generate_branch_slug(self, description: str) -> str:
        try:
            payload = json.dumps({
                "model": "gpt-4o-mini",
                "max_tokens": 50,
                "messages": [{"role": "user", "content": (
                    "Generate a concise git branch name slug for this task. "
                    "Rules: lowercase, hyphens only, 3-5 words max, no prefix. "
                    "Just output the slug, nothing else.\n\n"
                    f"Task: {description}"
                )}],
            }).encode()

            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.get_api_key()}",
                },
            )

            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read())
                slug = data["choices"][0]["message"]["content"].strip().lower()
                slug = self._sanitize_slug(slug)
                if slug:
                    return slug
        except Exception:
            pass

        return self._fallback_slug(description)
