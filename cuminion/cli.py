"""CLI interface for Cuminion."""

import argparse
import sys

from . import config
from .providers import get_provider
from .minion import (
    MinionStatus,
    cleanup_minion,
    create_fix_review_task,
    create_task,
    create_ui_test_task,
    launch_minion,
    load_all_tasks,
    load_task,
    check_minion_status,
    get_minion_logs,
    stop_minion,
)
from .monitor import print_task_detail, print_task_table, watch_tasks


def _validate_provider() -> None:
    """Validate that the selected AI provider is properly configured."""
    provider = get_provider()
    errors = provider.validate_config()
    for error in errors:
        print(f"Error: {error}")
    if errors:
        sys.exit(1)


def cmd_run(args: argparse.Namespace) -> None:
    """Run a new coding task."""
    _validate_provider()
    if not config.GITHUB_TOKEN:
        print("Error: GITHUB_TOKEN environment variable is required.")
        sys.exit(1)

    description = " ".join(args.task)
    if not description:
        print("Error: Please provide a task description.")
        sys.exit(1)

    base = args.base or config.DEFAULT_BASE_BRANCH

    print(f"Creating task: {description}")
    task = create_task(description, base_branch=base)
    print(f"  Task ID:  {task.task_id}")
    print(f"  Branch:   {task.branch_name}")

    # Build the Docker image if needed
    _ensure_image()

    print(f"  Launching container...")
    task = launch_minion(task)

    if task.status == MinionStatus.FAILED:
        print(f"  FAILED: {task.error}")
        sys.exit(1)

    print(f"  Container: {task.container_id}")
    print(f"  Status:    {task.status.value}")
    print()
    print(f"Monitor with: cuminion status {task.task_id}")
    print(f"Watch logs:   cuminion logs {task.task_id}")
    print(f"Watch all:    cuminion watch")


def cmd_batch(args: argparse.Namespace) -> None:
    """Run multiple tasks from a file (one task per line)."""
    _validate_provider()
    if not config.GITHUB_TOKEN:
        print("Error: GITHUB_TOKEN environment variable is required.")
        sys.exit(1)

    import json
    from pathlib import Path

    task_file = Path(args.file)
    if not task_file.exists():
        print(f"Error: File not found: {args.file}")
        sys.exit(1)

    base = args.base or config.DEFAULT_BASE_BRANCH

    # Support both plain text (one task per line) and JSON array
    content = task_file.read_text().strip()
    if content.startswith("["):
        descriptions = json.loads(content)
    else:
        descriptions = [line.strip() for line in content.splitlines() if line.strip() and not line.startswith("#")]

    if not descriptions:
        print("Error: No tasks found in file.")
        sys.exit(1)

    _ensure_image()

    print(f"Launching {len(descriptions)} tasks...")
    print()

    tasks = []
    for desc in descriptions:
        task = create_task(desc, base_branch=base)
        task = launch_minion(task)
        tasks.append(task)

        status_marker = "OK" if task.status != MinionStatus.FAILED else "FAILED"
        print(f"  [{status_marker}] {task.task_id}: {desc[:60]}")

    print()
    print(f"Monitor all: cuminion watch")


def cmd_fix(args: argparse.Namespace) -> None:
    """Fix review comments on an existing PR."""
    _validate_provider()
    if not config.GITHUB_TOKEN:
        print("Error: GITHUB_TOKEN environment variable is required.")
        sys.exit(1)

    pr_identifier = args.pr_identifier
    instructions = args.instructions or ""

    print(f"Fetching PR '{pr_identifier}' info...")
    try:
        task = create_fix_review_task(pr_identifier, instructions=instructions)
    except RuntimeError as e:
        print(f"Error: {e}")
        sys.exit(1)

    print(f"  Task ID:  {task.task_id}")
    print(f"  Branch:   {task.branch_name}")
    print(f"  PR:       {task.pr_url}")
    print(f"  Mode:     fix-review")

    _ensure_image()

    print(f"  Launching container...")
    task = launch_minion(task, instructions=instructions)

    if task.status == MinionStatus.FAILED:
        print(f"  FAILED: {task.error}")
        sys.exit(1)

    print(f"  Container: {task.container_id}")
    print(f"  Status:    {task.status.value}")
    print()
    print(f"Monitor with: cuminion status {task.task_id}")
    print(f"Watch logs:   cuminion logs {task.task_id}")
    print(f"Watch all:    cuminion watch")


