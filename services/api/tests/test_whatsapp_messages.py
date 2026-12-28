"""Real WhatsApp messages without Meta, a database or an LLM (B-04, B-05). What happens in the
database is checked by ``make whatsapp-smoke``. All numbers are made up."""

from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import datetime

import fakeredis
import httpx
import pytest
import yaml
from anshin_core.prompts import DIR as PROMPTS
from app import whatsapp_cloud as cloud
from app import whatsapp_receive as receive
from app.db.seed import demo_phones

pytestmark = pytest.mark.asyncio
NUMBER = "919800000001"
HIDDEN = "IN.13491208655302741918"  # a sender who uses a username and hides the number


class FakeMeta:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.answers: list[httpx.Response | Exception] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-token"
        assert request.url.path == "/v27.0/1/messages"
        self.sent.append(json.loads(request.content))
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, Exception):
            raise answer
        return answer or httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})


def refusal(code: int, status: int = 400, message: str = "no") -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message}})


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(cloud, "get_redis", lambda: r)
    monkeypatch.setattr(receive, "get_redis", lambda: r)
    return r


@pytest.fixture(autouse=True)
def meta(monkeypatch) -> FakeMeta:
    fake = FakeMeta()
    for name, value in {
        "whatsapp_token": "test-token",
        "whatsapp_phone_number_id": "1",
        "whatsapp_cloud_api_version": "27.0",
        "whatsapp_booking_template": "",
    }.items():
        monkeypatch.setattr(cloud.settings, name, value)
    real = httpx.AsyncClient
    monkeypatch.setattr(
        cloud.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(fake), **kw),
    )
    return fake


# ----------------------------------------------------------------------- sending
async def test_a_text_carries_our_row_id_back():
    assert await cloud.send_row("obx_1", NUMBER, "chat_reply", "hello") == "wamid.1"


async def test_text_payload(meta):
    await cloud.send_row("obx_1", "+91 98000 00001", "chat_reply", "x" * 5000)
    sent = meta.sent[0]
    assert sent["to"] == NUMBER and "recipient" not in sent
    assert sent["biz_opaque_callback_data"] == "obx_1"
    assert sent["type"] == "text" and len(sent["text"]["body"]) == 4096


async def test_a_hidden_number_is_answered_by_its_id(meta):
    await cloud.send_row("obx_1", HIDDEN, "chat_reply", "hello")
    assert meta.sent[0]["recipient"] == HIDDEN and "to" not in meta.sent[0]


@pytest.mark.parametrize(
    ("answer", "retry"),
    [
        (refusal(131030), False),
        (refusal(131047), False),
        (refusal(190, 401), False),
        (refusal(130429, 429), True),
        (refusal(131000, 500), True),
        (httpx.Response(502, text="bad gateway"), True),
        (httpx.ConnectTimeout("slow"), True),
    ],
)
async def test_what_is_tried_again(meta, answer, retry):
    meta.answers = [answer]
    with pytest.raises(cloud.SendError) as err:
        await cloud.send_row("obx_1", NUMBER, "chat_reply", "hello")
    assert err.value.retry is retry


async def test_errors_never_quote_a_number(meta):
    meta.answers = [refusal(131030, message=f"{NUMBER} is not in the list")]
    with pytest.raises(cloud.SendError) as err:
        await cloud.send_row("obx_1", NUMBER, "chat_reply", "hello")
    assert NUMBER not in str(err.value) and "131030" in str(err.value)


@pytest.mark.parametrize("lang", ["en", "kn", "hi"])
async def test_booking_template_outside_the_window(monkeypatch, meta, lang):
    """The values are taken from the text in messages.yaml: this fails if its lines change."""
    monkeypatch.setattr(cloud.settings, "whatsapp_booking_template", "booked")
    texts = yaml.safe_load((PROMPTS / "messages.yaml").read_text(encoding="utf-8"))
    body = texts["booking_confirmed"][lang].format(
        patient="Asha", when="Tue 10:30", doctor="Dr. Rao", department="Medicine OPD"
    )
    await cloud.send_row("obx_1", NUMBER, "booking_confirmed", body)
    template = meta.sent[0]["template"]
    values = [p["text"] for p in template["components"][0]["parameters"]]
    assert template["name"] == "booked" and template["language"]["code"] == lang
    assert values == ["Asha · Tue 10:30", "Dr. Rao · Medicine OPD"]

    await cloud.open_window(NUMBER)
    await cloud.send_row("obx_1", NUMBER, "booking_confirmed", body)
    assert meta.sent[1]["type"] == "text" and meta.sent[1]["text"]["body"] == body


