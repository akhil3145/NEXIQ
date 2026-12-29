"""The installer edits a file that belongs to another app, so it must never lose anything."""

import json

import pytest

from scripts import setup_claude_desktop as setup

EXISTING = {
    "preferences": {"theme": "dark", "name": "Zoë"},
    "mcpServers": {"other": {"command": "npx", "args": ["-y", "x"], "env": {"A": "1"}}},
}


@pytest.fixture
def config_file(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    path.write_text(json.dumps(EXISTING, ensure_ascii=False), encoding="utf-8")
    return path


def run(path, *flags):
    return setup.main([*flags, "--config", str(path)])


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_preview_changes_nothing(config_file, tmp_path):
    before = config_file.read_bytes()
    assert run(config_file) == 0
    assert config_file.read_bytes() == before
    assert list(tmp_path.iterdir()) == [config_file]


def test_apply_keeps_everything_else_and_makes_an_exact_backup(config_file, tmp_path):
    before = config_file.read_bytes()
    assert run(config_file, "--apply") == 0
    after = load(config_file)
    entry = after["mcpServers"].pop("nexiq")
    assert after == EXISTING
    assert entry["command"].endswith(r".venv\Scripts\python.exe")
    assert entry["args"][0].endswith("server.py")
    backups = list(tmp_path.glob("*.backup-*"))
    assert [b.read_bytes() for b in backups] == [before]
    assert not list(tmp_path.glob("*.tmp"))


def test_apply_twice_changes_nothing_the_second_time(config_file, tmp_path):
    run(config_file, "--apply")
    first = config_file.read_bytes()
    assert run(config_file, "--apply") == 0
    assert config_file.read_bytes() == first
    assert len(list(tmp_path.glob("*.backup-*"))) == 1


def test_remove_restores_the_original_content(config_file):
    run(config_file, "--apply")
    assert run(config_file, "--remove") == 0
    assert load(config_file) == EXISTING


def test_missing_or_empty_file_is_created(tmp_path):
    for name, content in (("missing.json", None), ("empty.json", "")):
        path = tmp_path / name
        if content is not None:
            path.write_text(content)
        assert run(path, "--apply") == 0
        assert list(load(path)["mcpServers"]) == ["nexiq"]


@pytest.mark.parametrize("content", ['{"a": 1,}', "[]", '{"mcpServers": []}', '{"mcpServers": null}', "\x00"])
def test_unexpected_content_is_left_alone(tmp_path, content):
    path = tmp_path / "claude_desktop_config.json"
    path.write_text(content)
    assert run(path, "--apply") == 1
    assert path.read_text() == content
    assert list(tmp_path.iterdir()) == [path]


def test_another_server_with_our_name_is_not_replaced(config_file):
    settings = load(config_file)
    settings["mcpServers"]["nexiq"] = {"command": "something-else"}
    config_file.write_text(json.dumps(settings))
    assert run(config_file, "--apply") == 1
    assert load(config_file) == settings


def test_a_change_made_by_claude_desktop_meanwhile_is_not_overwritten(config_file, tmp_path):
    stale = config_file.read_bytes()
    config_file.write_text('{"newer": true}')
    with pytest.raises(setup.SetupError, match="changed in the meantime"):
        setup.write(config_file, stale, {"mcpServers": {}})
    assert load(config_file) == {"newer": True}
    assert not list(tmp_path.glob("*.tmp"))


def test_finds_the_folder_in_use_and_skips_the_one_left_behind(tmp_path):
    local, roaming = tmp_path / "Local", tmp_path / "Roaming"
    old = roaming / "Claude"
    old.mkdir(parents=True)
    assert setup.find_config(local, roaming) == old / setup.CONFIG_NAME  # classic install

    (old / ".user-data-left.claude_abc").touch()
    with pytest.raises(setup.SetupError, match="not found"):
        setup.find_config(local, roaming)

    new = local / "Claude-Data" / "claude_abc"
    new.mkdir(parents=True)
    assert setup.find_config(local, roaming) == new / setup.CONFIG_NAME  # current Store build
