import importlib
import os

import pytest


def test_require_returns_value(monkeypatch):
    from app import config

    monkeypatch.setenv("SOME_SETTING", "value-1")
    assert config.require("SOME_SETTING") == "value-1"


def test_require_missing_exits_with_name(monkeypatch):
    from app import config

    monkeypatch.delenv("MISSING_SETTING", raising=False)
    with pytest.raises(SystemExit) as exc:
        config.require("MISSING_SETTING")
    assert "MISSING_SETTING" in str(exc.value)


def test_model_default_is_opus_5_5(monkeypatch):
    from app import config

    monkeypatch.delenv("CLAUDE_MODEL", raising=False)
    importlib.reload(config)
    assert config.MODEL == "claude-opus-5-5"


def test_progress_auto_days_empty_means_off(monkeypatch):
    from app import config

    monkeypatch.setenv("PROGRESS_AUTO_DAYS", "")
    importlib.reload(config)
    assert config.PROGRESS_AUTO_DAYS == 0


def test_mealie_token_prefers_the_role_token_then_the_legacy_one():
    from app import config

    assert config.mealie_token("read", {}) is None
    assert config.mealie_token("write", {}) is None
    legacy = {"MEALIE_API_TOKEN": "legacy"}
    assert config.mealie_token("read", legacy) == "legacy"
    assert config.mealie_token("write", legacy) == "legacy"
    mixed = {**legacy, "MEALIE_READ_TOKEN": "r"}
    assert config.mealie_token("read", mixed) == "r"
    assert config.mealie_token("write", mixed) == "legacy"
    assert config.mealie_token("write", {"MEALIE_WRITE_TOKEN": "w"}) == "w"


def test_secret_file_is_read_and_stripped(tmp_path):
    from app import config

    secret = tmp_path / "token"
    secret.write_text("abc123\n")
    env = {"DISCORD_TOKEN_FILE": str(secret)}
    config.load_secret_files(env)
    assert env["DISCORD_TOKEN"] == "abc123"


def test_secret_without_file_is_untouched():
    from app import config

    env = {"DISCORD_TOKEN": "plain"}
    config.load_secret_files(env)
    assert env == {"DISCORD_TOKEN": "plain"}


@pytest.mark.parametrize("case", ["both", "missing", "empty"])
def test_bad_secret_file_exits_naming_the_variable(tmp_path, case):
    from app import config

    good = tmp_path / "good"
    good.write_text("abc123\n")
    empty = tmp_path / "empty"
    empty.write_text("\n")
    env = {
        "both": {"DISCORD_TOKEN": "plain", "DISCORD_TOKEN_FILE": str(good)},
        "missing": {"DISCORD_TOKEN_FILE": str(tmp_path / "absent")},
        "empty": {"DISCORD_TOKEN_FILE": str(empty)},
    }[case]
    with pytest.raises(SystemExit) as exc:
        config.load_secret_files(env)
    assert "DISCORD_TOKEN" in str(exc.value)


def test_proxy_url_is_read_from_https_proxy(monkeypatch):
    from app import config

    monkeypatch.setenv("HTTPS_PROXY", "http://egress:3128")
    importlib.reload(config)
    assert config.PROXY_URL == "http://egress:3128"
    # Leave the module as the environment (no proxy) defines it for later tests.
    monkeypatch.setenv("HTTPS_PROXY", "")
    importlib.reload(config)


def test_proxy_url_is_none_when_https_proxy_is_empty(monkeypatch):
    from app import config

    monkeypatch.setenv("HTTPS_PROXY", "")
    importlib.reload(config)
    assert config.PROXY_URL is None


def test_ensure_data_dir_creates_and_accepts_a_writable_directory(tmp_path):
    from app import config

    target = tmp_path / "data"
    config.ensure_data_dir(target)
    assert target.is_dir()


def test_ensure_data_dir_exits_with_a_clear_message_when_it_is_a_file(tmp_path):
    from app import config

    blocker = tmp_path / "data"
    blocker.write_text("not a directory")
    with pytest.raises(SystemExit) as exc:
        config.ensure_data_dir(blocker)
    message = str(exc.value)
    assert str(blocker) in message and "writable by uid" in message


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory permissions")
def test_ensure_data_dir_exits_when_the_directory_is_read_only(tmp_path):
    from app import config

    target = tmp_path / "data"
    target.mkdir(mode=0o500)
    try:
        with pytest.raises(SystemExit) as exc:
            config.ensure_data_dir(target)
        assert "Cannot write to the data directory" in str(exc.value)
    finally:
        target.chmod(0o700)
