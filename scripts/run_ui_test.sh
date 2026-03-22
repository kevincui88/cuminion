#!/bin/bash
set -euo pipefail

# UI Test runner script - runs inside the Docker container.
# Simplified version of run_minion.sh — no git, no build, no validation.
#
# Environment variables expected:
#   AI_PROVIDER          - Provider name: "anthropic", "openai", or "google"
#   TASK_ID              - Task identifier
#   UI_TEST_TARGET_URL   - URL to test against
#   UI_TEST_AUTH_TOKEN   - Session cookie/token (optional)
#   UI_TEST_CASES        - JSON array of test cases
#
# Provider-specific env vars (set by orchestrator based on AI_PROVIDER):
#   ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY
#   CLAUDE_MODEL / CODEX_MODEL / GEMINI_MODEL
#
# Files expected:
#   /tmp/minion_prompt.txt     - The full prompt for the AI agent (mounted by orchestrator)
#   /home/cuminion/.claude.json  - MCP config for Playwright (mounted by orchestrator)

PROMPT_FILE="/tmp/minion_prompt.txt"
MCP_CONFIG="/home/cuminion/.claude.json"
PROVIDER="${AI_PROVIDER:-anthropic}"

# Source provider-specific functions
PROVIDER_SCRIPT="/scripts/providers/${PROVIDER}.sh"
if [ ! -f "$PROVIDER_SCRIPT" ]; then
    echo "ERROR: Unknown AI provider '${PROVIDER}'. No script at ${PROVIDER_SCRIPT}"
    echo "  Available providers: anthropic, openai, google"
    exit 1
fi
source "$PROVIDER_SCRIPT"

# Force non-interactive mode for npm/npx (prevent download prompts)
export CI=true
export npm_config_yes=true

echo "========================================="
echo "  Cuminion — UI Test Mode"
echo "  Task:     ${TASK_ID:-unknown}"
echo "  Provider: ${AI_CLI_NAME}"
echo "  Target:   ${UI_TEST_TARGET_URL:-not set}"
echo "  $(date)"
echo "========================================="

# --- Step 1: Verify Chromium ---
echo ""
echo "[1/4] Verifying Chromium installation..."
CHROMIUM_BIN=$(find "${PLAYWRIGHT_BROWSERS_PATH:-/opt/playwright-browsers}" -name "chrome" -o -name "chromium" 2>/dev/null | head -1)
if [ -n "$CHROMIUM_BIN" ] && [ -f "$CHROMIUM_BIN" ]; then
    echo "  Chromium: OK — ${CHROMIUM_BIN}"
elif command -v chromium-browser >/dev/null 2>&1; then
    echo "  Chromium: OK — $(which chromium-browser)"
elif command -v chromium >/dev/null 2>&1; then
    echo "  Chromium: OK — $(which chromium)"
else
    echo "  WARNING: Chromium not found in ${PLAYWRIGHT_BROWSERS_PATH:-/opt/playwright-browsers}"
    echo "  Installed browsers:"
    ls -la "${PLAYWRIGHT_BROWSERS_PATH:-/opt/playwright-browsers}"/ 2>/dev/null || echo "  (directory not found)"
    echo "  (Playwright MCP will attempt to find/install Chromium on its own)"
fi

# --- Step 2: Verify MCP config ---
echo ""
echo "[2/4] Checking MCP configuration..."
if [ -f "$MCP_CONFIG" ]; then
    echo "  MCP config found at ${MCP_CONFIG}"
    cat "$MCP_CONFIG"
else
    echo "  WARNING: MCP config not found at ${MCP_CONFIG}, creating default..."
    mkdir -p "$(dirname "$MCP_CONFIG")"
    cat > "$MCP_CONFIG" << 'MCPJSON'
{
  "mcpServers": {
    "playwright": {
      "command": "node",
      "args": ["/usr/local/lib/node_modules/@playwright/mcp/cli.js", "--headless"]
    }
  }
}
MCPJSON
    echo "  Default MCP config created."
fi

# Validate prompt file
if [ ! -f "${PROMPT_FILE}" ]; then
    echo "ERROR: Prompt file not found at ${PROMPT_FILE}"
    exit 1
fi

# Create screenshots directory
mkdir -p /workspace/screenshots

# --- Step 3: Verify AI CLI works ---
echo ""
echo "[3/4] Verifying ${AI_CLI_NAME}..."
check_ai_cli

# --- Step 4: Run the actual UI test ---
echo ""
echo "========================================="
echo "[4/4] Starting ${AI_CLI_NAME} (UI Test)"
echo "  Provider: ${PROVIDER}"
echo "  Model: ${!AI_MODEL_VAR:-default}"
echo "  Prompt size: $(wc -c < ${PROMPT_FILE}) bytes"
echo "  MCP config: ${MCP_CONFIG}"
echo "========================================="
echo ""

cd /workspace

# Disable set -e for the AI CLI pipeline
set +e

run_ai_session_with_mcp "$(cat /tmp/minion_prompt.txt)" "$MCP_CONFIG"

# Show raw output size for debugging
RAW_SIZE=$(wc -c < /tmp/ai_raw_output.log 2>/dev/null || echo "0")
echo ""
echo "  Raw output: ${RAW_SIZE} bytes"
if [ "$RAW_SIZE" -eq 0 ]; then
    echo "  WARNING: ${AI_CLI_NAME} produced zero output!"
    echo "  This usually means the CLI failed to start or connect to the API."
fi

echo ""
echo "========================================="
echo "  Cuminion UI Test Finished"
echo "  Provider: ${AI_CLI_NAME}"
echo "  Exit Code: ${AI_EXIT_CODE}"
echo "  $(date)"
echo "========================================="
exit ${AI_EXIT_CODE}
