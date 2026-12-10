"""Removing steps that cannot work locally from workflow files."""

from pathlib import Path

import yaml

from openpipe.workflow_steps import (
    ignore_job_rules,
    ignore_job_rules_in_checkout,
    assume_needs_succeeded,
    AWS_CONFIGURE_CREDENTIALS,
    apply_step_plans,
    aws_region_of_steps,
    edit_job_steps,
    job_closure,
    keep_jobs,
    remove_steps,
    uses_aws_credentials_action,
)


WORKFLOW = """\
on:
  pull_request:
jobs:
  lint:
    steps:
      - uses: actions/checkout@v6
      - name: Install AWS CLI
        run: pip install awscli
      - uses: aws-actions/configure-aws-credentials@v6
        with:
          aws-region: eu-west-1
          role-to-assume: arn:aws:iam::1:role/GitHubActions
      # comment kept
      - name: Authenticate
        id: ca
        run: echo hi
      - name: Named
        uses: aws-actions/configure-aws-credentials@v4
        with:
          x: y
      - run: echo done
"""


def test_steps_with_a_matching_uses_are_removed_and_the_rest_is_untouched() -> None:
    result = remove_steps(WORKFLOW, [AWS_CONFIGURE_CREDENTIALS])
    assert result is not None
    text, removed = result
    assert removed == ["aws-actions/configure-aws-credentials@v6", "aws-actions/configure-aws-credentials@v4"]
    assert "configure-aws-credentials" not in text
    assert "role-to-assume" not in text
    assert text.startswith("on:\n  pull_request:\n")
    for kept in ("actions/checkout@v6", "pip install awscli", "# comment kept", "echo hi", "echo done"):
        assert kept in text


def test_nothing_matching_returns_none() -> None:
    assert remove_steps(WORKFLOW, ["docker/login-action"]) is None
    assert remove_steps(WORKFLOW, []) is None


def test_the_literal_region_of_the_credentials_action_is_found() -> None:
    assert aws_region_of_steps(WORKFLOW) == "eu-west-1"
    assert aws_region_of_steps(WORKFLOW.replace("eu-west-1", "${{ vars.REGION }}")) is None
    assert aws_region_of_steps("jobs:\n  a:\n    steps:\n      - run: echo\n") is None


