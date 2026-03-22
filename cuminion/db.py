"""SQLite storage for prompt templates and tasks."""

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import config

DB_PATH = config.PROJECT_ROOT / "cuminion.db"

_DEFAULT_SYSTEM_PROMPT = """\
## TASK

{task_description}

## CONTEXT

- **Branch:** `{branch_name}` (created from `{base_branch}`)
- You are an autonomous coding agent. Complete the task fully, then push and create a PR.

## WORKFLOW

### Phase 0: Understand
- Read the README and explore the repo structure to understand the codebase.
- Identify the relevant files, modules, and patterns.

### Phase 1: Write Tests (Red)
- Write failing tests FIRST that define the expected behavior for your task.
- Run `/scripts/test.sh` to confirm they fail as expected.

### Phase 2: Implement (Green)
- Write the minimum code to make the tests pass.
- Run `/scripts/build.sh` to confirm it compiles.
- Run `/scripts/test.sh` to confirm all tests pass.

### Phase 3: Refactor
- Clean up the code while keeping tests green.
- Run `/scripts/build.sh` and `/scripts/test.sh` again to verify.

### Phase 4: Review ({min_dev_cycles} cycles)
- Review your own changes for correctness, quality, and conventions.
- Fix any issues found. Repeat the review cycle at least {min_dev_cycles} times.

### Phase 5: Commit & PR
- Stage and commit your changes with a clear commit message.
- Push the branch: `git push origin {branch_name}`
- Create a pull request: `gh pr create --base {base_branch} --head {branch_name} --title "<concise title>" --body "<description of changes>"`

## RULES
1. ALL code changes MUST compile. Run `/scripts/build.sh` before declaring done.
2. ALL code changes MUST pass tests. Run `/scripts/test.sh` to verify.
3. New features MUST include tests.
4. NEVER declare the task complete until build and tests pass with exit code 0.
5. If a test fails, fix it. Do not skip or delete tests.

## BEGIN

Start now. Begin with Phase 0 — explore the repository.\
"""

_DEFAULT_FIX_REVIEW_PROMPT = """\
## TASK

Fix the review comments on PR #{pr_number}.

## CONTEXT

- **Branch:** `{branch_name}` (based on `{base_branch}`)
- You are on the PR branch. The code is already checked out.

## WORKFLOW

1. Fetch the review comments:
   ```
   gh pr view {pr_number} --comments --json comments,reviews
   gh api repos/$GITHUB_ORG/$GITHUB_REPO/pulls/{pr_number}/comments
   ```

2. Read and understand each review comment.

3. For each comment:
   - Navigate to the referenced file and line.
   - Make the requested change.
   - If the comment is ambiguous, make the most reasonable interpretation.

4. Run `/scripts/build.sh` to confirm the build passes.

5. Run `/scripts/test.sh` to confirm tests pass.

6. Commit the fixes with a clear message referencing the PR:
   ```
   git add -A
   git commit -m "Address review comments on PR #{pr_number}"
   ```

7. Push: `git push origin {branch_name}`

## RULES
1. ALL code changes MUST compile and pass tests.
2. Do NOT start new work — only address the review comments.
3. If a review comment conflicts with another, use your best judgment and note it in the commit message.

## BEGIN

Start now. Fetch the PR review comments and address each one.\
"""

_DEFAULT_UI_TEST_PROMPT = """\
## UI TEST EXECUTION

You are a UI testing agent. Your job is to execute UI test scenarios against a web application
using the Playwright MCP browser tools.

**Target URL:** {target_url}

{auth_instructions}

## TEST CASES

{test_cases}

## INSTRUCTIONS

1. For each test case, execute the steps described using the Playwright MCP tools:
   - `browser_navigate` — navigate to URLs
   - `browser_click` — click elements (use CSS selectors or text content)
   - `browser_fill` — fill in form fields
   - `browser_snapshot` — capture the current page accessibility snapshot (use to find elements)
   - `browser_take_screenshot` — take a screenshot of the current page state

2. Before each test case, navigate to the target URL to ensure a clean starting state.

3. Use `browser_snapshot` frequently to understand the current page state and find elements.

4. If a step fails, record the failure and move on to the next test case.

5. Take a screenshot after each test case completes (pass or fail).

6. After ALL test cases are complete, output a structured results block in EXACTLY this format:

```
=== UI TEST RESULTS ===
| # | Test Case | Status | Notes |
|---|-----------|--------|-------|
| 1 | <title> | PASS/FAIL | <brief notes> |
| 2 | <title> | PASS/FAIL | <brief notes> |
=== END UI TEST RESULTS ===
```

Be thorough and methodical. Report exactly what you observe on screen.\
"""

