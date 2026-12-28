"""The ntfy relay, end to end, against a small fake ntfy server (no internet needed)."""

from __future__ import annotations

import asyncio
import json
import secrets
import socket
import time
from collections import defaultdict

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from otp_bridge.daemon import Service
from otp_bridge.devphone import FakePhone
from otp_bridge.doctor import _relay_check
from otp_bridge.settings import SettingError, Settings, save_settings, update_setting

from conftest import FakeSelector


class FakeNtfy:
    """Just enough of ntfy: POST /<topic>, GET /<topic>/json (NDJSON stream with `since`)."""

    def __init__(self) -> None:
        self.cache: dict[str, list[dict]] = defaultdict(list)
        self.subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self.posts: list[tuple[str, dict, str]] = []

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/{topic}", self.publish)
        app.router.add_get("/{topic}/json", self.stream)
        return app

    async def publish(self, request: web.Request) -> web.Response:
        topic = request.match_info["topic"]
        body = await request.text()
        self.posts.append((topic, dict(request.headers), body))
        event = {"id": secrets.token_hex(6), "time": int(time.time()), "event": "message", "topic": topic,
                 "message": body}
        self.cache[topic].append(event)
        for q in self.subscribers[topic]:
            q.put_nowait(event)
        return web.json_response(event)

    async def stream(self, request: web.Request) -> web.StreamResponse:
        topic = request.match_info["topic"]
        since = request.query.get("since", "")
        resp = web.StreamResponse()
        await resp.prepare(request)

        async def send(event: dict) -> None:
            await resp.write((json.dumps(event) + "\n").encode())

        await send({"event": "open", "topic": topic})
        cached = self.cache[topic]
        ids = [e["id"] for e in cached]
        if since in ids:
            cached = cached[ids.index(since) + 1:]
        for event in cached:
            await send(event)
        q: asyncio.Queue = asyncio.Queue()
        self.subscribers[topic].append(q)
        try:
            while True:
                try:
                    await send(await asyncio.wait_for(q.get(), 0.5))
                except asyncio.TimeoutError:
                    await send({"event": "keepalive"})
        finally:
            self.subscribers[topic].remove(q)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def until(check, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        await asyncio.sleep(0.05)
    return False


@pytest.fixture
async def ntfy():
    fake = FakeNtfy()
    server = TestServer(fake.app(), host="127.0.0.1")
    await server.start_server()
    yield fake, f"http://127.0.0.1:{server.port}"
    await server.close()


@pytest.fixture
async def service(ntfy):
    _, url = ntfy
    save_settings(Settings(mode="both", relay=True, relay_server=url))
    selector = FakeSelector()
    svc = Service(selector=selector, discovery=False, host="127.0.0.1", port=free_port())
    await svc.start_network()
    assert await until(lambda: svc.relay.connected), "relay did not connect"
    yield svc, selector.backend
    await svc.stop_network()
    await svc.bridge.shutdown()


async def paired_phone(svc) -> FakePhone:
    uri = (await svc.handle({"cmd": "pair_start"}))["uri"]
    phone = FakePhone.load()
    await asyncio.to_thread(phone.pair_qr, uri, "127.0.0.1")
    return phone


async def test_pairing_tells_the_phone_the_relay_server(service, ntfy):
    svc, _ = service
    _, url = ntfy
    phone = await paired_phone(svc)
    assert phone.laptops[0].relay == url
    assert phone.laptops[0].topic == svc.identity.relay_topic


async def test_code_arrives_through_the_relay(service, ntfy):
    svc, backend = service
    fake, _ = ntfy
    phone = await paired_phone(svc)
    outcomes = await asyncio.to_thread(phone.send, "482913", "Viber", 0, None, "relay")
    assert outcomes[0].ok and "relay" in outcomes[0].detail
    assert await until(lambda: backend.copies == ["482913"])
    topic, headers, body = fake.posts[-1]
    assert topic == svc.identity.relay_topic
    assert headers.get("Firebase") == "no"
    assert "482913" not in body  # ntfy only ever sees ciphertext
    status = await svc.handle({"cmd": "status"})
    assert status["network"]["relay"]["connected"] and status["network"]["relay"]["last_code"]


async def test_auto_falls_back_to_the_relay_when_direct_fails(service):
    svc, backend = service
    phone = await paired_phone(svc)
    phone.laptops[0].port = free_port()  # nothing listens there: direct delivery fails
    outcomes = await asyncio.to_thread(phone.send, "135790", "SMS")
    assert outcomes[0].ok and "relay" in outcomes[0].detail
    assert await until(lambda: "135790" in backend.copies)


async def test_relay_copy_of_a_direct_code_is_ignored(service, ntfy):
    svc, backend = service
    phone = await paired_phone(svc)
    laptop = phone.laptops[0]
    envelope = phone.envelope_for(laptop, "246802", "SMS")
    assert (await asyncio.to_thread(phone.deliver, laptop, envelope)).ok
    assert (await asyncio.to_thread(phone.deliver_relay, laptop, envelope)).ok
    await asyncio.sleep(0.5)
    assert backend.copies == ["246802"]  # once, not twice


async def test_garbage_and_foreign_messages_are_ignored(service, ntfy):
    svc, backend = service
    fake, url = ntfy
    import urllib.request

    for body in (b"hello", b'{"v":1,"from":"0000000000000000","n":"x","c":"y"}', b"[1,2]"):
        req = urllib.request.Request(f"{url}/{svc.identity.relay_topic}", data=body, method="POST")
        await asyncio.to_thread(urllib.request.urlopen, req)
    await asyncio.sleep(0.5)
    assert backend.copies == [] and svc.relay.connected


async def test_switching_the_relay_off(service):
    svc, _ = service
    update_setting("relay", "off")
    status = await svc.handle({"cmd": "status"})
    assert status["network"]["relay"]["enabled"] is False


def test_relay_server_setting():
    assert update_setting("relay-server", "https://ntfy.example.org/")[1] == "https://ntfy.example.org"
    for bad in ("ntfy.sh", "http://ntfy.sh", "https://", "ftp://x", "https://a b"):
        with pytest.raises(SettingError):
            update_setting("relay-server", bad)


def test_relay_doctor_check():
    assert _relay_check({"enabled": False}).status == "info"
    assert _relay_check({"enabled": True, "connected": True, "server": "https://ntfy.sh"}).status == "ok"
    warn = _relay_check({"enabled": True, "connected": False, "error": "no connection", "server": "https://ntfy.sh"})
    assert warn.status == "warn" and "no connection" in warn.detail
