#!/bin/bash
set -euo pipefail

# Cuminion runner script - runs inside the Docker container.
# Environment variables expected:
#   REPO_URL           - Git SSH URL for the repo
#   BRANCH_NAME        - Branch to create or checkout
#   BASE_BRANCH        - Base branch to branch from
#   AI_PROVIDER        - Provider name: "anthropic", "openai", or "google"
#   GITHUB_TOKEN       - GitHub token for creating PRs
#   MINION_MODE        - "new" (default) or "fix-review"
#
# Provider-specific env vars (set by orchestrator based on AI_PROVIDER):
#   ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY
#   CLAUDE_MODEL / CODEX_MODEL / GEMINI_MODEL
#
# Files expected:
#   /tmp/minion_prompt.txt - The full prompt for the AI agent (mounted by orchestrator)

PROMPT_FILE="/tmp/minion_prompt.txt"
MODE="${MINION_MODE:-new}"
REPO_DIR="/workspace/repo"
PROVIDER="${AI_PROVIDER:-anthropic}"

# Source provider-specific functions
PROVIDER_SCRIPT="/scripts/providers/${PROVIDER}.sh"
if [ ! -f "$PROVIDER_SCRIPT" ]; then
    echo "ERROR: Unknown AI provider '${PROVIDER}'. No script at ${PROVIDER_SCRIPT}"
    echo "  Available providers: anthropic, openai, google"
    exit 1
fi
source "$PROVIDER_SCRIPT"

echo "========================================="
echo "  Cuminion Starting"
echo "  Task:     ${TASK_ID:-unknown}"
echo "  Mode:     ${MODE}"
echo "  Provider: ${AI_CLI_NAME}"
echo "  Branch:   ${BRANCH_NAME}"
echo "  $(date)"
echo "========================================="

# --- Dev cluster port forwarding ---
if [ -n "${DEVCLUSTER_HOST:-}" ]; then
    echo ""
    echo "[0/3] Setting up dev cluster port forwarding..."
    socat TCP-LISTEN:6432,fork,reuseaddr TCP:${DEVCLUSTER_HOST}:6432 &
    socat TCP-LISTEN:9092,fork,reuseaddr TCP:${DEVCLUSTER_HOST}:9092 &
    socat TCP-LISTEN:6379,fork,reuseaddr TCP:${DEVCLUSTER_HOST}:6379 &
    socat TCP-LISTEN:9200,fork,reuseaddr TCP:${DEVCLUSTER_HOST}:9200 &
    socat TCP-LISTEN:22181,fork,reuseaddr TCP:${DEVCLUSTER_HOST}:22181 &
    sleep 1
    echo "  Forwarding localhost:6432 → ${DEVCLUSTER_HOST}:6432 (Postgres)"
    echo "  Forwarding localhost:9092 → ${DEVCLUSTER_HOST}:9092 (Kafka)"
    echo "  Forwarding localhost:6379 → ${DEVCLUSTER_HOST}:6379 (Redis)"
    echo "  Forwarding localhost:9200 → ${DEVCLUSTER_HOST}:9200 (Elasticsearch)"
    echo "  Forwarding localhost:22181 → ${DEVCLUSTER_HOST}:22181 (Zookeeper)"
    echo "  Dev cluster ready."
fi

# Validate prompt file exists
if [ ! -f "${PROMPT_FILE}" ]; then
    echo "ERROR: Prompt file not found at ${PROMPT_FILE}"
    exit 1
fi

# Configure GitHub CLI auth
echo "${GITHUB_TOKEN}" | gh auth login --with-token 2>/dev/null || true

# --- Step 1: Clone the repository (shallow for speed) ---
echo ""
echo "[1/3] Cloning repository..."

if [ -d "${REPO_DIR}" ]; then
    echo "  Repository already exists, fetching latest..."
    cd "${REPO_DIR}"
    git fetch --depth=1 --quiet origin
else
    if [ "${MODE}" = "fix-review" ]; then
        git clone --depth=1 --branch "${BRANCH_NAME}" --quiet "${REPO_URL}" "${REPO_DIR}"
    else
        git clone --depth=1 --branch "${BASE_BRANCH}" --quiet "${REPO_URL}" "${REPO_DIR}"
    fi
    cd "${REPO_DIR}"
fi

echo "  Clone complete."

# --- Step 1b: Detect project type ---
source /scripts/detect_project.sh
echo "  Project type: ${PROJECT_TYPE}"

