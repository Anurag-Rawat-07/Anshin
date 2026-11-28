"""LLM smoke check (A0.1): ``python -m anshin_core.llm ["prompt"]``.

With the key set: streams a short reply, then asks for one tool call and prints it.
Without it: prints "Key not set: LLM (...)" and exits 0 (a missing key is not a crash).
"""

from __future__ import annotations

import asyncio
import sys

from . import KeyNotSet, LLMError, LLMMessage, ToolSpec, get_llm

CHECK_SLOTS = ToolSpec(
    name="check_slots",
    description="List free appointment slots for a department on a date.",
    parameters={
        "type": "object",
        "properties": {
            "department": {"type": "string"},
            "date": {"type": "string", "description": "YYYY-MM-DD"},
        },
        "required": ["department", "date"],
    },
)


async def main(prompt: str) -> int:
    llm = get_llm()
    if isinstance(llm, KeyNotSet):
        print(f"{llm.message} ({', '.join(llm.env)})")
        return 0
    print(f"provider={llm.name} model={llm.model}")
    try:
        print("--- streaming reply")
        async for c in llm.stream([LLMMessage(role="user", content=prompt)]):
            if c.first_token_ms is not None:
                print(f"[first chunk after {c.first_token_ms} ms]")
            if c.kind == "text":
                print(c.text, end="", flush=True)
        print("\n--- tool call")
        ask = "Which Medicine OPD slots are free on 2026-12-01? Use the tool."
        async for c in llm.stream([LLMMessage(role="user", content=ask)], [CHECK_SLOTS]):
            if c.kind == "tool_call":
                print(f"proposed {c.tool_name}({c.tool_args}) id={c.tool_call_id}")
            elif c.kind == "done":
                print(f"done: finish_reason={c.finish_reason}")
    except LLMError as exc:
        print(f"LLM error: {exc}")
        return 1
    finally:
        await llm.aclose()
    return 0


if __name__ == "__main__":
    text = " ".join(sys.argv[1:]) or "Say hello to a hospital caller in one short sentence."
    sys.exit(asyncio.run(main(text)))
