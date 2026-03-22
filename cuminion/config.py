"""Configuration for Cuminion."""

import os
from pathlib import Path

# Paths
PROJECT_ROOT = Path(__file__).parent.parent

# Load .env file from project root (no third-party dependency needed)
_env_file = PROJECT_ROOT / ".env"
if _env_file.exists():
    for _line in _env_file.read_text().splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _key, _, _val = _line.partition("=")
            _key = _key.strip()
            _val = _val.strip()
            # Don't override env vars already set in the shell
            if _key not in os.environ:
                os.environ[_key] = _val
TASKS_DIR = PROJECT_ROOT / "tasks"
LOGS_DIR = PROJECT_ROOT / "logs"

# Docker
DOCKER_IMAGE_NAME = "cuminion"
DOCKER_IMAGE_TAG = "latest"
CONTAINER_PREFIX = "cuminion"
CONTAINER_WORKSPACE = "/workspace"
CONTAINER_REPO_DIR = f"{CONTAINER_WORKSPACE}/repo"

# Git / GitHub
GITHUB_ORG = os.environ.get("GITHUB_ORG", "")
GITHUB_REPO = os.environ.get("GITHUB_REPO", "")
REPO_SSH_URL = f"git@github.com:{GITHUB_ORG}/{GITHUB_REPO}.git"
REPO_HTTPS_URL = f"https://github.com/{GITHUB_ORG}/{GITHUB_REPO}.git"
DEFAULT_BASE_BRANCH = os.environ.get("DEFAULT_BASE_BRANCH", "main")
BRANCH_PREFIX = "cuminion"

# AI Provider selection: "anthropic", "openai", or "google"
AI_PROVIDER = os.environ.get("AI_PROVIDER", "anthropic")

# Provider-specific API keys (only the selected provider's key is required)
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# Provider-specific model overrides (optional — providers have sensible defaults)
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-5-20250929")
CODEX_MODEL = os.environ.get("CODEX_MODEL", "o3")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-pro")

# SSH key path (host path, will be mounted read-only into container)
# Expand ~ to the actual home directory since Docker requires absolute paths
SSH_KEY_PATH = str(Path(os.environ.get("SSH_KEY_PATH", str(Path.home() / ".ssh"))).expanduser().resolve())

# GitHub CLI auth token (for creating PRs)
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")

# Dev cluster networks — set to connect Cuminion to your local dev cluster
# so tests can reach existing services (Postgres, Kafka, Redis, etc.)
# instead of spinning up new containers via TestContainers.
# Set to empty string to disable (Cuminion will use default bridge network).
DEVCLUSTER_NETWORK = os.environ.get("DEVCLUSTER_NETWORK", "")
# Additional networks to connect the container to (comma-separated).
DEVCLUSTER_EXTRA_NETWORKS = os.environ.get("DEVCLUSTER_EXTRA_NETWORKS", "")

# Hostname where dev cluster services are reachable within the Docker network.
DEVCLUSTER_HOST = os.environ.get("DEVCLUSTER_HOST", "")

# TDD Cycle
MIN_DEV_JUDGE_CYCLES = 3

# Post-exit validation retries
MAX_VALIDATION_RETRIES = int(os.environ.get("MAX_VALIDATION_RETRIES", "2"))

# UI Testing (Playwright MCP)
UI_TEST_TARGET_URL = os.environ.get("UI_TEST_TARGET_URL", "")
UI_TEST_AUTH_TOKEN = os.environ.get("UI_TEST_AUTH_TOKEN", "")
UI_TEST_SCREENSHOTS_DIR = LOGS_DIR / "screenshots"

# Monitoring
STATUS_FILE = TASKS_DIR / ".status.json"
