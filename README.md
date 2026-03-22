# Cuminion

Autonomous AI coding agents in Docker containers. Spawns AI-powered coding agents that clone your repo, implement tasks (new features, bug fixes, PR review fixes), run build/test validation loops, and submit pull requests — all inside isolated containers.

Supports multiple AI providers: **Anthropic (Claude Code)**, **OpenAI (Codex)**, and **Google (Gemini CLI)**.

## Features

- **New task mode** — Create features or fixes on a fresh branch with TDD validation (build > test file check > tests pass)
- **PR fix mode** — Automatically fix review comments on existing pull requests
- **UI test mode** *(experimental)* — Automated browser testing via Playwright MCP with headless Chromium (still in development, not fully working yet)
- **Validation loop** — Post-exit build & test checks with up to 2 automatic retries
- **Web dashboard** — Flask-based UI for creating tasks, streaming logs, and managing prompts/knowledge base
- **CLI monitoring** — Real-time terminal dashboard with `cuminion watch`
- **Multi-language** — Auto-detects project type: Java (Maven/Gradle), Python, Node.js
- **Multi-provider** — Switch between Anthropic, OpenAI, and Google with one env var

## Prerequisites

- **Python 3.11+**
- **Docker** (containers run Ubuntu 24.04 with Java 21, Maven, Node.js, Python, AI CLI tools)
- **GitHub personal access token** (with `repo` scope)
- **API key** for your chosen AI provider
- **SSH keys** configured for GitHub access

## Quick Start

### 1. Install

```bash
pip install -e .
```

### 2. Configure environment

```bash
cp .env.example .env
```

Edit `.env` and fill in the required values:

```bash
# Pick your AI provider: "anthropic", "openai", or "google"
AI_PROVIDER=anthropic

# Provider API key (only the one matching AI_PROVIDER is required)
ANTHROPIC_API_KEY=sk-ant-...    # for AI_PROVIDER=anthropic
# OPENAI_API_KEY=sk-...         # for AI_PROVIDER=openai
# GEMINI_API_KEY=...            # for AI_PROVIDER=google

GITHUB_TOKEN=ghp_...            # GitHub PAT with repo scope
GITHUB_ORG=your-org             # GitHub organization
GITHUB_REPO=your-repo           # Repository name
SSH_KEY_PATH=~/.ssh             # Path to SSH keys for git clone
```

### 3. Build the Docker image

```bash
cuminion build
# or: make build
```

### 4. Run a task

```bash
# Launch a coding task
cuminion run "Add unit tests for UserService.getUser method"

# Use a specific provider
cuminion --provider openai run "Add caching to UserService"

# Launch multiple tasks from a file (one per line)
cuminion batch tasks.txt

# Fix PR review comments
cuminion fix 123
cuminion fix feature-branch --instructions "Focus on performance"

# UI testing
cuminion ui-test "Test the login flow"
```

## CLI Reference

| Command | Description |
|---------|-------------|
| `cuminion run <description>` | Launch a coding task |
| `cuminion batch <file>` | Launch tasks from a file |
| `cuminion fix <pr-or-branch>` | Fix review comments on a PR |
| `cuminion ui-test <description>` | Run UI tests with Playwright |
| `cuminion status` | Show all tasks |
| `cuminion status <task_id>` | Show details for a single task |
| `cuminion watch` | Real-time monitoring dashboard |
| `cuminion logs <task_id>` | Stream task logs |
| `cuminion stop <task_id>` | Stop a running task |
| `cuminion cleanup` | Remove stopped containers |
| `cuminion build` | Build the Docker image |
| `cuminion ui` | Launch web dashboard (default port 7777) |

Global flags:
- `--provider <name>` — Override the AI provider (`anthropic`, `openai`, `google`)

## Web Dashboard

```bash
cuminion ui --port 7777
```

Open `http://localhost:7777` to access the dashboard. Features:

- Create and monitor tasks
- Live log streaming (SSE)
- Edit prompt templates (system, fix_review, validation_retry, ui_test)
- Manage knowledge base entries

### REST API

- `GET/POST /api/tasks` — List or create tasks
- `POST /api/tasks/fix` — Create fix-review task
- `POST /api/tasks/ui-test` — Create UI test task
- `GET /api/tasks/<id>` — Task details
- `GET /api/tasks/<id>/logs/stream` — SSE log stream
- `GET/PUT /api/prompts/<name>` — Manage prompt templates
- `GET/POST/PUT/DELETE /api/knowledge/<name>` — Manage knowledge base

## How It Works

1. **Create** — Generates a task ID and AI-generated branch name
2. **Launch** — Starts a Docker container with the task prompt, SSH keys, and environment
3. **Execute** (inside container):
   - Clones the repo and creates a branch
   - Auto-detects project type (Java, Python, Node.js)
   - Runs the AI coding agent with the task prompt
   - Validates: build check > test file check > test pass
   - Retries on validation failure (up to 2 retries)
   - Pushes and creates a PR
4. **Monitor** — Poll status, stream logs, detect completion

## Adding a New AI Provider

1. Create `cuminion/providers/newprovider.py` — implement the `Provider` base class
2. Create `scripts/providers/newprovider.sh` — implement shell functions (`run_ai_session`, `install_guardrails`, etc.)
3. Register in `cuminion/providers/__init__.py`
4. Add the npm install line to the `Dockerfile`

## License

MIT
