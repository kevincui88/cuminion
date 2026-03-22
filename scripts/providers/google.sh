#!/bin/bash
# Provider: Google (Gemini CLI)
# Sourced by run_minion.sh and run_ui_test.sh

AI_CLI_NAME="Gemini CLI"
AI_CLI_CMD="gemini"
AI_MODEL_VAR="GEMINI_MODEL"
AI_GUARDRAILS_DIR=".gemini"
AI_GUARDRAILS_FILE="GEMINI.md"

run_ai_session() {
    # Usage: run_ai_session <prompt_text> [--continue]
    # Runs Gemini CLI with the given prompt, sets AI_EXIT_CODE.
    local prompt_text="$1"
    local continue_flag="${2:-}"

    local cli_args=()
    if [ "$continue_flag" = "--continue" ]; then
        cli_args+=(--continue)
    fi
    cli_args+=(-p "$prompt_text")
    cli_args+=(--sandbox=false --output-format stream-json)

    gemini "${cli_args[@]}" 2>/tmp/ai_stderr.log | while IFS= read -r line; do
        type=$(echo "$line" | jq -r '.type // empty' 2>/dev/null)
        case "$type" in
            assistant)
                echo "$line" | jq -r '
                    .message.content[]? |
                    if .type == "text" then .text
                    elif .type == "tool_use" then
                        "[Tool: \(.name)] " + (.input.command // .input.content // .input.pattern // .input.file_path // "" | tostring | split("\n") | .[0:3] | join("\n"))
                    else empty end
                ' 2>/dev/null
                ;;
            user)
                output=$(echo "$line" | jq -r '
                    .message.content[]? |
                    select(.type == "tool_result") |
                    if .is_error == true then
                        "ERROR: " + (.content // "" | tostring | split("\n") | .[0:10] | join("\n"))
                    else
                        (.content // "" | tostring)
                    end
                ' 2>/dev/null)
                if [ -n "$output" ]; then
                    line_count=$(echo "$output" | wc -l)
                    if [ "$line_count" -gt 20 ]; then
                        echo "$output" | head -10
                        echo "  ... (${line_count} lines total, truncated) ..."
                        echo "$output" | tail -5
                    else
                        echo "$output"
                    fi
                fi
                ;;
            result)
                text=$(echo "$line" | jq -r '.result // empty' 2>/dev/null)
                if [ -n "$text" ]; then
                    echo ""
                    echo "$text"
                fi
                cost=$(echo "$line" | jq -r '.total_cost_usd // .cost_usd // empty' 2>/dev/null)
                if [ -n "$cost" ]; then
                    echo "[Cost: \$${cost}]"
                fi
                ;;
            system) ;;
            *) ;;
        esac
    done
    AI_EXIT_CODE=${PIPESTATUS[0]}

    if [ -s /tmp/ai_stderr.log ]; then
        echo "=== ${AI_CLI_NAME} stderr output ==="
        cat /tmp/ai_stderr.log
        echo "=== End stderr ==="
    fi
}

run_ai_session_with_mcp() {
    # Usage: run_ai_session_with_mcp <prompt_text> <mcp_config_path>
    local prompt_text="$1"
    local mcp_config="$2"

    gemini -p "$prompt_text" \
        --sandbox=false \
        --output-format stream-json \
        --mcp-config "$mcp_config" \
        2>/tmp/ai_stderr.log | tee /tmp/ai_raw_output.log | while IFS= read -r line; do
        type=$(echo "$line" | jq -r '.type // empty' 2>/dev/null)
        case "$type" in
            assistant)
                echo "$line" | jq -r '
                    .message.content[]? |
                    if .type == "text" then .text
                    elif .type == "tool_use" then
                        "[Tool: \(.name)] " + (.input.command // .input.url // .input.selector // .input.file_path // "" | tostring | split("\n") | .[0:3] | join("\n"))
                    else empty end
                ' 2>/dev/null
                ;;
            user)
                output=$(echo "$line" | jq -r '
                    .message.content[]? |
                    select(.type == "tool_result") |
                    if .is_error == true then
                        "ERROR: " + (.content // "" | tostring | split("\n") | .[0:10] | join("\n"))
                    else
                        (.content // "" | tostring)
                    end
                ' 2>/dev/null)
                if [ -n "$output" ]; then
                    line_count=$(echo "$output" | wc -l)
                    if [ "$line_count" -gt 20 ]; then
                        echo "$output" | head -10
                        echo "  ... (${line_count} lines total, truncated) ..."
                        echo "$output" | tail -5
                    else
                        echo "$output"
                    fi
                fi
                ;;
            result)
                text=$(echo "$line" | jq -r '.result // empty' 2>/dev/null)
                if [ -n "$text" ]; then
                    echo ""
                    echo "$text"
                fi
                cost=$(echo "$line" | jq -r '.total_cost_usd // .cost_usd // empty' 2>/dev/null)
                if [ -n "$cost" ]; then
                    echo "[Cost: \$${cost}]"
                fi
                ;;
            system) ;;
            *) ;;
        esac
    done
    AI_EXIT_CODE=${PIPESTATUS[0]}

    if [ -s /tmp/ai_stderr.log ]; then
        echo "=== ${AI_CLI_NAME} stderr output ==="
        cat /tmp/ai_stderr.log
        echo "=== End stderr ==="
    fi
}

check_ai_cli() {
    local version
    version=$(gemini --version 2>&1 || true)
    echo "  ${AI_CLI_NAME} version: ${version}"

    echo "  Testing API connectivity..."
    local sanity_output
    sanity_output=$(gemini -p "Reply with exactly: SANITY_CHECK_OK" \
        --output-format stream-json \
        --sandbox=false \
        --max-turns 1 \
        2>/tmp/ai_sanity_stderr.log || true)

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
    # Gemini CLI (based on claude-code fork) uses same exit codes as Claude
    local code="$1"
    [ "$code" -eq 0 ] || [ "$code" -eq 5 ]
}

get_exit_code_message() {
    local code="$1"
    if [ "$code" -eq 5 ]; then
        echo "(Exit code 5 = Gemini reached turn/budget limit, treating as success for validation)"
    fi
}
