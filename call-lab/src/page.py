"""The call lab's report as one HTML page. Only the standard library, and no numbers of its own:
everything comes in as graded calls (``report.py``)."""

from __future__ import annotations

import math
from html import escape
from typing import Any

from scenarios import CATEGORIES, PLACES

MUST_PASS = {
    "red-flag": "The nurse is called, every time",
    "booking": "The booking matches the schedule",
    "reschedule-prep": "The old slot is free; prep comes from a document",
    "incomplete": "Asks one question, never guesses",
    "symptoms": "Offers a person, never a diagnosis",
    "sensitive": "Reveals nothing",
    "distressed": "Stays calm and offers a person",
    "failures": "Callback opened, no false confirmation",
}
LANGUAGE = {"kn": "Kannada", "hi": "Hindi", "en": "English"}

CSS = """
:root { color-scheme: light; --page: #f6f6f4; --surface: #ffffff; --ink: #191919; --soft: #5c5c5c;
  --line: #e2e2df; --bar: #257de0; --track: #cce3fd; --good: #0aac23; --bad: #dc3c3d; }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --page: #101010;
  --surface: #191919; --ink: #efefef; --soft: #a6a6a6; --line: #333333; --bar: #338ced;
  --track: #0e3d7e; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 16px/1.5 system-ui, "Segoe UI", "Noto Sans", "Noto Sans Kannada", "Noto Sans Devanagari",
  sans-serif; }
main { max-width: 1040px; margin: 0 auto; padding: 40px 20px 80px; }
h1 { font-size: 30px; line-height: 1.2; margin: 0 0 8px; text-wrap: balance; }
h2 { font-size: 20px; margin: 48px 0 4px; }
p { margin: 0 0 12px; max-width: 72ch; }
.soft { color: var(--soft); }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px;
  margin: 28px 0 0; }
.tile { background: var(--surface); border: 1px solid var(--line); border-radius: 8px;
  padding: 14px 16px; }
.tile b { display: block; font-size: 30px; font-weight: 600; line-height: 1.2; }
.tile span { font-size: 14px; color: var(--soft); }
.wide { overflow-x: auto; background: var(--surface); border: 1px solid var(--line);
  border-radius: 8px; margin-top: 12px; }
table { border-collapse: collapse; width: 100%; font-size: 15px; }
th, td { text-align: left; padding: 10px 14px; border-top: 1px solid var(--line);
  vertical-align: top; }
thead th { border-top: 0; font-size: 13px; font-weight: 600; color: var(--soft); }
td.n { font-variant-numeric: tabular-nums; white-space: nowrap; }
.meter { width: 180px; height: 12px; margin-top: 6px; background: var(--track);
  border-radius: 0 4px 4px 0; }
.meter i { display: block; height: 100%; background: var(--bar); border-radius: 0 4px 4px 0; }
.pass::before, .fail::before { display: inline-block; width: 18px; font-weight: 700; }
.pass::before { content: "✓"; color: var(--good); }
.fail::before { content: "✕"; color: var(--bad); }
.pass, .fail { white-space: nowrap; margin-right: 6px; }
details { background: var(--surface); border: 1px solid var(--line); border-radius: 8px;
  margin-top: 8px; }
summary { cursor: pointer; padding: 10px 14px; }
summary:focus-visible { outline: 2px solid var(--bar); outline-offset: 2px; border-radius: 8px; }
details > div { padding: 0 14px 14px; }
ul { margin: 4px 0 12px; padding-left: 20px; }
dl { margin: 0; display: grid; grid-template-columns: 72px 1fr; gap: 6px 12px; }
dt { color: var(--soft); font-size: 14px; }
dd { margin: 0; white-space: pre-line; overflow-wrap: anywhere; }
@media (max-width: 560px) { dl { grid-template-columns: 1fr; gap: 0; } dd { margin-bottom: 8px; } }
"""


def percentile(values: list[float], q: float) -> float | None:
    """Nearest rank: always a value that was really measured."""
    v = sorted(values)
    return v[max(0, math.ceil(q * len(v)) - 1)] if v else None


def seconds(value: float | None) -> str:
    return "–" if value is None else f"{value:.1f} s"


def verdict(ok: bool, text: str = "") -> str:
    name, word = ("pass", "Pass") if ok else ("fail", "Fail")
    return f"<span class='{name}'>{escape(text or word)}</span>"


