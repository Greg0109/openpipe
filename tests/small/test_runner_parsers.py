"""Status inference from real captured ``act --json`` and gitlab-ci-local output."""

from pathlib import Path

from openpipe.models import PipelineDefinition, PipelineJob, WorkflowInfo
from openpipe.runners.act import ActParser, build_args, format_env_file, job_env, workflow_target
from openpipe.runners.base import JobUpdate, Output, RunnerEvent, RunRequest, StepUpdate
from openpipe.runners.gitlab_ci_local import GitlabParser
from openpipe.runners.gitlab_ci_local import build_args as gitlab_args


def _act_definition() -> PipelineDefinition:
    return PipelineDefinition(provider="github", workflows=[WorkflowInfo(name="CI", file=".github/workflows/ci.yml")])


def _feed_act(path: Path, definition: PipelineDefinition) -> list[RunnerEvent]:
    parser = ActParser.for_definition(definition)
    events: list[RunnerEvent] = []
    for line in path.read_text().splitlines():
        events.extend(parser.feed("stdout", line))
    return events


def test_act_success_output(fixtures_dir: Path) -> None:
    events = _feed_act(fixtures_dir / "output/act_success.jsonl", _act_definition())
    jobs = [e for e in events if isinstance(e, JobUpdate)]
    assert [(e.job, e.status) for e in jobs] == [
        ("ci.yml/build", "running"),
        ("ci.yml/build", "success"),
        ("ci.yml/test", "running"),
        ("ci.yml/test", "success"),
    ]
    steps = [(e.job, e.step, e.status) for e in events if isinstance(e, StepUpdate)]
    assert ("ci.yml/build", "Say hello", "running") in steps
    assert ("ci.yml/build", "Second step", "success") in steps
    assert ("ci.yml/test", "Run tests", "success") in steps
    assert any(isinstance(e, StepUpdate) and e.duration_seconds for e in events)
    stdout = [e.text for e in events if isinstance(e, Output) and e.stream == "stdout"]
    assert stdout == ["hello from build", "line one", "line two", "tests ok"]
    assert not any(isinstance(e, Output) and "docker" in e.text for e in events)  # noise filtered


def test_act_failure_output(fixtures_dir: Path) -> None:
    events = _feed_act(fixtures_dir / "output/act_failure.jsonl", PipelineDefinition(provider="github"))
    jobs = [(e.job, e.status) for e in events if isinstance(e, JobUpdate)]
    assert jobs == [("boom", "running"), ("boom", "failed")]
    steps = [(e.step, e.status) for e in events if isinstance(e, StepUpdate) and e.status != "running"]
    assert steps == [("ok", "success"), ("bad", "failed")]
    assert any(isinstance(e, Output) and e.stream == "stderr" and "exitcode '3'" in e.text for e in events)


def test_act_plain_lines() -> None:
    parser = ActParser(lambda _w, j: j)
    assert parser.feed("stderr", "Error: Job 'x' failed") == [Output(None, "stderr", "Error: Job 'x' failed")]
    assert parser.feed("stdout", "not json") == [Output(None, "stdout", "not json")]
    assert parser.feed("stdout", "{broken") == [Output(None, "stdout", "{broken")]
    assert parser.feed("stdout", "  ") == []
    assert parser.feed("stdout", '{"level":"error","msg":"boom"}') == [Output(None, "stderr", "boom")]


