"""Monitoring dashboard for Cuminion tasks."""

import os
import re
import time
from datetime import datetime

from .minion import (
    MinionStatus,
    MinionTask,
    check_minion_status,
    get_minion_logs,
    load_all_tasks,
)


# ANSI color codes
class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"


STATUS_COLORS = {
    MinionStatus.PENDING: Colors.DIM,
    MinionStatus.STARTING: Colors.YELLOW,
    MinionStatus.CLONING: Colors.YELLOW,
    MinionStatus.CODING: Colors.CYAN,
    MinionStatus.COMPLETED: Colors.GREEN,
    MinionStatus.FAILED: Colors.RED,
}

STATUS_ICONS = {
    MinionStatus.PENDING: "○",
    MinionStatus.STARTING: "◐",
    MinionStatus.CLONING: "◑",
    MinionStatus.CODING: "●",
    MinionStatus.COMPLETED: "✓",
    MinionStatus.FAILED: "✗",
}

# Patterns to detect what phase/activity the minion is in
PHASE_PATTERNS = [
    (re.compile(r"TASK COMPLETE", re.IGNORECASE), "DONE", Colors.GREEN),
    (re.compile(r"CYCLE 3 COMPLETE", re.IGNORECASE), "Cycle 3 done - Production ready", Colors.GREEN),
    (re.compile(r"CYCLE 2 COMPLETE", re.IGNORECASE), "Cycle 2 done - Quality reviewed", Colors.CYAN),
    (re.compile(r"CYCLE 1 COMPLETE", re.IGNORECASE), "Cycle 1 done - Correctness reviewed", Colors.CYAN),
    (re.compile(r"REFACTOR PHASE COMPLETE", re.IGNORECASE), "Refactor phase done", Colors.CYAN),
    (re.compile(r"GREEN PHASE COMPLETE", re.IGNORECASE), "Green phase done - Tests passing", Colors.GREEN),
    (re.compile(r"RED PHASE COMPLETE", re.IGNORECASE), "Red phase done - Tests written", Colors.YELLOW),
    (re.compile(r"Cycle 3|Production Readiness", re.IGNORECASE), "Judge Cycle 3: Production readiness", Colors.MAGENTA),
    (re.compile(r"Cycle 2|Quality.*Conventions", re.IGNORECASE), "Judge Cycle 2: Quality & conventions", Colors.MAGENTA),
    (re.compile(r"Cycle 1|Correctness Review", re.IGNORECASE), "Judge Cycle 1: Correctness", Colors.MAGENTA),
    (re.compile(r"REFACTOR", re.IGNORECASE), "Phase 3: Refactoring", Colors.CYAN),
    (re.compile(r"PHASE 2|GREEN|implement", re.IGNORECASE), "Phase 2: Implementing (Green)", Colors.GREEN),
    (re.compile(r"PHASE 1|RED|failing test|write.*test", re.IGNORECASE), "Phase 1: Writing tests (Red)", Colors.YELLOW),
    (re.compile(r"PHASE 0|UNDERSTAND|explor|READ.*README|directory structure", re.IGNORECASE), "Phase 0: Exploring codebase", Colors.BLUE),
    (re.compile(r"pre-commit|hook|formatter|linter", re.IGNORECASE), "Fixing pre-commit issues", Colors.YELLOW),
    (re.compile(r"git push|gh pr create|pull request", re.IGNORECASE), "Phase 4: Creating PR", Colors.GREEN),
    (re.compile(r"git commit", re.IGNORECASE), "Phase 4: Committing", Colors.CYAN),
    (re.compile(r"git clone|Cloning", re.IGNORECASE), "Cloning repository", Colors.DIM),
]


def _detect_current_phase(logs: str) -> tuple[str, str]:
    """Detect the current phase from the latest logs. Returns (phase_label, color)."""
    # Check lines from bottom up to find the most recent phase indicator
    lines = logs.strip().splitlines()
    for line in reversed(lines[-100:]):
        for pattern, label, color in PHASE_PATTERNS:
            if pattern.search(line):
                return label, color
    return "Working...", Colors.DIM


def _get_terminal_width() -> int:
    """Get terminal width, default 120."""
    try:
        return os.get_terminal_size().columns
    except OSError:
        return 120


def print_task_table(tasks: list[MinionTask]) -> None:
    """Print a formatted table of all tasks."""
    if not tasks:
        print(f"{Colors.DIM}No tasks found.{Colors.RESET}")
        return

    width = _get_terminal_width()

    # Header
    print()
    print(f"{Colors.BOLD}{'ID':<10} {'Status':<12} {'Branch':<45} {'PR':<8} {'Description'}{Colors.RESET}")
    print("─" * min(width, 120))

    for task in tasks:
        color = STATUS_COLORS.get(task.status, Colors.RESET)
        icon = STATUS_ICONS.get(task.status, "?")
        pr_indicator = "✓" if task.pr_url else "-"
        desc = task.description[:55] + "..." if len(task.description) > 58 else task.description

        print(
            f"{color}{icon} {task.task_id:<8}{Colors.RESET} "
            f"{color}{task.status.value:<12}{Colors.RESET} "
            f"{Colors.DIM}{task.branch_name:<45}{Colors.RESET} "
            f"{pr_indicator:<8} "
            f"{desc}"
        )

    # Summary
    print("─" * min(width, 120))
    active = sum(1 for t in tasks if t.status in (MinionStatus.STARTING, MinionStatus.CLONING, MinionStatus.CODING))
    completed = sum(1 for t in tasks if t.status == MinionStatus.COMPLETED)
    failed = sum(1 for t in tasks if t.status == MinionStatus.FAILED)
    pending = sum(1 for t in tasks if t.status == MinionStatus.PENDING)

    print(
        f"  {Colors.CYAN}{active} active{Colors.RESET}  "
        f"{Colors.GREEN}{completed} completed{Colors.RESET}  "
        f"{Colors.RED}{failed} failed{Colors.RESET}  "
        f"{Colors.DIM}{pending} pending{Colors.RESET}  "
        f"({len(tasks)} total)"
    )
    print()


