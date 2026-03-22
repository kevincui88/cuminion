"""Minion lifecycle management - spinning up Docker containers with AI coding agents."""

import json
import subprocess
import time
import uuid
from dataclasses import dataclass, field, fields, asdict
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

from . import config, db
from .providers import get_provider


class MinionStatus(str, Enum):
    PENDING = "pending"
    STARTING = "starting"
    CLONING = "cloning"
    CODING = "coding"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class MinionTask:
    task_id: str
    description: str
    branch_name: str
    base_branch: str = config.DEFAULT_BASE_BRANCH
    mode: str = "new"  # "new" or "fix-review"
    pr_number: Optional[int] = None
    status: MinionStatus = MinionStatus.PENDING
    container_id: Optional[str] = None
    pr_url: Optional[str] = None
    error: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    log_file: Optional[str] = None
    prompt_sent: Optional[str] = None
    parent_task_id: Optional[str] = None
    dismissed: bool = False
    target_url: Optional[str] = None
    test_source: Optional[str] = None
    test_cases_json: Optional[str] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        # Store as int for SQLite compatibility (0/1)
        d["dismissed"] = int(bool(self.dismissed))
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "MinionTask":
        d = dict(d)
        d["status"] = MinionStatus(d["status"])
        d["dismissed"] = bool(d.get("dismissed") or 0)
        valid = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in valid})


def _get_docker_socket_gid() -> str:
    """Get the GID of /var/run/docker.sock for --group-add."""
    import os
    try:
        return str(os.stat("/var/run/docker.sock").st_gid)
    except OSError:
        return "0"


def _generate_branch_slug(description: str) -> str:
    """Use the configured AI provider to generate a concise, meaningful branch name slug."""
    provider = get_provider()
    return provider.generate_branch_slug(description)


def create_task(description: str, base_branch: str = config.DEFAULT_BASE_BRANCH) -> MinionTask:
    """Create a new minion task."""
    task_id = uuid.uuid4().hex[:8]
    slug = _generate_branch_slug(description)
    branch_name = f"{config.BRANCH_PREFIX}/{task_id}-{slug}"

    task = MinionTask(
        task_id=task_id,
        description=description,
        branch_name=branch_name,
        base_branch=base_branch,
    )

    config.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)

    task.log_file = str(config.LOGS_DIR / f"{task_id}.log")
    _save_task(task)

    return task


def create_fix_review_task(pr_identifier, instructions: str = "") -> MinionTask:
    """Create a task to fix review comments on an existing PR.

    Args:
        pr_identifier: PR number (int or str of digits) or branch name (str).
        instructions: Additional user instructions to include in the prompt.
    """
    pr_identifier = str(pr_identifier).strip()

    # gh pr view accepts both PR numbers and branch names
    try:
        result = subprocess.run(
            ["gh", "pr", "view", pr_identifier,
             "--repo", f"{config.GITHUB_ORG}/{config.GITHUB_REPO}",
             "--json", "number,headRefName,baseRefName,title,url"],
            capture_output=True, text=True, timeout=15,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Failed to fetch PR '{pr_identifier}': {result.stderr}")

        pr_info = json.loads(result.stdout)
    except RuntimeError:
        raise
    except Exception as e:
        raise RuntimeError(f"Cannot fetch PR '{pr_identifier}': {e}")

    task_id = uuid.uuid4().hex[:8]
    pr_number = pr_info["number"]
    branch_name = pr_info["headRefName"]
    base_branch = pr_info["baseRefName"]
    pr_title = pr_info.get("title", "")
    pr_url = pr_info.get("url", "")

    desc = f"Fix review comments on PR #{pr_number}: {pr_title}"
    if instructions:
        desc += f" | Instructions: {instructions}"

    # Find the original parent task that created this branch
    parent_id = _find_parent_task_id(branch_name)

    task = MinionTask(
        task_id=task_id,
        description=desc,
        branch_name=branch_name,
        base_branch=base_branch,
        mode="fix-review",
        pr_number=pr_number,
        pr_url=pr_url,
        parent_task_id=parent_id,
    )

    config.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)

    task.log_file = str(config.LOGS_DIR / f"{task_id}.log")
    _save_task(task)

    return task