def cmd_ui_test(args: argparse.Namespace) -> None:
    """Launch a UI test."""
    _validate_provider()

    description = " ".join(args.scenario)
    if not description and not args.file:
        print("Error: Please provide a test scenario description or --file.")
        sys.exit(1)

    target_url = args.url or config.UI_TEST_TARGET_URL
    auth_token = args.auth_token or ""

    # Build test cases from file or description
    test_cases = []
    test_source = "natural_language"

    if args.file:
        import json
        from pathlib import Path

        file_path = Path(args.file)
        if not file_path.exists():
            print(f"Error: File not found: {args.file}")
            sys.exit(1)

        content = file_path.read_text().strip()
        if file_path.suffix == ".json":
            test_source = "testrail_json"
            test_cases = json.loads(content)
        elif file_path.suffix == ".csv":
            test_source = "testrail_csv"
            import csv
            import io
            reader = csv.DictReader(io.StringIO(content))
            for row in reader:
                test_cases.append({
                    "title": row.get("Title", row.get("title", "")),
                    "description": row.get("Steps", row.get("steps", row.get("Description", ""))),
                })
        else:
            # Plain text — one test case per line
            for line in content.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    test_cases.append({"title": line[:80], "description": line})

        if not description:
            description = f"UI test from {file_path.name} ({len(test_cases)} cases)"

    if not test_cases:
        test_cases = [{"title": description[:80], "description": description}]

    print(f"Creating UI test: {description}")
    print(f"  Target URL: {target_url}")
    print(f"  Test cases: {len(test_cases)}")

    # Temporarily set auth token if provided
    if auth_token:
        config.UI_TEST_AUTH_TOKEN = auth_token

    task = create_ui_test_task(
        description=description,
        test_cases=test_cases,
        target_url=target_url,
        test_source=test_source,
    )
    print(f"  Task ID:  {task.task_id}")

    _ensure_image()

    print(f"  Launching UI test...")
    task = launch_minion(task)

    if task.status == MinionStatus.FAILED:
        print(f"  FAILED: {task.error}")
        sys.exit(1)

    print(f"  Container: {task.container_id}")
    print(f"  Status:    {task.status.value}")
    print()
    print(f"Monitor with: cuminion status {task.task_id}")
    print(f"Watch logs:   cuminion logs {task.task_id}")
    print(f"Watch all:    cuminion watch")


def cmd_status(args: argparse.Namespace) -> None:
    """Show status of a task or all tasks."""
    if args.task_id:
        task = load_task(args.task_id)
        if not task:
            print(f"Task not found: {args.task_id}")
            sys.exit(1)
        task = check_minion_status(task)
        print_task_detail(task)
    else:
        tasks = load_all_tasks()
        # Refresh active tasks
        for task in tasks:
            if task.status in (MinionStatus.STARTING, MinionStatus.CLONING, MinionStatus.CODING):
                check_minion_status(task)
        tasks = load_all_tasks()
        print_task_table(tasks)


def cmd_logs(args: argparse.Namespace) -> None:
    """Show logs for a task."""
    task = load_task(args.task_id)
    if not task:
        print(f"Task not found: {args.task_id}")
        sys.exit(1)

    tail = args.tail or 100
    logs = get_minion_logs(task, tail=tail)
    print(logs)


def cmd_watch(args: argparse.Namespace) -> None:
    """Watch all tasks in real-time."""
    interval = args.interval or 5
    watch_tasks(interval=interval)


def cmd_stop(args: argparse.Namespace) -> None:
    """Stop a running task."""
    task = load_task(args.task_id)
    if not task:
        print(f"Task not found: {args.task_id}")
        sys.exit(1)

    print(f"Stopping {task.task_id}...")
    task = stop_minion(task)
    print(f"Status: {task.status.value}")


def cmd_cleanup(args: argparse.Namespace) -> None:
    """Clean up completed/failed containers."""
    tasks = load_all_tasks()
    cleaned = 0

    for task in tasks:
        if task.status in (MinionStatus.COMPLETED, MinionStatus.FAILED):
            cleanup_minion(task)
            cleaned += 1
            print(f"  Removed container for {task.task_id}")

    print(f"\nCleaned up {cleaned} containers.")


def cmd_ui(args: argparse.Namespace) -> None:
    """Launch the web UI."""
    from .web import run_server
    port = args.port or 7777
    run_server(port=port, debug=args.debug)


def cmd_build(args: argparse.Namespace) -> None:
    """Build the Cuminion Docker image."""
    _build_image()


def _ensure_image() -> None:
    """Build Docker image if it doesn't exist."""
    import subprocess

    result = subprocess.run(
        ["docker", "images", "-q", f"{config.DOCKER_IMAGE_NAME}:{config.DOCKER_IMAGE_TAG}"],
        capture_output=True,
        text=True,
    )

    if not result.stdout.strip():
        print("  Building Docker image (first time)...")
        _build_image()


