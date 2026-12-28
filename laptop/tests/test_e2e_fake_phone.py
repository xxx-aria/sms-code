"""End to end over real sockets: the daemon's network side and the fake phone."""

from __future__ import annotations

import asyncio
import socket

import pytest
from typer.testing import CliRunner

from otp_bridge.cli import app
from otp_bridge.daemon import Service
from otp_bridge.devphone import FakePhone, PhoneError
from otp_bridge.identity import DeviceStore
from otp_bridge.settings import Settings, save_settings

from conftest import FakeSelector


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
async def service():
    save_settings(Settings(mode="both", clear_after=45))
    selector = FakeSelector()
    svc = Service(selector=selector, discovery=False, relay=False, host="127.0.0.1", port=free_port())
    await svc.start_network()
    assert svc.receiver.listening
    yield svc, selector.backend
    await svc.stop_network()
    await svc.bridge.shutdown()


async def qr_pair(svc, name="Galaxy S26 Ultra") -> FakePhone:
    uri = (await svc.handle({"cmd": "pair_start"}))["uri"]
    phone = FakePhone.load()
    phone.name = name
    await asyncio.to_thread(phone.pair_qr, uri, "127.0.0.1")
    return phone


async def test_pair_by_qr_and_receive_codes(service):
    svc, backend = service
    phone = await qr_pair(svc)
    assert (await svc.handle({"cmd": "pair_status"}))["state"] == "paired"
    assert [d.name for d in DeviceStore().list()] == ["Galaxy S26 Ultra"]

    outcomes = await asyncio.to_thread(phone.send, "482913", "Viber")
    assert outcomes[0].ok and "copied+shown" in outcomes[0].detail
    assert backend.clipboard == "482913"
    assert backend.popups[-1].source == "Viber"


async def test_replay_stale_and_unpaired_are_refused(service):
    svc, backend = service
    phone = await qr_pair(svc)
    laptop = phone.laptops[0]

    envelope = phone.envelope_for(laptop, "111111", "SMS")
    first = await asyncio.to_thread(phone.deliver, laptop, envelope)
    again = await asyncio.to_thread(phone.deliver, laptop, envelope)
    assert first.ok and not again.ok and "replay" in again.detail

    stale = await asyncio.to_thread(phone.send, "222222", "SMS", 180)
    assert not stale[0].ok and "older than 2 minutes" in stale[0].detail

    DeviceStore().remove(DeviceStore().list()[0].id)
    gone = await asyncio.to_thread(phone.send, "333333", "SMS")
    assert not gone[0].ok and "does not know this phone" in gone[0].detail
    assert backend.copies == ["111111"]


async def test_pair_by_backup_code_with_words(service):
    svc, _ = service
    status = await svc.handle({"cmd": "pair_start"})
    phone = FakePhone.load()
    seen: list[list[str]] = []

    def confirm(words):
        seen.append(words)
        return True

    task = asyncio.create_task(asyncio.to_thread(phone.pair_code, status["code"], "127.0.0.1", svc.port, confirm))
    for _ in range(100):
        status = await svc.handle({"cmd": "pair_status"})
        if status["state"] == "confirm" and status.get("phone_confirmed"):
            break
        await asyncio.sleep(0.05)
    assert status["words"] == seen[0]
    await svc.handle({"cmd": "pair_decide", "accept": True})
    laptop = await task
    assert laptop.id == svc.identity.id
    assert len(DeviceStore().list()) == 1


async def test_backup_code_words_rejected_on_laptop(service):
    svc, _ = service
    status = await svc.handle({"cmd": "pair_start"})
    phone = FakePhone.load()
    task = asyncio.create_task(asyncio.to_thread(phone.pair_code, status["code"], "127.0.0.1", svc.port,
                                                 lambda words: True))
    for _ in range(100):
        if (await svc.handle({"cmd": "pair_status"})).get("phone_confirmed"):
            break
        await asyncio.sleep(0.05)
    await svc.handle({"cmd": "pair_decide", "accept": False})
    with pytest.raises(PhoneError):
        await task
    assert DeviceStore().list() == []


async def test_wrong_backup_code(service):
    svc, _ = service
    await svc.handle({"cmd": "pair_start"})
    with pytest.raises(PhoneError, match="wrong pairing code"):
        await asyncio.to_thread(FakePhone.load().pair_code, "000000x", "127.0.0.1", svc.port, lambda w: True)


async def test_network_status(service):
    svc, _ = service
    status = await svc.handle({"cmd": "status"})
    net = status["network"]
    assert net["listening"] and net["port"] == svc.port and net["id"] == svc.identity.id


async def test_devices_and_unpair_commands(service):
    svc, _ = service
    await qr_pair(svc, "Galaxy S26 Ultra")
    runner = CliRunner()
    listed = runner.invoke(app, ["devices"])
    assert listed.exit_code == 0 and "Galaxy S26 Ultra" in listed.output
    refused = runner.invoke(app, ["unpair", "galaxy"])  # not a terminal: needs --yes
    assert refused.exit_code == 1 and DeviceStore().list()
    removed = runner.invoke(app, ["unpair", "galaxy", "--yes"])
    assert removed.exit_code == 0 and DeviceStore().list() == []
    assert "No phone is paired yet" in runner.invoke(app, ["devices"]).output
