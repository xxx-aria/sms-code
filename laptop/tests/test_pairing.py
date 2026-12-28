from __future__ import annotations

import asyncio

import pytest

from otp_bridge.crypto import b64d, b64e, generate_key, random_bytes
from otp_bridge.identity import DeviceStore, Identity
from otp_bridge.pairing import MAX_ATTEMPTS, PAIR_TTL, PairingManager
from otp_bridge.protocol import (
    PairLink,
    ProtocolError,
    build_pair_request,
    build_sas_confirm,
    build_sas_start,
    open_sealed,
    sas_commit_ok,
    sas_words,
)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def env():
    identity = Identity.load_or_create()
    store = DeviceStore()
    clock = Clock()
    changes: list[bool] = []
    manager = PairingManager(identity, store, name=lambda: "ThinkPad", hosts=lambda: ["192.168.0.215"],
                             port=lambda: 47390, on_change=changes.append, clock=clock)
    return identity, store, manager, clock, changes


# ── QR ────────────────────────────────────────────────────────────────


def test_qr_pairing(env):
    identity, store, manager, _, changes = env
    status = manager.start()
    assert status["state"] == "waiting" and len(status["code"]) == 7
    link = PairLink.parse(status["uri"])
    assert link.laptop_id == identity.id and link.hosts == ("192.168.0.215",)

    phone = generate_key()
    reply = manager.handle_qr(build_pair_request(phone, link, "Galaxy S26 Ultra"))
    welcome = open_sealed(phone, identity.public_key, reply)  # proves it came from the real laptop
    assert welcome["id"] == identity.id and welcome["topic"] == identity.relay_topic
    assert [d.name for d in store.list()] == ["Galaxy S26 Ultra"]
    assert manager.status()["state"] == "paired"
    assert changes == [True, False]


def test_qr_secret_is_one_time(env):
    _, _, manager, _, _ = env
    link = PairLink.parse(manager.start()["uri"])
    manager.handle_qr(build_pair_request(generate_key(), link, "Phone A"))
    with pytest.raises(ProtocolError) as e:
        manager.handle_qr(build_pair_request(generate_key(), link, "Phone B"))
    assert e.value.reason == "not-pairing"


def test_qr_wrong_secret_counts_attempts(env):
    _, store, manager, _, _ = env
    link = PairLink.parse(manager.start()["uri"])
    fake = PairLink(link.laptop_id, link.laptop_key, random_bytes(16), link.name, link.hosts, link.port, link.topic)
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(ProtocolError):
            manager.handle_qr(build_pair_request(generate_key(), fake, "Attacker"))
    assert manager.status()["state"] == "failed"
    with pytest.raises(ProtocolError):  # even the right secret no longer works
        manager.handle_qr(build_pair_request(generate_key(), link, "Phone"))
    assert store.list() == []


def test_session_expires(env):
    _, _, manager, clock, changes = env
    link = PairLink.parse(manager.start()["uri"])
    clock.t += PAIR_TTL + 1
    assert manager.status()["state"] == "expired" and not manager.active
    with pytest.raises(ProtocolError):
        manager.handle_qr(build_pair_request(generate_key(), link, "Phone"))
    assert changes[-1] is False


def test_no_pairing_without_session(env):
    identity, _, manager, _, _ = env
    link = PairLink(identity.id, bytes(identity.public_key), random_bytes(16), "x", (), 1, "t")
    with pytest.raises(ProtocolError) as e:
        manager.handle_qr(build_pair_request(generate_key(), link, "Phone"))
    assert e.value.reason == "not-pairing"


def test_restart_invalidates_old_qr(env):
    _, _, manager, _, _ = env
    old = PairLink.parse(manager.start()["uri"])
    manager.start()
    with pytest.raises(ProtocolError):
        manager.handle_qr(build_pair_request(generate_key(), old, "Phone"))


# ── Backup code + words ───────────────────────────────────────────────


class SasPhone:
    """The phone side of the word check, as the Android app will do it."""

    def __init__(self, manager: PairingManager, name: str = "Galaxy S26 Ultra") -> None:
        self.manager = manager
        self.key = generate_key()
        self.name = name

    def start(self, code: str) -> dict:
        self.started = self.manager.handle_sas_start(build_sas_start(self.key, code, self.name))
        self.laptop_key = b64d(self.started["pk"], 32)
        return self.started

    def reveal(self) -> list[str]:
        nonce = random_bytes(32)
        reply = self.manager.handle_sas_reveal({"v": 1, "session": self.started["session"], "nonce": b64e(nonce)})
        laptop_nonce = b64d(reply["nonce"], 32)
        assert sas_commit_ok(self.laptop_key, bytes(self.key.public_key), laptop_nonce,
                             b64d(self.started["commit"], 32))
        return sas_words(bytes(self.key.public_key), self.laptop_key, nonce, laptop_nonce)

    async def confirm(self, ok: bool = True) -> dict:
        return await self.manager.handle_sas_confirm(
            build_sas_confirm(self.key, self.laptop_key, self.started["session"], ok))