def print_task_detail(task: MinionTask) -> None:
    """Print detailed info about a single task."""
    color = STATUS_COLORS.get(task.status, Colors.RESET)
    icon = STATUS_ICONS.get(task.status, "?")

    print()
    print(f"{Colors.BOLD}Task: {task.task_id}{Colors.RESET}")
    print(f"  Status:      {color}{icon} {task.status.value}{Colors.RESET}")
    print(f"  Description: {task.description}")
    print(f"  Branch:      {task.branch_name}")
    print(f"  Base:        {task.base_branch}")
    print(f"  Container:   {task.container_id or '(none)'}")
    print(f"  Created:     {task.created_at}")
    print(f"  Started:     {task.started_at or '-'}")
    print(f"  Completed:   {task.completed_at or '-'}")
    if task.pr_url:
        print(f"  PR:          {Colors.GREEN}{task.pr_url}{Colors.RESET}")
    if task.error:
        print(f"  Error:       {Colors.RED}{task.error}{Colors.RESET}")
    print()


def watch_tasks(interval: int = 5) -> None:
    """Continuously monitor all tasks, refreshing every `interval` seconds."""
    try:
        while True:
            width = _get_terminal_width()

            # Clear screen
            print("\033[2J\033[H", end="")
            print(f"{Colors.BOLD}Cuminion Monitor{Colors.RESET} - {datetime.now().strftime('%H:%M:%S')}")
            print(f"{Colors.DIM}Press Ctrl+C to exit | Refreshing every {interval}s{Colors.RESET}")

            tasks = load_all_tasks()

            # Refresh status for active tasks
            for task in tasks:
                if task.status in (MinionStatus.STARTING, MinionStatus.CLONING, MinionStatus.CODING):
                    check_minion_status(task)

            # Reload after status updates
            tasks = load_all_tasks()
            print_task_table(tasks)

            # Show live activity for each active task
            active_tasks = [t for t in tasks if t.status in (
                MinionStatus.CODING, MinionStatus.STARTING, MinionStatus.CLONING,
            )]

            if active_tasks:
                print(f"{Colors.BOLD}Live Activity{Colors.RESET}")
                print("─" * min(width, 120))

            for task in active_tasks:
                logs = get_minion_logs(task, tail=80)
                if not logs.strip():
                    print(f"  {Colors.CYAN}[{task.task_id}]{Colors.RESET} {Colors.DIM}Waiting for output...{Colors.RESET}")
                    print()
                    continue

                # Detect current phase
                phase_label, phase_color = _detect_current_phase(logs)

                # Get the last meaningful lines (skip blank lines)
                recent_lines = [
                    l for l in logs.strip().splitlines()
                    if l.strip()
                ][-20:]

                # Print header with phase
                print(
                    f"  {Colors.CYAN}[{task.task_id}]{Colors.RESET} "
                    f"{phase_color}{Colors.BOLD}{phase_label}{Colors.RESET}"
                )

                # Print recent activity lines
                for line in recent_lines:
                    # Truncate long lines to terminal width
                    display_line = line[:width - 6] if len(line) > width - 6 else line

                    # Highlight interesting lines
                    if any(kw in line.upper() for kw in ["ERROR", "FAIL", "EXCEPTION"]):
                        print(f"    {Colors.RED}{display_line}{Colors.RESET}")
                    elif any(kw in line.upper() for kw in ["PASS", "SUCCESS", "COMPLETE", "OK"]):
                        print(f"    {Colors.GREEN}{display_line}{Colors.RESET}")
                    elif any(kw in line.upper() for kw in ["WARN", "SKIP"]):
                        print(f"    {Colors.YELLOW}{display_line}{Colors.RESET}")
                    else:
                        print(f"    {Colors.DIM}{display_line}{Colors.RESET}")

                print()

            # Show completed/failed tasks with results
            finished = [t for t in tasks if t.status in (MinionStatus.COMPLETED, MinionStatus.FAILED)]
            if finished:
                print(f"{Colors.BOLD}Completed{Colors.RESET}")
                print("─" * min(width, 120))
                for task in finished:
                    color = STATUS_COLORS.get(task.status, Colors.RESET)
                    icon = STATUS_ICONS.get(task.status, "?")
                    elapsed = ""
                    if task.started_at and task.completed_at:
                        try:
                            start = datetime.fromisoformat(task.started_at)
                            end = datetime.fromisoformat(task.completed_at)
                            mins = int((end - start).total_seconds() / 60)
                            elapsed = f" ({mins}m)"
                        except ValueError:
                            pass

                    pr_info = f" -> {task.pr_url}" if task.pr_url else ""
                    err_info = f" | {task.error}" if task.error else ""
                    desc = task.description[:60] + "..." if len(task.description) > 63 else task.description

                    print(
                        f"  {color}{icon} {task.task_id}{Colors.RESET} "
                        f"{desc}"
                        f"{Colors.DIM}{elapsed}{Colors.RESET}"
                        f"{Colors.GREEN}{pr_info}{Colors.RESET}"
                        f"{Colors.RED}{err_info}{Colors.RESET}"
                    )
                print()

            time.sleep(interval)

    except KeyboardInterrupt:
        print(f"\n{Colors.DIM}Monitor stopped.{Colors.RESET}")