# --- Step 1c: Install git pre-commit hook (auto-format on commit) ---
mkdir -p "${REPO_DIR}/.git/hooks"
cat > "${REPO_DIR}/.git/hooks/pre-commit" << 'HOOK'
#!/bin/bash
# Auto-format staged files before commit.
# Delegates to /scripts/lint.sh which auto-detects the project type.
/scripts/lint.sh 2>/dev/null || true
# Re-stage any files that were reformatted
git diff --name-only | xargs -r git add
HOOK
chmod +x "${REPO_DIR}/.git/hooks/pre-commit"
echo "  Git pre-commit hook installed."

# --- Step 1d: Set up project-specific tooling ---
if [ -f "${REPO_DIR}/src/java/settings.xml" ]; then
    echo "  Found Maven settings.xml, configuring..."
    mkdir -p ~/.m2
    cp "${REPO_DIR}/src/java/settings.xml" ~/.m2/settings.xml
    echo "  Maven settings installed to ~/.m2/settings.xml"
fi

# Install Python dependencies if it's a Python project
if [ "$PROJECT_TYPE" = "python" ]; then
    echo "  Installing Python dependencies..."
    cd "${REPO_DIR}"
    if [ -f "pyproject.toml" ]; then
        pip install -e ".[dev]" 2>/dev/null || pip install -e . 2>/dev/null || true
    elif [ -f "requirements.txt" ]; then
        pip install -r requirements.txt 2>/dev/null || true
    elif [ -f "setup.py" ]; then
        pip install -e ".[dev]" 2>/dev/null || pip install -e . 2>/dev/null || true
    fi
    if [ -f "requirements-dev.txt" ]; then
        pip install -r requirements-dev.txt 2>/dev/null || true
    fi
    echo "  Python dependencies installed."
fi

# --- Step 2: Set up branch ---
echo ""
if [ "${MODE}" = "fix-review" ]; then
    echo "[2/3] Checking out branch: ${BRANCH_NAME}"
    echo "  Already on the correct branch from clone."
else
    echo "[2/3] Creating branch: ${BRANCH_NAME}"
    git checkout -b "${BRANCH_NAME}"
    echo "  Branch created."
fi

# --- Step 2b: Install guardrails (provider-specific) ---
install_guardrails "${REPO_DIR}"

# --- Configuration ---
MAX_VALIDATION_RETRIES="${MAX_VALIDATION_RETRIES:-2}"
RETRY_PROMPT_TEMPLATE="/tmp/validation_retry_prompt.txt"

# --- Helper functions ---

check_has_changes() {
    # Check if there are any committed changes vs the base
    local changed
    changed=$(git diff --name-only HEAD~1 2>/dev/null || true)
    [ -n "$changed" ]
}

check_tests_written() {
    # Check if git diff contains new test files (language-agnostic).
    local test_files
    test_files=$(git diff --name-only HEAD~1 2>/dev/null | grep -iE '(test_|_test\.|tests\.|\.test\.|Test\.java|Tests\.java|IT\.java|\.spec\.|\.test\.ts|\.test\.js)' || true)
    if [ -n "$test_files" ]; then
        return 0
    fi
    return 1
}

validate_work() {
    local mode="$1"
    local issues=""
    local has_failures=0

    echo ""
    echo "========================================="
    echo "  Post-Exit Validation"
    echo "  Project type: ${PROJECT_TYPE}"
    echo "========================================="

    if ! check_has_changes; then
        echo "  No changes detected (no git diff). Skipping validation."
        echo "" > /tmp/validation_issues.txt
        return 0
    fi

    # Check 1: Build
    echo ""
    echo "  [Check 1/3] Build..."
    if /scripts/build.sh > /tmp/validation_build.log 2>&1; then
        echo "  [Check 1/3] Build: PASSED"
    else
        has_failures=1
        issues="${issues}\n--- BUILD FAILED ---\n$(tail -50 /tmp/validation_build.log)\n"
        echo "  [Check 1/3] Build: FAILED"
    fi

    # Check 2: Test files exist (new mode only)
    if [ "$mode" = "new" ]; then
        echo ""
        echo "  [Check 2/3] Test files exist..."
        if check_tests_written; then
            echo "  [Check 2/3] Test files: FOUND"
        else
            has_failures=1
            issues="${issues}\n--- NO TEST FILES ---\nNo new test files found in the diff.\nNew features MUST include tests.\n"
            echo "  [Check 2/3] Test files: MISSING"
        fi
    else
        echo ""
        echo "  [Check 2/3] Test files: SKIPPED (fix-review mode)"
    fi

    # Check 3: Tests pass
    echo ""
    echo "  [Check 3/3] Tests..."
    if /scripts/test.sh > /tmp/validation_test.log 2>&1; then
        echo "  [Check 3/3] Tests: PASSED"
    else
        has_failures=1
        issues="${issues}\n--- TESTS FAILED ---\n$(tail -80 /tmp/validation_test.log)\n"
        echo "  [Check 3/3] Tests: FAILED"
    fi

    echo -e "$issues" > /tmp/validation_issues.txt

    echo ""
    if [ "$has_failures" -eq 1 ]; then
        echo "  Validation: FAILED"
    else
        echo "  Validation: ALL CHECKS PASSED"
    fi
    echo "========================================="

    return $has_failures
}