_DEFAULT_VALIDATION_RETRY_PROMPT = """\
## VALIDATION FAILED — FIX REQUIRED

The automated post-exit validation detected the following issues with your work:

{validation_issues}

## INSTRUCTIONS

1. Read the errors above carefully.
2. Fix every build error and test failure.
3. Run `/scripts/build.sh` to confirm the build passes.
4. Run `/scripts/test.sh` to confirm tests pass.
5. Do NOT declare done until all checks pass with exit code 0.

Focus only on fixing the issues above. Do not start new work or refactor unrelated code.\
"""

_local = threading.local()


def _get_conn() -> sqlite3.Connection:
    """Get a thread-local SQLite connection."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        _local.conn = conn
    return conn


def init_db() -> None:
    """Create tables and seed defaults if they don't exist."""
    conn = _get_conn()

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prompt_templates (
            name TEXT PRIMARY KEY,
            template TEXT NOT NULL,
            updated_at TEXT
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            task_id TEXT PRIMARY KEY,
            description TEXT NOT NULL,
            branch_name TEXT NOT NULL,
            base_branch TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'new',
            pr_number INTEGER,
            status TEXT NOT NULL DEFAULT 'pending',
            container_id TEXT,
            pr_url TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            started_at TEXT,
            completed_at TEXT,
            log_file TEXT,
            prompt_sent TEXT,
            parent_task_id TEXT,
            dismissed INTEGER DEFAULT 0
        )
        """
    )

    # Migration: add parent_task_id for existing databases
    try:
        conn.execute("ALTER TABLE tasks ADD COLUMN parent_task_id TEXT")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # column already exists

    # Migration: add dismissed for existing databases
    try:
        conn.execute("ALTER TABLE tasks ADD COLUMN dismissed INTEGER DEFAULT 0")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # column already exists

    # Migration: add UI test columns for existing databases
    for col_def in [
        "target_url TEXT",
        "test_source TEXT",
        "test_cases_json TEXT",
    ]:
        try:
            conn.execute(f"ALTER TABLE tasks ADD COLUMN {col_def}")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # column already exists

    # Backfill: link existing fix-review tasks to their parent "new" task by branch_name
    conn.execute(
        """
        UPDATE tasks SET parent_task_id = (
            SELECT p.task_id FROM tasks p
            WHERE p.branch_name = tasks.branch_name
              AND p.mode = 'new'
            ORDER BY p.created_at ASC
            LIMIT 1
        )
        WHERE mode = 'fix-review' AND parent_task_id IS NULL
        """
    )
    conn.commit()

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_entries (
            name TEXT PRIMARY KEY,
            content TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT,
            mode TEXT NOT NULL DEFAULT 'all'
        )
        """
    )

    # Migration: add mode column for existing databases
    try:
        conn.execute("ALTER TABLE knowledge_entries ADD COLUMN mode TEXT NOT NULL DEFAULT 'all'")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # column already exists

    conn.commit()

    # Seed default prompts if table is empty
    row = conn.execute("SELECT COUNT(*) FROM prompt_templates").fetchone()
    if row[0] == 0:
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO prompt_templates (name, template, updated_at) VALUES (?, ?, ?)",
            ("system", _DEFAULT_SYSTEM_PROMPT, now),
        )
        conn.execute(
            "INSERT INTO prompt_templates (name, template, updated_at) VALUES (?, ?, ?)",
            ("fix_review", _DEFAULT_FIX_REVIEW_PROMPT, now),
        )
        conn.commit()

    # Migration: replace placeholder prompts from older versions with real defaults
    for prompt_name, default_template in [("system", _DEFAULT_SYSTEM_PROMPT), ("fix_review", _DEFAULT_FIX_REVIEW_PROMPT)]:
        row = conn.execute(
            "SELECT template FROM prompt_templates WHERE name = ?", (prompt_name,)
        ).fetchone()
        if row and row["template"].strip().startswith("<!-- Edit"):
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE prompt_templates SET template = ?, updated_at = ? WHERE name = ?",
                (default_template, now, prompt_name),
            )
            conn.commit()

    # Seed validation_retry prompt if it doesn't exist (migration-safe)
    row = conn.execute(
        "SELECT COUNT(*) FROM prompt_templates WHERE name = 'validation_retry'"
    ).fetchone()
    if row[0] == 0:
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO prompt_templates (name, template, updated_at) VALUES (?, ?, ?)",
            ("validation_retry", _DEFAULT_VALIDATION_RETRY_PROMPT, now),
        )
        conn.commit()

    # Seed ui_test prompt if it doesn't exist (migration-safe)
    row = conn.execute(
        "SELECT COUNT(*) FROM prompt_templates WHERE name = 'ui_test'"
    ).fetchone()
    if row[0] == 0:
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO prompt_templates (name, template, updated_at) VALUES (?, ?, ?)",
            ("ui_test", _DEFAULT_UI_TEST_PROMPT, now),
        )
        conn.commit()

    # Seed default knowledge entries if table is empty
    row = conn.execute("SELECT COUNT(*) FROM knowledge_entries").fetchone()
    if row[0] == 0:
        now = datetime.now(timezone.utc).isoformat()
        _seed_knowledge = [
            (
                "Project Overview",
                "Describe your project's tech stack, repo structure, and key modules here.\n\n"
                "Example:\n"
                "- **Language**: Python 3.12 / Java 21 / TypeScript\n"
                "- **Build system**: pip + pyproject.toml / Maven / npm\n"
                "- **Key modules**: List your packages or modules\n"
                "- **Repo structure**: Describe where source, tests, configs live",
            ),
            (
                "Coding Conventions",
                "Describe project-specific conventions beyond standard style guides here.\n\n"
                "Example:\n"
                "- Import ordering rules\n"
                "- Logging framework and patterns\n"
                "- Exception handling conventions\n"
                "- Dependency injection or configuration patterns",
            ),
            (
                "Testing Patterns",
                "Describe testing frameworks, patterns, and test directory structure here.\n\n"
                "Example:\n"
                "- **Framework**: pytest / JUnit 5 / Jest\n"
                "- **Test location**: `tests/` or `src/test/`\n"
                "- **Running tests**: `/scripts/test.sh` (auto-detects project type)\n"
                "- **Base test classes**: Describe any common test base classes or utilities\n"
                "- **Fixtures**: Describe how test data/fixtures are managed",
            ),
        ]
        for name, content in _seed_knowledge:
            conn.execute(
                "INSERT INTO knowledge_entries (name, content, enabled, updated_at) VALUES (?, ?, 1, ?)",
                (name, content, now),
            )
        conn.commit()


