"""Scoped runs: glob matching, file selection and the GitLab script editor."""

from pathlib import Path

import pytest

from openpipe.models import ScopeMap, ScopeRule
from openpipe.scope import glob_match, plan_scope, select_files
from openpipe.workflow_steps import replace_script_lines


def test_glob_match_crosses_directories_only_with_double_star() -> None:
    assert glob_match("src/a/b.py", "src/**/*.py")
    assert glob_match("src/b.py", "src/**/*.py")
    assert glob_match("conftest.py", "**/conftest.py")
    assert glob_match("a/conftest.py", "**/conftest.py")
    assert glob_match(".github/w/ci.yml", ".github/**")
    assert not glob_match("tests/a/b.py", "tests/*.py")
    assert not glob_match("a/b.py", "*.py")


RULE = ScopeRule(
    step="Unit tests",
    command="pytest {files}",
    files=["tests/**/test_*.py"],
    map=[ScopeMap(pattern="src/**/*.py", to="tests/test_{stem}.py")],
)


def test_select_files_takes_changed_tests_and_mapped_ones_that_exist() -> None:
    existing = {"tests/test_billing.py", "tests/test_new.py"}
    changed = ["src/billing.py", "src/gone.py", "tests/test_new.py", "README.md"]
    assert select_files(RULE, changed, existing.__contains__) == ["tests/test_billing.py", "tests/test_new.py"]


def test_plan_scope_builds_quoted_commands_and_falls_back_to_a_noop() -> None:
    plan = plan_scope(["tests/test_a b.py"], [RULE], [], lambda _name: True)
    assert plan.commands[0] == "pytest 'tests/test_a b.py'"
    nothing = plan_scope(["README.md"], [RULE], [], lambda _name: True)
    assert nothing.commands[0].startswith("echo ")
    assert nothing.files == []


def test_a_changed_dependency_file_forces_a_full_run() -> None:
    plan = plan_scope(["uv.lock", "src/a.py"], [RULE], ["uv.lock"], lambda _name: True)
    assert plan.full_because == "uv.lock"
    assert plan.commands == {}


GITLAB = """stages: [test]
.base:
  script:
    - just env-sync
test-small:
  stage: test
  script:
    - just env-sync
    - just test-s
    - "echo done"
test-medium:
  script:
    - just test-s
"""


def test_replace_script_lines_edits_only_the_named_job() -> None:
    text, replaced = replace_script_lines(GITLAB, "test-small", {"just test-s": "uv run pytest tests/small/a.py"})
    assert replaced == ["just test-s"]
    assert '    - "uv run pytest tests/small/a.py"' in text
    assert text.count("- just test-s") == 1  # test-medium keeps its line
    assert text.count("- just env-sync") == 2
    assert replace_script_lines(GITLAB, "ghost", {"just test-s": "x"}) == (GITLAB, [])


def test_explicit_files_are_normalised_and_checked(tmp_path: Path) -> None:
    from openpipe.errors import SourceError
    from openpipe.scope import explicit_files

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("x", encoding="utf-8")
    assert explicit_files(tmp_path, ["./pkg/a.py", "pkg/a.py"]) == ["pkg/a.py"]
    for bad in ("/etc/passwd", "../x.py", "pkg/missing.py", " "):
        with pytest.raises(SourceError):
            explicit_files(tmp_path, [bad])
