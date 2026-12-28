"""Checks and reports test calls (task A-04). See README.md in this folder.

check_calls.py --recent                       the last calls on the server, to find their ids
check_calls.py --real 1=<call id> 6=<call id> judge real calls against calls.yaml
check_calls.py --scripted 1 2 ...             report on the scripted calls in OUT
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
from results import fetch, get, judge, report, scenarios  # noqa: E402

API = os.getenv("API_INTERNAL_URL", "http://api:8000")
HUMAN = "still to fill in by hand: did the caller hear every answer, and was it right?"


def recent() -> None:
    for c in get(API, "/api/dashboard/calls?limit=15", []):
        kind = "WhatsApp" if c["id"].startswith("anshin-wa-") else "browser"
        print(c["started_at"][:19], kind, c["lang"], c["outcome"] or c["status"], c["id"])


def real(pairs: list[str]) -> str:
    from agent.replies import claims_booking

    cases, results = scenarios(), []
    for pair in pairs:
        cid, call_id = pair.split("=", 1)
        case, record = cases[cid], fetch(API, call_id)
        detail = record["detail"]
        lines = [t["text"] for t in detail.get("transcript", []) if t["speaker"] == "agent"]
        problems = judge(case, record, [x for x in lines if x], claims_booking)
        if detail and call_id.startswith("anshin-wa-") != (case["channel"] == "whatsapp"):
            problems.append("wrong channel for this scenario")
        results.append(
            {k: case[k] for k in ("id", "lang", "title")}
            | {
                "kind": "real " + ("WhatsApp" if case["channel"] == "whatsapp" else "browser"),
                "connected": bool(detail),
                "turns": [],
                "timings": detail.get("timings", []),
                "problems": problems,
                "notes": [HUMAN],
            }
        )
    return report(results, kind="REAL calls, made by a person", header=header())


def scripted(ids: list[str]) -> str:
    out, results = Path(os.getenv("OUT", "/out")), []
    for cid in ids:
        f = out / f"{cid}.json"
        if f.exists():
            results.append(json.loads(f.read_text(encoding="utf-8")))
        else:
            results.append(
                {k: scenarios()[cid][k] for k in ("id", "lang", "title")}
                | {"kind": "scripted", "connected": False, "turns": [], "timings": []}
                | {"problems": ["the test itself did not finish"], "notes": []}
            )
    text = report(results, kind="SCRIPTED calls (synthetic voice, not real calls)", header=header())
    return text + (
        "\nReal here: LiveKit rooms, Sarvam, the LLM, the engine and its records. Not real: the "
        "caller (Sarvam's voice, no microphone or phone network) and, for WhatsApp, Meta and "
        "LiveKit's WhatsApp connector. Do not count these as the A-04 calls.\n"
    )


def header() -> dict[str, str]:
    from anshin_core.config import get_settings

    s = get_settings()
    return {
        "Date": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z"),
        "Server": os.getenv("SERVER", "laptop"),
        "Models": f"{s.sarvam_stt_model}, {s.sarvam_tts_model} ({s.sarvam_tts_speaker}), "
        f"{s.llm_model}",
        "LiveKit": "Cloud" if s.livekit_url.startswith("wss://") else "local",
    }


if __name__ == "__main__":
    what, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    if what == "--recent":
        recent()
    elif what == "--real" and args:
        print(real(args))
    elif what == "--scripted" and args:
        print(scripted(args))
    elif what == "--setup" and len(args) == 2:  # for run_calls.sh
        who = scenarios()[args[1]].get(args[0]) or []
        print(who if isinstance(who, str) else " ".join(who))
    else:
        sys.exit(__doc__)
