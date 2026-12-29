"""macOS backends: the OTPPopup helper (popup + clipboard), or plain pbcopy/pbpaste.

The helper is a small native program (macos_helper/OTPPopup.swift) built by `otp setup`.
The service starts it once and talks to it with JSON lines (see the Swift file header).
Without it, codes still go to the clipboard via pbcopy/pbpaste, but there is no popup:
macOS notifications would stay in Notification Center, which would be a log of codes.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import shutil
from pathlib import Path
from typing import Callable

from otp_bridge.desktop.base import BackendError, Popup

log = logging.getLogger(__name__)

REPLY_TIMEOUT = 3


class MacHelperBackend:
    name = "macOS popup helper"

    def __init__(self, helper: Path) -> None:
        self._helper = helper
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task | None = None
        self._replies: dict[int, asyncio.Future] = {}
        self._req = itertools.count(1)
        self._on_copied: Callable[[str], None] = lambda _id: None
        self._on_closed: Callable[[str], None] = lambda _id: None

    async def available(self) -> bool:
        return self._helper.exists()

    def set_listeners(self, on_copied: Callable[[str], None], on_closed: Callable[[str], None]) -> None:
        self._on_copied, self._on_closed = on_copied, on_closed

    async def version(self) -> str | None:
        try:
            return str(await self._request({"cmd": "ping"}))
        except BackendError:
            return None

    async def copy(self, text: str) -> None:
        await self._send({"cmd": "set_clipboard", "text": text})

    async def clear_if(self, text: str) -> bool:
        return bool(await self._request({"cmd": "clear_if", "text": text}))

    async def show_popup(self, popup: Popup) -> None:
        a = popup.appearance
        await self._send({
            "cmd": "show", "id": popup.id, "code": popup.code, "source": popup.source,
            "copied": popup.copied, "clear_after": popup.clear_after, "preview": popup.preview,
            "style": a.style, "position": a.position, "size": a.size, "theme": a.theme,
            "monitor": a.monitor, "duration": a.popup_time,
        })

    async def close(self) -> None:
        if self._proc is not None and self._proc.returncode is None:
            self._proc.stdin.close()
            try:
                await asyncio.wait_for(self._proc.wait(), 2)
            except asyncio.TimeoutError:
                self._proc.kill()
        if self._reader is not None:
            self._reader.cancel()

    # ── Internals ─────────────────────────────────────────────────────

    async def _ensure(self) -> asyncio.subprocess.Process:
        if self._proc is None or self._proc.returncode is not None:
            try:
                self._proc = await asyncio.create_subprocess_exec(
                    str(self._helper), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL)
            except OSError as exc:
                raise BackendError(f"cannot start the popup helper: {exc}") from exc
            self._reader = asyncio.get_running_loop().create_task(self._read(self._proc))
        return self._proc

    async def _send(self, message: dict) -> None:
        proc = await self._ensure()
        try:
            proc.stdin.write(json.dumps(message).encode() + b"\n")
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise BackendError("the popup helper stopped") from exc

    async def _request(self, message: dict) -> object:
        req = next(self._req)
        future = asyncio.get_running_loop().create_future()
        self._replies[req] = future
        try:
            await self._send({**message, "req": req})
            return await asyncio.wait_for(future, REPLY_TIMEOUT)
        except asyncio.TimeoutError as exc:
            raise BackendError("the popup helper did not answer") from exc
        finally:
            self._replies.pop(req, None)

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        while True:
            line = await proc.stdout.readline()
            if not line:
                return
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("event")
            if kind == "copied":
                self._on_copied(str(event.get("id")))
            elif kind == "closed":
                self._on_closed(str(event.get("id")))
            elif kind == "reply":
                future = self._replies.get(event.get("req"))
                if future is not None and not future.done():
                    future.set_result(event.get("result"))


class MacPasteboardBackend:
    """Fallback without the helper: clipboard only (pbcopy/pbpaste ship with macOS)."""

    name = "macOS clipboard only (popup helper not built)"

    async def available(self) -> bool:
        return bool(shutil.which("pbcopy") and shutil.which("pbpaste"))

    def set_listeners(self, on_copied: Callable[[str], None], on_closed: Callable[[str], None]) -> None:
        pass

    async def copy(self, text: str) -> None:
        await _run(["pbcopy"], stdin=text.encode())

    async def clear_if(self, text: str) -> bool:
        current = await _run(["pbpaste"])
        if current.decode(errors="replace") != text:
            return False
        await _run(["pbcopy"], stdin=b"")
        return True

    async def show_popup(self, popup: Popup) -> None:
        raise BackendError("the popup needs the OTPPopup helper: run otp setup")


async def _run(cmd: list[str], stdin: bytes | None = None) -> bytes:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError as exc:
        raise BackendError(f"{cmd[0]} is not available") from exc
    out, _ = await asyncio.wait_for(proc.communicate(stdin), timeout=5)
    if proc.returncode != 0:
        raise BackendError(f"{cmd[0]} exited with {proc.returncode}")
    return out
