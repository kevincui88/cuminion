#!/bin/bash
# Test wrapper — auto-detects project type and runs the appropriate test suite.
# Full output is saved to /tmp/test.log for debugging.
#
# Usage:
#   /scripts/test.sh                       # runs all tests
#   /scripts/test.sh -pl <module>          # (Java/Maven) tests specific module(s)
#   /scripts/test.sh <extra-args>          # passes args to the underlying test tool

set -uo pipefail

REPO_DIR="${REPO_DIR:-/workspace/repo}"
LOG_FILE="/tmp/test.log"

source /scripts/detect_project.sh

case "$PROJECT_TYPE" in
    java-maven)
        if [ ! -d "$PROJECT_DIR" ]; then
            echo "ERROR: Build directory not found: $PROJECT_DIR"
            exit 1
        fi
        cd "$PROJECT_DIR"

        echo "Running tests: mvn test $*"
        echo "(full output in $LOG_FILE)"

        mvn test "$@" > "$LOG_FILE" 2>&1
        EXIT_CODE=$?

        if [ $EXIT_CODE -eq 0 ]; then
            echo ""
            echo "TESTS PASSED"
            grep -E "^\[INFO\] Tests run:|^\[INFO\] BUILD" "$LOG_FILE" | tail -10
        else
            echo ""
            echo "TESTS FAILED (exit code $EXIT_CODE)"
            echo ""
            echo "=== Failed Tests ==="
            grep -E "^\[ERROR\].*Tests run:|^\[ERROR\].*FAILURE|<<< FAILURE|<<< ERROR" "$LOG_FILE" | head -20
            echo ""
            echo "=== Failure Details ==="
            sed -n '/\[ERROR\] Failed tests:/,/\[ERROR\] Tests run:/p' "$LOG_FILE" | head -40
            echo ""
            echo "=== Last 15 lines ==="
            tail -15 "$LOG_FILE"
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

        echo "Running tests with Gradle (full output in $LOG_FILE)..."
        $GRADLE_CMD test "$@" > "$LOG_FILE" 2>&1
        EXIT_CODE=$?

        if [ $EXIT_CODE -eq 0 ]; then
            echo "TESTS PASSED"
        else
            echo "TESTS FAILED (exit code $EXIT_CODE)"
            echo ""
            echo "=== Last 30 lines ==="
            tail -30 "$LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    python)
        cd "$PROJECT_DIR"

        echo "Running Python tests (full output in $LOG_FILE)..."

        # Detect test runner
        if command -v pytest >/dev/null 2>&1 || python3 -m pytest --version >/dev/null 2>&1; then
            echo "Using pytest"
            python3 -m pytest "$@" -v > "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        elif [ -f "manage.py" ]; then
            echo "Using Django test runner"
            python3 manage.py test "$@" > "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        else
            echo "Using unittest"
            python3 -m unittest discover "$@" > "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        fi

        if [ $EXIT_CODE -eq 0 ]; then
            echo ""
            echo "TESTS PASSED"
            # Show summary from pytest if available
            grep -E "^(PASSED|FAILED|ERROR|=)" "$LOG_FILE" | tail -5
        else
            echo ""
            echo "TESTS FAILED (exit code $EXIT_CODE)"
            echo ""
            echo "=== Failure Details ==="
            # Show FAILED lines and short test summary from pytest
            grep -E "^(FAILED|ERROR|E )" "$LOG_FILE" | head -20
            echo ""
            echo "=== Last 20 lines ==="
            tail -20 "$LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    node)
        cd "$PROJECT_DIR"

        echo "Running Node.js tests (full output in $LOG_FILE)..."

        if grep -q '"test"' package.json 2>/dev/null; then
            npm test "$@" > "$LOG_FILE" 2>&1
            EXIT_CODE=$?
        else
            echo "WARNING: No test script defined in package.json"
            EXIT_CODE=0
        fi

        if [ $EXIT_CODE -eq 0 ]; then
            echo "TESTS PASSED"
        else
            echo "TESTS FAILED (exit code $EXIT_CODE)"
            echo ""
            echo "=== Last 20 lines ==="
            tail -20 "$LOG_FILE"
        fi
        exit $EXIT_CODE
        ;;

    *)
        echo "WARNING: Unknown project type. No test step."
        echo "TESTS PASSED (skipped — unknown project type)"
        exit 0
        ;;
esac
