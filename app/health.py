"""Heartbeat file shared by the bot and the container healthcheck.

Imports nothing from the rest of the app, so `python -m app.health` runs
without any Discord settings.
"""

import os
import time
from pathlib import Path

HEARTBEAT_PATH = Path(os.environ.get("HEARTBEAT_PATH", "/tmp/heartbeat"))


def touch(path: Path | None = None) -> None:
    target = path or HEARTBEAT_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch()


def is_healthy(max_age_s: float = 180, path: Path | None = None) -> bool:
    target = path or HEARTBEAT_PATH
    try:
        age = time.time() - target.stat().st_mtime
    except OSError:
        return False
    return age <= max_age_s


def main() -> int:
    return 0 if is_healthy() else 1


if __name__ == "__main__":
    raise SystemExit(main())
