"""Starts the Anshin that is tested: a new, empty database, the demo patients, and the api.

``python engine.py`` serves it for the calls with sound; ``run.py`` uses it for the text calls."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import asyncpg

LOG = Path("/tmp/anshin.log")


class EngineError(RuntimeError):
    """Anshin did not start."""


async def _new_database(url: str) -> None:
    server, name = url.replace("+asyncpg", "").rsplit("/", 1)
    if not name.startswith("anshin_lab"):
        raise EngineError(f"The lab empties its database, so it refuses the name {name!r}.")
    db = await asyncpg.connect(f"{server}/postgres")
    try:
        await db.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        await db.execute(f'CREATE DATABASE "{name}"')
    finally:
        await db.close()


async def _step(what: str, *command: str) -> None:
    p = await asyncio.create_subprocess_exec(
        *command, cwd="/app", stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    out, _ = await p.communicate()
    if p.returncode:
        raise EngineError(f"{what} failed: {out.decode('utf-8', 'replace')[-800:]}")


async def start(host: str = "127.0.0.1") -> asyncio.subprocess.Process:
    await _new_database(os.environ["DATABASE_URL"])
    await _step("The migration", "alembic", "upgrade", "head")
    await _step("The seed", sys.executable, "-m", "app.db.seed")
    LOG.write_text("")
    with open(LOG, "ab") as log:
        return await asyncio.create_subprocess_exec(
            *("uvicorn", "app.main:app", "--host", host, "--port", "8000"),
            *("--log-level", "warning"),
            cwd="/app",
            stdout=log,
            stderr=subprocess.STDOUT,
        )


def last_lines(n: int = 15) -> str:
    return "\n".join(LOG.read_text("utf-8", "replace").splitlines()[-n:]) if LOG.exists() else ""


async def main() -> int:
    api = await start("0.0.0.0")
    code = await api.wait()
    print(last_lines(40))
    return code


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