def test_act_arguments_never_contain_secret_values(tmp_path: Path) -> None:
    request = RunRequest(
        run_id="abc",
        checkout=tmp_path,
        definition=PipelineDefinition(provider="github"),
        event="pull_request",
        env={"API_KEY": "s3cret"},
        github_token="ghp_token",
        platform_image="img:1",
        extra_args=["--reuse"],
    )
    args = build_args(request, "ci.yml", "build")
    assert args[:3] == ["act", "pull_request", "--json"]
    assert ["-W", ".github/workflows/ci.yml"] == args[args.index("-W") : args.index("-W") + 2]
    assert "ubuntu-latest=img:1" in args
    assert "--label openpipe.run=abc" in args[args.index("--container-options") + 1]
    assert args[-1] == "--reuse"
    assert "s3cret" not in " ".join(args)
    assert "ghp_token" not in " ".join(args)
    env_file = tmp_path / "run.env"
    with_file = build_args(request, "ci.yml", "build", env_file)
    assert ["--env-file", str(env_file)] == with_file[with_file.index("--env-file") : with_file.index("--env-file") + 2]
    assert "--env" not in with_file
    assert "s3cret" not in " ".join(with_file)
    assert workflow_target("a/b.yml") == "a/b.yml"


def test_empty_variables_are_not_passed_as_secrets_because_act_would_prompt(tmp_path: Path) -> None:
    request = RunRequest(
        run_id="abc",
        checkout=tmp_path,
        definition=PipelineDefinition(provider="github"),
        env={"FILLED": "x", "EMPTY": ""},
    )
    args = build_args(request, None, None)
    secrets = [args[i + 1] for i, arg in enumerate(args) if arg == "-s"]
    assert secrets == ["FILLED"]


def _gitlab_definition(*names: str) -> list[str]:
    return list(names)


def _feed_gitlab(path: Path, names: list[str]) -> list[RunnerEvent]:
    parser = GitlabParser(names)
    events: list[RunnerEvent] = []
    for line in path.read_text().splitlines():
        stream, _, text = line.partition("|")
        events.extend(parser.feed("stderr" if stream == "E" else "stdout", text))
    return events


def test_gitlab_success_output(fixtures_dir: Path) -> None:
    events = _feed_gitlab(fixtures_dir / "output/gitlab_success.txt", ["build-job", "unit", "lint"])
    status = {}
    for event in events:
        if isinstance(event, JobUpdate):
            status[event.job] = event.status
    assert status == {"build-job": "success", "unit": "success", "lint": "success"}
    steps = [(e.job, e.step, e.status) for e in events if isinstance(e, StepUpdate)]
    assert ("build-job", 'echo "building $GREETING"', "running") in steps
    assert ("unit", 'echo "unit ok"', "success") in steps
    out = [(e.job, e.text) for e in events if isinstance(e, Output) and e.stream != "system"]
    assert ("build-job", "building hi") in out
    assert ("build-job", "to stderr") in out


def test_gitlab_failure_output(fixtures_dir: Path) -> None:
    events = _feed_gitlab(fixtures_dir / "output/gitlab_failure.txt", ["build-job", "unit"])
    jobs = [(e.job, e.status) for e in events if isinstance(e, JobUpdate)]
    assert jobs[0] == ("build-job", "running")
    assert ("build-job", "failed") in jobs
    assert not any(job == "unit" for job, _ in jobs)  # never started
    out = [e.text for e in events if isinstance(e, Output) and e.job == "build-job" and e.stream != "system"]
    assert out.count("building") == 1  # the post-summary repetition is dropped
    assert any(isinstance(e, StepUpdate) and e.step == "exit 7" and e.status == "failed" for e in events)


def test_gitlab_parser_misc_lines() -> None:
    parser = GitlabParser(["build", "build docs"])
    assert parser.feed("stderr", "\x1b[31mError: boom\x1b[0m") == [Output(None, "stderr", "Error: boom")]
    assert parser.feed("stdout", "") == []
    events = parser.feed("stdout", "build docs > hello")
    assert Output("build docs", "stdout", "hello") in events
    assert parser.feed("stdout", "build other text")[-1] == Output("build", "stdout", "other text")
    assert parser.feed("stdout", " WARN  unknown") == []


