"""LiveKit Agents worker. OWNER: Role A.

The worker always registers with LiveKit (ws://livekit:7880, devkey/secret) and joins every
caller room. Speech is Sarvam (Saaras STT, Bulbul TTS). It never exits because of a missing
key:

* LLM key missing -> mode ``demo_script``: the rule-based demo script answers instead of a
  model, through the same guards and tools (``DEMO_SCRIPT=false`` -> mode ``listen_only``:
  the caller is transcribed and Anshin says, in their language, that the key is not set).
* SARVAM_API_KEY missing -> the agent stays in the room, tells the browser "Key not set:
  SARVAM" (data topic ``agent_status``) and starts talking once speech is ready.

A heartbeat (Redis ``anshin:agent:heartbeat`` + a file for the Docker healthcheck) reports
the mode to /status.
"""

from __future__ import annotations

import json
import logging
import pathlib
import sys
import threading
import time

import redis
from anshin_core.config import get_settings, missing_keys

from .healthcheck import HEARTBEAT_FILE

log = logging.getLogger("anshin.agent")
HEARTBEAT_KEY = "anshin:agent:heartbeat"
HEARTBEAT_EVERY_S = 5
#: ready processes waiting for a call. LiveKit's default (4) starts four at once, each with
#: seconds of imports and ~200 MB: on one small server that starves the calls themselves.
IDLE_PROCESSES = 2
INIT_TIMEOUT_S = 30.0  # LiveKit's 10 s is too short when the whole stack is starting
#: this worker is the only one: a call it refuses is a caller in silence
MAX_LOAD = 0.95
STATE: dict = {"mode": "starting", "missing_keys": []}


def _heartbeat_loop() -> None:
    r = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    while True:
        pathlib.Path(HEARTBEAT_FILE).touch()
        try:
            r.set(HEARTBEAT_KEY, json.dumps({"ts": time.time(), **STATE}), ex=60)
        except Exception as exc:  # noqa: BLE001 - redis down must not kill the worker
            log.warning("heartbeat failed: %s", exc)
        time.sleep(HEARTBEAT_EVERY_S)


def start_heartbeat() -> None:
    threading.Thread(target=_heartbeat_loop, daemon=True).start()


def prewarm(proc) -> None:  # proc: livekit.agents.JobProcess
    """Load the Silero VAD once per process (bundled model, no download)."""
    from livekit.plugins import silero

    from .near import NearVAD
    from .pipeline import load_early

    load_early()  # heavy imports and files now, not during the first call
    min_silence_s = get_settings().vad_min_silence_ms / 1000
    detector = silero.VAD.load(min_silence_duration=min_silence_s)
    proc.userdata["vad"] = NearVAD(detector, min_silence_s)


async def entrypoint(ctx) -> None:  # ctx: livekit.agents.JobContext
    from .pipeline import CallPipeline

    await ctx.connect()
    log.info("joined room %s", ctx.room.name)
    await CallPipeline(ctx, vad=ctx.proc.userdata["vad"]).run()


def run_livekit_worker() -> None:
    from livekit.agents import WorkerOptions, cli

    s = get_settings()
    sys.argv = [sys.argv[0], "start"]
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            prewarm_fnc=prewarm,
            ws_url=s.livekit_url,
            api_key=s.livekit_api_key,
            api_secret=s.livekit_api_secret,
            agent_name="",  # empty -> automatically dispatched to every new room
            num_idle_processes=IDLE_PROCESSES,
            initialize_process_timeout=INIT_TIMEOUT_S,
            load_threshold=MAX_LOAD,
        )
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    missing = [k for k in missing_keys() if k == "LLM"]
    demo = bool(missing) and get_settings().demo_script
    mode = "demo_script" if demo else "listen_only" if missing else "ready"
    STATE.update(mode=mode, missing_keys=missing)
    if demo:
        log.warning("Key not set: LLM. Calls are answered by the demo script (DEMO_SCRIPT).")
    elif missing:
        log.warning("Key not set: LLM. Joining calls in listen-only mode (captions + safety).")
    if "SARVAM" in missing_keys():
        log.warning("Key not set: SARVAM. Calls connect, but Anshin cannot hear or speak.")
    start_heartbeat()
    while True:
        try:
            run_livekit_worker()
            log.warning("LiveKit worker exited; restarting in 5 s")
        except SystemExit as exc:
            log.warning("LiveKit worker stopped (%s); restarting in 5 s", exc.code)
        except Exception:  # noqa: BLE001 - stay up; /status shows the error mode
            log.exception("LiveKit worker crashed; restarting in 5 s")
        STATE["mode"] = "error"
        time.sleep(5)


if __name__ == "__main__":
    main()
