set shell := ["bash", "-c"]

slug := "openpipe"
envvar_prefix := "OPENPIPE"
api_port := "1234"

current_version := `grep -m 1 '^version' pyproject.toml | tr -s ' ' | tr -d '"' | tr -d "'" | cut -d' ' -f3`
current_uid := `id -u $USER`
current_gid := `id -g $USER`
current_user := current_uid + ":" + current_gid
rootdir := justfile_directory()

image_name := env('IMAGE_NAME', slug)
image_version := env('IMAGE_VERSION', current_version)

# Run node tooling through the Nix dev shell unless we are already inside it (direnv does this for you).
nix_wrap := `if [ -n "${IN_NIX_SHELL:-}" ] || ! command -v nix >/dev/null 2>&1; then echo ""; else echo "nix develop --command"; fi`

# HELP AND INFORMATION
##############################################################################

# List available recipes
[group('help')]
default:
    @just --list

# Show current project version
[group('help')]
version:
    @echo {{current_version}}

# ENVIRONMENT SETUP
##############################################################################

# Check if Nix is installed (flakes enabled)
[group('setup')]
check-nix:
    #!/usr/bin/env bash
    if ! command -v nix >/dev/null 2>&1; then
        echo "Nix is not installed. Install it from https://install.determinate.systems/ (or https://nixos.org/download)."
        echo "Nix is optional for day-to-day work (uv is enough) but required for 'just nix-*' and reproducible builds."
        exit 1
    fi

# Check if direnv is installed
[group('setup')]
check-direnv:
    #!/usr/bin/env bash
    if ! command -v direnv &> /dev/null; then
        echo "Direnv is not installed. Please install direnv first."
        exit 1
    fi

# Check if git-lfs is installed
[group('setup')]
check-git-lfs:
    #!/usr/bin/env bash
    if ! command -v git-lfs &> /dev/null; then
        echo "Git LFS is not installed. Please install Git LFS first."
        echo "Visit: https://git-lfs.github.io/ for installation instructions"
        exit 1
    fi

# Set up development environment (.env, uv.lock, virtualenv, frontend dependencies)
[group('setup')]
setup-env:
    #!/usr/bin/env bash
    set -euo pipefail
    echo "Setting up development environment..."

    # Copy .env.example to .env if .env doesn't exist
    if [[ ! -f ".env" ]] && [[ -f ".env.example" ]]; then
        echo "Copying .env.example to .env..."
        cp .env.example .env
    fi

    # uv is the Python package manager (provided by the Nix dev shell when Nix is used)
    if ! command -v uv >/dev/null 2>&1; then
        echo "ERROR: uv is not available."
        echo "Either enter the Nix shell ('nix develop' / direnv) or install uv: https://docs.astral.sh/uv/"
        exit 1
    fi

    # Create lock file if it doesn't exist
    if [[ ! -f "uv.lock" ]]; then
        echo "Creating uv.lock file..."
        just env-lock
    fi

    # Create/sync virtual environment
    if [[ ! -d ".venv" ]] || ! uv run python --version >/dev/null 2>&1; then
        echo "Creating virtual environment..."
        just env-sync
    fi

    # Frontend dependencies (npm from Nix)
    if [[ ! -d "frontend/node_modules" ]]; then
        just frontend-install
    fi

# Set up git-lfs tracking
[group('setup')]
setup-git-lfs: check-git-lfs
    @git lfs install
    @git lfs track --lockable

# Set up git hooks: fast checks on commit, lint + security audits on push
[group('setup')]
setup-git: setup-git-lfs
    @pre-commit install -t pre-commit -t pre-push
    @just hooks-run

# Run every git hook (both stages) against all files, exactly as CI does
[group('setup')]
hooks-run:
    pre-commit run --all-files --hook-stage pre-commit
    pre-commit run --all-files --hook-stage pre-push

# Set up complete project environment
[group('setup')]
setup: setup-env
    @echo "Setup complete."
    @echo "If you want to use git:"
    @echo "  git init . --initial-branch=main && git add ."
    @echo "  just setup-git"
    @echo "If you use Nix: 'git add' your files first (flakes only see tracked files), then 'just nix-build'."

# Clean Python caches and build artifacts
[group('setup')]
clean:
    #!/usr/bin/env bash
    rm -rf .pytest_cache
    rm -rf build/
    rm -rf dist/
    rm -rf public/
    rm -rf docs/_build
    rm -rf *.egg-info
    rm -f result result-*
    find . -name "__pycache__" -type d -not -path "./frontend/node_modules/*" -exec rm -rf {} + 2>/dev/null || true
    find . -name "*.pyc" -delete 2>/dev/null || true
    find . -name "*.pyo" -delete 2>/dev/null || true

# Clean virtual environment (and node_modules)
[group('setup')]
clean-env:
    #!/usr/bin/env bash
    if [[ -d ".venv" ]]; then
        echo "Removing .venv directory..."
        rm -rf .venv
        echo "Virtual environment removed."
    else
        echo "No .venv directory found."
    fi
    rm -rf frontend/node_modules

# DEPENDENCY MANAGEMENT - PYTHON (uv)
##############################################################################
# uv.lock is the source of truth for Python packages; Nix reads it via uv2nix.

# Lock dependencies to specific versions (pass extra args)
[group('deps')]
env-lock *args="":
    uv lock {{args}}

# Sync dependencies with lockfile (pass extra args)
[group('deps')]
env-sync *args="":
    uv sync {{args}}

# List installed dependencies (pass extra args)
[group('deps')]
env-list *args="":
    uv tree {{args}}

# Add dependencies (add --group dev or --group docs for non-production dependencies)
[group('deps')]
env-add *args:
    #!/usr/bin/env bash
    if [[ -z "{{args}}" ]]; then
        echo "Usage: just env-add [--group GROUP] package1 package2 ..."
        echo "Examples:"
        echo "  just env-add requests fastapi           # Add production dependencies"
        echo "  just env-add --group dev pytest ruff    # Add development dependencies"
        echo "  just env-add --group docs mkdocs        # Add documentation dependencies"
        exit 1
    fi
    uv add {{args}}

