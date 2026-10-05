"""Settings store: validation, overrides, env locks, masking."""

from pathlib import Path

import pytest

from openpipe.errors import ConflictError, ValidationFailedError
from openpipe.settings_store import DictSource, SettingsStore, coerce, env_var_name, SCHEMA_BY_KEY


@pytest.fixture
def store(tmp_path: Path, settings_values: dict[str, object]) -> SettingsStore:
    return SettingsStore(DictSource(settings_values), tmp_path / "overrides.json", environ={})


def test_effective_value_defaults_to_source(store: SettingsStore) -> None:
    assert store.get_int("runner.max_concurrent_runs") == 2
    assert store.get_bool("watcher.enabled") is False
    assert store.get_list("paths.local_roots")


def test_patch_persists_and_wins_over_source(store: SettingsStore, tmp_path: Path) -> None:
    store.patch({"runner.keep_runs": "75", "watcher.enabled": "true", "git.user_name": " Bob "})
    assert store.get_int("runner.keep_runs") == 75
    assert store.get_bool("watcher.enabled") is True
    assert store.get_str("git.user_name") == "Bob"
    reloaded = SettingsStore(store._source, tmp_path / "overrides.json", environ={})  # noqa: SLF001
    assert reloaded.get_int("runner.keep_runs") == 75


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("runner.keep_runs", 0, "at least"),
        ("runner.keep_runs", 10**9, "at most"),
        ("runner.keep_runs", "abc", "integer"),
        ("runner.keep_runs", True, "integer"),
        ("docker.mode", "swarm", "one of"),
        ("watcher.enabled", "maybe", "true or false"),
        ("nope.key", 1, "unknown"),
        ("runner.act_extra_args", 5, "list"),
    ],
)
def test_patch_rejects_invalid_values(store: SettingsStore, key: str, value: object, message: str) -> None:
    with pytest.raises(ValidationFailedError, match=message):
        store.patch({key: value})
    assert not store.overrides_path.exists()


def test_env_locked_keys_return_409_and_ignore_overrides(tmp_path: Path, settings_values: dict[str, object]) -> None:
    locked = SettingsStore(
        DictSource(settings_values), tmp_path / "o.json", environ={env_var_name("runner.keep_runs"): "9"}
    )
    with pytest.raises(ConflictError, match="OPENPIPE_RUNNER__KEEP_RUNS"):
        locked.patch({"runner.keep_runs": 5})
    field = next(f for f in locked.fields() if f.key == "runner.keep_runs")
    assert field.locked is True


def test_readonly_paths_are_locked(store: SettingsStore) -> None:
    with pytest.raises(ConflictError, match="read-only"):
        store.patch({"paths.data_dir": "/x"})


def test_password_is_masked_and_blank_keeps_value(store: SettingsStore) -> None:
    store.patch({"git.token": "ghp_secret"})
    field = next(f for f in store.fields() if f.key == "git.token")
    assert field.value == ""
    assert field.is_set is True
    store.patch({"git.token": ""})
    assert store.get_str("git.token") == "ghp_secret"
    store.patch({"git.token": None})
    assert store.get_str("git.token") == ""


def test_list_coercion_accepts_strings() -> None:
    field = SCHEMA_BY_KEY["paths.local_roots"]
    assert coerce(field, "/a, /b\n/c") == ["/a", "/b", "/c"]
    assert coerce(field, '["/a", "/b"]') == ["/a", "/b"]
    assert coerce(field, None) == []


def test_unreadable_overrides_file_is_ignored(store: SettingsStore) -> None:
    store.overrides_path.write_text("{not json")
    assert store.get_int("runner.keep_runs") == 50
    store.overrides_path.write_text("[1]")
    assert store.get_int("runner.keep_runs") == 50


def test_fields_expose_schema_metadata(store: SettingsStore) -> None:
    fields = {f.key: f for f in store.fields()}
    assert fields["runner.keep_runs"].min == 1
    assert fields["docker.mode"].options == ["auto", "dind", "socket"]
    assert fields["runner.max_concurrent_runs"].restart_required is True
