"""Which Anshin is tested. The version is a hash of the engine's source files, so the same files are
the same version on every computer, also with changes that are not committed."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

ENGINE = Path("/engine")  # the folders of Anshin, read-only (docker-compose.yml)
SKIP = {"__pycache__", "tests", "scripts", "eval", "eval_audio"}


def engine_version(root: Path = ENGINE) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root)
        if not path.is_file() or parts.parts[0] == "git" or SKIP & set(parts.parts):
            continue
        digest.update(parts.as_posix().encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:7]


def commit(git: Path = ENGINE / "git") -> str:
    """The commit that is checked out, without the git program."""
    try:
        head = (git / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head[:7]
        ref = head.removeprefix("ref: ")
        if (git / ref).exists():
            return (git / ref).read_text().strip()[:7]
        packed = re.search(rf"^(\w+) {re.escape(ref)}$", (git / "packed-refs").read_text(), re.M)
        return packed.group(1)[:7] if packed else "unknown"
    except OSError:
        return "unknown"