async def test_sas_pairing_phone_confirms_first(env):
    identity, store, manager, _, _ = env
    code = manager.start()["code"]
    phone = SasPhone(manager)
    phone.start(code)
    words = phone.reveal()
    status = manager.status()
    assert status["state"] == "confirm" and status["words"] == words and len(words) == 4

    confirm = asyncio.create_task(phone.confirm())
    await asyncio.sleep(0.05)
    assert manager.status()["phone_confirmed"] is True and not confirm.done()
    manager.decide(True)
    welcome = open_sealed(phone.key, identity.public_key, await confirm)
    assert welcome["ok"] and [d.name for d in store.list()] == ["Galaxy S26 Ultra"]


async def test_sas_pairing_laptop_confirms_first(env):
    _, store, manager, _, _ = env
    phone = SasPhone(manager)
    phone.start(manager.start()["code"])
    phone.reveal()
    manager.decide(True)
    assert store.list() == []  # not until the phone confirms too
    await phone.confirm()
    assert len(store.list()) == 1


async def test_sas_laptop_rejects(env):
    _, store, manager, _, _ = env
    phone = SasPhone(manager)
    phone.start(manager.start()["code"])
    phone.reveal()
    confirm = asyncio.create_task(phone.confirm())
    await asyncio.sleep(0.05)
    manager.decide(False)
    with pytest.raises(ProtocolError) as e:
        await confirm
    assert e.value.reason == "rejected" and store.list() == []
    assert manager.status()["state"] == "failed"


async def test_sas_phone_says_no_match(env):
    _, store, manager, _, _ = env
    phone = SasPhone(manager)
    phone.start(manager.start()["code"])
    phone.reveal()
    with pytest.raises(ProtocolError):
        await phone.confirm(ok=False)
    assert manager.status()["state"] == "failed" and store.list() == []


def test_sas_wrong_code_limited(env):
    _, _, manager, _, _ = env
    real = manager.start()["code"].replace("-", "")
    wrong = "000000" if real != "000000" else "111111"
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(ProtocolError) as e:
            SasPhone(manager).start(wrong)
        assert e.value.reason == "wrong-code"
    assert manager.status()["state"] == "failed"


def test_sas_accepts_code_with_dash_or_spaces(env):
    _, _, manager, _, _ = env
    code = manager.start()["code"]  # "123-456"
    assert SasPhone(manager).start(code.replace("-", " "))["session"]


def test_sas_only_one_phone_at_a_time(env):
    _, _, manager, _, _ = env
    code = manager.start()["code"]
    SasPhone(manager).start(code)
    with pytest.raises(ProtocolError) as e:
        SasPhone(manager, "Other").start(code)
    assert e.value.reason == "busy"


def test_man_in_the_middle_sees_different_words(env):
    """An attacker relaying between phone and laptop must use its own keys on each side.
    The laptop committed to its nonce first, so the two word lists differ (except with
    probability 2^-32)."""
    identity, _, manager, _, _ = env
    code = manager.start()["code"]

    # Attacker talks to the laptop with its own key…
    attacker = SasPhone(manager, "Galaxy S26 Ultra")
    attacker.start(code)
    laptop_words = attacker.reveal()

    # …and pretends to be the laptop towards the real phone, with another key.
    fake_laptop_key = bytes(generate_key().public_key)
    phone_key = bytes(generate_key().public_key)
    phone_words = sas_words(phone_key, fake_laptop_key, random_bytes(32), random_bytes(32))

    assert manager.status()["words"] == laptop_words
    assert phone_words != laptop_words


def test_sas_commitment_detects_swapped_nonce():
    laptop_key, phone_key = bytes(generate_key().public_key), bytes(generate_key().public_key)
    from otp_bridge.protocol import sas_commitment

    nonce = random_bytes(32)
    commit = sas_commitment(laptop_key, phone_key, nonce)
    assert sas_commit_ok(laptop_key, phone_key, nonce, commit)
    assert not sas_commit_ok(laptop_key, phone_key, random_bytes(32), commit)


async def test_cancel_wakes_waiting_phone(env):
    _, _, manager, _, _ = env
    phone = SasPhone(manager)
    phone.start(manager.start()["code"])
    phone.reveal()
    confirm = asyncio.create_task(phone.confirm())
    await asyncio.sleep(0.05)
    manager.cancel()
    with pytest.raises(ProtocolError):
        await confirm
