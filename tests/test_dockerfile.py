"""Static guards on the Dockerfile and .dockerignore (the image is built on the NAS, not in CI)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _instructions():
    """Return the Dockerfile as (keyword, arguments) pairs, joining continuation lines."""
    text = (ROOT / "Dockerfile").read_text().replace("\\\n", " ")
    pairs = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        keyword, _, args = line.partition(" ")
        pairs.append((keyword.upper(), args.strip()))
    return pairs


def _args(keyword):
    return [args for kw, args in _instructions() if kw == keyword]


def test_base_image_is_pinned_by_digest():
    assert re.fullmatch(r"python:3\.12-slim@sha256:[0-9a-f]{64}", _args("FROM")[0])


def test_dependencies_install_with_require_hashes():
    pip_lines = [a for a in _args("RUN") if "pip install" in a]
    assert pip_lines
    assert all("--require-hashes" in line for line in pip_lines)


def test_final_user_is_numeric_and_not_root():
    user = _args("USER")[-1]
    uid, _, gid = user.partition(":")
    assert uid.isdigit() and uid != "0"
    assert not gid or (gid.isdigit() and gid != "0")


def test_healthcheck_runs_the_health_module():
    healthchecks = _args("HEALTHCHECK")
    assert healthchecks
    assert "app.health" in healthchecks[-1]


def test_dockerignore_excludes_secrets():
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    assert "secrets/" in lines