build_retry_prompt() {
    local template
    if [ -f "$RETRY_PROMPT_TEMPLATE" ]; then
        template=$(cat "$RETRY_PROMPT_TEMPLATE")
    else
        template="Validation failed. Fix these issues:\n\n{validation_issues}"
    fi
    local issues
    issues=$(cat /tmp/validation_issues.txt)
    echo "${template//\{validation_issues\}/$issues}"
}

# --- Step 3: Run AI coding session with validation loop ---
echo ""
echo "[3/3] Starting ${AI_CLI_NAME} session..."
echo "  Provider: ${PROVIDER}"
echo "  Model: ${!AI_MODEL_VAR:-default}"
echo "  Mode:  ${MODE}"
echo "  Branch: ${BRANCH_NAME}"
echo "  Prompt size: $(wc -c < ${PROMPT_FILE}) bytes"
echo "  Max validation retries: ${MAX_VALIDATION_RETRIES}"
echo ""

cd "${REPO_DIR}"

# Disable set -e for the AI CLI pipeline
set +e

ATTEMPT=0
RETRIES_USED=0
FINAL_EXIT_CODE=0

while true; do
    ATTEMPT=$((ATTEMPT + 1))

    if [ "$ATTEMPT" -eq 1 ]; then
        echo "--- ${AI_CLI_NAME} Session (initial) ---"
        run_ai_session "$(cat /tmp/minion_prompt.txt)"
    else
        echo ""
        echo "--- ${AI_CLI_NAME} Session (retry ${RETRIES_USED}/${MAX_VALIDATION_RETRIES}) ---"
        RETRY_PROMPT=$(build_retry_prompt)
        run_ai_session "$RETRY_PROMPT" "--continue"
    fi

    echo ""
    echo "  ${AI_CLI_NAME} exit code: ${AI_EXIT_CODE}"

    if ! is_exit_code_success "${AI_EXIT_CODE}"; then
        echo "  ${AI_CLI_NAME} exited with error code ${AI_EXIT_CODE}, skipping validation."
        FINAL_EXIT_CODE=${AI_EXIT_CODE}
        break
    fi

    # Print provider-specific exit code info
    EXIT_MSG=$(get_exit_code_message "${AI_EXIT_CODE}")
    if [ -n "$EXIT_MSG" ]; then
        echo "  ${EXIT_MSG}"
    fi

    # Run post-exit validation
    if validate_work "$MODE"; then
        echo "  Validation passed. Done."
        FINAL_EXIT_CODE=0
        break
    fi

    # Validation failed — check if we can retry
    if [ "$RETRIES_USED" -ge "$MAX_VALIDATION_RETRIES" ]; then
        echo ""
        echo "  Validation failed after ${RETRIES_USED} retries. Giving up."
        FINAL_EXIT_CODE=1
        break
    fi

    RETRIES_USED=$((RETRIES_USED + 1))
    echo ""
    echo "  Validation failed. Retrying (${RETRIES_USED}/${MAX_VALIDATION_RETRIES})..."
done

echo ""
echo "========================================="
echo "  Cuminion Finished"
echo "  Provider: ${AI_CLI_NAME}"
echo "  Attempts: ${ATTEMPT} (${RETRIES_USED} retries)"
echo "  Exit Code: ${FINAL_EXIT_CODE}"
echo "  $(date)"
echo "========================================="
exit ${FINAL_EXIT_CODE}
