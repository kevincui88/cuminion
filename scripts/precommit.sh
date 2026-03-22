#!/bin/bash
# Pre-commit gate — runs build, tests, and lint in sequence.
# ALL must pass before this script exits 0. Use this before `git add && git commit`.
#
# Usage:
#   /scripts/precommit.sh              # auto-detects project type and runs all checks
#   /scripts/precommit.sh -pl profile  # (Java/Maven) override: test only the profile module
#
# This script ensures no steps are skipped. If any step fails, it stops immediately.

set -uo pipefail

REPO_DIR="${REPO_DIR:-/workspace/repo}"
cd "$REPO_DIR"

source /scripts/detect_project.sh

echo "========================================="
echo "  Pre-commit Gate"
echo "  Project type: ${PROJECT_TYPE}"
echo "  Args: ${*:-none}"
echo "  $(date)"
echo "========================================="

# --- Step 1: Build ---
echo ""
echo "[1/3] Building project..."
/scripts/build.sh "$@"
if [ $? -ne 0 ]; then
    echo ""
    echo "GATE FAILED at step 1/3: Build failed. Fix build errors before committing."
    exit 1
fi

# --- Step 2: Tests ---
echo ""
echo "[2/3] Running tests..."
/scripts/test.sh "$@"
if [ $? -ne 0 ]; then
    echo ""
    echo "GATE FAILED at step 2/3: Tests failed. Fix test failures before committing."
    exit 1
fi

# --- Step 3: Format ---
echo ""
echo "[3/3] Formatting code..."
/scripts/lint.sh
if [ $? -ne 0 ]; then
    echo ""
    echo "GATE FAILED at step 3/3: Formatting failed. Check /tmp/lint.log."
    exit 1
fi

echo ""
echo "========================================="
echo "  GATE PASSED — all checks succeeded"
echo "  Ready to commit."
echo "========================================="
exit 0
