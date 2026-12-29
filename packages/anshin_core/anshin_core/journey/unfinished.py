"""A caller whose call stopped in the middle (the network, a flat battery) calls again.

Code decides it from the journey, not from what the caller says: a phone call on one of the
patients that this number may book for, a few minutes ago, before a visit was booked. The greeting
then asks for the date of birth instead of "are you a new patient?". Nothing personal is said
before that: the caller must be verified in this call too.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from ..store import EngineStore
from .machine import JourneySnapshot
from .states import Channel, JourneyState

WITHIN = timedelta(minutes=30)
IN_THE_MIDDLE = frozenset({JourneyState.COLLECT_DETAILS, JourneyState.OFFER_AND_BOOK})


async def unfinished_call(
    store: EngineStore, hospital_id: str, patient_ids: Iterable[str], now: datetime
) -> JourneySnapshot | None:
    """The journey of the last call that stopped before a visit was booked, if there is one."""
    found: list[tuple[datetime, JourneySnapshot]] = []
    for patient_id in patient_ids:
        journey = await store.open_journey(hospital_id, patient_id)
        if journey is None or journey.state not in IN_THE_MIDDLE:
            continue
        last = await store.journey_history(journey.journey_id, limit=1)
        if last and last[-1].channel == Channel.VOICE.value and now - last[-1].ts <= WITHIN:
            found.append((last[-1].ts, journey))
    return max(found, key=lambda f: f[0])[1] if found else None