# Update Python dependencies (add package names to update only those)
[group('deps')]
env-update *args="":
    #!/usr/bin/env bash
    if [[ -z "{{args}}" ]]; then
        echo "Updating all Python dependencies..."
        uv lock --upgrade
    else
        echo "Updating with args: {{args}}"
        uv lock --upgrade-package {{args}}
    fi
    echo "uv.lock changed? 'just nix-build' verifies Nix still builds with it."

# Update backend (Python) dependencies; same as env-update (usage: just backend-update [package...])
[group('deps')]
backend-update *args="": (env-update args)

# Update everything: Python (uv), frontend (npm) and Nix inputs
[group('deps')]
update-deps: backend-update frontend-update nix-update

# SYSTEM PACKAGES AND REPRODUCIBLE BUILDS - NIX
##############################################################################
# flake.nix owns system packages (devShell), the Nix build and the Nix-built OCI image.
# Flakes only see git-tracked files: 'git add' new files before running nix-* recipes.

# Enter the Nix development shell (same toolchain as CI)
[group('nix')]
nix-shell: check-nix
    nix develop

# Build the project reproducibly with Nix (result -> ./result)
[group('nix')]
nix-build target="default": check-nix
    nix build .#{{target}} --print-build-logs

# Run the project through Nix (arguments are forwarded)
[group('nix')]
nix-run *args="": check-nix
    nix run . -- {{args}}

# Run every Nix check (package build, tests, ...)
[group('nix')]
nix-check: check-nix
    nix flake check --print-build-logs

# Format flake.nix with nixfmt
[group('nix')]
nix-fmt: check-nix
    nix fmt

# Lint Nix files (nixfmt, statix, deadnix)
[group('nix')]
nix-lint: check-nix
    nix develop --command bash -c 'nixfmt --check $(git ls-files "*.nix") && statix check . && deadnix --fail .'

# Update Nix inputs: system packages, toolchains (usage: just nix-update [input])
[group('nix')]
nix-update *inputs="": check-nix
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -z "{{inputs}}" ]]; then
        python3 {{justfile_directory()}}/scripts/nix_update_aged.py
    else
        python3 {{justfile_directory()}}/scripts/nix_update_aged.py {{inputs}}
    fi
    git --no-pager diff --stat flake.lock || true
    echo "Verify the update with: just nix-check"

# Verify uv.lock is in sync with pyproject.toml (required for the Nix build)
[group('nix')]
nix-lock-check:
    uv lock --check

# Show host platform and which Nix system it maps to (linux/macOS, x86_64/arm64)
[group('nix')]
platform-info:
    #!/usr/bin/env bash
    os=$(uname -s | tr '[:upper:]' '[:lower:]'); arch=$(uname -m)
    case "$arch" in arm64|aarch64) arch=aarch64 ;; amd64|x86_64) arch=x86_64 ;; esac
    echo "Host:        $(uname -s) $(uname -m)"
    echo "Nix system:  ${arch}-${os/darwin/darwin}"
    echo "Supported:   x86_64-linux aarch64-linux x86_64-darwin aarch64-darwin"
    command -v nix >/dev/null 2>&1 && nix --version || echo "Nix:         not installed"

# Show flake outputs and pinned inputs
[group('nix')]
nix-info: check-nix
    nix flake show
    nix flake metadata

# Garbage-collect old Nix store paths
[group('nix')]
nix-gc: check-nix
    nix store gc

# Build the OCI image with Nix (linux; on macOS needs a linux builder)
[group('nix')]
nix-docker-build: check-nix
    nix build .#docker --print-build-logs

# Push the Nix-built image to a registry without Docker (skopeo from Nix). Usage: just nix-docker-push ghcr.io/me/app:1.0.0
[group('nix')]
nix-docker-push destination: nix-docker-build
    nix run nixpkgs#skopeo -- copy docker-archive:result docker://{{destination}}

# Build the OCI image with Nix and load it into the local Docker daemon (needs Docker; the push recipe above does not)
[group('nix')]
nix-docker-load: nix-docker-build
    docker load < result

# DEPENDENCY MANAGEMENT - FRONTEND (npm provided by Nix, no global install)
##############################################################################
# frontend/package-lock.json is the source of truth; Nix builds from it (no extra hash to maintain).

# Install frontend dependencies from the lockfile
[group('deps')]
frontend-install:
    cd frontend && {{nix_wrap}} npm ci

# Start the Vite dev server (proxies /api to the FastAPI dev server)
[group('deps')]
frontend-dev *args="":
    cd frontend && {{nix_wrap}} npm run dev -- {{args}}

# Build the production frontend bundle (frontend/dist)
[group('deps')]
frontend-build:
    cd frontend && {{nix_wrap}} npm run build

# Lint the frontend with Biome
[group('deps')]
frontend-lint:
    cd frontend && {{nix_wrap}} npm run lint

# Format the frontend with Biome
[group('deps')]
frontend-format:
    cd frontend && {{nix_wrap}} npm run format

# Run frontend unit tests
[group('deps')]
frontend-test *args="":
    cd frontend && {{nix_wrap}} npm test -- {{args}}

# Add frontend dependencies (usage: just frontend-add [-D] package ...)
[group('deps')]
frontend-add *args:
    cd frontend && {{nix_wrap}} npm install {{args}}

# Update frontend dependencies to the latest allowed versions
[group('deps')]
frontend-update:
    cd frontend && {{nix_wrap}} npm update

# Refresh frontend/package-lock.json without installing
[group('deps')]
frontend-lock:
    cd frontend && {{nix_wrap}} npm install --package-lock-only

# VERSIONING
##############################################################################