def test_uses_aws_credentials_action_detects_the_step(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    assert not uses_aws_credentials_action(tmp_path)
    (workflows / "a.yml").write_text("jobs:\n  b:\n    steps:\n      - uses: actions/checkout@v6\n")
    assert not uses_aws_credentials_action(tmp_path)
    (workflows / "c.yml").write_text("steps:\n  - uses: aws-actions/configure-aws-credentials@v6\n")
    assert uses_aws_credentials_action(tmp_path)


PLAN_WORKFLOW = """\
name: CI
on:
  pull_request:
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
      - name: Ruff
        run: ruff check .
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
      - name: Install
        run: |
          pip install uv
          uv sync
      # the slow ones
      - name: "Unit tests"
        working-directory: backend
        run: |
          uv run pytest tests/small
          uv run pytest tests/medium
        env:
          X: "1"
      - name: Coverage
        uses: codecov/codecov-action@v4
      - run: echo done
"""


PIPEFAIL = "(set -o pipefail) 2>/dev/null && set -o pipefail"


def test_edit_job_steps_replaces_a_run_and_skips_others_in_the_named_job_only() -> None:
    edit = edit_job_steps(PLAN_WORKFLOW, "test", ["coverage"], {"unit tests": "uv run pytest tests/small/test_x.py -q"})

    assert edit.job_found
    assert edit.names == ["Install", "Unit tests", "Coverage"]
    assert edit.skipped == ["Coverage"]
    assert edit.replaced == ["Unit tests"]
    assert "codecov" not in edit.text
    assert "uv run pytest tests/small/test_x.py -q" in edit.text
    assert "uv run pytest tests/medium" not in edit.text
    # untouched: the other job, the setup steps, comments, the sibling keys of the edited step
    assert "run: ruff check ." in edit.text
    assert "uv sync" in edit.text
    assert "# the slow ones" in edit.text
    assert "working-directory: backend" in edit.text
    assert '          X: "1"' in edit.text
    assert yaml.safe_load(edit.text)["jobs"]["test"]["steps"][2]["run"].strip() == (
        PIPEFAIL + "\nuv run pytest tests/small/test_x.py -q"
    )


def test_edit_job_steps_reports_a_step_without_a_command_and_an_unknown_job() -> None:
    edit = edit_job_steps(PLAN_WORKFLOW, "test", [], {"Coverage": "echo hi"})
    assert edit.no_run == ["Coverage"]
    assert "codecov/codecov-action" in edit.text
    assert not edit_job_steps(PLAN_WORKFLOW, "nope", [], {}).job_found


def test_edit_job_steps_handles_a_one_line_run_on_the_dash_line() -> None:
    text = "jobs:\n  a:\n    steps:\n      - name: One\n        run: echo 1\n      - name: Two\n        run: echo 2\n"
    edit = edit_job_steps(text, "a", [], {"Two": "echo changed\necho again"})
    assert yaml.safe_load(edit.text)["jobs"]["a"]["steps"][1]["run"].strip() == PIPEFAIL + "\necho changed\necho again"
    assert yaml.safe_load(edit.text)["jobs"]["a"]["steps"][0]["run"] == "echo 1"


def test_a_replaced_run_fails_when_a_piped_command_fails() -> None:
    text = "jobs:\n  a:\n    steps:\n      - name: T\n        run: echo 1\n"
    edit = edit_job_steps(text, "a", [], {"T": "pytest | grep -E '^OK'"})
    assert yaml.safe_load(edit.text)["jobs"]["a"]["steps"][0]["run"].startswith(PIPEFAIL + "\n")


def test_a_replaced_run_keeps_a_step_with_its_own_shell_untouched() -> None:
    text = "jobs:\n  a:\n    steps:\n      - name: T\n        shell: python\n        run: print(1)\n"
    edit = edit_job_steps(text, "a", [], {"T": "print(2)"})
    assert yaml.safe_load(edit.text)["jobs"]["a"]["steps"][0]["run"].strip() == "print(2)"


def test_apply_step_plans_edits_the_checkout_and_names_the_steps_that_exist(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(PLAN_WORKFLOW, encoding="utf-8")

    problems = apply_step_plans(
        tmp_path,
        [("ci.yml/test", ["Coverage"], {"Unit tests": "pytest -q tests/small/test_x.py"}), ("ci.yml/test", ["Nope"], {})],
    )

    assert len(problems) == 1
    assert "no step named 'Nope'" in problems[0]
    assert "Install, Unit tests" in problems[0]
    assert "pytest -q tests/small/test_x.py" in (workflows / "ci.yml").read_text(encoding="utf-8")
    assert apply_step_plans(tmp_path, [("ci.yml/ghost", [], {})]) == ["ci.yml/ghost: job not found in the workflows"]


_JOBS_WORKFLOW = """name: ci
on: push  # trigger
jobs:
  detect:
    runs-on: ubuntu-latest
    steps:
      - run: echo detect
  lint:
    needs: [detect]
    runs-on: ubuntu-latest
    steps:
      - run: echo lint
  tests:
    needs: detect
    runs-on: ubuntu-latest
    steps:
      - run: echo tests
  deploy:
    needs: [lint, tests]
    runs-on: ubuntu-latest
    steps:
      - run: echo deploy
"""


def test_job_closure_includes_needs() -> None:
    assert job_closure(_JOBS_WORKFLOW, ["lint", "tests"]) == {"detect", "lint", "tests"}
    assert job_closure(_JOBS_WORKFLOW, ["deploy"]) == {"detect", "lint", "tests", "deploy"}
    assert job_closure(_JOBS_WORKFLOW, ["missing"]) is None
    assert job_closure("jobs: [", ["a"]) is None


def test_keep_jobs_drops_the_others_textually() -> None:
    result = keep_jobs(_JOBS_WORKFLOW, {"detect", "lint", "tests"})
    assert result is not None
    assert "on: push  # trigger" in result
    assert "echo deploy" not in result
    assert all(f"echo {name}" in result for name in ("detect", "lint", "tests"))
    assert keep_jobs("name: x\n", {"a"}) is None


def test_a_removed_step_with_an_id_stays_as_a_no_op_so_later_references_resolve() -> None:
    text = (
        "jobs:\n  a:\n    steps:\n"
        "      - name: Configure AWS\n        id: aws-credentials\n        if: always()\n"
        "        uses: aws-actions/configure-aws-credentials@v6\n        with:\n          role-to-assume: x\n"
        "      - if: steps.aws-credentials.outcome == 'success'\n        run: echo notify\n"
    )
    result = remove_steps(text, [AWS_CONFIGURE_CREDENTIALS])
    assert result is not None
    assert result[0] == (
        "jobs:\n  a:\n    steps:\n"
        "      - id: aws-credentials\n        name: Configure AWS\n        if: always()\n"
        "        run: echo 'skipped by OpenPipe (cannot run locally)'\n"
        "      - if: steps.aws-credentials.outcome == 'success'\n        run: echo notify\n"
    )
    assert "role-to-assume" not in result[0]


def test_keep_jobs_can_drop_the_needs_of_the_jobs_it_keeps() -> None:
    text = _JOBS_WORKFLOW.replace("    needs: detect\n", "    needs:\n      - detect\n")
    result = keep_jobs(text, {"lint", "tests"}, drop_needs=True)
    assert result is not None
    assert "needs" not in result and "detect" not in result.replace("echo detect", "")
    assert "echo lint" in result and "echo tests" in result
    assert "runs-on: ubuntu-latest\n    steps:" in result
    assert job_closure(text, ["tests"], with_needs=False) == {"tests"}


def test_standalone_drops_needs_and_the_job_level_if() -> None:
    text = (
        "jobs:\n  changes:\n    runs-on: x\n  tests:\n    needs: [changes]\n"
        "    if: >-\n      needs.changes.outputs.be == 'true'\n    runs-on: x\n    steps:\n      - if: always()\n        run: a\n"
    )
    result = keep_jobs(text, {"tests"}, drop_needs=True)
    assert result is not None
    assert "needs" not in result
    assert "needs.changes" not in result
    assert "runs-on: x" in result
    assert "- if: always()" in result  # step-level conditions stay


def test_the_pipefail_line_is_harmless_in_a_shell_without_pipefail() -> None:
    import shutil
    import subprocess

    if shutil.which("dash") is None:
        return
    script = f"{PIPEFAIL}\necho ran"
    assert subprocess.run(["dash", "-e", "-c", script], capture_output=True, text=True, check=False).stdout == "ran\n"
    failing = subprocess.run(["bash", "-e", "-c", f"{PIPEFAIL}\nfalse | cat"], capture_output=True, check=False)
    assert failing.returncode != 0


def test_a_standalone_job_sees_its_dependencies_as_succeeded() -> None:
    text = "- if: needs.lint.result == 'success'\n- if: needs['a-b'].result != 'skipped' && needs.x.outputs.y\n"
    result = assume_needs_succeeded(text)
    assert result == "- if: 'success' == 'success'\n- if: 'success' != 'skipped' && needs.x.outputs.y\n"


RULED = """\
on: [pull_request, push]
jobs:
  setup:
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - run: echo setup
        if: github.ref == 'refs/heads/main'
  test:
    needs: setup
    if: |
      github.ref == 'refs/heads/main' &&
      github.actor != 'bot'
    runs-on: ubuntu-latest
    steps:
      - run: echo test
  deploy:
    if: github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    steps:
      - run: echo deploy
  tag:
    permissions:
      contents: write
    if: github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    steps:
      - run: echo tag
  notify:
    if: failure()
    runs-on: ubuntu-latest
    steps:
      - run: echo notify
"""


def test_ignore_job_rules_unlocks_checks_and_keeps_shipping_jobs():
    text, unlocked, kept = ignore_job_rules(RULED)
    jobs = yaml.safe_load(text)["jobs"]
    assert (unlocked, kept) == (["setup", "test"], ["deploy", "tag", "notify"])
    assert [name for name, job in jobs.items() if "if" in job] == ["deploy", "tag", "notify"]
    assert jobs["test"]["needs"] == "setup"
    assert jobs["setup"]["steps"][0]["if"]  # step conditions stay


def test_ignore_job_rules_in_checkout(tmp_path):
    directory = tmp_path / ".github" / "workflows"
    directory.mkdir(parents=True)
    (directory / "ci.yml").write_text(RULED)
    assert ignore_job_rules_in_checkout(tmp_path)[0] == ["ci.yml/setup", "ci.yml/test"]
    assert ignore_job_rules_in_checkout(tmp_path / "nothing") == ([], [])
    assert ignore_job_rules("jobs: [broken")[1:] == ([], [])


DOWNSTREAM = """\
on: [pull_request, push]
jobs:
  build:
    if: github.event_name == 'push'
    runs-on: ubuntu-latest
    steps:
      - run: echo build
  deploy:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - run: echo deploy
  ship:
    needs: [deploy]
    if: needs.deploy.result == 'success'
    uses: ./.github/workflows/release.yml
  disabled:
    if: ${{ false }}
    runs-on: ubuntu-latest
    steps:
      - run: echo never
"""


def test_ignore_job_rules_holds_back_deploys_behind_an_unlocked_job():
    text, unlocked, kept = ignore_job_rules(DOWNSTREAM)
    jobs = yaml.safe_load(text)["jobs"]
    assert (unlocked, sorted(kept)) == (["build"], ["deploy", "disabled", "ship"])
    assert "if" not in jobs["build"]
    assert jobs["deploy"]["if"] is False
    assert jobs["ship"]["if"] is False
    assert jobs["disabled"]["if"] == "${{ false }}"


def test_ignore_job_rules_unlocks_nothing_when_a_deploy_cannot_be_held_back():
    flow = DOWNSTREAM + "  publish: {needs: build, runs-on: x, steps: [{run: echo}]}\n"
    text, unlocked, kept = ignore_job_rules(flow)
    assert (text, unlocked) == (flow, [])
    assert "publish" in kept
