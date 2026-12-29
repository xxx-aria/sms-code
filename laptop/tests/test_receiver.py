from __future__ import annotations

import asyncio
import logging

import pytest
from aiohttp.test_utils import TestClient, TestServer

from otp_bridge.crypto import b64d, b64e, generate_key, random_bytes
from otp_bridge.identity import DeviceStore, Identity
from otp_bridge.pairing import PairingManager
from otp_bridge.protocol import (
    PairLink,
    build_code,
    build_pair_request,
    build_sas_confirm,
    build_sas_start,
    now_ms,
    open_sealed,
    sas_commit_ok,
    sas_words,
)
from otp_bridge.receiver import MAX_FAILURES, Receiver


@pytest.fixture
async def env():
    identity = Identity.load_or_create()
    store = DeviceStore()
    pairing = PairingManager(identity, store, name=lambda: "ThinkPad", hosts=lambda: ["127.0.0.1"],
                             port=lambda: 47390)
    delivered = []

    async def deliver(msg):
        delivered.append(msg)
        return "copied+shown"

    receiver = Receiver(identity, store, pairing, deliver, name=lambda: "ThinkPad")
    client = TestClient(TestServer(receiver.build_app()))
    await client.start_server()
    yield client, identity, store, pairing, delivered
    await client.close()


async def pair_by_qr(client, pairing, name="Galaxy S26 Ultra"):
    link = PairLink.parse(pairing.start()["uri"])
    phone = generate_key()
    resp = await client.post("/v1/pair", json=build_pair_request(phone, link, name))
    assert resp.status == 200
    return phone, link, await resp.json()


async def test_info_has_no_secrets(env):
    client, identity, _, _, _ = env
    info = await (await client.get("/v1/info")).json()
    assert info["id"] == identity.id and info["name"] == "ThinkPad" and info["pairing"] is False
    assert set(info) == {"app", "v", "version", "id", "name", "pairing", "now"}


async def test_pair_then_send_code(env):
    client, identity, store, pairing, delivered = env
    phone, link, reply = await pair_by_qr(client, pairing)
    welcome = open_sealed(phone, identity.public_key, reply)
    assert welcome["id"] == identity.id and len(store.list()) == 1

    resp = await client.post("/v1/code", json=build_code(phone, link.laptop_key, link.laptop_id, 1, "482913", "SMS"))
    assert resp.status == 200
    ack = open_sealed(phone, identity.public_key, await resp.json())
    assert ack["ack"] == 1 and ack["result"] == "copied+shown"
    assert [(m.code, m.source) for m in delivered] == [("482913", "SMS")]


async def test_unknown_phone_is_refused(env):
    client, identity, _, _, delivered = env
    stranger = generate_key()
    resp = await client.post("/v1/code", json=build_code(stranger, bytes(identity.public_key), identity.id, 1,
                                                         "482913", "SMS"))
    assert resp.status == 403 and (await resp.json())["error"] == "unknown-device"
    assert delivered == []


async def test_replay_and_stale_are_refused(env):
    client, _, _, pairing, delivered = env
    phone, link, _ = await pair_by_qr(client, pairing)
    envelope = build_code(phone, link.laptop_key, link.laptop_id, 1, "482913", "SMS")
    assert (await client.post("/v1/code", json=envelope)).status == 200
    resp = await client.post("/v1/code", json=envelope)
    assert resp.status == 409 and (await resp.json())["error"] == "replay"

    old = build_code(phone, link.laptop_key, link.laptop_id, 2, "135790", "SMS", ts=now_ms() - 180_000)
    resp = await client.post("/v1/code", json=old)
    body = await resp.json()
    assert resp.status == 422 and body["error"] == "stale" and isinstance(body["now"], int)
    assert len(delivered) == 1


async def test_malformed_requests(env):
    client, _, _, _, _ = env
    assert (await client.post("/v1/code", data=b"not json")).status == 400
    assert (await client.post("/v1/code", json=[1, 2])).status == 400
    assert (await client.post("/v1/code", json={"v": 1})).status == 400
    assert (await client.post("/v1/code", data=b"x" * 20000)).status == 413
    assert (await client.get("/v1/code")).status == 405


async def test_pairing_closed_by_default(env):
    client, identity, _, _, _ = env
    link = PairLink(identity.id, bytes(identity.public_key), random_bytes(16), "x", (), 1, "t")
    resp = await client.post("/v1/pair", json=build_pair_request(generate_key(), link, "Phone"))
    assert resp.status == 409 and (await resp.json())["error"] == "not-pairing"


async def test_rate_limit_after_many_refusals(env):
    client, _, _, _, _ = env
    for _ in range(MAX_FAILURES):
        await client.post("/v1/code", json={"v": 1})
    resp = await client.get("/v1/info")
    assert resp.status == 429


async def test_sas_pairing_over_http(env):
    client, identity, store, pairing, _ = env
    code = pairing.start()["code"]
    phone = generate_key()
    started = await (await client.post("/v1/pair/sas/start", json=build_sas_start(phone, code, "Galaxy"))).json()
    laptop_key = b64d(started["pk"], 32)
    assert laptop_key == bytes(identity.public_key)

    nonce = random_bytes(32)
    reveal = await (await client.post("/v1/pair/sas/reveal",
                                      json={"v": 1, "session": started["session"], "nonce": b64e(nonce)})).json()
    laptop_nonce = b64d(reveal["nonce"], 32)
    assert sas_commit_ok(laptop_key, bytes(phone.public_key), laptop_nonce, b64d(started["commit"], 32))
    words = sas_words(bytes(phone.public_key), laptop_key, nonce, laptop_nonce)
    assert pairing.status()["words"] == words

    confirm = asyncio.create_task(client.post("/v1/pair/sas/confirm",
                                              json=build_sas_confirm(phone, laptop_key, started["session"])))
    await asyncio.sleep(0.1)
    pairing.decide(True)
    resp = await confirm
    assert resp.status == 200
    assert open_sealed(phone, identity.public_key, await resp.json())["ok"] is True
    assert [d.name for d in store.list()] == ["Galaxy"]


async def test_wrong_backup_code(env):
    client, _, _, pairing, _ = env
    pairing.start()
    resp = await client.post("/v1/pair/sas/start", json=build_sas_start(generate_key(), "999999x", "Phone"))
    body = await resp.json()
    assert resp.status == 403 and body["error"] == "wrong-code" and body["attempts_left"] == 4


async def test_nothing_secret_in_logs(env, caplog):
    caplog.set_level(logging.DEBUG)
    client, identity, _, pairing, _ = env
    phone, link, _ = await pair_by_qr(client, pairing)
    await client.post("/v1/code", json=build_code(phone, link.laptop_key, link.laptop_id, 1, "482913", "SMS"))
    await client.post("/v1/code", json=build_code(phone, link.laptop_key, link.laptop_id, 1, "482913", "SMS"))
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ("482913", b64e(link.secret), b64e(bytes(identity.secret_key)), b64e(bytes(phone))):
        assert secret not in text
    assert "replay" in text


def test_remote_contact_is_remembered_across_restarts():
    from otp_bridge import receiver

    assert receiver._read_remote_ok() is None
    receiver._write_remote_ok(1_766_890_000)
    assert receiver._read_remote_ok() == 1_766_890_000
