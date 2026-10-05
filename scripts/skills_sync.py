#!/usr/bin/env python3
"""
Keep the Claude Code skills in `.claude/skills/` in sync with the project.

The project is *fingerprinted* (Justfile recipes, Python/frontend dependencies, Nix inputs, source
modules, HTTP routes, Docker/CI files, template version). The fingerprint of the last reviewed state is
stored in `.claude/skills/.state.json`. This script compares the two and reports

* **drift**       - things added/removed since skills were last reviewed,
* **gaps**        - recipes, routes or modules that no skill mentions,
* **stale refs**  - skills that mention `just <recipe>` / paths that no longer exist,
* **suggestions** - new skills worth creating (e.g. a database dependency appeared) or skills to update.

Commands (standard library only, runs on Linux/macOS, x86_64/arm64):

    python3 scripts/skills_sync.py check [--strict] [--format text|json]
    python3 scripts/skills_sync.py suggest        # JSON for Claude to act on
    python3 scripts/skills_sync.py snapshot       # mark the current state as reviewed
    python3 scripts/skills_sync.py hook           # Claude Code hook entry point (reads stdin JSON)

Workflow: change the project -> `just skills-check` -> let Claude update/create skills following
`.claude/skills/skill-maintainer/SKILL.md` -> `just skills-snapshot`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / ".claude" / "skills"
STATE_FILE = SKILLS_DIR / ".state.json"
CLAUDE_MD = ROOT / "CLAUDE.md"

# Files whose modification should make Claude re-check the skills (PostToolUse hook).
WATCHED = (
    "Justfile",
    "pyproject.toml",
    "flake.nix",
    "frontend/package.json",
    "docker/Dockerfile",
    ".gitlab-ci.yml",
    ".github/workflows/ci.yml",
    "copier.yml",
    ".copier-answers.yml",
)
WATCHED_PREFIXES = ("src/", "frontend/src/")

# dependency name -> (topic, skill suffix, what the skill should cover)
TOPICS: dict[str, tuple[str, str]] = {
    "sqlalchemy": ("database", "models, sessions, migrations and how tests isolate the DB"),
    "sqlmodel": ("database", "models, sessions, migrations and how tests isolate the DB"),
    "alembic": ("database", "migration workflow (create, upgrade, downgrade) and conventions"),
    "psycopg": ("database", "connection settings, pooling and local/dev databases"),
    "asyncpg": ("database", "connection settings, pooling and local/dev databases"),
    "redis": ("cache-queue", "keys, TTL conventions, local redis service (docker/Nix)"),
    "celery": ("background-jobs", "task definitions, retries, how to run workers locally"),
    "arq": ("background-jobs", "task definitions, retries, how to run workers locally"),
    "rq": ("background-jobs", "task definitions, retries, how to run workers locally"),
    "httpx": ("integrations", "external clients, timeouts, mocking in tests"),
    "requests": ("integrations", "external clients, timeouts, mocking in tests"),
    "boto3": ("cloud", "services used, credentials handling, local emulation"),
    "kafka-python": ("messaging", "topics, schemas, consumers and test strategy"),
    "aio-pika": ("messaging", "queues, schemas, consumers and test strategy"),
    "pika": ("messaging", "queues, schemas, consumers and test strategy"),
    "pydantic-settings": ("configuration", "settings layout and environment overrides"),
    "playwright": ("e2e-testing", "how end-to-end tests run locally, in CI and under Nix"),
    "selenium": ("e2e-testing", "how end-to-end tests run locally, in CI and under Nix"),
    "torch": ("ml", "model loading, GPU/CPU, packaging heavy wheels with Nix"),
    "tensorflow": ("ml", "model loading, GPU/CPU, packaging heavy wheels with Nix"),
    "scikit-learn": ("ml", "model training/serving conventions"),
    "transformers": ("ml", "model loading, caching, packaging with Nix"),
    "pandas": ("data", "data loading and transformation conventions"),
    "polars": ("data", "data loading and transformation conventions"),
    "structlog": ("logging", "log fields and formats (project uses stdlib logging by default)"),
    "opentelemetry-api": ("observability", "tracing/metrics setup and exporters"),
    "prometheus-client": ("observability", "metrics naming and scraping"),
    "authlib": ("auth", "login flow, token validation and test fixtures"),
    "python-jose": ("auth", "login flow, token validation and test fixtures"),
    "pyjwt": ("auth", "login flow, token validation and test fixtures"),
    "tailwindcss": ("styling", "design tokens and component conventions"),
    "react-router-dom": ("frontend-routing", "route structure and data loading"),
    "react-router": ("frontend-routing", "route structure and data loading"),
    "@tanstack/react-query": ("frontend-data", "query keys, caching and API client conventions"),
    "zustand": ("frontend-state", "store layout and persistence"),
    "redux": ("frontend-state", "store layout and persistence"),
    "@playwright/test": ("e2e-testing", "how end-to-end tests run locally, in CI and under Nix"),
}


# ----------------------------------------------------------------------------------------------
# Fingerprint
# ----------------------------------------------------------------------------------------------


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _norm(name: str) -> str:
    return re.split(r"[\[<>=!~; ]", name.strip(), maxsplit=1)[0].lower().replace("_", "-")


def justfile_recipes() -> dict[str, str]:
    """Return {recipe: section}. A section is a `# TITLE` line followed by a `####` rule."""
    recipes: dict[str, str] = {}
    section = "general"
    lines = _read(ROOT / "Justfile").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("####") and i > 0 and lines[i - 1].startswith("# "):
            section = lines[i - 1][2:].strip().lower()
            continue
        match = re.match(r"^([a-zA-Z_][\w-]*)(\s+[^:]*)?:(?!=)", line)
        if match and not line.startswith(("set ", "export ")):
            recipes[match.group(1)] = section
    return recipes


def python_dependencies() -> dict[str, list[str]]:
    """Return {group: [dependency names]} from pyproject.toml ('main' = runtime)."""
    text = _read(ROOT / "pyproject.toml")
    try:
        import tomllib  # noqa: PLC0415

        data = tomllib.loads(text)
        groups = {"main": [_norm(d) for d in data.get("project", {}).get("dependencies", [])]}
        for name, deps in data.get("dependency-groups", {}).items():
            groups[name] = [_norm(d) for d in deps if isinstance(d, str)]
        return {k: sorted(v) for k, v in groups.items()}
    except Exception:  # noqa: BLE001  (python < 3.11 or malformed file: fall back to a regex scan)
        names = sorted({_norm(m) for m in re.findall(r'^\s*"([A-Za-z0-9_.\-\[\]]+)[^"]*",?\s*$', text, re.M)})
        return {"main": names}


def frontend_dependencies() -> list[str]:
    data = _read(ROOT / "frontend" / "package.json")
    if not data:
        return []
    pkg = json.loads(data)
    return sorted({*pkg.get("dependencies", {}), *pkg.get("devDependencies", {})})


def flake_inputs() -> list[str]:
    text = _read(ROOT / "flake.nix")
    names = set(re.findall(r"^\s{4}([A-Za-z][\w-]*)\s*=\s*\{", text, re.M))
    names |= set(re.findall(r"^\s{4}([A-Za-z][\w-]*)\.url\s*=", text, re.M))
    return sorted(names)


def source_layout() -> dict[str, list[str]]:
    """Return {'modules': [...], 'routes': [...], 'frontend': [...]}."""
    modules: list[str] = []
    routes: list[str] = []
    src = ROOT / "src"
    if src.is_dir():
        for pkg in src.iterdir():
            if not pkg.is_dir():
                continue
            for path in sorted(pkg.rglob("*.py")):
                rel = path.relative_to(src).as_posix()
                if path.name != "__init__.py":
                    modules.append(rel)
                for method, route in re.findall(
                    r'@\w+\.(get|post|put|delete|patch)\(\s*["\']([^"\']*)["\']', _read(path)
                ):
                    routes.append(f"{method.upper()} {route}")
    frontend: list[str] = []
    fsrc = ROOT / "frontend" / "src"
    if fsrc.is_dir():
        frontend = sorted(p.relative_to(ROOT).as_posix() for p in fsrc.rglob("*") if p.suffix in {".ts", ".tsx"})
    return {"modules": sorted(modules), "routes": sorted(routes), "frontend": frontend}


def template_info() -> dict[str, str]:
    answers = _read(ROOT / ".copier-answers.yml")
    commit = re.search(r"^_commit:\s*(.+)$", answers, re.M)
    ptype = re.search(r"^project_type:\s*(.+)$", answers, re.M)
    return {"commit": commit.group(1).strip() if commit else "", "project_type": ptype.group(1).strip() if ptype else ""}


def project_slug() -> str:
    match = re.search(r'^name\s*=\s*"([^"]+)"', _read(ROOT / "pyproject.toml"), re.M)
    return (match.group(1) if match else ROOT.name).replace("_", "-")


def fingerprint() -> dict:
    layout = source_layout()
    files = [
        p for p in ("docker/Dockerfile", ".gitlab-ci.yml", ".github/workflows/ci.yml", "flake.nix", "mkdocs.yml")
        if (ROOT / p).exists()
    ]
    return {
        "recipes": justfile_recipes(),
        "python": python_dependencies(),
        "frontend_deps": frontend_dependencies(),
        "flake_inputs": flake_inputs(),
        "modules": layout["modules"],
        "routes": layout["routes"],
        "frontend_files": layout["frontend"],
        "files": files,
        "template": template_info(),
    }


# ----------------------------------------------------------------------------------------------
# Skills corpus
# ----------------------------------------------------------------------------------------------


def skill_files() -> list[Path]:
    return sorted(SKILLS_DIR.glob("*/SKILL.md")) if SKILLS_DIR.is_dir() else []


def corpus() -> str:
    return "\n".join(_read(p) for p in [*skill_files(), CLAUDE_MD])


def skill_names() -> list[str]:
    return [p.parent.name for p in skill_files()]


# ----------------------------------------------------------------------------------------------
# Analysis
# ----------------------------------------------------------------------------------------------


def _diff(old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
    return sorted(set(new) - set(old)), sorted(set(old) - set(new))


def analyse() -> dict:
    now = fingerprint()
    previous = json.loads(_read(STATE_FILE) or "null")
    text = corpus()
    slug = project_slug()
    drift: list[dict] = []
    suggestions: list[dict] = []

    def add_drift(kind: str, added: list[str], removed: list[str], skill_hint: str) -> None:
        if added or removed:
            drift.append({"kind": kind, "added": added, "removed": removed, "update": skill_hint})

    if previous is None:
        drift.append({"kind": "no-snapshot", "added": [], "removed": [],
                      "update": "Skills were never reviewed: read them, fix anything wrong, then run `just skills-snapshot`."})
    else:
        add_drift("recipes", *_diff(list(previous["recipes"]), list(now["recipes"])), f"{slug}-dev (and the matching topic skill)")
        old_py = sorted({d for g in previous["python"].values() for d in g})
        new_py = sorted({d for g in now["python"].values() for d in g})
        add_drift("python-dependencies", *_diff(old_py, new_py), f"{slug}-deps")
        add_drift("frontend-dependencies", *_diff(previous["frontend_deps"], now["frontend_deps"]), f"{slug}-deps / {slug}-frontend")
        add_drift("nix-inputs", *_diff(previous["flake_inputs"], now["flake_inputs"]), f"{slug}-nix")
        add_drift("modules", *_diff(previous["modules"], now["modules"]), f"{slug}-dev")
        add_drift("routes", *_diff(previous["routes"], now["routes"]), f"{slug}-api")
        add_drift("frontend-files", *_diff(previous["frontend_files"], now["frontend_files"]), f"{slug}-frontend")
        add_drift("ci/docker files", *_diff(previous["files"], now["files"]), f"{slug}-release")
        if previous["template"] != now["template"]:
            drift.append({"kind": "template-version", "added": [now["template"]["commit"]],
                          "removed": [previous["template"]["commit"]],
                          "update": "Template updated: re-read the template changelog and update skills for new features."})

    # Gaps: things added since the last review that no skill mentions yet.
    def added(kind: str) -> list[str]:
        return next((d["added"] for d in drift if d["kind"] == kind), [])

    gaps: dict[str, list[str]] = {
        "recipes": [r for r in added("recipes") if not re.search(rf"\b{re.escape(r)}\b", text)],
        "routes": [r for r in added("routes") if r.split(" ", 1)[1] not in text],
        "modules": [m for m in added("modules") if Path(m).stem not in text],
    }

    # Stale references: skills mention `just x` where x is no longer a recipe.
    stale = sorted({r for r in re.findall(r"`just ([a-z][\w-]*[a-z0-9])(?![\w*-])", text) if r not in now["recipes"]})

    # Skills without valid front matter.
    invalid = [p.parent.name for p in skill_files()
               if not re.match(r"^---\nname: .+\ndescription: .+\n", _read(p), re.S)]

    # Suggestion 1: dependency topics without a skill.
    names = skill_names()
    all_deps = {d for g in now["python"].values() for d in g} | set(now["frontend_deps"])
    by_topic: dict[str, list[str]] = defaultdict(list)
    for dep in sorted(all_deps):
        if dep in TOPICS:
            by_topic[TOPICS[dep][0]].append(dep)
    for topic, deps in by_topic.items():
        if not any(topic.split("-")[-1] in n for n in names):
            covers = TOPICS[deps[0]][1]
            suggestions.append({"type": "new-skill", "name": f"{slug}-{topic}",
                                "reason": f"dependencies {', '.join(deps)} have no matching skill", "should_cover": covers})

    # Suggestion 2: Justfile sections with >=3 recipes that no skill covers.
    sections: dict[str, list[str]] = defaultdict(list)
    for recipe, section in now["recipes"].items():
        sections[section].append(recipe)
    for section, recipes in sections.items():
        uncovered = [r for r in recipes if r in gaps["recipes"]]
        if len(uncovered) >= 3 and section not in {"general", "help and information"}:
            suggestions.append({"type": "new-skill-or-update", "name": f"{slug}-{re.sub(r'[^a-z0-9]+', '-', section).strip('-')}",
                                "reason": f"Justfile section '{section}' has {len(uncovered)} undocumented recipes",
                                "should_cover": ", ".join(f"just {r}" for r in uncovered)})

    # Suggestion 3: a new top-level source package with several files.
    per_pkg: dict[str, list[str]] = defaultdict(list)
    for module in now["modules"]:
        parts = Path(module).parts
        if len(parts) > 2:  # <pkg>/<subpkg>/file.py
            per_pkg[parts[1]].append(module)
    for subpkg, files in per_pkg.items():
        if len(files) >= 3 and subpkg not in text and subpkg not in {"config", "tests"}:
            suggestions.append({"type": "new-skill-or-update", "name": f"{slug}-{subpkg.replace('_', '-')}",
                                "reason": f"package '{subpkg}' has {len(files)} modules and is not mentioned by any skill",
                                "should_cover": "purpose, public entry points, conventions, how to test it"})

    # Suggestion 4: many new routes -> keep API skill authoritative.
    if len(gaps["routes"]) >= 3:
        suggestions.append({"type": "update-skill", "name": f"{slug}-api",
                            "reason": f"{len(gaps['routes'])} routes are undocumented", "should_cover": ", ".join(gaps["routes"][:8])})

    return {"drift": drift, "gaps": gaps, "stale_refs": stale, "invalid_skills": invalid,
            "suggestions": suggestions, "fingerprint": now, "has_snapshot": previous is not None}


def is_dirty(report: dict) -> bool:
    gaps = any(report["gaps"].values())
    return bool(report["drift"] or report["stale_refs"] or report["invalid_skills"] or report["suggestions"] or gaps)


def render(report: dict, *, compact: bool = False) -> str:
    out: list[str] = []
    if not is_dirty(report):
        return "Claude skills are in sync with the project."
    out.append("Claude skills need attention (see .claude/skills/skill-maintainer/SKILL.md for the update protocol):")
    for item in report["drift"]:
        added = f" +{', '.join(item['added'][:6])}" if item["added"] else ""
        removed = f" -{', '.join(item['removed'][:6])}" if item["removed"] else ""
        out.append(f"  * drift [{item['kind']}]{added}{removed}  -> update {item['update']}")
    for kind, items in report["gaps"].items():
        if items:
            out.append(f"  * undocumented {kind}: {', '.join(items[:8])}{' ...' if len(items) > 8 else ''}")
    if report["stale_refs"]:
        out.append(f"  * stale references to missing recipes: {', '.join('just ' + r for r in report['stale_refs'])}")
    if report["invalid_skills"]:
        out.append(f"  * skills with invalid front matter: {', '.join(report['invalid_skills'])}")
    for s in report["suggestions"]:
        out.append(f"  * suggest {s['type']} '{s['name']}': {s['reason']} (cover: {s['should_cover']})")
    if not compact:
        out.append("")
        out.append("When the skills are updated run: just skills-snapshot")
    return "\n".join(out)


# ----------------------------------------------------------------------------------------------
# Commands
# ----------------------------------------------------------------------------------------------


def cmd_check(args: argparse.Namespace) -> int:
    report = analyse()
    if args.format == "json":
        print(json.dumps({k: v for k, v in report.items() if k != "fingerprint"}, indent=2))
    else:
        print(render(report))
    return 1 if args.strict and is_dirty(report) else 0


def cmd_suggest(_: argparse.Namespace) -> int:
    report = analyse()
    print(json.dumps({k: v for k, v in report.items() if k != "fingerprint"}, indent=2))
    return 0


def cmd_snapshot(_: argparse.Namespace) -> int:
    SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(fingerprint(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Snapshot written to {STATE_FILE.relative_to(ROOT)}. Commit it together with the skill changes.")
    return 0


def _is_watched(file_path: str) -> bool:
    try:
        rel = Path(file_path).resolve().relative_to(ROOT).as_posix()
    except (ValueError, OSError):
        return False
    return rel in WATCHED or rel.startswith(WATCHED_PREFIXES)


def cmd_hook(_: argparse.Namespace) -> int:
    """Claude Code hook: SessionStart reports drift, PostToolUse reacts to edits of watched files."""
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        event = {}
    name = event.get("hook_event_name", "SessionStart")
    if name == "PostToolUse":
        path = (event.get("tool_input") or {}).get("file_path", "")
        if not path or not _is_watched(path) or not is_dirty(report := analyse()):
            return 0
        message = "Project changed. " + render(report, compact=True)
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": message}}))
        return 0
    report = analyse()
    if is_dirty(report):
        print(render(report))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="report drift, gaps and suggestions")
    check.add_argument("--strict", action="store_true", help="exit 1 when anything needs attention")
    check.add_argument("--format", choices=["text", "json"], default="text")
    check.set_defaults(func=cmd_check)
    sub.add_parser("suggest", help="print JSON suggestions").set_defaults(func=cmd_suggest)
    sub.add_parser("snapshot", help="record the current project state as reviewed").set_defaults(func=cmd_snapshot)
    sub.add_parser("hook", help="Claude Code hook entry point").set_defaults(func=cmd_hook)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
