"""Removing steps that cannot work locally from workflow files."""

from pathlib import Path

from openpipe.workflow_steps import (
    AWS_CONFIGURE_CREDENTIALS,
    aws_region_of_steps,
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