# Bump version (usage: just version-bump MAJOR|MINOR|PATCH or just version-bump 1.2.3)
[group('release')]
version-bump increment *extra_args="":
    #!/usr/bin/env bash
    if [[ -z "{{increment}}" ]]; then
        echo "Usage: just version-bump MAJOR|MINOR|PATCH [extra_args]"
        echo "   or: just version-bump 1.2.3 [extra_args]"
        exit 1
    fi

    increment="{{increment}}"
    extra_args="{{extra_args}}"

    if [[ "$increment" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        # Specific version format (e.g., 1.2.3)
        uv run cz bump "$increment" $extra_args
    else
        # Increment type (MAJOR, MINOR, PATCH)
        uv run cz bump --increment "$increment" $extra_args
    fi
# CODE QUALITY AND TESTING
##############################################################################

# Run small and medium tests (plus frontend tests)
[group('quality')]
test: test-s test-m frontend-test

# Run small tests (pass extra args, e.g. coverage flags)
[group('quality')]
test-s *args="":
    #!/usr/bin/env bash
    uv run pytest tests/small \
        --html=docs/_build/test-reports/small-test/index.html \
        --junitxml=docs/_build/test-reports/small-test/junit.xml \
        -o junit_suite_name=small-test \
        {{args}}

# Run medium tests (pass extra args, e.g. coverage flags)
[group('quality')]
test-m *args="":
    #!/usr/bin/env bash
    if [[ ! -d tests/medium ]]; then
        echo "No medium tests in this project type; skipping."
        exit 0
    fi
    uv run pytest tests/medium \
        --gherkin-terminal-reporter \
        --html=docs/_build/test-reports/medium-test/index.html \
        --junitxml=docs/_build/test-reports/medium-test/junit.xml \
        -o junit_suite_name=medium-test \
        {{args}}

# Run large tests (no coverage - these run against deployed systems)
[group('quality')]
test-l *args="":
    #!/usr/bin/env bash
    if [[ ! -d tests/large ]]; then
        echo "No large tests in this project type; skipping."
        exit 0
    fi
    uv run pytest tests/large \
        --html=docs/_build/test-reports/large-test/index.html \
        --junitxml=docs/_build/test-reports/large-test/junit.xml \
        -o junit_suite_name=large-test \
        {{args}}

# Run small and medium tests with combined coverage report
[group('quality')]
coverage:
    #!/usr/bin/env bash
    set -euo pipefail

    echo "Running small tests with coverage..."
    COVERAGE_FILE=docs/_build/coverage/small-test/.coverage \
    just test-s \
        --cov src \
        --cov-report term-missing \
        --cov-report html:docs/_build/coverage/small-test \
        --cov-report xml:docs/_build/coverage/small-test/coverage.xml

    if [[ -d tests/medium ]]; then
        echo "Running medium tests with coverage..."
        COVERAGE_FILE=docs/_build/coverage/medium-test/.coverage \
        just test-m \
            --cov src \
            --cov-report term \
            --cov-report html:docs/_build/coverage/medium-test \
            --cov-report xml:docs/_build/coverage/medium-test/coverage.xml
    fi

    echo "Generating combined coverage report..."
    uv run coverage combine --keep docs/_build/coverage/*/.coverage
    uv run coverage report --fail-under=90
    uv run coverage html -d docs/_build/coverage/total
    uv run coverage xml -o docs/_build/coverage/total/coverage.xml

# Format code with ruff (pass extra args)
[group('quality')]
format *args="":
    uv run ruff format {{args}} .

# Lint code with ruff and Biome (pass extra args)
[group('quality')]
lint *args="":
    #!/usr/bin/env bash
    if ! uv run ruff check {{args}} src; then
        echo ""
        echo "Linting failed! Review the changes and/or use --fix and/or --unsafe-fixes for auto-repair"
        echo "Examples:"
        echo "  just lint --fix                  # Apply safe fixes"
        echo "  just lint --fix --unsafe-fixes   # Apply all available fixes"
        exit 1
    fi
    just frontend-lint

# Static security analysis of the source code with bandit (pass extra args). Dependencies: just audit
[group('quality')]
security *args="":
    uv run bandit -v -r src/openpipe {{args}}

# Run all code quality checks
[group('quality')]
check: format lint

# SECURITY AUDITS - DEPENDENCIES AND SYSTEM PACKAGES
##############################################################################
# Three layers are audited, matching who owns them (see docs/guides/security.md):
#   Python (uv.lock) -> pip-audit    Frontend (package-lock.json) -> npm audit
#   System/Nix closure -> vulnix     Everything on disk -> trivy (lockfiles, secrets, misconfig)

trivy := `command -v trivy >/dev/null 2>&1 && echo trivy || echo "nix run nixpkgs#trivy --"`
gitleaks := `command -v gitleaks >/dev/null 2>&1 && echo gitleaks || echo "nix run nixpkgs#gitleaks --"`

# Audit Python dependencies from uv.lock for known vulnerabilities (pip-audit, PyPI advisory DB + OSV)
[group('security')]
audit-python *args="":
    #!/usr/bin/env bash
    set -euo pipefail
    req=$(mktemp)
    trap 'rm -f "$req"' EXIT
    uv export --frozen --no-emit-project --all-groups -o "$req" >/dev/null
    uv run pip-audit --requirement "$req" --disable-pip --progress-spinner off {{args}}

# Audit frontend dependencies from package-lock.json (fails on moderate or worse)
[group('security')]
audit-frontend level="moderate":
    cd frontend && {{nix_wrap}} npm audit --audit-level {{level}}

# Audit the runtime closure of the Nix build (what ships) with vulnix. Python wheels are left to pip-audit; fails on CVSS >= min_score
[group('security')]
audit-system target="default" min_score="7.0": check-nix
    #!/usr/bin/env bash
    set -euo pipefail
    path=$(nix build .#{{target}} --no-link --print-out-paths | head -1)
    python3 scripts/audit_system.py "$path" --min-score {{min_score}}

# Audit the development shell closure (host tooling: python, uv, just, node, ...). Informational: not part of `just audit`
[group('security')]
audit-system-dev min_score="9.0": check-nix
    #!/usr/bin/env bash
    set -euo pipefail
    system=$(nix eval --impure --raw --expr builtins.currentSystem)
    path=$(nix build ".#devShells.${system}.default" --no-link --print-out-paths | head -1)
    python3 scripts/audit_system.py "$path" --min-score {{min_score}}

# Scan lockfiles, secrets and misconfigurations in the working tree with trivy (HIGH/CRITICAL fail)
[group('security')]
audit-fs *args="":
    {{trivy}} fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL --exit-code 1 --skip-dirs node_modules,.venv,docs/_build {{args}} .

# Scan the git history and working tree for committed secrets (gitleaks)
[group('security')]
audit-secrets:
    {{gitleaks}} detect --source . --no-banner --redact

# Scan a built image for OS and library vulnerabilities (builds the Docker image first)
[group('security')]
audit-image: docker-build
    {{trivy}} image --severity HIGH,CRITICAL --exit-code 1 {{image_name}}:{{image_version}}

# Run every dependency/system audit: code (bandit), Python, frontend, system closure, secrets, filesystem
[group('security')]
audit:
    #!/usr/bin/env bash
    set -uo pipefail
    failed=()
    run() { echo ""; echo "=== just $*"; just "$@" || failed+=("$*"); }
    run security
    run audit-python
    run audit-frontend
    if command -v nix >/dev/null 2>&1; then run audit-system; else echo "(skipping Nix closure audit: nix not installed)"; fi
    run audit-secrets
    run audit-fs
    echo ""
    if [[ ${#failed[@]} -gt 0 ]]; then
        echo "Audit FAILED: ${failed[*]}"; exit 1
    fi
    echo "Audit passed."

# DOCUMENTATION
##############################################################################

# Build complete documentation
[group('docs')]
docs: docs-generate-openapi docs-build

# Build documentation site (pass extra args)
[group('docs')]
docs-build *args="":
    uv run mkdocs build --verbose --strict {{args}}

# Generate OpenAPI documentation (pass extra args)
[group('docs')]
docs-generate-openapi *args="":
    uv run python scripts/gen_openapi_implemented.py {{args}}

# Serve documentation locally (pass extra args)
[group('docs')]
docs-serve *args="":
    uv run mkdocs serve --dev-addr=0.0.0.0:8001 --verbose {{args}}

# BUILD AND DEPLOYMENT
##############################################################################

# Build Python package distribution (wheel + sdist, pass extra args)
[group('develop')]
dist *args="":
    uv build {{args}}

# Publish the distribution (needs UV_PUBLISH_TOKEN)
[group('develop')]
publish *args="":
    uv publish {{args}}

# Serve the API locally with reload (pass extra args)
[group('develop')]
serve *args="":
    #!/usr/bin/env bash
    set -euo pipefail
    # act, gitlab-ci-local, docker and git come from the Nix dev shell: fail now instead of in the first run.
    {{nix_wrap}} bash -c 'for tool in git act gitlab-ci-local docker; do command -v "$tool" >/dev/null || { echo "error: $tool not found: run inside nix develop (direnv) or install it" >&2; exit 1; }; done'
    exec {{nix_wrap}} uv run uvicorn src.openpipe.app:app --reload --reload-dir src --port {{api_port}} {{args}}

# Run API and frontend dev servers together (Ctrl+C stops both)
[group('develop')]
dev:
    #!/usr/bin/env bash
    set -euo pipefail
    trap 'kill 0' EXIT
    just serve &
    just frontend-dev &
    wait

# DOCKER OPERATIONS
##############################################################################
# Docker is the portable path (any CI); Nix builds an equivalent image: just nix-docker-build.

# Start docker services
[group('docker')]
docker-start containers="":
    #!/usr/bin/env bash
    if [[ -z "{{containers}}" ]]; then
        echo "Starting all docker-compose.*.yml services..."
        for compose_file in docker/docker-compose.*.yml; do
            if [[ -f "$compose_file" ]] && [[ "$compose_file" != "docker/docker-compose-dev.yml" ]]; then
                echo "Starting $compose_file..."
                ROOTDIR={{rootdir}} \
                    docker compose -f "$compose_file" \
                    up -d --remove-orphans
            fi
        done
    else
        IFS='+' read -ra container_array <<< "{{containers}}"
        for container in "${container_array[@]}"; do
            compose_file="docker/docker-compose.${container}.yml"
            if [[ -f "$compose_file" ]]; then
                echo "Starting $compose_file..."
                ROOTDIR={{rootdir}} \
                    docker compose -f "$compose_file" \
                    up -d --remove-orphans
            fi
        done
    fi

# Stop docker services
[group('docker')]
docker-stop containers="":
    #!/usr/bin/env bash
    if [[ -z "{{containers}}" ]]; then
        echo "Stopping all docker-compose.*.yml services..."
        for compose_file in docker/docker-compose.*.yml; do
            if [[ -f "$compose_file" ]] && [[ "$compose_file" != "docker/docker-compose-dev.yml" ]]; then
                echo "Stopping $compose_file..."
                ROOTDIR={{rootdir}} \
                    docker compose -f "$compose_file" \
                    rm -f -s -v
            fi
        done
    else
        IFS='+' read -ra container_array <<< "{{containers}}"
        for container in "${container_array[@]}"; do
            compose_file="docker/docker-compose.${container}.yml"
            if [[ -f "$compose_file" ]]; then
                echo "Stopping $compose_file..."
                ROOTDIR={{rootdir}} \
                    docker compose -f "$compose_file" \
                    rm -f -s -v
            fi
        done
    fi

# Run command in docker container
[group('docker')]
docker-run *args="":
    #!/usr/bin/env bash
    if [[ -z "{{args}}" ]]; then
        cmd="just --list"
    else
        cmd="{{args}}"
    fi

    echo "Running command in container: $cmd"
    ROOTDIR={{rootdir}} \
        docker compose -f docker/docker-compose-dev.yml \
        run --rm --remove-orphans \
        {{slug}}-dev bash -c "$cmd"

# Open shell in docker container
[group('docker')]
docker-shell:
    #!/usr/bin/env bash
    ROOTDIR={{rootdir}} \
        docker compose -f docker/docker-compose-dev.yml \
        run --rm {{slug}}-dev /bin/bash

# Lint Dockerfile
[group('docker')]
docker-lint:
    docker run --rm -i \
        hadolint/hadolint \
        hadolint - < docker/Dockerfile

# Build production docker image
[group('docker')]
docker-build revision="local-dev":
    #!/usr/bin/env bash
    DOCKER_BUILDKIT=1 docker build --pull -f docker/Dockerfile \
        --progress=plain \
        --build-arg VERSION={{image_version}} \
        --build-arg REVISION={{revision}} \
        --build-arg BUILD_DATE=$(date -u +'%Y-%m-%dT%H:%M:%SZ') \
        -t {{image_name}}:{{image_version}} \
        .
    echo "Image built: {{image_name}}:{{image_version}}"
    echo "Run the container to test with: docker run -p {{api_port}}:{{api_port}} {{image_name}}:{{image_version}}"
    echo "Or inspect it from bash: docker run -it -p {{api_port}}:{{api_port}} --entrypoint /bin/bash {{image_name}}:{{image_version}}"

# Build (and with PUSH=1 push) a linux/amd64 + linux/arm64 image with buildx
[group('docker')]
docker-build-multiarch registry="" revision="local-dev":
    #!/usr/bin/env bash
    set -euo pipefail
    tag="{{image_name}}:{{image_version}}"
    [[ -n "{{registry}}" ]] && tag="{{registry}}/$tag"
    docker buildx build --platform linux/amd64,linux/arm64 -f docker/Dockerfile \
        --build-arg VERSION={{image_version}} \
        --build-arg REVISION={{revision}} \
        --build-arg BUILD_DATE=$(date -u +'%Y-%m-%dT%H:%M:%SZ') \
        -t "$tag" ${PUSH:+--push} .
    echo "Built $tag for linux/amd64 and linux/arm64 (set PUSH=1 to push)."

# OPENPIPE: CONTAINER LIFECYCLE (docker compose, docker/docker-compose.example.yml)
##############################################################################
# `just image` once, then `just up`. The container is called `openpipe`; the UI is on http://localhost:1234.

compose_file := env('OPENPIPE_COMPOSE_FILE', rootdir + "/docker/docker-compose.example.yml")
compose := "ROOTDIR=" + rootdir + " docker compose -f " + compose_file
# Run a command in the running container; allocates a TTY only when stdin is one.
dx := "docker exec $([ -t 0 ] && echo -it || echo -i) openpipe"
api_url := env('OPENPIPE_API_URL', "http://localhost:" + api_port)

# Build the image with Nix and stream it into the local Docker daemon (fast: no tarball, unchanged layers are skipped)
[group('openpipe: container')]
image: check-nix
    $(nix build .#docker-stream --no-link --print-out-paths --print-build-logs) | docker load

# Start OpenPipe in the background (compose); then open http://localhost:1234
[group('openpipe: container')]
up *args="":
    {{compose}} up -d --remove-orphans {{args}}
    @echo "OpenPipe is starting: {{api_url}}  (just logs | just system | just open)"

# Stop and remove the container (volumes are kept)
[group('openpipe: container')]
down *args="":
    {{compose}} down {{args}}

# Restart the container
[group('openpipe: container')]
restart:
    {{compose}} restart

# Follow the logs (optionally of one service, e.g. `just logs openpipe`)
[group('openpipe: container')]
logs service="":
    {{compose}} logs -f --tail 200 {{service}}

# Show the compose services and their health
[group('openpipe: container')]
ps:
    {{compose}} ps

# Open a shell inside the running container
[group('openpipe: container')]
shell:
    {{dx}} bash

# Run any command inside the running container (usage: just exec git --version)
[group('openpipe: container')]
exec *args:
    {{dx}} {{args}}

# AWS SSO login from inside the container, without a browser callback: open the printed URL on ANY device and enter the code
[group('openpipe: container')]
aws-login profile:
    {{dx}} aws sso login --profile {{profile}} --use-device-code

# AWS SSO login on the host (what .envrc/direnv uses). Add --use-device-code for the URL+code flow (no local browser, e.g. over SSH)
[group('openpipe: container')]
aws-login-host profile *args:
    aws sso login --profile {{profile}} {{args}}

# Run the `openpipe` CLI inside the container (usage: just cli runs list)
[group('openpipe: container')]
cli *args:
    {{dx}} openpipe {{args}}

# Run docker inside the container, i.e. the engine that runs your pipelines (usage: just docker-inner ps -a)
[group('openpipe: container')]
docker-inner *args="ps":
    {{dx}} docker {{args}}

# Docker and tool health of the running server (docker mode, git, act, gitlab-ci-local)
[group('openpipe: container')]
system:
    curl -fsS {{api_url}}/api/system | (command -v jq >/dev/null 2>&1 && jq . || cat)

# Open the UI in the default browser
[group('openpipe: container')]
open:
    #!/usr/bin/env bash
    url="{{api_url}}"
    if command -v xdg-open >/dev/null 2>&1; then xdg-open "$url"; elif command -v open >/dev/null 2>&1; then open "$url"; else echo "$url"; fi

# Wipe the state volume (database, runs, settings overrides) so the setup wizard shows again. Asks first.
[confirm("This deletes ALL OpenPipe state (repositories, runs, settings overrides, checkouts). Continue?")]
[group('openpipe: container')]
reset-state:
    {{compose}} down
    docker volume rm openpipe-data || true
    @echo "State wiped. Run 'just up' and the setup wizard starts from scratch."

# Wipe the local dev state (.data/state) used by `just serve`/`just dev`. Asks first.
[confirm("This deletes .data/state (repositories, runs, settings overrides). Continue?")]
[group('openpipe: container')]
reset-state-local:
    rm -rf .data/state
    @echo "Local state wiped."

# Delete every image cached by the inner Docker engine (runner images are re-pulled on the next run). Asks first.
[confirm("This removes all images, stopped containers and volumes of the inner Docker engine. Continue?")]
[group('openpipe: container')]
prune-runner-cache:
    {{dx}} docker system prune -af --volumes

# OPENPIPE: LOCAL CLI (uses the project virtualenv; the server must run for API commands, e.g. `just dev`)
##############################################################################

# Run the openpipe CLI from the working tree (usage: just openpipe runs list)
[group('openpipe: cli')]
openpipe *args:
    uv run openpipe {{args}}

# Detect the pipeline of a path or git URL, in-process (usage: just detect examples/gitlab-ci-demo)
[group('openpipe: cli')]
detect target *args:
    uv run openpipe detect {{target}} {{args}}

# Run a pipeline in-process with local Docker (usage: just run examples/gitlab-ci-demo [--workflow ci.yml] [--job build])
[group('openpipe: cli')]
run target *args:
    uv run openpipe run {{target}} --local {{args}}

# List runs known to the server
[group('openpipe: cli')]
runs *args="":
    uv run openpipe runs list {{args}}

# Show the logs of a run (add --follow to stream)
[group('openpipe: cli')]
run-logs id *args="":
    uv run openpipe runs logs {{id}} {{args}}

# List the followed repositories
[group('openpipe: cli')]
repos:
    uv run openpipe repos list

# Follow a repository (usage: just repo-add https://github.com/me/app main develop; no branches = default)
[group('openpipe: cli')]
repo-add url *branches:
    #!/usr/bin/env bash
    set -euo pipefail
    args=()
    for b in {{branches}}; do args+=(--branch "$b"); done
    uv run openpipe repos add "{{url}}" "${args[@]}"

# Run `act` from the Nix shell (usage: just act -l)
[group('openpipe: cli')]
act *args:
    {{nix_wrap}} act {{args}}

# Run `gitlab-ci-local` from the Nix shell (usage: just gitlab-ci-local --list)
[group('openpipe: cli')]
gitlab-ci-local *args:
    {{nix_wrap}} gitlab-ci-local {{args}}

# OPENPIPE: EXAMPLES AND SMOKE TEST
##############################################################################

# Run the GitHub Actions demo (where = local | container)
[group('openpipe: examples')]
example-github where="local":
    @just _example github-actions-demo {{where}}

# Run the GitLab CI demo (where = local | container)
[group('openpipe: examples')]
example-gitlab where="local":
    @just _example gitlab-ci-demo {{where}}

# Run both example pipelines (where = local | container)
[group('openpipe: examples')]
examples where="local": (example-github where) (example-gitlab where)

# Run one example: local = copy to a temp git repo and run in-process; container = run it through the running container
[private]
_example name where:
    #!/usr/bin/env bash
    set -euo pipefail
    case "{{where}}" in
      local)
        tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
        cp -R "examples/{{name}}/." "$tmp/"
        git -C "$tmp" init -q && git -C "$tmp" add -A
        git -C "$tmp" -c user.name=demo -c user.email=demo@localhost commit -qm demo
        uv run openpipe run "$tmp" --local
        ;;
      container)
        # The compose file mounts OPENPIPE_PROJECTS_DIR (default: the parent of this repository) at /projects.
        base="${OPENPIPE_PROJECTS_DIR:-}"
        if [[ -z "$base" ]]; then rel="/projects/$(basename "{{rootdir}}")"; else rel="/projects"; fi
        {{dx}} openpipe run "$rel/examples/{{name}}" --follow
        ;;
      *) echo "where must be local or container"; exit 1 ;;
    esac

# End-to-end smoke test: image up, /alive, system health, then both examples through the container
[group('openpipe: examples')]
e2e:
    #!/usr/bin/env bash
    set -euo pipefail
    just up
    for _ in $(seq 1 90); do
        curl -fsS "{{api_url}}/alive" >/dev/null 2>&1 && break
        sleep 2
    done
    curl -fsS "{{api_url}}/alive" >/dev/null || { echo "server did not become healthy"; just logs openpipe; exit 1; }
    just system
    just examples container
    echo "e2e passed."

# CLAUDE CODE SKILLS (self-maintaining, see docs/guides/claude-skills.md)
##############################################################################

# Report drift between the project and .claude/skills, with suggestions for new skills
[group('skills')]
skills-check *args="":
    python3 scripts/skills_sync.py check {{args}}

# Print machine-readable suggestions (JSON) for Claude to act on
[group('skills')]
skills-suggest:
    python3 scripts/skills_sync.py suggest

# Record the current project state as reviewed (run after updating skills)
[group('skills')]
skills-snapshot:
    python3 scripts/skills_sync.py snapshot

# Fail when skills are stale (used by CI and pre-push)
[group('skills')]
skills-verify:
    python3 scripts/skills_sync.py check --strict

# TEMPLATE UTILS (copier)
##############################################################################
# This project was generated by a copier template. Template improvements flow in
# with 'copier update', which 3-way merges them with your local changes.

# Inside the Nix shell `copier` is provided by flake.nix; otherwise fall back to uv.
copier := `command -v copier >/dev/null 2>&1 && echo copier || echo "uvx --with copier-templates-extensions copier"`

# Show which template version this project uses and which is the latest
[group('template')]
template-status:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ ! -f ".copier-answers.yml" ]]; then
        echo "No .copier-answers.yml found; this project was not generated from a template."
        exit 1
    fi
    src=$(grep -m1 '^_src_path:' .copier-answers.yml | sed -E 's/_src_path:[[:space:]]*//')
    current=$(grep -m1 '^_commit:' .copier-answers.yml | sed -E 's/_commit:[[:space:]]*//')
    echo "Template:        $src"
    echo "Current version: $current"
    if [[ "$src" == http* || "$src" == git@* || "$src" == ssh://* ]]; then
        remote="$src"
    elif [[ -d "$src/.git" ]]; then
        remote="$src"
    else
        echo "Cannot reach template source; skipping latest-version check."; exit 0
    fi
    latest=$(git ls-remote --tags "$remote" 2>/dev/null | grep -v '\^{}' | cut -d/ -f3 | sort -V | tail -n1 || true)
    if [[ -z "$latest" ]]; then
        echo "Latest version:  (no tags found on template)"
        exit 0
    fi
    echo "Latest version:  $latest"
    if [[ "$current" == "$latest" ]]; then
        echo "The project is using the latest version of the template."
    else
        echo "A newer template version is available. Run: just template-update"
        exit 1
    fi

# Alias kept for CI jobs
[group('template')]
check-template-update: template-status

# Preview what a template update would change (runs on a throwaway clone; your files are untouched)
[group('template')]
template-diff ref="":
    #!/usr/bin/env bash
    set -euo pipefail
    ref="{{ref}}"
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    git clone -q . "$tmp/project"
    cd "$tmp/project"
    {{copier}} update --trust --defaults --skip-answered ${ref:+--vcs-ref "$ref"} >/dev/null
    git --no-pager diff --stat
    git --no-pager diff

# Pull template updates into this project (usage: just template-update [ref], ref defaults to latest tag)
[group('template')]
template-update ref="":
    #!/usr/bin/env bash
    set -euo pipefail
    ref="{{ref}}"
    if [[ -n "$(git status --porcelain)" ]]; then
        echo "Working tree is not clean. Commit or stash your changes first (copier needs a clean tree)."
        exit 1
    fi
    {{copier}} update --trust --skip-answered ${ref:+--vcs-ref "$ref"}
    echo ""
    echo "Template update applied. Next steps:"
    echo "  1. Resolve conflicts (look for *.rej files and <<<<<<< markers)"
    echo "  2. just env-lock && just nix-lock-check   # refresh lock files"
    echo "  3. just nix-update                        # optional: bump Nix inputs"
    echo "  4. just skills-check                      # skills may need to learn the new template features"
    echo "  5. just test && just lint && git add -A && git commit -m 'chore: update from template'"

# Show which CI provider this project uses
[group('template')]
ci-provider:
    @grep -m1 '^ci_provider:' .copier-answers.yml || echo "ci_provider not recorded"

# Switch CI provider (github | gitlab): regenerates the CI files, removes the old ones
[group('template')]
ci-switch provider:
    #!/usr/bin/env bash
    set -euo pipefail
    provider="{{provider}}"
    case "$provider" in github|gitlab) ;; *) echo "Usage: just ci-switch github|gitlab"; exit 1 ;; esac
    current=$(grep -m1 '^ci_provider:' .copier-answers.yml | sed -E 's/ci_provider:[[:space:]]*//')
    if [[ "$current" == "$provider" ]]; then
        echo "Already using $provider."; exit 0
    fi
    if [[ -n "$(git status --porcelain)" ]]; then
        echo "Working tree is not clean. Commit or stash your changes first."; exit 1
    fi
    {{copier}} update --trust --defaults --data ci_provider="$provider"
    echo ""
    echo "Switched CI from $current to $provider. Review with 'git status', then:"
    if [[ "$provider" == "github" ]]; then
        echo "  - .github/workflows/ci.yml was created, .gitlab-ci.yml and .gitlab/ were removed"
        echo "  - set the PYPI_TOKEN secret (packages) and enable GitHub Pages (Settings > Pages > GitHub Actions)"
    else
        echo "  - .gitlab-ci.yml was created, .github/ was removed"
        echo "  - set CI/CD variables (PYPI/registry credentials) and enable Pages if needed"
    fi
    echo "  - update the project URL in pyproject.toml / mkdocs.yml if the repository moved"

# Re-run the template with different answers (e.g. change project type or Python version)
[group('template')]
template-reconfigure:
    {{copier}} update --trust


# AUTOUPDATE (template, flake.lock, uv.lock, package-lock.json)
##############################################################################
# CI runs `just autoupdate-pr` on a schedule (see .github/workflows/autoupdate.yml or the
# `autoupdate` job in .gitlab-ci.yml). The same recipes work locally.

# Update everything in the working tree: template, Nix inputs, uv.lock, frontend lock
autoupdate:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -n "$(git status --porcelain)" ]]; then
        echo "Working tree is not clean. Commit or stash your changes first."; exit 1
    fi
    echo "== template"
    {{copier}} update --trust --defaults --skip-answered --conflict inline
    echo "== Nix inputs (flake.lock)"
    python3 {{justfile_directory()}}/scripts/nix_update_aged.py
    echo "== Python dependencies (uv.lock)"
    uv lock --upgrade
    echo "== Frontend dependencies (package-lock.json)"
    (cd frontend && {{nix_wrap}} npm update --package-lock-only)
    git --no-pager diff --stat

