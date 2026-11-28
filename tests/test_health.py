import os
import time

from app import health


def age(path, seconds):
    old = time.time() - seconds
    os.utime(path, (old, old))


def test_touch_creates_the_file_and_it_is_healthy(tmp_path):
    path = tmp_path / "heartbeat"
    health.touch(path)
    assert path.exists()
    assert health.is_healthy(path=path) is True


def test_touch_creates_missing_parent_directories(tmp_path):
    path = tmp_path / "run" / "heartbeat"
    health.touch(path)
    assert path.exists()


def test_missing_file_is_unhealthy(tmp_path):
    assert health.is_healthy(path=tmp_path / "heartbeat") is False


def test_unreadable_path_is_unhealthy_not_an_error(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    assert health.is_healthy(path=blocker / "heartbeat") is False


def test_stale_file_is_unhealthy(tmp_path):
    path = tmp_path / "heartbeat"
    health.touch(path)
    age(path, 400)
    assert health.is_healthy(max_age_s=180, path=path) is False
    assert health.is_healthy(max_age_s=600, path=path) is True


def test_main_returns_zero_when_healthy(tmp_path, monkeypatch):
    path = tmp_path / "heartbeat"
    monkeypatch.setattr(health, "HEARTBEAT_PATH", path)
    health.touch()
    assert health.main() == 0


def test_main_returns_one_when_missing_or_stale(tmp_path, monkeypatch):
    path = tmp_path / "heartbeat"
    monkeypatch.setattr(health, "HEARTBEAT_PATH", path)
    assert health.main() == 1
    health.touch()
    age(path, 400)
    assert health.main() == 1
