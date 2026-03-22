"""Web UI for Cuminion - Flask app with live log streaming."""

import json
import subprocess
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory

from . import config, db
from .providers import get_provider
from .minion import (
    MinionStatus,
    check_minion_status,
    cleanup_minion,
    create_fix_review_task,
    create_task,
    create_ui_test_task,
    get_minion_logs,
    launch_minion,
    load_all_tasks,
    load_task,
    stop_minion,
)

app = Flask(__name__, static_folder=None)

STATIC_DIR = Path(__file__).parent / "static"


# --- Static files ---

@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/static/<path:filename>")
def static_files(filename):
    return send_from_directory(STATIC_DIR, filename)


# --- API ---

@app.route("/api/tasks")
def api_list_tasks():
    tasks = load_all_tasks()
    # Refresh active task statuses
    for task in tasks:
        if task.status in (MinionStatus.STARTING, MinionStatus.CLONING, MinionStatus.CODING):
            check_minion_status(task)
    # Reload after updates
    tasks = load_all_tasks()
    return jsonify([t.to_dict() for t in tasks])


@app.route("/api/tasks", methods=["POST"])
def api_create_task():
    data = request.get_json()
    if not data or not data.get("description"):
        return jsonify({"error": "description is required"}), 400

    description = data["description"]
    base_branch = data.get("base_branch", config.DEFAULT_BASE_BRANCH)

    # Validate env
    provider_errors = get_provider().validate_config()
    if provider_errors:
        return jsonify({"error": provider_errors[0]}), 500
    if not config.GITHUB_TOKEN:
        return jsonify({"error": "GITHUB_TOKEN not set"}), 500

    # Check Docker image exists
    result = subprocess.run(
        ["docker", "images", "-q", f"{config.DOCKER_IMAGE_NAME}:{config.DOCKER_IMAGE_TAG}"],
        capture_output=True, text=True,
    )
    if not result.stdout.strip():
        return jsonify({"error": "Docker image not built. Run: cuminion build"}), 500

    task = create_task(description, base_branch=base_branch)
    task = launch_minion(task)

    return jsonify(task.to_dict()), 201


@app.route("/api/tasks/fix", methods=["POST"])
def api_fix_review():
    data = request.get_json()
    if not data:
        return jsonify({"error": "pr_identifier is required"}), 400

    # Accept either pr_identifier (new) or pr_number (legacy)
    pr_identifier = data.get("pr_identifier") or data.get("pr_number")
    if not pr_identifier:
        return jsonify({"error": "pr_identifier is required (PR number or branch name)"}), 400

    instructions = data.get("instructions", "")

    provider_errors = get_provider().validate_config()
    if provider_errors:
        return jsonify({"error": provider_errors[0]}), 500
    if not config.GITHUB_TOKEN:
        return jsonify({"error": "GITHUB_TOKEN not set"}), 500

    result = subprocess.run(
        ["docker", "images", "-q", f"{config.DOCKER_IMAGE_NAME}:{config.DOCKER_IMAGE_TAG}"],
        capture_output=True, text=True,
    )
    if not result.stdout.strip():
        return jsonify({"error": "Docker image not built. Run: cuminion build"}), 500

    try:
        task = create_fix_review_task(pr_identifier, instructions=instructions)
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 400

    task = launch_minion(task, instructions=instructions)

    return jsonify(task.to_dict()), 201


@app.route("/api/tasks/ui-test", methods=["POST"])
def api_create_ui_test():
    data = request.get_json()
    if not data or not data.get("description"):
        return jsonify({"error": "description is required"}), 400

    description = data["description"]
    target_url = data.get("target_url", "")
    auth_token = data.get("auth_token", "")
    test_source = data.get("test_source", "natural_language")

    # Build test_cases list from description if none provided
    test_cases = data.get("test_cases")
    if not test_cases:
        test_cases = [{"title": description[:80], "description": description}]

    provider_errors = get_provider().validate_config()
    if provider_errors:
        return jsonify({"error": provider_errors[0]}), 500

    # Check Docker image exists
    result = subprocess.run(
        ["docker", "images", "-q", f"{config.DOCKER_IMAGE_NAME}:{config.DOCKER_IMAGE_TAG}"],
        capture_output=True, text=True,
    )
    if not result.stdout.strip():
        return jsonify({"error": "Docker image not built. Run: cuminion build"}), 500

    # Temporarily set auth token if provided per-request
    original_token = config.UI_TEST_AUTH_TOKEN
    if auth_token:
        config.UI_TEST_AUTH_TOKEN = auth_token

    try:
        task = create_ui_test_task(
            description=description,
            test_cases=test_cases,
            target_url=target_url,
            test_source=test_source,
        )
        task = launch_minion(task)
    finally:
        config.UI_TEST_AUTH_TOKEN = original_token

    return jsonify(task.to_dict()), 201


