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
default:
    @just --list

# Show current project version
version:
    @echo {{current_version}}

# ENVIRONMENT SETUP
##############################################################################

# Check if Nix is installed (flakes enabled)
check-nix:
    #!/usr/bin/env bash
    if ! command -v nix >/dev/null 2>&1; then
        echo "Nix is not installed. Install it from https://install.determinate.systems/ (or https://nixos.org/download)."
        echo "Nix is optional for day-to-day work (uv is enough) but required for 'just nix-*' and reproducible builds."
        exit 1
    fi

# Check if direnv is installed
check-direnv:
    #!/usr/bin/env bash
    if ! command -v direnv &> /dev/null; then
        echo "Direnv is not installed. Please install direnv first."
        exit 1
    fi

# Check if git-lfs is installed
check-git-lfs:
    #!/usr/bin/env bash
    if ! command -v git-lfs &> /dev/null; then
        echo "Git LFS is not installed. Please install Git LFS first."
        echo "Visit: https://git-lfs.github.io/ for installation instructions"
        exit 1
    fi

# Set up development environment (.env, uv.lock, virtualenv, frontend dependencies)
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
setup-git-lfs: check-git-lfs
    @git lfs install
    @git lfs track --lockable

# Set up git hooks: fast checks on commit, lint + security audits on push
setup-git: setup-git-lfs
    @pre-commit install -t pre-commit -t pre-push
    @just hooks-run

# Run every git hook (both stages) against all files, exactly as CI does
hooks-run:
    pre-commit run --all-files --hook-stage pre-commit
    pre-commit run --all-files --hook-stage pre-push

# Set up complete project environment
setup: setup-env
    @echo "Setup complete."
    @echo "If you want to use git:"
    @echo "  git init . --initial-branch=main && git add ."
    @echo "  just setup-git"
    @echo "If you use Nix: 'git add' your files first (flakes only see tracked files), then 'just nix-build'."

# Clean Python caches and build artifacts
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
env-lock *args="":
    uv lock {{args}}

# Sync dependencies with lockfile (pass extra args)
env-sync *args="":
    uv sync {{args}}

# List installed dependencies (pass extra args)
env-list *args="":
    uv tree {{args}}

# Add dependencies (add --group dev or --group docs for non-production dependencies)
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

# SYSTEM PACKAGES AND REPRODUCIBLE BUILDS - NIX
##############################################################################
# flake.nix owns system packages (devShell), the Nix build and the Nix-built OCI image.
# Flakes only see git-tracked files: 'git add' new files before running nix-* recipes.

# Enter the Nix development shell (same toolchain as CI)
nix-shell: check-nix
    nix develop

# Build the project reproducibly with Nix (result -> ./result)
nix-build target="default": check-nix
    nix build .#{{target}} --print-build-logs

# Run the project through Nix (arguments are forwarded)
nix-run *args="": check-nix
    nix run . -- {{args}}

# Run every Nix check (package build, tests, ...)
nix-check: check-nix
    nix flake check --print-build-logs

# Format flake.nix with nixfmt
nix-fmt: check-nix
    nix fmt

# Lint Nix files (nixfmt, statix, deadnix)
nix-lint: check-nix
    nix develop --command bash -c 'nixfmt --check flake.nix && statix check . && deadnix --fail .'

# Update Nix inputs: system packages, toolchains (usage: just nix-update [input])
nix-update *inputs="": check-nix
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -z "{{inputs}}" ]]; then
        nix flake update
    else
        nix flake update {{inputs}}
    fi
    git --no-pager diff --stat flake.lock || true
    echo "Verify the update with: just nix-check"

# Verify uv.lock is in sync with pyproject.toml (required for the Nix build)
nix-lock-check:
    uv lock --check

# Show host platform and which Nix system it maps to (linux/macOS, x86_64/arm64)
platform-info:
    #!/usr/bin/env bash
    os=$(uname -s | tr '[:upper:]' '[:lower:]'); arch=$(uname -m)
    case "$arch" in arm64|aarch64) arch=aarch64 ;; amd64|x86_64) arch=x86_64 ;; esac
    echo "Host:        $(uname -s) $(uname -m)"
    echo "Nix system:  ${arch}-${os/darwin/darwin}"
    echo "Supported:   x86_64-linux aarch64-linux x86_64-darwin aarch64-darwin"
    command -v nix >/dev/null 2>&1 && nix --version || echo "Nix:         not installed"

