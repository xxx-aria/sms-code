from __future__ import annotations

import asyncio

import pytest

from otp_bridge import ipc
from otp_bridge.daemon import Service
from otp_bridge.settings import Settings, save_settings

from conftest import FakeSelector


async def call(cmd, **args):
    return await asyncio.to_thread(ipc.request, cmd, **args)


@pytest.fixture
async def service():
    selector = FakeSelector()
    svc = Service(selector=selector)
    server = await ipc.serve(svc.handle)
    yield svc, selector.backend
    server.close()
    await server.wait_closed()
    await svc.bridge.shutdown()


async def test_ping_and_status(service):
    assert (await call("ping"))["ok"]
    status = await call("status")
    assert status["backend"] == "fake"


async def test_deliver_goes_through_the_bridge(service):
    _, backend = service
    save_settings(Settings(mode="both"))
    reply = await call("deliver", code="482913", source="Test")
    assert reply == {"ok": True, "result": "copied+shown", "backend": "fake"}
    assert backend.clipboard == "482913"


async def test_deliver_rejects_bad_codes(service):
    reply = await call("deliver", code="12", source="Test")
    assert reply["ok"] is False


async def test_preview_with_overrides(service):
    _, backend = service
    assert (await call("preview", appearance={"style": "bold", "bogus": 1}))["ok"]
    assert backend.popups[-1].appearance.style == "bold"
    assert backend.copies == []


async def test_unknown_command(service):
    assert (await call("explode"))["ok"] is False


async def test_only_one_service_at_a_time(service):
    with pytest.raises(RuntimeError):
        await ipc.serve(Service(selector=FakeSelector()).handle)


def test_client_reports_when_not_running():
    with pytest.raises(ipc.DaemonNotRunning):
        ipc.request("ping")
    assert ipc.is_running() is False


async def test_socket_is_private(service):
    mode = ipc.paths.socket_path().stat().st_mode & 0o777
    assert mode == 0o600
    assert ipc.paths.runtime_dir().stat().st_mode & 0o777 == 0o700
