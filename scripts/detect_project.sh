#!/bin/bash
# Detect the project type and set variables for build/test/lint commands.
# This script is sourced by other scripts to determine the project type.
#
# Sets the following variables:
#   PROJECT_TYPE   - "java-maven", "java-gradle", "python", "node", "unknown"
#   PROJECT_DIR    - The directory containing the project root (build files)
#
# The detection is based on the presence of build files in the repo.

REPO_DIR="${REPO_DIR:-/workspace/repo}"

detect_project_type() {
    # Check for Java (Maven) — supports both root and src/java/ layouts
    if [ -f "${REPO_DIR}/src/java/pom.xml" ]; then
        PROJECT_TYPE="java-maven"
        PROJECT_DIR="${REPO_DIR}/src/java"
        return
    fi
    if [ -f "${REPO_DIR}/pom.xml" ]; then
        PROJECT_TYPE="java-maven"
        PROJECT_DIR="${REPO_DIR}"
        return
    fi

    # Check for Java (Gradle) — supports both root and src/java/ layouts
    if [ -f "${REPO_DIR}/src/java/build.gradle" ] || [ -f "${REPO_DIR}/src/java/build.gradle.kts" ]; then
        PROJECT_TYPE="java-gradle"
        PROJECT_DIR="${REPO_DIR}/src/java"
        return
    fi
    if [ -f "${REPO_DIR}/build.gradle" ] || [ -f "${REPO_DIR}/build.gradle.kts" ]; then
        PROJECT_TYPE="java-gradle"
        PROJECT_DIR="${REPO_DIR}"
        return
    fi

    # Check for Python
    if [ -f "${REPO_DIR}/pyproject.toml" ] || [ -f "${REPO_DIR}/setup.py" ] || [ -f "${REPO_DIR}/setup.cfg" ]; then
        PROJECT_TYPE="python"
        PROJECT_DIR="${REPO_DIR}"
        return
    fi
    # Also check for requirements.txt as a fallback
    if [ -f "${REPO_DIR}/requirements.txt" ]; then
        PROJECT_TYPE="python"
        PROJECT_DIR="${REPO_DIR}"
        return
    fi

    # Check for Node.js
    if [ -f "${REPO_DIR}/package.json" ]; then
        PROJECT_TYPE="node"
        PROJECT_DIR="${REPO_DIR}"
        return
    fi

    PROJECT_TYPE="unknown"
    PROJECT_DIR="${REPO_DIR}"
}

detect_project_type
