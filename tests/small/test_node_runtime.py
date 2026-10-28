from pathlib import Path

import pytest
import yaml

from openpipe.node_runtime import ensure_node, mount_node_in_checkout, mount_node_in_workflow, node_arch, node_url
from openpipe.pipelines.github import parse_workflow


def test_node_arch_and_url() -> None:
    assert node_arch("arm64") == "arm64"
    assert node_arch("x86_64") == "x64"
    with pytest.raises(ValueError, match="riscv"):
        node_arch("riscv64")
    assert node_url("v24.11.0", "x64") == "https://nodejs.org/dist/v24.11.0/node-v24.11.0-linux-x64.tar.xz"


async def test_ensure_node_reuses_existing_binary(tmp_path: Path) -> None:
    (tmp_path / "node-v24.11.0-linux-x64").write_text("bin")
    assert await ensure_node(tmp_path, "24.11.0", "x86_64") == tmp_path / "node-v24.11.0-linux-x64"


def test_container_jobs_are_detected() -> None:
    text = "on: push\njobs:\n  a:\n    container: python:3.13\n    steps: []\n  b:\n    runs-on: ubuntu-latest\n    steps: []\n"
    _, jobs, _ = parse_workflow(".github/workflows/ci.yml", text)
    assert {j.name: j.container for j in jobs} == {"a": True, "b": False}


NODE = Path("/data/node/node-v24-linux-arm64")
MOUNT = f"-v {NODE}:/usr/local/bin/node:ro"


def test_string_container_becomes_mapping_with_mount() -> None:
    text = "jobs:\n  lint:\n    runs-on: x\n    container: python:3.13 # py\n    steps: []\n"
    result = mount_node_in_workflow(text, NODE)
    assert result == (
        "jobs:\n  lint:\n    runs-on: x\n    container:\n      image: python:3.13\n"
        f"      options: {MOUNT}\n    steps: []\n"
    )


def test_mapping_container_gets_options_added_or_extended() -> None:
    plain = "jobs:\n  a:\n    container:\n      image: py\n      env:\n        A: b\n    steps: []\n"
    result = mount_node_in_workflow(plain, NODE)
    assert result is not None
    assert f"      options: {MOUNT}\n      image: py" in result
    assert yaml.safe_load(result)["jobs"]["a"]["container"] == {"image": "py", "env": {"A": "b"}, "options": MOUNT}
    extended = "jobs:\n  a:\n    container:\n      image: py\n      options: --cpus 2\n    steps: []\n"
    result = mount_node_in_workflow(extended, NODE)
    assert result is not None
    assert yaml.safe_load(result)["jobs"]["a"]["container"]["options"] == f"--cpus 2 {MOUNT}"


def test_other_containers_are_left_alone() -> None:
    text = "jobs:\n  a:\n    runs-on: x\n    services:\n      db:\n        image: pg\n    steps:\n      - run: ls\n"
    assert mount_node_in_workflow(text, NODE) is None
    flow = "jobs:\n  a:\n    container: {image: py}\n    steps: []\n"
    assert mount_node_in_workflow(flow, NODE) is None


def test_checkout_workflows_are_rewritten(tmp_path: Path) -> None:
    directory = tmp_path / ".github" / "workflows"
    directory.mkdir(parents=True)
    (directory / "a.yml").write_text("on: push\njobs:\n  a:\n    container: py\n    steps: []\n")
    (directory / "b.yml").write_text("on: push\njobs:\n  b:\n    runs-on: x\n    steps: []\n")
    assert mount_node_in_checkout(tmp_path, NODE) == ["a.yml"]
    assert "on: push" in (directory / "a.yml").read_text()
