"""Checks the running api's WhatsApp webhook with signed, made-up events (stack up):

    docker compose exec -T api python - < services/api/scripts/whatsapp_webhook_smoke.py

It proves the signature check and the routing only. It is not a WhatsApp call: the call event is
deliberately 5 minutes old, so the api never asks LiveKit to answer it.
"""

import hashlib
import hmac
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from anshin_core.config import get_settings

URL = "http://127.0.0.1:8000/webhooks/whatsapp"
s = get_settings()
failed = 0


def ask(name: str, want: int, data: bytes | None = None, query: str = "", signature: str = ""):
    global failed
    req = urllib.request.Request(URL + query, data=data)
    req.add_header("X-Hub-Signature-256", signature)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            got, body = r.status, r.read()
    except urllib.error.HTTPError as exc:
        got, body = exc.code, b""
    failed += got != want
    print(f"{'PASS' if got == want else 'FAIL'}  {name}: {got} (expected {want})")
    return body


def query(token: str) -> str:
    ask = {"hub.mode": "subscribe", "hub.verify_token": token, "hub.challenge": "1234"}
    return "?" + urllib.parse.urlencode(ask)


missing = [n for n in ("WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN") if not getattr(s, n.lower())]
call = {
    "id": f"wacid.smoke{time.time_ns()}",
    "event": "connect",
    "direction": "USER_INITIATED",
    "timestamp": str(int(time.time()) - 300),
    "session": {"sdp_type": "offer", "sdp": "v=0\r\n"},
}
value = {"metadata": {"phone_number_id": s.whatsapp_phone_number_id}, "calls": [call]}
body = json.dumps({"entry": [{"changes": [{"field": "calls", "value": value}]}]}).encode()
good = "sha256=" + hmac.new(s.whatsapp_app_secret.encode(), body, hashlib.sha256).hexdigest()

ask("wrong verify token", 403, query=query("wrong"))
if missing:
    print("Key not set:", ", ".join(missing), "(the rest cannot be checked)")
    ask("nothing gets in without the app secret", 503 if not s.whatsapp_app_secret else 401, body)
else:
    challenge = ask("right verify token", 200, query=query(s.whatsapp_verify_token))
    failed += challenge != b"1234"
    ask("wrong signature", 401, body, signature="sha256=00")
    ask("no signature", 401, body)
    ask("signed call event", 200, body, signature=good)
    print("Now look for 'WhatsApp call ...: too_late' (or what is not set) in the api log.")
sys.exit(1 if failed else 0)