# Run `autoupdate` on a branch, push it and open a pull request (what CI does). Draft when merge conflicts need a human.
autoupdate-pr branch="autoupdate/all":
    #!/usr/bin/env bash
    set -euo pipefail
    base="${AUTOUPDATE_BASE:-$(git rev-parse --abbrev-ref HEAD)}"
    just autoupdate
    if [[ -z "$(git status --porcelain)" ]]; then
        echo "Everything is up to date."; exit 0
    fi
    conflicts=$(grep -rIl --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.venv -e '^<<<<<<< ' . || true)
    title="chore: autoupdate (template, locks)"
    if [[ -n "$conflicts" ]]; then
        title="$title - needs manual conflict resolution"
        echo "Conflicts in:"; echo "$conflicts"
    fi
    git checkout -B "{{branch}}"
    git add -A
    git commit -q -m "chore: autoupdate (template, flake.lock, uv.lock)"
    git push --force origin "{{branch}}"
    draft=""; [[ -n "$conflicts" ]] && draft="--draft"
    body="Automated update: template ($(grep -m1 '^_commit:' .copier-answers.yml)), flake.lock, uv.lock. CI on this branch must pass before merging."
    if gh pr view "{{branch}}" >/dev/null 2>&1; then
        gh pr edit "{{branch}}" --title "$title" --body "$body"
    else
        gh pr create --base "$base" --head "{{branch}}" --title "$title" --body "$body" $draft
    fi