# NOTE: Wildcard <task_id> routes MUST come after literal routes like /fix and /ui-test
# to avoid Flask matching "ui-test" or "fix" as a task_id.
@app.route("/api/tasks/<task_id>")
def api_get_task(task_id):
    task = load_task(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    if task.status in (MinionStatus.STARTING, MinionStatus.CLONING, MinionStatus.CODING):
        check_minion_status(task)
        task = load_task(task_id)
    return jsonify(task.to_dict())


@app.route("/api/tasks/<task_id>/stop", methods=["POST"])
def api_stop_task(task_id):
    task = load_task(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    task = stop_minion(task)
    return jsonify(task.to_dict())


@app.route("/api/tasks/<task_id>/cleanup", methods=["POST"])
def api_cleanup_task(task_id):
    task = load_task(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    cleanup_minion(task)
    return jsonify({"ok": True})


@app.route("/api/tasks/<task_id>/dismiss", methods=["POST"])
def api_dismiss_task(task_id):
    task = load_task(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    db.set_task_dismissed(task_id, True)
    task.dismissed = True
    return jsonify(task.to_dict())


@app.route("/api/tasks/<task_id>/undismiss", methods=["POST"])
def api_undismiss_task(task_id):
    task = load_task(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    db.set_task_dismissed(task_id, False)
    task.dismissed = False
    return jsonify(task.to_dict())


@app.route("/api/tasks/<task_id>/prompt")
def api_get_task_prompt(task_id):
    """Return the prompt that was sent for a specific task."""
    prompt = db.get_task_prompt(task_id)
    if prompt is None:
        return jsonify({"error": "Task not found or no prompt stored"}), 404
    return jsonify({"prompt": prompt})


@app.route("/api/tasks/<task_id>/logs")
def api_get_logs(task_id):
    """Return full logs as JSON."""
    task = load_task(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    tail = request.args.get("tail", 500, type=int)
    logs = get_minion_logs(task, tail=tail)
    return jsonify({"logs": logs})


@app.route("/api/tasks/<task_id>/logs/stream")
def api_stream_logs(task_id):
    """Server-Sent Events stream of live logs via polling docker logs."""
    task = load_task(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404

    def generate():
        container_name = f"{config.CONTAINER_PREFIX}-{task_id}"
        last_len = 0

        while True:
            # Fetch all logs from docker (stdout + stderr)
            try:
                result = subprocess.run(
                    ["docker", "logs", container_name],
                    capture_output=True, text=True, timeout=5,
                )
                full_logs = result.stdout + result.stderr
            except Exception:
                # Fall back to log file on disk
                log_path = config.LOGS_DIR / f"{task_id}.log"
                if log_path.exists():
                    full_logs = log_path.read_text()
                else:
                    full_logs = ""

            # Only send new content since last poll
            if len(full_logs) > last_len:
                new_content = full_logs[last_len:]
                last_len = len(full_logs)
                yield f"data: {json.dumps({'text': new_content})}\n\n"

            # Check if task finished
            current_task = load_task(task_id)
            if current_task and current_task.status in (MinionStatus.COMPLETED, MinionStatus.FAILED):
                # One final fetch to capture remaining logs
                try:
                    result = subprocess.run(
                        ["docker", "logs", container_name],
                        capture_output=True, text=True, timeout=5,
                    )
                    final_logs = result.stdout + result.stderr
                    if len(final_logs) > last_len:
                        yield f"data: {json.dumps({'text': final_logs[last_len:]})}\n\n"
                except Exception:
                    pass
                yield f"data: {json.dumps({'done': True, 'status': current_task.status.value})}\n\n"
                break

            time.sleep(1)

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# --- Prompt templates API ---

@app.route("/api/prompts")
def api_list_prompts():
    return jsonify(db.list_prompts())


@app.route("/api/prompts/<name>")
def api_get_prompt(name):
    template = db.get_prompt(name)
    if template is None:
        return jsonify({"error": "Prompt not found"}), 404
    return jsonify({"name": name, "template": template})


@app.route("/api/prompts/<name>", methods=["PUT"])
def api_update_prompt(name):
    data = request.get_json()
    if not data or "template" not in data:
        return jsonify({"error": "template is required"}), 400
    db.update_prompt(name, data["template"])
    return jsonify({"ok": True})


# --- Knowledge Base API ---

@app.route("/api/knowledge")
def api_list_knowledge():
    return jsonify(db.list_knowledge())


@app.route("/api/knowledge", methods=["POST"])
def api_create_knowledge():
    data = request.get_json()
    if not data or not data.get("name"):
        return jsonify({"error": "name is required"}), 400
    if db.get_knowledge(data["name"]):
        return jsonify({"error": "Entry already exists"}), 409
    db.create_knowledge(data["name"], data.get("content", ""), mode=data.get("mode", "all"))
    return jsonify({"ok": True}), 201


@app.route("/api/knowledge/<name>")
def api_get_knowledge(name):
    entry = db.get_knowledge(name)
    if not entry:
        return jsonify({"error": "Entry not found"}), 404
    return jsonify(entry)


@app.route("/api/knowledge/<name>", methods=["PUT"])
def api_update_knowledge(name):
    data = request.get_json()
    if not data:
        return jsonify({"error": "Request body required"}), 400
    existing = db.get_knowledge(name)
    if not existing:
        return jsonify({"error": "Entry not found"}), 404
    content = data.get("content", existing["content"])
    enabled = data.get("enabled", bool(existing["enabled"]))
    mode = data.get("mode", existing.get("mode", "all"))
    db.update_knowledge(name, content, enabled, mode=mode)
    return jsonify({"ok": True})


@app.route("/api/knowledge/<name>", methods=["DELETE"])
def api_delete_knowledge(name):
    db.delete_knowledge(name)
    return jsonify({"ok": True})


def run_server(host: str = "127.0.0.1", port: int = 7777, debug: bool = False):
    """Start the web UI server."""
    print(f"Cuminion UI: http://{host}:{port}")
    app.run(host=host, port=port, debug=debug, threaded=True)
