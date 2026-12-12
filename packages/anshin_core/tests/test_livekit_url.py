"""Which LiveKit URL the browser gets (task A-02)."""

from __future__ import annotations

from anshin_core.config import Settings, livekit_client_url


def _url(value: str) -> str | None:
    return livekit_client_url(Settings(livekit_url=value))


def test_cloud_url_is_handed_to_the_browser() -> None:
    assert _url("wss://anshin-test.livekit.cloud") == "wss://anshin-test.livekit.cloud"


def test_surrounding_spaces_are_stripped() -> None:
    assert _url("  wss://anshin-test.livekit.cloud \n") == "wss://anshin-test.livekit.cloud"


def test_local_dev_server_returns_none_so_the_web_build_url_is_used() -> None:
    # ws://livekit:7880 is a Docker hostname: a browser cannot resolve it.
    assert _url("ws://livekit:7880") is None


def test_empty_url_returns_none() -> None:
    assert _url("") is None