def create_ui_test_task(
    description: str,
    test_cases: list[dict],
    target_url: str = "",
    test_source: str = "natural_language",
    auth_token: str = "",
) -> MinionTask:
    """Create a UI test task.

    Args:
        description: Natural language description of the test scenario.
        test_cases: List of test case dicts with 'title' and 'description' keys.
        target_url: URL to test against (defaults to config.UI_TEST_TARGET_URL).
        test_source: Origin of test cases — 'natural_language', 'testrail_csv', 'testrail_json'.
        auth_token: Pre-authenticated session cookie/token.
    """
    task_id = uuid.uuid4().hex[:8]
    target = target_url or config.UI_TEST_TARGET_URL

    task = MinionTask(
        task_id=task_id,
        description=description,
        branch_name=f"ui-test/{task_id}",
        base_branch="N/A",
        mode="ui-test",
        target_url=target,
        test_source=test_source,
        test_cases_json=json.dumps(test_cases),
    )

    config.TASKS_DIR.mkdir(parents=True, exist_ok=True)
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    config.UI_TEST_SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

    task.log_file = str(config.LOGS_DIR / f"{task_id}.log")
    _save_task(task)

    return task


def launch_minion(task: MinionTask, instructions: str = "") -> MinionTask:
    """Launch a Docker container for this task and start the AI coding session.

    Args:
        task: The MinionTask to launch.
        instructions: Additional user instructions (used for fix-review mode).
    """
    task.status = MinionStatus.STARTING
    task.started_at = datetime.now().isoformat()
    task.log_file = str(config.LOGS_DIR / f"{task.task_id}.log")
    _save_task(task)

    container_name = f"{config.CONTAINER_PREFIX}-{task.task_id}"

    # Build the full prompt based on mode
    if task.mode == "ui-test":
        prompt = build_ui_test_prompt(task)
    elif task.mode == "fix-review" and task.pr_number:
        prompt = build_fix_review_prompt(task.pr_number, task.branch_name, task.base_branch, instructions=instructions)
    else:
        prompt = build_system_prompt(task.description, task.branch_name, task.base_branch)
    task.prompt_sent = prompt
    prompt_file = config.TASKS_DIR / f"{task.task_id}.prompt"
    prompt_file.write_text(prompt)

    if task.mode == "ui-test":
        # --- UI test mode: headless browser via Playwright MCP ---

        # Write MCP config JSON for Playwright
        # Use node directly instead of npx to avoid npx resolution/download prompts
        # that can hang silently in non-interactive containers.
        mcp_config = {
            "mcpServers": {
                "playwright": {
                    "command": "node",
                    "args": ["/usr/local/lib/node_modules/@playwright/mcp/cli.js", "--headless"],
                }
            }
        }
        mcp_config_file = config.TASKS_DIR / f"{task.task_id}.mcp.json"
        mcp_config_file.write_text(json.dumps(mcp_config, indent=2))

        screenshots_dir = str(config.UI_TEST_SCREENSHOTS_DIR.resolve())

        docker_cmd = [
            "docker", "run",
            "-dt",  # detached with pseudo-TTY (forces Node.js unbuffered output)
            "--name", container_name,
            "--shm-size", "2g",  # Chromium needs shared memory
            # Mount prompt (read-only)
            "-v", f"{str(prompt_file.resolve())}:/tmp/minion_prompt.txt:ro",
            # Mount MCP config (read-only)
            "-v", f"{str(mcp_config_file.resolve())}:/home/cuminion/.claude.json:ro",
            # Mount screenshots directory
            "-v", f"{screenshots_dir}:/workspace/screenshots",
            # AI provider environment variables
            *[arg for k, v in get_provider().get_docker_env_vars().items() for arg in ("-e", f"{k}={v}")],
            "-e", f"TASK_ID={task.task_id}",
            "-e", f"MINION_MODE=ui-test",
            "-e", f"UI_TEST_TARGET_URL={task.target_url or config.UI_TEST_TARGET_URL}",
            "-e", f"UI_TEST_AUTH_TOKEN={config.UI_TEST_AUTH_TOKEN}",
            "-e", f"UI_TEST_CASES={task.test_cases_json or '[]'}",
            # Prevent npm/npx interactive prompts inside the container
            "-e", "CI=true",
            "-e", "npm_config_yes=true",
            # Resource limits
            "--memory", "8g",
            "--cpus", "2",
            # Image + script
            f"{config.DOCKER_IMAGE_NAME}:{config.DOCKER_IMAGE_TAG}",
            "/bin/bash", "/scripts/run_ui_test.sh",
        ]
    else:
        # --- Coding mode (new / fix-review) ---

        # Write validation retry prompt template for post-exit validation loop
        retry_template = db.get_prompt("validation_retry") or ""
        retry_prompt_file = config.TASKS_DIR / f"{task.task_id}.retry_prompt"
        retry_prompt_file.write_text(retry_template)

        # Docker run command — run the script directly as the container's main process.
        # This way all stdout/stderr goes to `docker logs` naturally.
        docker_cmd = [
            "docker", "run",
            "-dt",  # detached with pseudo-TTY (forces Node.js unbuffered output)
            "--name", container_name,
            # Mount SSH keys (read-only)
            "-v", f"{config.SSH_KEY_PATH}:/home/cuminion/.ssh:ro",
            # Mount the prompt file (read-only)
            "-v", f"{str(prompt_file.resolve())}:/tmp/minion_prompt.txt:ro",
            # Mount the validation retry prompt template (read-only)
            "-v", f"{str(retry_prompt_file.resolve())}:/tmp/validation_retry_prompt.txt:ro",
            # AI provider environment variables
            *[arg for k, v in get_provider().get_docker_env_vars().items() for arg in ("-e", f"{k}={v}")],
            "-e", f"GITHUB_TOKEN={config.GITHUB_TOKEN}",
            "-e", f"TASK_ID={task.task_id}",
            "-e", f"BRANCH_NAME={task.branch_name}",
            "-e", f"BASE_BRANCH={task.base_branch}",
            "-e", f"REPO_URL={config.REPO_SSH_URL}",
            "-e", f"MINION_MODE={task.mode}",
            "-e", f"MAX_VALIDATION_RETRIES={config.MAX_VALIDATION_RETRIES}",
            # JVM builds need memory headroom (harmless for non-Java projects)
            "-e", "MAVEN_OPTS=-Xmx4g -Xms1g",
            "-e", "GRADLE_OPTS=-Xmx4g -Xms1g",
            # Resource limits
            "--memory", "16g",
            "--cpus", "4",
        ]

        if config.DEVCLUSTER_NETWORK:
            docker_cmd.extend(["--network", config.DEVCLUSTER_NETWORK])
            devcluster_host = config.DEVCLUSTER_HOST
            docker_cmd.extend([
                "-e", f"DEVCLUSTER_HOST={devcluster_host}",
                "-e", "JAVA_TOOL_OPTIONS=-Dsonar.projectKey=minion",
                "-e", "MAVEN_OPTS=-Xmx4g -Xms1g -Dpostgres.testcontainer.disabled=true",
                "-e", "SPRING_DATA_CASSANDRA_CONTACT_POINTS=cassandra",
                "-e", "SPRING_DATA_CASSANDRA_PORT=9042",
                "-e", "TEMPORAL_SERVICE_ADDRESS=temporal:7233",
                "-e", "AWS_ENDPOINT_URL=http://localstack:4566",
            ])
        else:
            docker_cmd.extend([
                "-v", "/var/run/docker.sock:/var/run/docker.sock",
                "--group-add", _get_docker_socket_gid(),
                "-e", "TESTCONTAINERS_HOST_OVERRIDE=host.docker.internal",
            ])

        # The image — override CMD to run the script as PID 1
        docker_cmd.extend([
            f"{config.DOCKER_IMAGE_NAME}:{config.DOCKER_IMAGE_TAG}",
            "/bin/bash", "/scripts/run_minion.sh",
        ])

    try:
        result = subprocess.run(
            docker_cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )

        if result.returncode != 0:
            task.status = MinionStatus.FAILED
            task.error = f"Docker launch failed: {result.stderr}"
            _save_task(task)
            return task

        task.container_id = result.stdout.strip()[:12]

        # Connect to additional dev cluster networks (e.g. temporal-network)
        # docker run only accepts one --network, so we connect extras post-launch.
        if config.DEVCLUSTER_EXTRA_NETWORKS:
            for net in config.DEVCLUSTER_EXTRA_NETWORKS.split(","):
                net = net.strip()
                if net:
                    subprocess.run(
                        ["docker", "network", "connect", net, container_name],
                        capture_output=True, text=True, timeout=10,
                    )

        task.status = MinionStatus.CODING
        _save_task(task)

    except subprocess.TimeoutExpired:
        task.status = MinionStatus.FAILED
        task.error = "Timeout launching container"
        _save_task(task)
    except Exception as e:
        task.status = MinionStatus.FAILED
        task.error = str(e)
        _save_task(task)

    return task