# Show flake outputs and pinned inputs
nix-info: check-nix
    nix flake show
    nix flake metadata

# Garbage-collect old Nix store paths
nix-gc: check-nix
    nix store gc

# Build the OCI image with Nix (linux; on macOS needs a linux builder)
nix-docker-build: check-nix
    nix build .#docker --print-build-logs

# Push the Nix-built image to a registry without Docker (skopeo from Nix). Usage: just nix-docker-push ghcr.io/me/app:1.0.0
nix-docker-push destination: nix-docker-build
    nix run nixpkgs#skopeo -- copy docker-archive:result docker://{{destination}}

# Build the OCI image with Nix and load it into the local Docker daemon (needs Docker; the push recipe above does not)
nix-docker-load: nix-docker-build
    docker load < result

# DEPENDENCY MANAGEMENT - FRONTEND (npm provided by Nix, no global install)
##############################################################################
# frontend/package-lock.json is the source of truth; Nix builds from it (no extra hash to maintain).

# Install frontend dependencies from the lockfile
frontend-install:
    cd frontend && {{nix_wrap}} npm ci

# Start the Vite dev server (proxies /api to the FastAPI dev server)
frontend-dev *args="":
    cd frontend && {{nix_wrap}} npm run dev -- {{args}}

# Build the production frontend bundle (frontend/dist)
frontend-build:
    cd frontend && {{nix_wrap}} npm run build

# Lint the frontend with Biome
frontend-lint:
    cd frontend && {{nix_wrap}} npm run lint

# Format the frontend with Biome
frontend-format:
    cd frontend && {{nix_wrap}} npm run format

# Run frontend unit tests
frontend-test *args="":
    cd frontend && {{nix_wrap}} npm test -- {{args}}

# Add frontend dependencies (usage: just frontend-add [-D] package ...)
frontend-add *args:
    cd frontend && {{nix_wrap}} npm install {{args}}

# Update frontend dependencies to the latest allowed versions
frontend-update:
    cd frontend && {{nix_wrap}} npm update

# Refresh frontend/package-lock.json without installing
frontend-lock:
    cd frontend && {{nix_wrap}} npm install --package-lock-only

# VERSIONING
##############################################################################

# Bump version (usage: just version-bump MAJOR|MINOR|PATCH or just version-bump 1.2.3)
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
test: test-s test-m frontend-test

# Run small tests (pass extra args, e.g. coverage flags)
test-s *args="":
    #!/usr/bin/env bash
    uv run pytest tests/small \
        --html=docs/_build/test-reports/small-test/index.html \
        --junitxml=docs/_build/test-reports/small-test/junit.xml \
        -o junit_suite_name=small-test \
        {{args}}

# Run medium tests (pass extra args, e.g. coverage flags)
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
format *args="":
    uv run ruff format {{args}} .

# Lint code with ruff and Biome (pass extra args)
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
security *args="":
    uv run bandit -v -r src/openpipe {{args}}

# Run all code quality checks
check: format lint

# SECURITY AUDITS - DEPENDENCIES AND SYSTEM PACKAGES
##############################################################################
# Three layers are audited, matching who owns them (see docs/guides/security.md):
#   Python (uv.lock) -> pip-audit    Frontend (package-lock.json) -> npm audit
#   System/Nix closure -> vulnix     Everything on disk -> trivy (lockfiles, secrets, misconfig)

trivy := `command -v trivy >/dev/null 2>&1 && echo trivy || echo "nix run nixpkgs#trivy --"`
gitleaks := `command -v gitleaks >/dev/null 2>&1 && echo gitleaks || echo "nix run nixpkgs#gitleaks --"`

# Audit Python dependencies from uv.lock for known vulnerabilities (pip-audit, PyPI advisory DB + OSV)
audit-python *args="":
    #!/usr/bin/env bash
    set -euo pipefail
    req=$(mktemp)
    trap 'rm -f "$req"' EXIT
    uv export --frozen --no-emit-project --all-groups -o "$req" >/dev/null
    uv run pip-audit --requirement "$req" --disable-pip --progress-spinner off {{args}}

# Audit frontend dependencies from package-lock.json (fails on moderate or worse)
audit-frontend level="moderate":
    cd frontend && {{nix_wrap}} npm audit --audit-level {{level}}

