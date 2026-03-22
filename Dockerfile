FROM ubuntu:24.04

# Prevent interactive prompts during package installation
ENV DEBIAN_FRONTEND=noninteractive

# Install system dependencies + Node.js + Java + build tools in one layer
# Uses Ubuntu's built-in nodejs package (v18) which is sufficient for AI CLI tools
RUN apt-get update && apt-get install -y \
    curl \
    git \
    openssh-client \
    jq \
    build-essential \
    python3 \
    python3-pip \
    ca-certificates \
    gnupg \
    nodejs \
    npm \
    unzip \
    wget \
    socat \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Install JDK 21 (latest LTS) for building Java projects
# Symlink to arch-agnostic path so JAVA_HOME works on both amd64 and arm64
RUN apt-get update && apt-get install -y openjdk-21-jdk && rm -rf /var/lib/apt/lists/* \
    && ln -s /usr/lib/jvm/java-21-openjdk-$(dpkg --print-architecture) /usr/lib/jvm/java-21
ENV JAVA_HOME=/usr/lib/jvm/java-21
ENV PATH="${JAVA_HOME}/bin:${PATH}"

# Install Maven 3.9.9
ARG MAVEN_VERSION=3.9.9
RUN curl -ksL "https://archive.apache.org/dist/maven/maven-3/${MAVEN_VERSION}/binaries/apache-maven-${MAVEN_VERSION}-bin.tar.gz" \
    | tar -xz -C /opt \
    && ln -s /opt/apache-maven-${MAVEN_VERSION}/bin/mvn /usr/local/bin/mvn
ENV MAVEN_HOME=/opt/apache-maven-${MAVEN_VERSION}

# Install Gradle 8.12 (gradlew in repos will use its own version, this is a fallback)
ARG GRADLE_VERSION=8.12
RUN curl -ksL "https://services.gradle.org/distributions/gradle-${GRADLE_VERSION}-bin.zip" -o /tmp/gradle.zip \
    && unzip -q /tmp/gradle.zip -d /opt \
    && ln -s /opt/gradle-${GRADLE_VERSION}/bin/gradle /usr/local/bin/gradle \
    && rm /tmp/gradle.zip

# Install GitHub CLI via direct .deb download
RUN ARCH=$(dpkg --print-architecture) \
    && GH_VERSION=$(curl -ksL https://api.github.com/repos/cli/cli/releases/latest | grep '"tag_name"' | sed 's/.*"v\(.*\)".*/\1/') \
    && curl -ksL "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_${ARCH}.deb" -o /tmp/gh.deb \
    && dpkg -i /tmp/gh.deb \
    && rm /tmp/gh.deb

# Install Python dev tools (pre-commit, pytest, common formatters)
RUN pip3 install --break-system-packages pre-commit pytest ruff black

# Install google-java-format for Java code formatting
ARG GJF_VERSION=1.25.2
RUN curl -ksL "https://github.com/google/google-java-format/releases/download/v${GJF_VERSION}/google-java-format-${GJF_VERSION}-all-deps.jar" \
    -o /opt/google-java-format.jar

# Install AI coding CLI tools based on selected provider (default: all)
ARG AI_PROVIDER=all
RUN if [ "$AI_PROVIDER" = "anthropic" ] || [ "$AI_PROVIDER" = "all" ]; then \
        echo "Installing Claude Code CLI..." && \
        npm install -g @anthropic-ai/claude-code; \
    fi && \
    if [ "$AI_PROVIDER" = "openai" ] || [ "$AI_PROVIDER" = "all" ]; then \
        echo "Installing Codex CLI..." && \
        npm install -g @openai/codex; \
    fi && \
    if [ "$AI_PROVIDER" = "google" ] || [ "$AI_PROVIDER" = "all" ]; then \
        echo "Installing Gemini CLI..." && \
        npm install -g @anthropic-ai/claude-code@gemini; \
    fi

# Install Playwright MCP server and Chromium with system deps (for UI testing mode)
# PLAYWRIGHT_BROWSERS_PATH ensures browsers are installed to a shared location
# accessible by the non-root user at runtime.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright-browsers
RUN npm install -g playwright @playwright/mcp \
    && npx playwright install --with-deps chromium \
    && chmod -R o+rx /opt/playwright-browsers

# Set up workspace
RUN mkdir -p /workspace /scripts

# Copy all scripts (runner + build/test/lint wrappers)
COPY scripts/ /scripts/
RUN chmod +x /scripts/*.sh && chmod +x /scripts/providers/*.sh 2>/dev/null || true

# Configure git defaults
RUN git config --global user.name "Cuminion" \
    && git config --global user.email "cuminion@example.com" \
    && git config --global init.defaultBranch main

# Install Docker CLI (for TestContainers — uses the host Docker socket mounted at runtime)
RUN ARCH=$(uname -m) \
    && if [ "$ARCH" = "aarch64" ]; then ARCH="aarch64"; elif [ "$ARCH" = "x86_64" ]; then ARCH="x86_64"; fi \
    && curl -ksL "https://download.docker.com/linux/static/stable/${ARCH}/docker-27.5.1.tgz" -o /tmp/docker.tgz \
    && tar -xzf /tmp/docker.tgz --strip-components=1 -C /usr/local/bin docker/docker \
    && rm /tmp/docker.tgz \
    && docker --version

# Create non-root user (some AI CLIs refuse to run as root)
RUN useradd -m -s /bin/bash cuminion \
    && chown -R cuminion:cuminion /workspace /scripts

# Configure SSH for both root (used during git clone) and cuminion user
RUN mkdir -p /root/.ssh \
    && echo "Host github.com\n  StrictHostKeyChecking no\n  UserKnownHostsFile /dev/null" > /root/.ssh/config \
    && mkdir -p /home/cuminion/.ssh \
    && echo "Host github.com\n  StrictHostKeyChecking no\n  UserKnownHostsFile /dev/null" > /home/cuminion/.ssh/config \
    && chown -R cuminion:cuminion /home/cuminion/.ssh

# Configure git for the cuminion user
RUN su - cuminion -c 'git config --global user.name "Cuminion" && git config --global user.email "cuminion@example.com" && git config --global init.defaultBranch main && git config --global transfer.hideRefs false && git config --global advice.detachedHead false'

USER cuminion
WORKDIR /workspace

# Keep container running (entrypoint waits for work)
CMD ["tail", "-f", "/dev/null"]
