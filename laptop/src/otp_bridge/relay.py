"""Receiving codes through the ntfy relay, for when the phone is not on the laptop's Wi-Fi.

The laptop keeps one streaming subscription to `<server>/<topic>/json`. The phone posts
the very same encrypted envelope it would send directly; ntfy only ever sees ciphertext,
and everything is verified exactly like a direct request (sender, recipient, age, replay).
The topic is random and lives only in the laptop's key file and the pairing QR code.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Awaitable, Callable

import aiohttp

from otp_bridge import __version__
from otp_bridge.identity import DeviceStore, Identity, StoreError
from otp_bridge.protocol import CodeMessage, ProtocolError, open_code

log = logging.getLogger(__name__)

BACKOFF = (1, 2, 5, 10, 30, 60)
CHECK_SETTINGS_EVERY = 10  # seconds, while the relay is switched off
MAX_LINE = 64 * 1024


class RelayListener:
    def __init__(
        self,
        identity: Identity,
        store: DeviceStore,
        deliver: Callable[[CodeMessage], Awaitable[str]],
        server: Callable[[], str],
        enabled: Callable[[], bool],
    ) -> None:
        self._identity = identity
        self._store = store
        self._deliver = deliver
        self._server = server
        self._enabled = enabled
        self._task: asyncio.Task | None = None
        self._since: str = "2m"  # after a restart, pick up codes sent in the last two minutes
        self.connected = False
        self.error: str | None = None
        self.connected_since: float | None = None
        self.last_code: float | None = None

    @property
    def server(self) -> str:
        return self._server()

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        self.connected = False

    # ── Loop ──────────────────────────────────────────────────────────

    async def _run(self) -> None:
        failures = 0
        headers = {"User-Agent": f"otp-bridge/{__version__}"}
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=120)
        async with aiohttp.ClientSession(headers=headers, timeout=timeout) as session:
            while True:
                if not self._enabled():
                    self.connected = False
                    self.error = None
                    await asyncio.sleep(CHECK_SETTINGS_EVERY)
                    continue
                server = self._server()
                try:
                    await self._listen(session, server)
                    failures = 0  # the server closed the stream normally: reconnect at once
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # network errors, server errors, …
                    self.connected = False
                    self.error = _describe(exc)
                    delay = BACKOFF[min(failures, len(BACKOFF) - 1)]
                    failures += 1
                    log.warning("Relay %s unavailable (%s); retrying in %d s", server, self.error, delay)
                    await asyncio.sleep(delay)

    async def _listen(self, session: aiohttp.ClientSession, server: str) -> None:
        url = f"{server}/{self._identity.relay_topic}/json"
        async with session.get(url, params={"since": self._since}) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")
            self.connected = True
            self.connected_since = time.time()
            self.error = None
            log.info("Relay connected (%s)", server)
            async for raw in resp.content:
                if not self._enabled() or self._server() != server:
                    log.info("Relay settings changed; reconnecting")
                    return
                if len(raw) > MAX_LINE:
                    continue
                await self.handle_line(raw)
        self.connected = False

    # ── Messages ──────────────────────────────────────────────────────

    async def handle_line(self, raw: bytes | str) -> None:
        try:
            event = json.loads(raw)
        except ValueError:
            return
        if not isinstance(event, dict) or event.get("event") != "message":
            return
        if isinstance(event.get("id"), str):
            self._since = event["id"]
        try:
            envelope = json.loads(event.get("message") or "")
            if not isinstance(envelope, dict):
                raise ValueError
        except ValueError:
            log.warning("Relay: ignored a message that is not an OTP Bridge envelope")
            return
        try:
            msg = open_code(self._identity, self._store, envelope)
        except ProtocolError as exc:
            if exc.reason == "replay":
                # Normal: the same code usually reached the laptop directly as well.
                log.debug("Relay: already received")
            else:
                log.warning("Relay: refused a message: %s", exc.reason)
            return
        except StoreError as exc:
            log.error("%s", exc)
            return
        self.last_code = time.time()
        log.info("Code received from %s via the relay", msg.device.name)
        await self._deliver(msg)


def _describe(exc: Exception) -> str:
    if isinstance(exc, aiohttp.ClientConnectorError):
        return "no connection"
    if isinstance(exc, asyncio.TimeoutError):
        return "timed out"
    return str(exc) or exc.__class__.__name__
