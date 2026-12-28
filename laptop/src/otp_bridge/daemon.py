"""The background service (`otp daemon`), started by systemd at login.

- Receives encrypted codes from paired phones over Wi-Fi (receiver.py) and announces
  itself on the local network (discovery.py).
- Runs pairing sessions started by `otp pair`.
- Takes test codes and commands from the `otp` command over the control socket.
Stage ґ adds the ntfy relay.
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
from otp_bridge.identity import DeviceStore, Identity, StoreError
from otp_bridge.netinfo import lan_addresses
from otp_bridge.pairing import PairingManager
from otp_bridge.protocol import CodeMessage
from otp_bridge.settings import load_settings

log = logging.getLogger("otp_bridge")


def setup_logging() -> None:
    # systemd's journal adds timestamps; keep lines short. Codes and keys are never logged.
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("aiohttp").setLevel(logging.WARNING)
    logging.getLogger("zeroconf").setLevel(logging.WARNING)


class Service:
    def __init__(self, selector: DesktopSelector | None = None, *, network: bool = True,
                 discovery: bool = True, relay: bool = True, host: str | None = None,
                 port: int | None = None) -> None:
        self.selector = selector or DesktopSelector()
        self.bridge = Bridge(self.selector.get)
        self.port = port if port is not None else load_settings().port
        self._host = host
        self._want_network = network
        self._want_discovery = discovery
        self._want_relay = relay
        self.store = DeviceStore()
        self.identity: Identity | None = None
        self.identity_error: str | None = None
        self.pairing: PairingManager | None = None
        self.receiver = None
        self.advertiser = None
        self.relay = None

    # ── Setup ─────────────────────────────────────────────────────────

    def _setup_identity(self) -> None:
        try:
            self.identity = Identity.load_or_create()
        except StoreError as exc:
            self.identity_error = str(exc)
            log.error("%s Pairing and receiving codes are disabled.", exc)
            return
        self.pairing = PairingManager(
            self.identity, self.store,
            name=lambda: load_settings().name,
            hosts=lan_addresses,
            port=lambda: self.port,
            on_change=self._pairing_changed,
            relay_server=lambda: load_settings().relay_server,
        )

    async def start_network(self) -> None:
        self._setup_identity()
        if self.identity is None:
            return
        if self._want_network:
            from otp_bridge.receiver import Receiver

            self.receiver = Receiver(self.identity, self.store, self.pairing, self.deliver_from_phone,
                                     name=lambda: load_settings().name)
            await self.receiver.start(self.port, self._host)
        if self._want_discovery and self.receiver is not None and self.receiver.listening:
            from otp_bridge.discovery import Advertiser

            self.advertiser = Advertiser(self.identity, name=lambda: load_settings().name, port=lambda: self.port)
            await self.advertiser.start()
        if self._want_relay:
            from otp_bridge.relay import RelayListener

            self.relay = RelayListener(self.identity, self.store, self.deliver_from_phone,
                                       server=lambda: load_settings().relay_server,
                                       enabled=lambda: load_settings().relay)
            await self.relay.start()

    async def stop_network(self) -> None:
        if self.pairing is not None:
            self.pairing.cancel()
        if self.relay is not None:
            await self.relay.stop()
        if self.advertiser is not None:
            await self.advertiser.stop()
        if self.receiver is not None:
            await self.receiver.stop()

    def _pairing_changed(self, active: bool) -> None:
        if self.advertiser is not None:
            asyncio.get_running_loop().create_task(self.advertiser.set_pairing(active))

    async def deliver_from_phone(self, msg: CodeMessage) -> str:
        try:
            return (await self.bridge.deliver(msg.code, msg.source)).value
        except (InvalidCode, BackendError) as exc:
            log.error("Could not deliver a code from %s: %s", msg.device.name, exc)
            return "failed"

    # ── Control commands from the `otp` command ───────────────────────

    def _network_status(self) -> dict[str, Any]:
        return {
            "listening": bool(self.receiver and self.receiver.listening),
            "port": self.port,
            "error": self.identity_error or (self.receiver.error if self.receiver else None),
            "addresses": lan_addresses(),
            "mdns": bool(self.advertiser and self.advertiser.active),
            "mdns_error": self.advertiser.error if self.advertiser else None,
            "id": self.identity.id if self.identity else None,
            "last_remote_ok": self.receiver.last_remote_ok if self.receiver else None,
            "relay": self._relay_status(),
        }

    def _relay_status(self) -> dict[str, Any]:
        settings = load_settings()
        if self.relay is None:
            return {"enabled": settings.relay, "running": False, "server": settings.relay_server}
        return {
            "enabled": settings.relay,
            "running": True,
            "server": settings.relay_server,
            "connected": self.relay.connected,
            "error": self.relay.error,
            "last_code": self.relay.last_code,
        }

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
                "network": self._network_status(),
            }

        if cmd == "deliver":
            try:
                result = await self.bridge.deliver(str(req.get("code", "")), str(req.get("source", "Test")))
            except (InvalidCode, BackendError) as exc:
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

        if cmd in ("pair_start", "pair_status", "pair_decide", "pair_cancel"):
            if self.pairing is None or self.receiver is None or not self.receiver.listening:
                reason = self.identity_error or (self.receiver.error if self.receiver else None)
                return {"ok": False, "error": reason or "The network receiver is not running."}
            if cmd == "pair_start":
                return {"ok": True, **self.pairing.start()}
            if cmd == "pair_decide":
                return {"ok": True, **self.pairing.decide(bool(req.get("accept")))}
            if cmd == "pair_cancel":
                self.pairing.cancel()
            return {"ok": True, **self.pairing.status()}

        return {"ok": False, "error": f"Unknown command: {cmd}"}

    # ── Main loop ─────────────────────────────────────────────────────

    async def run(self) -> None:
        server = await ipc.serve(self.handle)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)

        log.info("OTP Bridge %s started", __version__)
        try:
            log.info("Desktop: %s", await self.bridge.backend_name())
        except BackendError as exc:
            log.warning("Desktop not reachable yet: %s", exc)
        await self.start_network()

        await stop.wait()
        log.info("Stopping")
        server.close()
        await server.wait_closed()
        await self.stop_network()
        await self.bridge.shutdown()
        self.selector.close()


def main() -> None:
    setup_logging()
    try:
        asyncio.run(Service().run())
    except RuntimeError as exc:
        log.error("%s", exc)
        sys.exit(1)
