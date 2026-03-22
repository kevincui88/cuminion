#!/bin/bash
# Provider: OpenAI (Codex CLI)
# Sourced by run_minion.sh and run_ui_test.sh

AI_CLI_NAME="Codex"
AI_CLI_CMD="codex"
AI_MODEL_VAR="CODEX_MODEL"
AI_GUARDRAILS_DIR=".codex"
AI_GUARDRAILS_FILE="AGENTS.md"

run_ai_session() {
    # Usage: run_ai_session <prompt_text> [--continue]
    # Runs Codex CLI with the given prompt, sets AI_EXIT_CODE.
    local prompt_text="$1"
    local continue_flag="${2:-}"

    # Codex uses --full-auto for non-interactive mode and -q for quiet
    # It takes the prompt as a positional argument.
    # Note: Codex does not support --continue; for retries we pass full context.
    codex --full-auto -q "$prompt_text" 2>/tmp/ai_stderr.log
    AI_EXIT_CODE=$?

    if [ -s /tmp/ai_stderr.log ]; then
        echo "=== ${AI_CLI_NAME} stderr output ==="
        cat /tmp/ai_stderr.log
        echo "=== End stderr ==="
    fi
}

run_ai_session_with_mcp() {
    # Codex does not natively support MCP. Run without MCP config.
    local prompt_text="$1"
    local mcp_config="$2"

    echo "  NOTE: Codex does not support MCP natively. Running without browser automation."
    codex --full-auto -q "$prompt_text" 2>/tmp/ai_stderr.log | tee /tmp/ai_raw_output.log
    AI_EXIT_CODE=${PIPESTATUS[0]}

    if [ -s /tmp/ai_stderr.log ]; then
        echo "=== ${AI_CLI_NAME} stderr output ==="
        cat /tmp/ai_stderr.log
        echo "=== End stderr ==="
    fi
}

check_ai_cli() {
    local version
    version=$(codex --version 2>&1 || true)
    echo "  ${AI_CLI_NAME} version: ${version}"

    echo "  Testing API connectivity..."
    local sanity_output
    sanity_output=$(codex --full-auto -q "Reply with exactly: SANITY_CHECK_OK" 2>/tmp/ai_sanity_stderr.log || true)

    if echo "$sanity_output" | grep -q "SANITY_CHECK_OK"; then
        echo "  API connectivity: OK"
    elif [ -n "$sanity_output" ]; then
        echo "  API returned output (first 200 chars):"
        echo "  $(echo "$sanity_output" | head -c 200)"
    else
        echo "  WARNING: No output from sanity check!"
        echo "  Stderr: $(cat /tmp/ai_sanity_stderr.log 2>/dev/null | head -5)"
        echo "  (Proceeding anyway...)"
    fi
}

install_guardrails() {
    local repo_dir="$1"
    mkdir -p "${repo_dir}/${AI_GUARDRAILS_DIR}"
    cat > "${repo_dir}/${AI_GUARDRAILS_DIR}/${AI_GUARDRAILS_FILE}" << 'GUARDRAILS'
# MANDATORY RULES
1. ALL code changes MUST compile. Run `/scripts/build.sh` before declaring done.
2. ALL code changes MUST pass tests. Run `/scripts/test.sh` to verify.
3. New features MUST include tests.
4. NEVER declare the task complete until build and tests pass with exit code 0.
5. If a test fails, fix it. Do not skip or delete tests.
GUARDRAILS
    echo "  ${AI_GUARDRAILS_FILE} guardrails installed."
}

is_exit_code_success() {
    local code="$1"
    [ "$code" -eq 0 ]
}

get_exit_code_message() {
    local code="$1"
    # Codex only uses 0 for success
    echo ""
}