def check_minion_status(task: MinionTask) -> MinionTask:
    """Check if a minion container is still running and update status."""
    if not task.container_id:
        return task

    container_name = f"{config.CONTAINER_PREFIX}-{task.task_id}"

    try:
        # Check if container is still running
        result = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Status}}", container_name],
            capture_output=True,
            text=True,
            timeout=10,
        )

        container_status = result.stdout.strip()

        if container_status == "exited":
            # Check exit code
            exit_code_result = subprocess.run(
                ["docker", "inspect", "-f", "{{.State.ExitCode}}", container_name],
                capture_output=True,
                text=True,
                timeout=10,
            )
            exit_code = exit_code_result.stdout.strip()

            # Grab the logs
            _capture_logs(container_name, task)

            if exit_code == "0":
                task.status = MinionStatus.COMPLETED
                task.completed_at = datetime.now().isoformat()
                # Try to extract PR URL from logs (don't overwrite if already set)
                extracted_url = _extract_pr_url(task)
                if extracted_url:
                    task.pr_url = extracted_url
            else:
                task.status = MinionStatus.FAILED
                task.error = f"Container exited with code {exit_code}"
                task.completed_at = datetime.now().isoformat()

        elif container_status == "running":
            # Still running, capture latest logs
            _capture_logs(container_name, task)

    except subprocess.TimeoutExpired:
        pass
    except Exception as e:
        task.error = f"Status check failed: {e}"

    _save_task(task)
    return task


