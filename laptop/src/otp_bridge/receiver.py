"""The laptop's network endpoint: the phone sends codes and pairing requests here.

Plain HTTP on the local network is fine: every payload is end-to-end encrypted and
authenticated (see protocol.py). Nothing secret is ever logged; refused requests are
logged with their reason and address only.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from typing import Awaitable, Callable

from aiohttp import web

from otp_bridge import __version__
from otp_bridge.identity import DeviceStore, Identity, StoreError
from otp_bridge.pairing import PairingManager
from otp_bridge.protocol import VERSION, CodeMessage, ProtocolError, now_ms, open_code, seal

log = logging.getLogger(__name__)

MAX_BODY = 16 * 1024
FAIL_WINDOW = 60  # seconds
MAX_FAILURES = 30  # refused requests per address and window before 429

Deliver = Callable[[CodeMessage], Awaitable[str]]


def _remote_ok_file():
    from otp_bridge import paths

    return paths.state_dir() / "lan-ok"


def _read_remote_ok() -> float | None:
    try:
        return float(_remote_ok_file().read_text().strip())
    except (OSError, ValueError):
        return None


def _write_remote_ok(ts: float) -> None:
    from otp_bridge.fileio import atomic_write

    try:
        atomic_write(_remote_ok_file(), f"{ts:.0f}".encode(), mode=0o600)
    except OSError:
        pass


def _is_local(peer: str) -> bool:
    from otp_bridge.netinfo import lan_addresses

    return peer in ("127.0.0.1", "::1", "?") or peer.startswith("127.") or peer in lan_addresses()


class Receiver:
    def __init__(self, identity: Identity, store: DeviceStore, pairing: PairingManager,
                 deliver: Deliver, name: Callable[[], str]) -> None:
        self._identity = identity
        self._store = store
        self._pairing = pairing
        self._deliver = deliver
        self._name = name
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._runner: web.AppRunner | None = None
        self.port: int | None = None
        self.error: str | None = None
        # When a request from another device (not this laptop) last succeeded: proves the
        # firewall lets the phone in. Kept across restarts (a timestamp only).
        self.last_remote_ok: float | None = _read_remote_ok()

    # ── Lifecycle ─────────────────────────────────────────────────────

    def build_app(self) -> web.Application:
        app = web.Application(client_max_size=MAX_BODY, middlewares=[self._errors])
        app.router.add_get("/v1/info", self._info)
        app.router.add_post("/v1/code", self._code)
        app.router.add_post("/v1/pair", self._pair_qr)
        app.router.add_post("/v1/pair/sas/start", self._sas_start)
        app.router.add_post("/v1/pair/sas/reveal", self._sas_reveal)
        app.router.add_post("/v1/pair/sas/confirm", self._sas_confirm)
        app.router.add_post("/v1/pair/sas/cancel", self._sas_cancel)
        return app

    async def start(self, port: int, host: str | None = None) -> None:
        self._runner = web.AppRunner(self.build_app(), access_log=None, handle_signals=False)
        await self._runner.setup()
        try:
            site = web.TCPSite(self._runner, host=host, port=port, reuse_address=True)
            await site.start()
        except OSError as exc:
            self.error = f"cannot listen on port {port}: {exc.strerror or exc}"
            log.error("Network receiver disabled: %s", self.error)
            await self._runner.cleanup()
            self._runner = None
            return
        self.port = port
        self.error = None
        log.info("Listening for the phone on port %d", port)

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    @property
    def listening(self) -> bool:
        return self._runner is not None

    # ── Plumbing ──────────────────────────────────────────────────────

    @web.middleware
    async def _errors(self, request: web.Request, handler):
        peer = request.remote or "?"
        if self._blocked(peer):
            return web.json_response({"error": "rate-limited"}, status=429)
        try:
            response = await handler(request)
            if request.method == "POST" and not _is_local(peer):
                now = time.time()
                if self.last_remote_ok is None or now - self.last_remote_ok > 60:
                    _write_remote_ok(now)
                self.last_remote_ok = now
            return response
        except ProtocolError as exc:
            if exc.status in (400, 403):
                self._failures[peer].append(time.monotonic())
            log.warning("Refused %s from %s: %s", request.path, peer, exc.reason)
            return web.json_response({"error": exc.reason, **exc.extra}, status=exc.status)
        except StoreError as exc:
            log.error("%s", exc)
            return web.json_response({"error": "laptop-storage-error"}, status=500)

    def _blocked(self, peer: str) -> bool:
        window = self._failures[peer]
        cutoff = time.monotonic() - FAIL_WINDOW
        while window and window[0] < cutoff:
            window.popleft()
        if not window:
            self._failures.pop(peer, None)
        return len(window) >= MAX_FAILURES

    @staticmethod
    async def _json(request: web.Request) -> dict:
        try:
            body = await request.json()
        except web.HTTPRequestEntityTooLarge:
            raise
        except Exception:
            raise ProtocolError(400, "malformed") from None
        if not isinstance(body, dict):
            raise ProtocolError(400, "malformed")
        return body

    # ── Handlers ──────────────────────────────────────────────────────

    async def _info(self, request: web.Request) -> web.Response:
        return web.json_response({
            "app": "otp-bridge", "v": VERSION, "version": __version__,
            "id": self._identity.id, "name": self._name(), "pairing": self._pairing.active,
            "now": now_ms(),
        })

    async def _code(self, request: web.Request) -> web.Response:
        msg = open_code(self._identity, self._store, await self._json(request))
        result = await self._deliver(msg)
        log.info("Code received from %s", msg.device.name)
        ack = seal(self._identity.secret_key, msg.device.key, {"ack": msg.seq, "result": result, "ts": now_ms()})
        return web.json_response(ack)

    async def _pair_qr(self, request: web.Request) -> web.Response:
        return web.json_response(self._pairing.handle_qr(await self._json(request)))

    async def _sas_start(self, request: web.Request) -> web.Response:
        return web.json_response(self._pairing.handle_sas_start(await self._json(request)))

    async def _sas_reveal(self, request: web.Request) -> web.Response:
        return web.json_response(self._pairing.handle_sas_reveal(await self._json(request)))

    async def _sas_confirm(self, request: web.Request) -> web.Response:
        return web.json_response(await self._pairing.handle_sas_confirm(await self._json(request)))

    async def _sas_cancel(self, request: web.Request) -> web.Response:
        return web.json_response(self._pairing.handle_sas_cancel(await self._json(request)))
