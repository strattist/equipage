"""Settings read from the environment. Modules read these as `config.X` at call
time so tests can monkeypatch them."""

import os
import tempfile
from collections.abc import Mapping, MutableMapping
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent

DATA_DIR: Path = Path(os.environ.get("DATA_DIR", ROOT / "data"))
DB_PATH: Path = DATA_DIR / "agents.sqlite3"
PROFILE_PATH: Path = DATA_DIR / "profile.json"
PROMPTS_DIR: Path = ROOT / "prompts"

MODEL: str = os.environ.get("CLAUDE_MODEL") or "claude-opus-5-5"
TZ: ZoneInfo = ZoneInfo(os.environ.get("TZ") or "Europe/Paris")
PROGRESS_AUTO_DAYS: int = int(os.environ.get("PROGRESS_AUTO_DAYS") or 0)
PROGRESS_HOUR: int = int(os.environ.get("PROGRESS_HOUR") or 18)
NUTRITION_WEEKLY_HOUR: int = int(os.environ.get("NUTRITION_WEEKLY_HOUR") or 10)

# Egress proxy for Discord and Mealie (the Anthropic SDK reads HTTPS_PROXY itself).
PROXY_URL: str | None = os.environ.get("HTTPS_PROXY") or None

HISTORY_LIMIT = 24

SECRET_NAMES = (
    "ANTHROPIC_API_KEY",
    "DISCORD_TOKEN",
    "MEALIE_READ_TOKEN",
    "MEALIE_WRITE_TOKEN",
    "MEALIE_API_TOKEN",
)


def require(name: str) -> str:
    """Return the environment variable `name`, or exit naming it."""
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Missing required environment variable: {name}")
    return value


def mealie_token(role: str, env: Mapping[str, str] = os.environ) -> str | None:
    """Mealie API token for `role` ("read" or "write"): the role's own token, else the
    legacy single MEALIE_API_TOKEN, else None."""
    return (
        env.get(f"MEALIE_{role.upper()}_TOKEN") or env.get("MEALIE_API_TOKEN") or None
    )


def load_secret_files(env: MutableMapping[str, str] = os.environ) -> None:
    """For each secret `NAME` with `NAME_FILE` set, read that file (Docker secrets)
    and store its stripped text in `env[NAME]`. Exit naming the variable when both
    are set, or when the file cannot be read or is empty."""
    for name in SECRET_NAMES:
        path = env.get(f"{name}_FILE")
        if not path:
            continue
        if env.get(name):
            raise SystemExit(f"Set either {name} or {name}_FILE, not both")
        try:
            value = Path(path).read_text().strip()
        except OSError as exc:
            raise SystemExit(f"Cannot read {name}_FILE ({path}): {exc}") from exc
        if not value:
            raise SystemExit(f"{name}_FILE ({path}) is empty")
        env[name] = value


def ensure_data_dir(path: Path | None = None) -> None:
    """Exit with a clear message when the data directory cannot be written, instead of
    the bare `unable to open database file` SQLite would give later."""
    path = DATA_DIR if path is None else path
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path):
            pass
    except OSError as exc:
        raise SystemExit(
            f"Cannot write to the data directory {path}: {exc.strerror}. It must be "
            f"writable by uid {os.getuid()}; in Docker, the folder mounted on /data "
            f"must be owned by that uid and DATA_DIR must be /data."
        ) from exc


load_secret_files()