async def test_made_up_seed_numbers_never_reach_meta(monkeypatch):
    seeded = sorted(cloud.demo_numbers())
    assert seeded and not any(cloud.goes_to_meta(n) for n in seeded)
    assert cloud.goes_to_meta(NUMBER) and not cloud.goes_to_meta(None)
    monkeypatch.setattr(cloud.settings, "whatsapp_token", "")
    assert not cloud.goes_to_meta(NUMBER)


async def test_demo_phone_map():
    raw = " pat_ravi = 98000 00001, pat_lakshmi=+91 98000 00002,pat_x=12,,nonsense"
    assert demo_phones(raw) == {"pat_ravi": NUMBER, "pat_lakshmi": "919800000002"}
    assert demo_phones("") == {}


# --------------------------------------------------------------------- receiving
@pytest.fixture
def turns(monkeypatch):
    done: list[tuple] = []

    async def turn(_db, address, body, lang, *, reply_key, fixed_reply):
        await asyncio.sleep(0.01 if body == "one" else 0)
        done.append((address, body, lang, reply_key, fixed_reply))

    monkeypatch.setattr(receive, "run_whatsapp_turn", turn)
    receive_session = contextlib.asynccontextmanager(_no_session)
    monkeypatch.setattr(receive, "SessionLocal", receive_session)
    return done


async def _no_session():
    yield None


def text(body: str, n: int = 1, sender: str = NUMBER) -> dict:
    stamp = str(int(datetime.now().timestamp()))
    return {
        "from": sender,
        "id": f"wamid.{n}",
        "timestamp": stamp,
        "type": "text",
        "text": {"body": body},
    }


async def test_a_message_is_answered_once(turns, meta):
    assert await receive.on_message(text("hello")) == "answered"
    assert await receive.on_message(text("hello")) == "duplicate"
    assert len(turns) == 1 and turns[0][0] == NUMBER
    assert [m.get("status") for m in meta.sent] == ["read"]
    assert await cloud.window_open(NUMBER)


async def test_messages_of_one_person_stay_in_order(turns):
    await asyncio.gather(*(receive.on_message(text(b, i)) for i, b in enumerate(["one", "two"])))
    assert [t[1] for t in turns] == ["one", "two"]


async def test_a_hidden_number_still_gets_an_answer(turns):
    message = text("hello")
    del message["from"]
    message["from_user_id"] = HIDDEN
    assert await receive.on_message(message) == "answered"
    assert turns[0][0] == HIDDEN


async def test_photos_get_one_fixed_answer(turns):
    photo = {"from": NUMBER, "type": "image", "image": {"id": "1"}}
    assert await receive.on_message(photo | {"id": "wamid.a"}) == "media"
    assert await receive.on_message(photo | {"id": "wamid.b"}) == "media, answered already"
    assert [t[4] for t in turns] == ["whatsapp_text_only"]


async def test_a_reaction_is_ignored(turns):
    message = {"from": NUMBER, "id": "wamid.r", "type": "reaction", "reaction": {"emoji": "x"}}
    assert await receive.on_message(message) == "ignored"
    assert not turns


async def test_meta_down_for_read_receipts_does_not_stop_the_answer(turns, meta):
    meta.answers = [httpx.ConnectError("down")]
    assert await receive.on_message(text("hello")) == "answered"


@pytest.mark.parametrize("bad", [{}, {"id": 5}, {"id": "w", "from": NUMBER, "text": []}])
async def test_strange_messages_do_not_raise(turns, bad):
    assert await receive.on_message(bad) in ("no sender", "ignored")


async def test_a_button_counts_as_text():
    assert receive.message_text({"type": "button", "button": {"text": "Yes"}}) == "Yes"
    reply = {"type": "interactive", "interactive": {"button_reply": {"id": "1", "title": "No"}}}
    assert receive.message_text(reply) == "No"


@pytest.mark.parametrize(
    ("said", "lang"),
    [
        ("मेरी अपॉइंटमेंट कल शाम को कर दो", "hi"),
        ("ನಾಳೆ ಬೆಳಿಗ್ಗೆ appointment ಬೇಕು", "kn"),
        ("I want to change my appointment", "en"),
        ("naale appointment beku", None),
        ("kal ka appointment change karna hai", None),
        ("ok", None),
    ],
)
async def test_the_language_of_a_message(said, lang):
    assert receive.message_lang(said) == lang