def get_minion_logs(task: MinionTask, tail: int = 50) -> str:
    """Get recent logs from a minion container."""
    container_name = f"{config.CONTAINER_PREFIX}-{task.task_id}"

    try:
        # Script runs as PID 1, so docker logs captures everything
        result = subprocess.run(
            ["docker", "logs", "--tail", str(tail), container_name],
            capture_output=True,
            text=True,
            timeout=10,
        )
        output = result.stdout + result.stderr
        if output.strip():
            return output
    except Exception:
        pass

    # Fall back to captured log file on host
    if task.log_file and Path(task.log_file).exists():
        lines = Path(task.log_file).read_text().splitlines()
        return "\n".join(lines[-tail:])
    return "(no logs available)"


def stop_minion(task: MinionTask) -> MinionTask:
    """Stop a running minion container."""
    container_name = f"{config.CONTAINER_PREFIX}-{task.task_id}"

    try:
        subprocess.run(
            ["docker", "stop", container_name],
            capture_output=True,
            text=True,
            timeout=30,
        )
        _capture_logs(container_name, task)
        task.status = MinionStatus.FAILED
        task.error = "Manually stopped"
        task.completed_at = datetime.now().isoformat()
    except Exception as e:
        task.error = f"Failed to stop: {e}"

    _save_task(task)
    return task