def _build_image() -> None:
    """Build the Docker image."""
    import subprocess

    dockerfile_path = config.PROJECT_ROOT / "Dockerfile"
    provider = get_provider()
    provider_name = provider.info().name
    print(f"Building {config.DOCKER_IMAGE_NAME}:{config.DOCKER_IMAGE_TAG} (provider: {provider_name})...")

    result = subprocess.run(
        [
            "docker", "build",
            "--build-arg", f"AI_PROVIDER={provider_name}",
            "-t", f"{config.DOCKER_IMAGE_NAME}:{config.DOCKER_IMAGE_TAG}",
            "-f", str(dockerfile_path),
            str(config.PROJECT_ROOT),
        ],
        timeout=600,
    )

    if result.returncode != 0:
        print("Error: Docker build failed.")
        sys.exit(1)

    print("Docker image built successfully.")


def main() -> None:
    from .providers import list_providers

    parser = argparse.ArgumentParser(
        prog="cuminion",
        description="Cuminion - Autonomous AI coding agents in Docker containers",
    )
    parser.add_argument(
        "--provider",
        choices=list_providers(),
        help=f"AI provider to use (default: {config.AI_PROVIDER}, env: AI_PROVIDER)",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # run
    run_parser = subparsers.add_parser("run", help="Launch a new coding task")
    run_parser.add_argument("task", nargs="+", help="Task description")
    run_parser.add_argument("--base", help=f"Base branch (default: {config.DEFAULT_BASE_BRANCH})")
    run_parser.set_defaults(func=cmd_run)

    # batch
    batch_parser = subparsers.add_parser("batch", help="Launch multiple tasks from a file")
    batch_parser.add_argument("file", help="Path to task file (one task per line, or JSON array)")
    batch_parser.add_argument("--base", help=f"Base branch (default: {config.DEFAULT_BASE_BRANCH})")
    batch_parser.set_defaults(func=cmd_batch)

    # fix
    fix_parser = subparsers.add_parser("fix", help="Fix review comments on an existing PR")
    fix_parser.add_argument("pr_identifier", help="PR number or branch name")
    fix_parser.add_argument("--instructions", "-i", help="Additional instructions")
    fix_parser.set_defaults(func=cmd_fix)

    # ui-test
    ui_test_parser = subparsers.add_parser("ui-test", help="Launch a UI test with Playwright")
    ui_test_parser.add_argument("scenario", nargs="*", help="Test scenario description")
    ui_test_parser.add_argument("--url", help="Target URL")
    ui_test_parser.add_argument("--file", help="CSV/JSON file or plain text file with test cases")
    ui_test_parser.add_argument("--auth-token", help="Session cookie/token for authenticated testing")
    ui_test_parser.set_defaults(func=cmd_ui_test)

    # status
    status_parser = subparsers.add_parser("status", help="Show task status")
    status_parser.add_argument("task_id", nargs="?", help="Task ID (omit for all tasks)")
    status_parser.set_defaults(func=cmd_status)

    # logs
    logs_parser = subparsers.add_parser("logs", help="Show task logs")
    logs_parser.add_argument("task_id", help="Task ID")
    logs_parser.add_argument("--tail", type=int, help="Number of lines (default: 100)")
    logs_parser.set_defaults(func=cmd_logs)

    # watch
    watch_parser = subparsers.add_parser("watch", help="Real-time monitoring dashboard")
    watch_parser.add_argument("--interval", type=int, help="Refresh interval in seconds (default: 5)")
    watch_parser.set_defaults(func=cmd_watch)

    # stop
    stop_parser = subparsers.add_parser("stop", help="Stop a running task")
    stop_parser.add_argument("task_id", help="Task ID")
    stop_parser.set_defaults(func=cmd_stop)

    # cleanup
    cleanup_parser = subparsers.add_parser("cleanup", help="Remove stopped containers")
    cleanup_parser.set_defaults(func=cmd_cleanup)

    # ui
    ui_parser = subparsers.add_parser("ui", help="Launch web dashboard")
    ui_parser.add_argument("--port", type=int, help="Port (default: 7777)")
    ui_parser.add_argument("--debug", action="store_true", help="Enable debug mode (auto-reload on code changes)")
    ui_parser.set_defaults(func=cmd_ui)

    # build
    build_parser = subparsers.add_parser("build", help="Build the Docker image")
    build_parser.set_defaults(func=cmd_build)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    # Allow --provider to override the env var for this invocation
    if args.provider:
        import os
        os.environ["AI_PROVIDER"] = args.provider
        config.AI_PROVIDER = args.provider

    args.func(args)


if __name__ == "__main__":
    main()