# Audit the runtime closure of the Nix build (what ships) with vulnix. Python wheels are left to pip-audit; fails on CVSS >= min_score
audit-system target="default" min_score="7.0": check-nix
    #!/usr/bin/env bash
    set -euo pipefail
    path=$(nix build .#{{target}} --no-link --print-out-paths | head -1)
    python3 scripts/audit_system.py "$path" --min-score {{min_score}}

# Audit the development shell closure (host tooling: python, uv, just, node, ...). Informational: not part of `just audit`
audit-system-dev min_score="9.0": check-nix
    #!/usr/bin/env bash
    set -euo pipefail
    system=$(nix eval --impure --raw --expr builtins.currentSystem)
    path=$(nix build ".#devShells.${system}.default" --no-link --print-out-paths | head -1)
    python3 scripts/audit_system.py "$path" --min-score {{min_score}}

# Scan lockfiles, secrets and misconfigurations in the working tree with trivy (HIGH/CRITICAL fail)
audit-fs *args="":
    {{trivy}} fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL --exit-code 1 --skip-dirs node_modules,.venv,docs/_build {{args}} .

# Scan the git history and working tree for committed secrets (gitleaks)
audit-secrets:
    {{gitleaks}} detect --source . --no-banner --redact

# Scan a built image for OS and library vulnerabilities (builds the Docker image first)
audit-image: docker-build
    {{trivy}} image --severity HIGH,CRITICAL --exit-code 1 {{image_name}}:{{image_version}}

# Run every dependency/system audit: code (bandit), Python, frontend, system closure, secrets, filesystem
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
docs: docs-generate-openapi docs-build

# Build documentation site (pass extra args)
docs-build *args="":
    uv run mkdocs build --verbose --strict {{args}}

# Generate OpenAPI documentation (pass extra args)
docs-generate-openapi *args="":
    uv run python scripts/gen_openapi_implemented.py {{args}}

# Serve documentation locally (pass extra args)
docs-serve *args="":
    uv run mkdocs serve --dev-addr=0.0.0.0:8001 --verbose {{args}}

# BUILD AND DEPLOYMENT
##############################################################################

# Build Python package distribution (wheel + sdist, pass extra args)
dist *args="":
    uv build {{args}}

# Publish the distribution (needs UV_PUBLISH_TOKEN)
publish *args="":
    uv publish {{args}}

# Serve the API locally with reload (pass extra args)
serve *args="":
    uv run uvicorn src.openpipe.app:app --reload --port {{api_port}} {{args}}

# Run API and frontend dev servers together (Ctrl+C stops both)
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
docker-shell:
    #!/usr/bin/env bash
    ROOTDIR={{rootdir}} \
        docker compose -f docker/docker-compose-dev.yml \
        run --rm {{slug}}-dev /bin/bash

# Lint Dockerfile
docker-lint:
    docker run --rm -i \
        hadolint/hadolint \
        hadolint - < docker/Dockerfile

# Build production docker image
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

# Build and push a multi-architecture image (linux/amd64 + linux/arm64) with buildx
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

# CLAUDE CODE SKILLS (self-maintaining, see docs/guides/claude-skills.md)
##############################################################################

# Report drift between the project and .claude/skills, with suggestions for new skills
skills-check *args="":
    python3 scripts/skills_sync.py check {{args}}

# Print machine-readable suggestions (JSON) for Claude to act on
skills-suggest:
    python3 scripts/skills_sync.py suggest

# Record the current project state as reviewed (run after updating skills)
skills-snapshot:
    python3 scripts/skills_sync.py snapshot

# Fail when skills are stale (used by CI and pre-push)
skills-verify:
    python3 scripts/skills_sync.py check --strict

# TEMPLATE UTILS (copier)
##############################################################################
# This project was generated by a copier template. Template improvements flow in
# with 'copier update', which 3-way merges them with your local changes.

# Inside the Nix shell `copier` is provided by flake.nix; otherwise fall back to uv.
copier := `command -v copier >/dev/null 2>&1 && echo copier || echo "uvx --with copier-templates-extensions copier"`

# Show which template version this project uses and which is the latest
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
check-template-update: template-status

# Preview what a template update would change (runs on a throwaway clone; your files are untouched)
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
ci-provider:
    @grep -m1 '^ci_provider:' .copier-answers.yml || echo "ci_provider not recorded"

# Switch CI provider (github | gitlab): regenerates the CI files, removes the old ones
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
template-reconfigure:
    {{copier}} update --trust