def cleanup_minion(task: MinionTask) -> None:
    """Remove the Docker container for a completed/failed task."""
    container_name = f"{config.CONTAINER_PREFIX}-{task.task_id}"

    try:
        subprocess.run(
            ["docker", "rm", "-f", container_name],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception:
        pass


def load_all_tasks() -> list[MinionTask]:
    """Load all tasks from the database."""
    rows = db.load_all_task_dicts()
    tasks = []
    for d in rows:
        try:
            tasks.append(MinionTask.from_dict(d))
        except Exception:
            continue
    return tasks


def load_task(task_id: str) -> Optional[MinionTask]:
    """Load a single task by ID."""
    d = db.load_task_dict(task_id)
    if not d:
        return None
    try:
        return MinionTask.from_dict(d)
    except Exception:
        return None


# --- Internal helpers ---

def _find_parent_task_id(branch_name: str) -> Optional[str]:
    """Find the original 'new' mode task that created this branch."""
    rows = db.load_all_task_dicts()
    for row in rows:
        if row.get("branch_name") == branch_name and row.get("mode") == "new":
            return row["task_id"]
    return None


def _save_task(task: MinionTask) -> None:
    """Persist task state to SQLite."""
    db.save_task(task.to_dict())


def _capture_logs(container_name: str, task: MinionTask) -> None:
    """Capture container logs to disk via docker logs."""
    try:
        result = subprocess.run(
            ["docker", "logs", container_name],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if task.log_file:
            Path(task.log_file).parent.mkdir(parents=True, exist_ok=True)
            Path(task.log_file).write_text(result.stdout + result.stderr)
    except Exception:
        pass


def _extract_pr_url(task: MinionTask) -> Optional[str]:
    """Try to extract the PR URL from task logs."""
    if not task.log_file:
        return None
    log_path = Path(task.log_file)
    if not log_path.exists():
        return None

    content = log_path.read_text()
    # Look for GitHub PR URL pattern
    import re
    match = re.search(
        rf"https://github\.com/{re.escape(config.GITHUB_ORG)}/{re.escape(config.GITHUB_REPO)}/pull/\d+",
        content,
    )
    if match:
        return match.group(0)
    return None


# --- Prompt building ---

def _get_knowledge_section(mode: str = "coding") -> str:
    """Return the KB section to append to prompts, or empty string if no entries."""
    kb_text = db.get_all_enabled_knowledge(mode=mode)
    if not kb_text:
        return ""
    return f"\n\n## Project-Specific Knowledge Base\n\n{kb_text}\n"


def _get_devcluster_section() -> str:
    """Return dev cluster guidance if configured, or empty string."""
    if not config.DEVCLUSTER_NETWORK:
        return ""
    return """

## LOCAL DEV CLUSTER — TEST INFRASTRUCTURE (IMPORTANT)

This container is connected to a local dev cluster with all services already running.
**TestContainers CANNOT create containers from inside this container** (no Docker-in-Docker).

**What works:**
- Tests that connect to external services via forwarded ports
- Pure unit tests with mocks — always work

**What does NOT work:**
- Tests that try to create Docker containers (TestContainers) — these will fail. **Skip these tests.**
- Any test using `@Testcontainers` + `@Container` annotations.

**When running tests, if a test fails with Docker/TestContainers errors:**
1. Check if it uses TestContainers or requires Docker.
2. If so, skip that test class — it requires Docker which is not available.
3. Focus on running tests that use the dev cluster services or pure unit tests.
4. In the PR description, note which tests were skipped and why.
"""


def build_system_prompt(task_description: str, branch_name: str, base_branch: str) -> str:
    """Build the full system prompt for a coding minion."""
    template = db.get_prompt("system")
    if not template:
        raise RuntimeError("No 'system' prompt found in database. Check the Prompts page in the UI.")
    prompt = template.format(
        task_description=task_description,
        branch_name=branch_name,
        base_branch=base_branch,
        min_dev_cycles=config.MIN_DEV_JUDGE_CYCLES,
    )
    # Inject dev cluster info and KB section before the final "## BEGIN" line
    begin_marker = "\n## BEGIN"
    for section in [_get_devcluster_section(), _get_knowledge_section()]:
        if section and begin_marker in prompt:
            prompt = prompt.replace(begin_marker, section + begin_marker, 1)
        elif section:
            prompt += section
    return prompt


def build_fix_review_prompt(pr_number: int, branch_name: str, base_branch: str, instructions: str = "") -> str:
    """Build the prompt for fixing PR review comments on an existing branch."""
    template = db.get_prompt("fix_review")
    if not template:
        raise RuntimeError("No 'fix_review' prompt found in database. Check the Prompts page in the UI.")
    prompt = template.format(
        pr_number=pr_number,
        branch_name=branch_name,
        base_branch=base_branch,
    )

    # Inject sections before the BEGIN marker: instructions, dev cluster, KB
    begin_marker = "\n## BEGIN"
    if instructions:
        instructions_section = f"\n\n## ADDITIONAL INSTRUCTIONS FROM THE USER (MANDATORY)\nYou MUST follow these instructions in addition to fixing review comments:\n{instructions}\n"
        if begin_marker in prompt:
            prompt = prompt.replace(begin_marker, instructions_section + begin_marker, 1)
        else:
            prompt += instructions_section

    for section in [_get_devcluster_section(), _get_knowledge_section()]:
        if section and begin_marker in prompt:
            prompt = prompt.replace(begin_marker, section + begin_marker, 1)
        elif section:
            prompt += section
    return prompt


def build_ui_test_prompt(task: "MinionTask") -> str:
    """Build the prompt for a UI test minion."""
    template = db.get_prompt("ui_test")
    if not template:
        raise RuntimeError("No 'ui_test' prompt found in database. Check the Prompts page in the UI.")

    target_url = task.target_url or config.UI_TEST_TARGET_URL

    # Format test cases as readable text
    test_cases_list = json.loads(task.test_cases_json) if task.test_cases_json else []
    if test_cases_list:
        test_cases_text = "\n".join(
            f"### Test Case {i+1}: {tc.get('title', 'Untitled')}\n{tc.get('description', '')}\n"
            for i, tc in enumerate(test_cases_list)
        )
    else:
        test_cases_text = f"### Test Case 1: {task.description}\n{task.description}\n"

    # Auth instructions
    auth_token = config.UI_TEST_AUTH_TOKEN
    if auth_token:
        auth_instructions = (
            "## AUTHENTICATION\n\n"
            "Before navigating to the target URL, inject the following session cookies using "
            "`browser_console_execute`:\n\n"
            f"```\ndocument.cookie = \"{auth_token}\";\n```\n\n"
            "Do this before each test case to ensure authenticated access.\n"
        )
    else:
        auth_instructions = (
            "## AUTHENTICATION\n\n"
            "No auth token was provided. If the application requires login, "
            "attempt to interact with the login page as displayed.\n"
        )

    prompt = template.format(
        target_url=target_url,
        test_cases=test_cases_text,
        auth_instructions=auth_instructions,
    )

    # Append knowledge base (ui-test mode only)
    kb_section = _get_knowledge_section(mode="ui-test")
    if kb_section:
        prompt += kb_section

    return prompt