# SECRETS (sops + age)
##############################################################################
# secrets/secrets.env is sops-encrypted (safe to commit). The age private key stays on your machine.

export SOPS_AGE_KEY_FILE := env('SOPS_AGE_KEY_FILE', env('HOME') + '/.config/sops/age/keys.txt')

# Create an age key (once per machine), put its public key in .sops.yaml and encrypt secrets/secrets.env
secrets-init:
    #!/usr/bin/env bash
    set -euo pipefail
    for tool in sops age-keygen; do
        command -v "$tool" >/dev/null 2>&1 || { echo "$tool not found. Enter the Nix shell first: just nix-shell"; exit 1; }
    done
    if [[ ! -f "$SOPS_AGE_KEY_FILE" ]]; then
        mkdir -p "$(dirname "$SOPS_AGE_KEY_FILE")"
        age-keygen -o "$SOPS_AGE_KEY_FILE"
        chmod 600 "$SOPS_AGE_KEY_FILE"
        echo "Back up $SOPS_AGE_KEY_FILE: without it the secrets cannot be decrypted."
    fi
    pub=$(age-keygen -y "$SOPS_AGE_KEY_FILE")
    if grep -q 'age1replacewith' .sops.yaml; then
        sed -i.bak "s|age1replacewith[a-z0-9]*|$pub|" .sops.yaml && rm -f .sops.yaml.bak
        echo "Public key $pub written to .sops.yaml"
    fi
    if [[ ! -f secrets/secrets.env ]]; then
        sops --encrypt --filename-override secrets/secrets.env --input-type dotenv --output-type dotenv \
            secrets/secrets.example.env > secrets/secrets.env.tmp
        mv secrets/secrets.env.tmp secrets/secrets.env
        echo "Created secrets/secrets.env. Edit it with: just secrets-edit"
    fi

