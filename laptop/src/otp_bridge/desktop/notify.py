"""Fallback backend for Linux desktops without the GNOME extension.

Shows a standard desktop notification (fixed position, chosen by the desktop).
The clipboard works only when wl-clipboard is installed: GNOME does not let
background apps use the clipboard directly, while KDE and others do.
The notification is marked transient so it is not kept in the notification list.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from typing import Callable

from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from otp_bridge.desktop.base import BackendError, Popup

log = logging.getLogger(__name__)

_NOTIFY = dict(destination="org.freedesktop.Notifications", path="/org/freedesktop/Notifications",
               interface="org.freedesktop.Notifications")


def format_code(code: str) -> str:
    if not code.isdigit():
        return code
    if len(code) == 6:
        return f"{code[:3]} {code[3:]}"
    if len(code) == 8:
        return f"{code[:4]} {code[4:]}"
    return code


class NotificationBackend:
    name = "desktop notification"

    def __init__(self, bus: MessageBus) -> None:
        self._bus = bus
        self._on_copied: Callable[[str], None] = lambda _id: None
        self._on_closed: Callable[[str], None] = lambda _id: None
        self._ids: dict[int, tuple[str, str]] = {}  # notification id → (popup id, code)
        self._subscribed = False

    async def available(self) -> bool:
        return True

    def set_listeners(self, on_copied: Callable[[str], None], on_closed: Callable[[str], None]) -> None:
        self._on_copied, self._on_closed = on_copied, on_closed

    @staticmethod
    def has_wl_clipboard() -> bool:
        return bool(shutil.which("wl-copy") and shutil.which("wl-paste"))

    async def copy(self, text: str) -> None:
        if not self.has_wl_clipboard():
            raise BackendError("clipboard needs the GNOME extension (or wl-clipboard)")
        await self._run(["wl-copy", "--type", "text/plain"], stdin=text.encode())

    async def clear_if(self, text: str) -> bool:
        if not self.has_wl_clipboard():
            raise BackendError("clipboard needs the GNOME extension (or wl-clipboard)")
        current = await self._run(["wl-paste", "--no-newline", "--type", "text/plain"], check=False)
        if current.decode(errors="replace") != text:
            return False
        await self._run(["wl-copy", "--clear"])
        return True

    async def show_popup(self, popup: Popup) -> None:
        await self._subscribe()
        can_copy = self.has_wl_clipboard()
        actions = ["copy", "Copy"] if can_copy else []
        body = format_code(popup.code)
        if popup.copied:
            body += f"   ·   copied, clears in {popup.clear_after} s"
        hints = {"transient": Variant("b", True), "urgency": Variant("y", 1)}
        reply = await self._bus.call(
            Message(member="Notify", signature="susssasa{sv}i",
                    body=["OTP Bridge", 0, "dialog-password-symbolic", f"{popup.source} code",
                          body, actions, hints, popup.appearance.popup_time * 1000],
                    **_NOTIFY)
        )
        if reply.message_type == MessageType.ERROR:
            raise BackendError(f"Notify: {reply.error_name}")
        self._ids[reply.body[0]] = (popup.id, popup.code)

    # ── Internals ─────────────────────────────────────────────────────

    async def _subscribe(self) -> None:
        if self._subscribed:
            return
        rule = "type='signal',interface='org.freedesktop.Notifications'"
        await self._bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                     interface="org.freedesktop.DBus", member="AddMatch",
                                     signature="s", body=[rule]))
        self._bus.add_message_handler(self._handle_message)
        self._subscribed = True

    def _handle_message(self, msg: Message) -> None:
        if msg.message_type != MessageType.SIGNAL or msg.interface != _NOTIFY["interface"]:
            return
        entry = self._ids.get(msg.body[0])
        if entry is None:
            return
        popup_id, code = entry
        if msg.member == "ActionInvoked" and msg.body[1] == "copy":
            asyncio.get_running_loop().create_task(self._copy_from_action(popup_id, code))
        elif msg.member == "NotificationClosed":
            del self._ids[msg.body[0]]
            self._on_closed(popup_id)

    async def _copy_from_action(self, popup_id: str, code: str) -> None:
        try:
            await self.copy(code)
            self._on_copied(popup_id)
        except BackendError as exc:
            log.error("Copy from notification failed: %s", exc)

    @staticmethod
    async def _run(cmd: list[str], stdin: bytes | None = None, check: bool = True) -> bytes:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(stdin), timeout=5)
        if check and proc.returncode != 0:
            raise BackendError(f"{cmd[0]} exited with {proc.returncode}")
        return out