# --- Prompt templates ---

def get_prompt(name: str) -> str | None:
    """Return the template string for a given prompt name, or None."""
    conn = _get_conn()
    row = conn.execute(
        "SELECT template FROM prompt_templates WHERE name = ?", (name,)
    ).fetchone()
    return row["template"] if row else None


def update_prompt(name: str, template: str) -> None:
    """Upsert a prompt template."""
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO prompt_templates (name, template, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET template = excluded.template, updated_at = excluded.updated_at
        """,
        (name, template, now),
    )
    conn.commit()


def list_prompts() -> list[dict]:
    """Return all prompt names, templates, and updated_at."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT name, template, updated_at FROM prompt_templates ORDER BY name"
    ).fetchall()
    return [dict(row) for row in rows]


# --- Knowledge entries ---

def list_knowledge() -> list[dict]:
    """Return all knowledge entries."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT name, content, enabled, updated_at, mode FROM knowledge_entries ORDER BY name"
    ).fetchall()
    return [dict(row) for row in rows]


def get_knowledge(name: str) -> dict | None:
    """Return a single knowledge entry by name, or None."""
    conn = _get_conn()
    row = conn.execute(
        "SELECT name, content, enabled, updated_at, mode FROM knowledge_entries WHERE name = ?",
        (name,),
    ).fetchone()
    return dict(row) if row else None


def create_knowledge(name: str, content: str, mode: str = "all") -> None:
    """Insert a new knowledge entry."""
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO knowledge_entries (name, content, enabled, updated_at, mode) VALUES (?, ?, 1, ?, ?)",
        (name, content, now, mode),
    )
    conn.commit()


def update_knowledge(name: str, content: str, enabled: bool, mode: str = "all") -> None:
    """Upsert a knowledge entry."""
    conn = _get_conn()
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO knowledge_entries (name, content, enabled, updated_at, mode)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET content = excluded.content, enabled = excluded.enabled, updated_at = excluded.updated_at, mode = excluded.mode
        """,
        (name, content, int(enabled), now, mode),
    )
    conn.commit()


