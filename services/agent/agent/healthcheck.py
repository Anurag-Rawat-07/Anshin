"""Docker healthcheck: healthy while the worker keeps touching its heartbeat file.

Run as ``python -m agent.healthcheck``. Importing this module has no side effects.
"""

import os
import sys
import time

HEARTBEAT_FILE = "/tmp/anshin-agent-heartbeat"
MAX_AGE_S = 30


def is_healthy() -> bool:
    try:
        return time.time() - os.path.getmtime(HEARTBEAT_FILE) < MAX_AGE_S
    except OSError:
        return False


if __name__ == "__main__":
    sys.exit(0 if is_healthy() else 1)
