"""Local control channel between the `otp` command and the background service.

A Unix socket in the user's private runtime directory (mode 0700), one JSON
object per line in each direction.
"""

from __future__ import annotations

import asyncio
import json
import logging
import socket
from pathlib import Path
from typing import Any, Awaitable, Callable

from otp_bridge import paths

log = logging.getLogger(__name__)

Handler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
MAX_LINE = 64 * 1024


class DaemonNotRunning(ConnectionError):
    pass


# ── Server (daemon side) ──────────────────────────────────────────────


async def serve(handler: Handler, path: Path | None = None) -> asyncio.AbstractServer:
    path = path or paths.socket_path()
    paths.ensure_private_dir(path.parent)
    if path.exists():
        if _is_alive(path):
            raise RuntimeError("Another OTP Bridge service is already running.")
        path.unlink()

    async def on_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=10)
            if not line:
                return
            try:
                request = json.loads(line[:MAX_LINE])
                response = await handler(request)
            except Exception as exc:  # never crash the daemon on a bad request
                log.exception("Control request failed")
                response = {"ok": False, "error": str(exc)}
            writer.write(json.dumps(response).encode() + b"\n")
            await writer.drain()
        except (asyncio.TimeoutError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_unix_server(on_client, path=str(path), limit=MAX_LINE)
    path.chmod(0o600)
    return server


def _is_alive(path: Path) -> bool:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            s.connect(str(path))
        return True
    except OSError:
        return False


# ── Client (CLI side) ─────────────────────────────────────────────────


def request(cmd: str, timeout: float = 5, path: Path | None = None, **args: Any) -> dict[str, Any]:
    path = path or paths.socket_path()
    payload = json.dumps({"cmd": cmd, **args}).encode() + b"\n"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(path))
            s.sendall(payload)
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
    except (FileNotFoundError, ConnectionRefusedError) as exc:
        raise DaemonNotRunning("The OTP Bridge service is not running.") from exc
    except socket.timeout as exc:
        raise DaemonNotRunning("The OTP Bridge service did not answer in time.") from exc
    if not data:
        raise DaemonNotRunning("The OTP Bridge service closed the connection.")
    return json.loads(data)


def is_running() -> bool:
    try:
        return bool(request("ping", timeout=2).get("ok"))
    except DaemonNotRunning:
        return False
