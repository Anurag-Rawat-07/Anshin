"""What a browser caller's LiveKit token allows and reveals (task A-02). No key, no network."""

from __future__ import annotations

import json

import pytest
from anshin_core.config import Settings
from app.routers import livekit_token as lt
from livekit import api as lk

KEY, SECRET = "test-key", "a-test-secret-that-is-long-enough-for-hs256"


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch):
    async def ready() -> dict:
        return {"status": "ready"}

    async def _ask(url: str = "wss://x.livekit.cloud", **body):
        s = Settings(livekit_url=url, livekit_api_key=KEY, livekit_api_secret=SECRET)
        monkeypatch.setattr(lt, "settings", s)
        monkeypatch.setattr(lt, "speech_status", ready)
        out = await lt.token(lt.TokenRequest(**body))
        return out, lk.TokenVerifier(KEY, SECRET).verify(out["token"])

    return _ask


@pytest.mark.asyncio
async def test_a_caller_may_talk_in_their_own_room_and_nothing_more(ask) -> None:
    one, claims = await ask(lang="hi")
    two, _ = await ask(lang="hi")
    v = claims.video
    assert v.room_join and v.can_publish and v.can_subscribe
    assert v.room == one["room"] != two["room"]
    assert not (v.room_admin or v.room_create or v.room_list or v.room_record)
    assert claims.identity == one["identity"]
    assert json.loads(claims.metadata) == {"lang": "hi"}  # unknown number: nothing about anyone


@pytest.mark.asyncio
async def test_the_secret_stays_on_the_server_and_a_wrong_one_is_refused(ask) -> None:
    out, _ = await ask()
    assert SECRET not in json.dumps(out)
    with pytest.raises(Exception, match="(?i)signature"):
        lk.TokenVerifier(KEY, SECRET[::-1]).verify(out["token"])


@pytest.mark.asyncio
async def test_cloud_and_local_addresses(ask) -> None:
    assert (await ask())[0]["url"] == "wss://x.livekit.cloud"
    assert (await ask(url="ws://livekit:7880"))[0]["url"] is None


def test_the_environment_wins_over_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIVEKIT_URL", raising=False)
    assert Settings(_env_file=None).livekit_url == "ws://livekit:7880"
    monkeypatch.setenv("LIVEKIT_URL", "wss://y.livekit.cloud")
    assert Settings(_env_file=None).livekit_url == "wss://y.livekit.cloud"
