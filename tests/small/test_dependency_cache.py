from pathlib import Path

from openpipe.dependency_cache import cache_mounts
from openpipe.node_runtime import add_container_options_in_checkout


def test_cache_mounts_are_named_volumes_on_root_cache_directories() -> None:
    mounts = cache_mounts()
    assert "-v openpipe-cache-pip:/root/.cache/pip" in mounts
    assert "-v openpipe-cache-poetry-artifacts:/root/.cache/pypoetry/artifacts" in mounts
    assert all(mount.startswith("-v openpipe-cache-") for mount in mounts)


def test_container_jobs_get_the_cache_mounts_in_their_options(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "ci.yml").write_text("jobs:\n  lint:\n    runs-on: x\n    container: python:3.13\n    steps: []\n")
    assert add_container_options_in_checkout(tmp_path, " ".join(cache_mounts())) == ["ci.yml"]
    text = (workflows / "ci.yml").read_text()
    assert "image: python:3.13" in text
    assert "-v openpipe-cache-pnpm:/root/.local/share/pnpm/store" in text