# Edit the encrypted secrets in $EDITOR
secrets-edit:
    sops secrets/secrets.env

# Run a command with the secrets as environment variables (usage: just secrets-run just run)
secrets-run +cmd:
    sops exec-env secrets/secrets.env '{{cmd}}'

# Re-encrypt after changing the recipients in .sops.yaml
secrets-updatekeys:
    sops updatekeys secrets/secrets.env

# Fail when secrets/secrets.env is not encrypted (also runs as a pre-commit hook)
secrets-check:
    #!/usr/bin/env bash
    set -euo pipefail
    [[ -f secrets/secrets.env ]] || exit 0
    grep -q '^sops_version=' secrets/secrets.env || { echo "secrets/secrets.env is NOT encrypted. Run: just secrets-init"; exit 1; }


# NIXOS DEPLOYMENT (gnixosw only: the service is defined in ~/Projects/gnixos/hosts/gnixosw/openpipe.nix)
##############################################################################
# Flow: commit + push here, then `just deploy`. It bumps the openpipe flake input in gnixos and runs nh os switch.

gnixos_dir := env('GNIXOS_DIR', home_directory() + "/Projects/gnixos")
deploy_host := "gnixosw"

# Fail unless running on the work laptop
[private]
deploy-guard:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ "$(hostname)" != "{{deploy_host}}" ]]; then
        echo "Deploy is {{deploy_host}}-only (this host: $(hostname))."
        exit 1
    fi