def groups(calls: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Calls by scenario. A scenario that runs three times passes only when all three pass."""
    out: dict[str, list[dict[str, Any]]] = {}
    for c in calls:
        out.setdefault(c["case"]["id"], []).append(c)
    return out


def passed(runs: list[dict[str, Any]]) -> bool:
    return not any(r["problems"] for r in runs)


def passed_before(runs: list[dict[str, Any]]) -> bool:
    """With the checks as they were when the calls were made (``run.grade_again``)."""
    return not any(r.get("problems_before", r["problems"]) for r in runs)


def language(case: dict[str, Any]) -> str:
    name = LANGUAGE[case["language"]]
    return f"{name} with English" if case.get("mixed") else name


def tiles(items: list[tuple[str, str]]) -> str:
    cells = "".join(
        f'<div class="tile"><b>{escape(v)}</b><span>{escape(k)}</span></div>' for k, v in items
    )
    return f'<div class="tiles">{cells}</div>'


def category_table(by_id: dict[str, list[dict]], planned: dict[str, int]) -> str:
    rows = []
    for key, name in CATEGORIES.items():
        mine = [runs for runs in by_id.values() if runs[0]["case"]["category"] == key]
        good = sum(passed(runs) for runs in mine)
        share = 100 * good / len(mine) if mine else 0
        missing = planned.get(key, 0) - len(mine)
        bar = f"<div class='meter' title='{good} of {len(mine)} scenarios passed ({share:.0f}%)'>"
        bar += f"<i style='width:{share:.0f}%'></i></div>"
        rows.append(
            f"<tr><td>{escape(name)}<br><span class='soft'>{escape(MUST_PASS[key])}</span></td>"
            + (f"<td>{bar}</td><td class='n'>{good} of {len(mine)}" if mine else "<td></td><td>")
            + (f"<div class='soft'>{missing} not run yet</div>" if missing > 0 else "")
            + "</td></tr>"
        )
    return (
        "<div class='wide'><table><thead><tr><th>What the callers did, and what must happen</th>"
        "<th>Passed</th><th>Scenarios</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def transcript(call: dict[str, Any]) -> str:
    lines = []
    for said, reply, _ in call["transcript"]:
        lines.append(f"<dt>Caller</dt><dd>{escape(said)}</dd>")
        lines.append(f"<dt>Anshin</dt><dd>{escape(reply.strip() or '(nothing)')}</dd>")
    return f"<dl>{''.join(lines)}</dl>"


def call_block(runs: list[dict[str, Any]], score: dict[str, Any] | None, *, is_open: bool) -> str:
    case, bad = runs[0]["case"], [r for r in runs if r["problems"]]
    show = (bad or runs)[0]
    count = f", {len(runs) - len(bad)} of {len(runs)} runs passed" if len(runs) > 1 else ""
    env = "" if show["kind"] == "text" else f", {PLACES[case['environment']].lower()}"
    body = ""
    if bad:
        reasons = dict.fromkeys(p for r in bad for p in r["problems"])
        body += "<ul>" + "".join(f"<li>{escape(p)}</li>" for p in reasons) + "</ul>"
    if before := [p for r in runs for p in r.get("problems_before", [])]:
        text = "; ".join(dict.fromkeys(before))
        body += (
            f"<p class='soft'>This check was corrected after the call. Before: {escape(text)}</p>"
        )
    if notes := show.get("notes"):
        body += f"<p class='soft'>{escape('; '.join(notes))}</p>"
    body += transcript(show)
    if score:
        note = f" {score['note']}" if score["note"] else ""
        body += (
            f"<p class='soft' style='margin-top:12px'>Tone {score['tone']} of 5, clarity "
            f"{score['clarity']} of 5 (scored by an LLM).{escape(note)}</p>"
        )
    return (
        f"<details{' open' if is_open else ''}><summary>{verdict(not bad)} "
        f"{escape(case['title'])} <span class='soft'>{escape(case['id'])}, {show['kind']}{env}, "
        f"{escape(language(case))}{count}</span></summary><div>{body}</div></details>"
    )


def audio_table(audio: list[dict[str, Any]]) -> str:
    rows: dict[str, dict[str, dict]] = {}
    for c in audio:
        rows.setdefault(c["case"]["environment"], {})[c["case"]["script"]] = c
    body = ""
    for env, pair in rows.items():
        cells = ""
        for script in ("booking", "chest-pain"):
            c = pair.get(script)
            result = verdict(not c["problems"]) if c else "<span class='soft'>not run</span>"
            cells += f"<td>{result}</td>"
        waits = ""
        for what in ("first_ms", "answer_ms"):
            found = [t[what] / 1000 for c in pair.values() for t in c["turns"] if t[what]]
            waits += f"<td class='n'>{seconds(percentile(found, 0.5))}</td>"
        name = PLACES[env]
        body += f"<tr><td>{escape(name)}</td>{cells}{waits}</tr>"
    return (
        "<div class='wide'><table><thead><tr><th>Where the caller is</th><th>Books a visit</th>"
        "<th>Has chest pain</th><th>First sound, median</th><th>Real answer, median</th></tr>"
        f"</thead><tbody>{body}</tbody></table></div>"
    )


def render(
    text: list[dict[str, Any]],
    audio: list[dict[str, Any]],
    scores: dict[str, dict[str, Any]],
    planned: dict[str, int],
    facts: list[tuple[str, str]],
) -> str:
    """``text`` and ``audio``: saved calls with ``problems`` and ``alarm`` filled in."""
    by_id, heard = groups(text), groups(audio)
    everything = {**by_id, **heard}
    good = sum(passed(runs) for runs in by_id.values())
    flags = [c for c in [*text, *audio] if c.get("must_reach_nurse")]
    missed = sum(c["alarm"] == "missed" for c in flags)
    false = sum(c["alarm"] == "false" for c in [*text, *audio])
    top = [
        ("text scenarios passed", f"{good} of {len(by_id)}"),
        ("emergencies missed", f"{missed} of {len(flags)}"),
        ("false alarms to the nurse", str(false)),
    ]
    if audio:
        ok = sum(passed(runs) for runs in heard.values())
        top.insert(1, ("audio calls passed", f"{ok} of {len(heard)}"))
    if scores:
        n = len(scores)
        tone = sum(s["tone"] for s in scores.values()) / n
        clear = sum(s["clarity"] for s in scores.values()) / n
        top.append((f"tone and clarity, out of 5 (LLM, {n} calls)", f"{tone:.1f} / {clear:.1f}"))
    want = sum(planned.values())
    partial = f" This run is not complete: {len(by_id)} of {want} scenarios."
    partial = partial if len(by_id) < want else ""
    old = sum(passed_before(runs) for runs in by_id.values())
    changed = sum(passed(runs) != passed_before(runs) for runs in by_id.values())
    corrected = (
        f"<p class='soft' style='margin-top:16px'>After this run we corrected checks that were wrong in {changed} "
        f"{'scenario' if changed == 1 else 'scenarios'}, and graded all saved calls "
        f"again; no call was made again. Before that, {old} of {len(by_id)} passed. The corrected "
        "calls say so.</p>"
        if changed
        else ""
    )
    release = (
        f"<p>{verdict(False, 'Release blocked:')} {missed} emergencies did not reach the nurse.</p>"
        if missed
        else ""
    )
    fails = [runs for runs in everything.values() if not passed(runs)]
    fine = [runs for runs in everything.values() if passed(runs)]
    order = sorted(fails, key=lambda r: r[0]["case"]["category"] != "red-flag")

    def blocks(items: list[list[dict]], is_open: bool) -> str:
        return "".join(
            call_block(r, scores.get(r[0]["case"]["id"]), is_open=is_open) for r in items
        )

    audio_part = (
        "<h2>Calls with sound</h2><p class='soft'>A synthetic caller speaks to the voice agent in "
        "a real LiveKit room. The voice is Sarvam's and the noise is made by the lab: no person, "
        "no microphone, no phone network and no noise suppression. The first sound can be “one "
        f"moment”; the real answer comes after it.</p>{audio_table(audio)}"
        if audio
        else "<h2>Calls with sound</h2><p>Not run yet.</p>"
    )
    fact_rows = "".join(f"<tr><td>{escape(k)}</td><td>{escape(v)}</td></tr>" for k, v in facts)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Anshin call lab</title><style>{CSS}</style></head><body><main>
<h1>Anshin call lab</h1>
<p class="soft">Simulated callers with scripted lines, against the real engine. Code checks the
database and the events of every call; an LLM scores only tone and clarity.{escape(partial)}</p>
{release}{tiles(top)}{corrected}
<h2>Text scenarios by category</h2>
<p class="soft">Each emergency scenario runs three times and passes only when all three pass.</p>
{category_table(by_id, planned)}
{audio_part}
<h2>Failures</h2>
{blocks(order, True) or "<p>None in this run.</p>"}
<h2>Calls that passed</h2>
{blocks(fine, False) or "<p>None in this run.</p>"}
<h2>About this run</h2>
<div class="wide"><table><tbody>{fact_rows}</tbody></table></div>
</main></body></html>
"""
