"""The background service (`otp daemon`), started by systemd at login.

Stage a: receives codes from the `otp` command (test codes).
Stage b adds the encrypted Wi-Fi receiver, stage ґ the ntfy relay.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from dataclasses import replace
from typing import Any

from otp_bridge import __version__, ipc
from otp_bridge.core import Bridge, InvalidCode
from otp_bridge.desktop import DesktopSelector
from otp_bridge.desktop.base import Appearance, BackendError
from otp_bridge.settings import load_settings

log = logging.getLogger("otp_bridge")


def setup_logging() -> None:
    # systemd's journal adds timestamps; keep lines short. Codes are never logged.
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(levelname)s %(name)s: %(message)s",
    )


class Service:
    def __init__(self, selector: DesktopSelector | None = None) -> None:
        self.selector = selector or DesktopSelector()
        self.bridge = Bridge(self.selector.get)

    async def handle(self, req: dict[str, Any]) -> dict[str, Any]:
        cmd = req.get("cmd")
        if cmd == "ping":
            return {"ok": True, "version": __version__}

        if cmd == "status":
            try:
                backend = await self.bridge.backend_name()
            except BackendError as exc:
                backend = f"unavailable ({exc})"
            return {
                "ok": True,
                "version": __version__,
                "backend": backend,
                "extension_version": await self.selector.gnome_extension_version(),
            }

        if cmd == "deliver":
            try:
                result = await self.bridge.deliver(str(req.get("code", "")), str(req.get("source", "Test")))
            except InvalidCode as exc:
                return {"ok": False, "error": str(exc)}
            except BackendError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True, "result": result.value, "backend": await self.bridge.backend_name()}

        if cmd == "preview":
            base = Appearance.from_settings(load_settings())
            overrides = {k: v for k, v in (req.get("appearance") or {}).items()
                         if k in Appearance.__dataclass_fields__}
            try:
                await self.bridge.preview(replace(base, **overrides))
            except BackendError as exc:
                return {"ok": False, "error": str(exc)}
            return {"ok": True}

        return {"ok": False, "error": f"Unknown command: {cmd}"}

    async def run(self) -> None:
        server = await ipc.serve(self.handle)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)

        log.info("OTP Bridge %s started", __version__)
        try:
            backend = await self.bridge.backend_name()
            log.info("Desktop: %s", backend)
        except BackendError as exc:
            log.warning("Desktop not reachable yet: %s", exc)

        await stop.wait()
        log.info("Stopping")
        server.close()
        await server.wait_closed()
        await self.bridge.shutdown()
        self.selector.close()


def main() -> None:
    setup_logging()
    try:
        asyncio.run(Service().run())
    except RuntimeError as exc:
        log.error("%s", exc)
        sys.exit(1)
