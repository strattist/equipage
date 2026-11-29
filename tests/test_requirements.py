"""The dependency lock must be exact and hash-pinned so the image build can use --require-hashes."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIN = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?==[A-Za-z0-9.!+_-]+$"
)
HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}")


def _requirements():
    """Yield (requirement, hash options) per entry, joining continuation lines."""
    text = (ROOT / "requirements.txt").read_text().replace("\\\n", " ")
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        spec, _, rest = line.partition(" --hash=")
        # Drop an environment marker, which uv --universal appends to the pin.
        spec = spec.split(";", 1)[0].strip()
        hashes = HASH.findall(" --hash=" + rest) if rest else []
        yield spec, hashes


def test_requirements_in_exists():
    assert (ROOT / "requirements.in").is_file()


def test_every_requirement_is_pinned_with_hashes():
    entries = list(_requirements())
    assert entries
    for spec, hashes in entries:
        assert PIN.match(spec), f"not an exact pin: {spec!r}"
        assert hashes, f"no sha256 hash for {spec!r}"