def test_gitlab_arguments(tmp_path: Path) -> None:
    definition = PipelineDefinition(provider="gitlab", jobs=[PipelineJob(id="a", name="a", stage="s")])
    request = RunRequest(run_id="r", checkout=tmp_path, definition=definition, job="a", extra_args=["--privileged"])
    args = gitlab_args(request, tmp_path / "vars.yml")
    assert args[:3] == ["gitlab-ci-local", "--cwd", "."]
    assert args[-3:] == ["a", "--needs", "--privileged"]
    assert "--variables-file" in args
    request.no_deps = True
    no_needs = gitlab_args(request, None)
    assert no_needs[-2:] == ["a", "--privileged"]  # no --needs: only that job
    assert "--needs" not in no_needs
    request.no_deps = False
    request.job = None
    assert "--needs" not in gitlab_args(request, None)
    request.workflows = ["x"]
    assert "x" in gitlab_args(request, None)


def test_format_env_file_quotes_special_characters() -> None:
    text = format_env_file({"A": "plain", "B": 'q"u\\o$te', "C": "l1\nl2"})
    assert text == 'A="plain"\nB="q\\"u\\\\o\\$te"\nC="l1\\nl2"\n'


def test_job_env_trusts_the_checkout_for_git() -> None:
    env = job_env({"A": "1"})
    assert env["A"] == "1"
    assert (env["GIT_CONFIG_COUNT"], env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]) == ("1", "safe.directory", "*")


def test_job_env_keeps_a_pipeline_git_config() -> None:
    own = {"GIT_CONFIG_COUNT": "2"}
    assert job_env(own) == own


def test_platform_labels_map_every_ubuntu_label_the_workflows_use(tmp_path) -> None:
    from openpipe.runners.act import PLATFORM_LABELS, platform_labels  # noqa: PLC0415

    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        """jobs:
  changes:
    runs-on:
      - ubuntu-26.04
  arm:
    runs-on: [self-hosted, "ubuntu-24.04-arm"]
  slim:
    runs-on:
      labels: [ubuntu-slim]
  win:
    runs-on: windows-latest
  codebuild:
    runs-on:
      - codebuild-x-${{ github.run_id }}
""",
        encoding="utf-8",
    )
    labels = platform_labels(tmp_path)
    assert labels[: len(PLATFORM_LABELS)] == list(PLATFORM_LABELS)
    assert "ubuntu-26.04" in labels
    assert "ubuntu-24.04-arm" in labels
    assert "ubuntu-slim" in labels  # a {labels: [...]} mapping
    assert "windows-latest" not in labels  # only Ubuntu labels go to the Ubuntu image
    assert platform_labels(tmp_path / "nowhere") == list(PLATFORM_LABELS)


def test_unsupported_platform_lines_are_recognised() -> None:
    from openpipe.runners.act import unsupported_platform  # noqa: PLC0415

    line = '{"level":"info","msg":"🚧  Skipping unsupported platform -- Try running with `-P ubuntu-26.04=...`"}'
    assert unsupported_platform(line) == "ubuntu-26.04"
    assert unsupported_platform("🚧  Skipping unsupported platform -- Try running with `-P ubuntu-slim=...`") == "ubuntu-slim"
    assert unsupported_platform("Using docker host 'unix:///var/run/docker.sock'") is None


def test_a_job_skipped_for_its_runner_label_fails_the_run_with_a_clear_error() -> None:
    from openpipe.runners.act import _with_platform_failure  # noqa: PLC0415

    emitted: list = []
    code, tail = _with_platform_failure(["ubuntu-26.04"], 0, [], emitted.append)
    assert code == 1
    assert "ubuntu-26.04" in tail[-1]
    assert "ubuntu-26.04" in emitted[0].text
    assert _with_platform_failure([], 0, ["x"], emitted.append) == (0, ["x"])