def delete_knowledge(name: str) -> None:
    """Delete a knowledge entry."""
    conn = _get_conn()
    conn.execute("DELETE FROM knowledge_entries WHERE name = ?", (name,))
    conn.commit()


def get_all_enabled_knowledge(mode: str = "coding") -> str:
    """Concatenate all enabled knowledge entries matching the given mode.

    Entries with mode='all' are always included. Entries with a specific mode
    (e.g. 'coding', 'ui-test') are only included when that mode is requested.
    """
    conn = _get_conn()
    rows = conn.execute(
        "SELECT name, content FROM knowledge_entries WHERE enabled = 1 AND (mode = 'all' OR mode = ?) ORDER BY name",
        (mode,),
    ).fetchall()
    if not rows:
        return ""
    parts = []
    for row in rows:
        parts.append(f"### {row['name']}\n{row['content']}")
    return "\n\n".join(parts)


# --- Tasks ---

def save_task(task_dict: dict) -> None:
    """Insert or update a task."""
    conn = _get_conn()
    conn.execute(
        """
        INSERT INTO tasks (task_id, description, branch_name, base_branch, mode, pr_number,
                           status, container_id, pr_url, error, created_at, started_at,
                           completed_at, log_file, prompt_sent, parent_task_id, dismissed,
                           target_url, test_source, test_cases_json)
        VALUES (:task_id, :description, :branch_name, :base_branch, :mode, :pr_number,
                :status, :container_id, :pr_url, :error, :created_at, :started_at,
                :completed_at, :log_file, :prompt_sent, :parent_task_id, :dismissed,
                :target_url, :test_source, :test_cases_json)
        ON CONFLICT(task_id) DO UPDATE SET
            status = excluded.status,
            container_id = excluded.container_id,
            pr_url = excluded.pr_url,
            error = excluded.error,
            started_at = excluded.started_at,
            completed_at = excluded.completed_at,
            log_file = excluded.log_file,
            prompt_sent = COALESCE(excluded.prompt_sent, tasks.prompt_sent),
            parent_task_id = excluded.parent_task_id,
            dismissed = excluded.dismissed
        """,
        task_dict,
    )
    conn.commit()


def set_task_dismissed(task_id: str, dismissed: bool) -> None:
    """Set the dismissed flag on a task."""
    conn = _get_conn()
    conn.execute(
        "UPDATE tasks SET dismissed = ? WHERE task_id = ?",
        (int(dismissed), task_id),
    )
    conn.commit()


def load_task_dict(task_id: str) -> Optional[dict]:
    """Load a single task by ID."""
    conn = _get_conn()
    row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
    return dict(row) if row else None


def load_all_task_dicts() -> list[dict]:
    """Load all tasks, ordered by creation time descending."""
    conn = _get_conn()
    rows = conn.execute("SELECT * FROM tasks ORDER BY created_at DESC").fetchall()
    return [dict(row) for row in rows]


def get_task_prompt(task_id: str) -> Optional[str]:
    """Get the prompt that was sent for a specific task."""
    conn = _get_conn()
    row = conn.execute("SELECT prompt_sent FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
    return row["prompt_sent"] if row else None


# Initialize DB on module import
init_db()