# Update the openpipe flake input in gnixos to the pushed HEAD and activate it
[group('deploy')]
deploy: deploy-guard
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -n "$(git status --porcelain --untracked-files=no --ignore-submodules=all)" ]]; then
        echo "Uncommitted changes: commit and push first, the flake input only sees pushed commits."
        exit 1
    fi
    if [[ -n "$(git rev-list '@{u}..HEAD' 2>/dev/null)" ]]; then
        echo "Unpushed commits: run 'git push' first."
        exit 1
    fi
    cd {{gnixos_dir}}
    nix flake update openpipe
    just apply {{deploy_host}}
    echo "Deployed $(git -C {{rootdir}} rev-parse --short HEAD)."

# Lint + test, commit tracked changes, push, deploy and show the status (e.g. just deploy-all "fix: serialise runs")
[group('deploy')]
deploy-all message="chore: deploy": deploy-guard
    #!/usr/bin/env bash
    set -euo pipefail
    just lint
    just test
    # Tracked files only (untracked files and the kronis* gitlinks are never added).
    git add --update -- . ':!kronis-pmo' ':!kronis-sqs-notifier'
    if ! git diff --cached --quiet; then
        git commit -m "{{message}}"
    fi
    git push
    just deploy
    just deploy-status

# Re-apply gnixosw without bumping the input
[group('deploy')]
deploy-apply: deploy-guard
    cd {{gnixos_dir}} && just apply {{deploy_host}}

# Build the gnixosw system with the latest openpipe without activating
[group('deploy')]
deploy-build: deploy-guard
    cd {{gnixos_dir}} && nix flake update openpipe && just build {{deploy_host}}

# Service status (openpipe unit and tailnet exposure)
[group('deploy')]
deploy-status: deploy-guard
    systemctl status openpipe.service openpipe-tailscale.service --no-pager
    tailscale serve status

# Follow service logs (pass extra journalctl args)
[group('deploy')]
deploy-logs *args="": deploy-guard
    journalctl -fu openpipe.service {{args}}

# Restart the service (no rebuild)
[group('deploy')]
deploy-restart: deploy-guard
    sudo systemctl restart openpipe.service

# Roll back gnixosw to the previous generation
[group('deploy')]
deploy-rollback: deploy-guard
    nh os rollback