def test_act_json_on_stderr_is_parsed_and_its_docker_host_notice_dropped() -> None:
    from openpipe.runners.act import ActParser  # noqa: PLC0415

    parser = ActParser(lambda _workflow, job: job)
    notice = (
        '{"level":"info","msg":"Using docker host \'unix:///var/run/docker.sock\', and daemon socket '
        '\'unix:///var/run/docker.sock\'","time":"2026-10-21T15:36:11+02:00"}'
    )
    assert parser.feed("stderr", notice) == []  # noise: not a red raw-JSON "error" line any more
    assert parser.feed("stderr", '{"level":"warning","msg":"careful"}') == [Output(None, "system", "careful")]
    assert parser.feed("stderr", '{"level":"error","msg":"boom"}') == [Output(None, "stderr", "boom")]
    assert parser.feed("stderr", "{not json") == [Output(None, "stderr", "{not json")]


def test_act_merges_jobs_of_one_workflow_into_one_pass(tmp_path) -> None:
    from openpipe.runners.act import ActRunner

    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(
        "on: push\njobs:\n  detect:\n    runs-on: ubuntu-latest\n  lint:\n    needs: detect\n  tests:\n    needs: detect\n"
        "  deploy:\n    needs: [lint, tests]\n",
        encoding="utf-8",
    )
    passes = [("ci.yml", "lint"), ("ci.yml", "tests")]
    assert ActRunner._merge_passes(tmp_path, passes) == [("ci.yml", None)]  # noqa: SLF001
    assert "deploy" not in (workflows / "ci.yml").read_text(encoding="utf-8")
    assert ActRunner._merge_passes(tmp_path, [("ci.yml", "lint")]) == [("ci.yml", "lint")]  # noqa: SLF001


_NEEDS_WORKFLOW = """on: push
jobs:
  detect:
    runs-on: ubuntu-latest
  lint:
    needs: [detect]
    runs-on: ubuntu-latest
  tests:
    needs:
      - detect
      - lint
    if: needs.detect.outputs.run == 'true'
    runs-on: ubuntu-latest
    steps:
      - run: echo ${{ needs.detect.outputs.run }}
"""


def test_act_no_deps_cuts_the_workflow_to_the_chosen_jobs_without_needs(tmp_path) -> None:
    import pytest  # noqa: PLC0415

    from openpipe.errors import SourceError  # noqa: PLC0415
    from openpipe.runners.act import ActRunner  # noqa: PLC0415

    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text(_NEEDS_WORKFLOW, encoding="utf-8")
    events: list[RunnerEvent] = []
    passes = ActRunner._merge_passes(tmp_path, [("ci.yml", "tests")], events.append, no_deps=True)  # noqa: SLF001
    assert passes == [("ci.yml", None)]
    text = (workflows / "ci.yml").read_text(encoding="utf-8")
    assert "needs:" not in text.replace("needs.detect", "")
    assert "detect:" not in text and "lint:" not in text and "tests:" in text
    assert any(isinstance(e, Output) and "needs context" in e.text for e in events)

    (workflows / "ci.yml").write_text(_NEEDS_WORKFLOW, encoding="utf-8")
    both = ActRunner._merge_passes(tmp_path, [(None, "lint"), (None, "tests")], no_deps=True)  # noqa: SLF001
    assert both == [("ci.yml", None)]  # a bare job name is located in the checkout
    assert "detect:" not in (workflows / "ci.yml").read_text(encoding="utf-8")

    with pytest.raises(SourceError):
        ActRunner._merge_passes(tmp_path, [("ci.yml", "missing")], no_deps=True)  # noqa: SLF001


def test_act_container_options_carry_the_label_and_the_cache_mounts(tmp_path: Path) -> None:
    request = RunRequest(
        run_id="abc",
        checkout=tmp_path,
        definition=PipelineDefinition(provider="github"),
        container_options="-v openpipe-cache-pip:/root/.cache/pip",
    )
    args = build_args(request, None, None)
    assert args.count("--container-options") == 1
    assert args[args.index("--container-options") + 1] == (
        "--label openpipe.run=abc -v openpipe-cache-pip:/root/.cache/pip"
    )
