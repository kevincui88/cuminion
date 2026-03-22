#!/bin/bash
# Lint/format wrapper — auto-detects project type and runs the appropriate formatter.
# Full output is saved to /tmp/lint.log for debugging.
# Usage: /scripts/lint.sh

set -uo pipefail

REPO_DIR="${REPO_DIR:-/workspace/repo}"
LOG_FILE="/tmp/lint.log"

source /scripts/detect_project.sh

> "$LOG_FILE"  # truncate log
cd "$REPO_DIR"

case "$PROJECT_TYPE" in
    java-maven|java-gradle)
        GJF_JAR="/opt/google-java-format.jar"
        if [ ! -f "$GJF_JAR" ]; then
            echo "WARNING: google-java-format jar not found at $GJF_JAR"
            echo "FORMAT OK (skipped — formatter not available)"
            exit 0
        fi

        # Find modified .java files (staged + unstaged) relative to HEAD
        JAVA_FILES=$(git diff --name-only HEAD -- '*.java' 2>/dev/null || true)
        JAVA_FILES="${JAVA_FILES}
$(git ls-files --others --exclude-standard -- '*.java' 2>/dev/null || true)"
        JAVA_FILES=$(echo "$JAVA_FILES" | sort -u | grep -v '^$' || true)

        if [ -z "$JAVA_FILES" ]; then
            echo "No modified .java files — nothing to format."
            echo "FORMAT OK"
            exit 0
        fi

        FILE_COUNT=$(echo "$JAVA_FILES" | wc -l | tr -d ' ')
        echo "Formatting ${FILE_COUNT} modified .java file(s) with google-java-format..."

        FULL_PATHS=""
        while IFS= read -r f; do
            if [ -f "${REPO_DIR}/${f}" ]; then
                FULL_PATHS="${FULL_PATHS} ${REPO_DIR}/${f}"
            fi
        done <<< "$JAVA_FILES"

        if [ -z "$FULL_PATHS" ]; then
            echo "No valid .java files found to format."
            echo "FORMAT OK"
            exit 0
        fi

        java -jar "$GJF_JAR" --replace $FULL_PATHS >> "$LOG_FILE" 2>&1
        EXIT_CODE=$?

        if [ $EXIT_CODE -eq 0 ]; then
            echo "  google-java-format: OK — ${FILE_COUNT} file(s) formatted"
            echo "FORMAT OK — all files formatted to Google Style"
        else
            echo "  google-java-format: FAILED (exit code $EXIT_CODE)"
            tail -20 "$LOG_FILE"
            echo "FORMAT ISSUES — check output above and $LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    python)
        echo "Formatting Python files..."

        # Try ruff first (fastest), then black, then skip
        if command -v ruff >/dev/null 2>&1; then
            echo "Using ruff..."
            ruff check --fix . > "$LOG_FILE" 2>&1 || true
            ruff format . >> "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        elif command -v black >/dev/null 2>&1; then
            echo "Using black..."
            black . > "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        else
            echo "No Python formatter found (ruff or black). Skipping."
            echo "FORMAT OK (skipped — no formatter available)"
            exit 0
        fi

        if [ $EXIT_CODE -eq 0 ]; then
            echo "FORMAT OK"
        else
            echo "FORMAT ISSUES (exit code $EXIT_CODE)"
            tail -20 "$LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    node)
        echo "Formatting Node.js files..."

        # Try prettier, then eslint --fix
        if npx prettier --version >/dev/null 2>&1; then
            echo "Using prettier..."
            npx prettier --write . > "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        elif npx eslint --version >/dev/null 2>&1; then
            echo "Using eslint --fix..."
            npx eslint --fix . > "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        else
            echo "No formatter found. Skipping."
            echo "FORMAT OK (skipped — no formatter available)"
            exit 0
        fi

        if [ $EXIT_CODE -eq 0 ]; then
            echo "FORMAT OK"
        else
            echo "FORMAT ISSUES (exit code $EXIT_CODE)"
            tail -20 "$LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    *)
        echo "FORMAT OK (skipped — unknown project type)"
        exit 0
        ;;
esac
