#!/bin/bash
# Build wrapper — auto-detects project type and runs the appropriate build.
# Full output is saved to /tmp/build.log for debugging.
#
# Usage:
#   /scripts/build.sh                      # builds the project
#   /scripts/build.sh -pl <module>         # (Java/Maven) builds specific module(s)
#   /scripts/build.sh <extra-args>         # passes args to the underlying build tool

set -uo pipefail

REPO_DIR="${REPO_DIR:-/workspace/repo}"
LOG_FILE="/tmp/build.log"
MARKER="/tmp/.build_baseline_done"

source /scripts/detect_project.sh

case "$PROJECT_TYPE" in
    java-maven)
        if [ ! -d "$PROJECT_DIR" ]; then
            echo "ERROR: Build directory not found: $PROJECT_DIR"
            exit 1
        fi
        cd "$PROJECT_DIR"

        # Build the maven arguments
        MVN_ARGS="-DskipTests -pl !openapi-generator"
        if echo "$*" | grep -q '\-pl'; then
            MVN_ARGS="$* -am -DskipTests"
        fi

        if [ -f "$MARKER" ]; then
            echo "Building project (incremental, full output in $LOG_FILE)..."
            if echo "$*" | grep -q '\-pl'; then
                mvn install $MVN_ARGS > "$LOG_FILE" 2>&1
            else
                mvn install $MVN_ARGS "$@" > "$LOG_FILE" 2>&1
            fi
        else
            echo "Building project (clean baseline, full output in $LOG_FILE)..."
            if echo "$*" | grep -q '\-pl'; then
                mvn clean install $MVN_ARGS > "$LOG_FILE" 2>&1
            else
                mvn clean install $MVN_ARGS "$@" > "$LOG_FILE" 2>&1
            fi
        fi
        EXIT_CODE=$?

        if [ $EXIT_CODE -eq 0 ]; then
            touch "$MARKER"
            echo "BUILD SUCCESS"
            grep -E "^\[INFO\] (BUILD|Total time|Finished at)" "$LOG_FILE" | tail -5
        else
            echo "BUILD FAILED (exit code $EXIT_CODE)"
            echo ""
            echo "=== Error Output ==="
            grep -E "^\[ERROR\]" "$LOG_FILE" | head -30
            echo ""
            echo "=== Last 20 lines ==="
            tail -20 "$LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    java-gradle)
        if [ ! -d "$PROJECT_DIR" ]; then
            echo "ERROR: Build directory not found: $PROJECT_DIR"
            exit 1
        fi
        cd "$PROJECT_DIR"

        GRADLE_CMD="gradle"
        if [ -f "./gradlew" ]; then
            GRADLE_CMD="./gradlew"
        fi

        echo "Building project with Gradle (full output in $LOG_FILE)..."
        $GRADLE_CMD build -x test "$@" > "$LOG_FILE" 2>&1
        EXIT_CODE=$?

        if [ $EXIT_CODE -eq 0 ]; then
            echo "BUILD SUCCESS"
        else
            echo "BUILD FAILED (exit code $EXIT_CODE)"
            echo ""
            echo "=== Last 30 lines ==="
            tail -30 "$LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    python)
        cd "$PROJECT_DIR"

        echo "Checking Python project (full output in $LOG_FILE)..."

        # Install dependencies if not done yet
        if [ ! -f "/tmp/.python_deps_installed" ]; then
            echo "Installing dependencies..."
            if [ -f "pyproject.toml" ]; then
                pip install -e ".[dev]" > "$LOG_FILE" 2>&1 || pip install -e . > "$LOG_FILE" 2>&1 || true
            elif [ -f "requirements.txt" ]; then
                pip install -r requirements.txt > "$LOG_FILE" 2>&1
            elif [ -f "setup.py" ]; then
                pip install -e ".[dev]" > "$LOG_FILE" 2>&1 || pip install -e . > "$LOG_FILE" 2>&1 || true
            fi

            if [ -f "requirements-dev.txt" ]; then
                pip install -r requirements-dev.txt >> "$LOG_FILE" 2>&1 || true
            fi
            touch /tmp/.python_deps_installed
        fi

        # Syntax check with py_compile
        echo "Running syntax check..."
        ERRORS=""
        while IFS= read -r pyfile; do
            if ! python3 -m py_compile "$pyfile" 2>> "$LOG_FILE"; then
                ERRORS="${ERRORS}\n  ${pyfile}"
            fi
        done < <(find . -name '*.py' -not -path './.venv/*' -not -path './venv/*' -not -path './.tox/*' -not -path './build/*' -not -path './.eggs/*' | head -500)

        if [ -n "$ERRORS" ]; then
            echo "BUILD FAILED — syntax errors in:${ERRORS}"
            echo ""
            tail -20 "$LOG_FILE"
            exit 1
        fi

        echo "BUILD SUCCESS"
        exit 0
        ;;

    node)
        cd "$PROJECT_DIR"

        echo "Building Node.js project (full output in $LOG_FILE)..."

        # Install dependencies if not done yet
        if [ ! -f "/tmp/.node_deps_installed" ]; then
            echo "Installing dependencies..."
            if [ -f "yarn.lock" ]; then
                yarn install --frozen-lockfile > "$LOG_FILE" 2>&1 || yarn install > "$LOG_FILE" 2>&1
            elif [ -f "pnpm-lock.yaml" ]; then
                pnpm install --frozen-lockfile > "$LOG_FILE" 2>&1 || pnpm install > "$LOG_FILE" 2>&1
            else
                npm ci > "$LOG_FILE" 2>&1 || npm install > "$LOG_FILE" 2>&1
            fi
            touch /tmp/.node_deps_installed
        fi

        # Run build script if it exists
        if grep -q '"build"' package.json 2>/dev/null; then
            npm run build >> "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        else
            echo "(No build script defined in package.json, skipping)"
            EXIT_CODE=0
        fi

        if [ $EXIT_CODE -eq 0 ]; then
            echo "BUILD SUCCESS"
        else
            echo "BUILD FAILED (exit code $EXIT_CODE)"
            echo ""
            tail -20 "$LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    *)
        echo "WARNING: Unknown project type. No build step."
        echo "BUILD SUCCESS (skipped — unknown project type)"
        exit 0
        ;;
esac
