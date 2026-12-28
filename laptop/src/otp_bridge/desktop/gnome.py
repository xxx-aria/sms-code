"""GNOME backend: talks to the OTP Bridge GNOME Shell extension over D-Bus.

The extension runs inside the desktop itself, which is the only reliable way on
GNOME Wayland to place a popup anywhere and to use the clipboard from a
background service without stealing keyboard focus.
"""

from __future__ import annotations

import logging
from typing import Callable

from dbus_fast import Message, MessageType, Variant
from dbus_fast.aio import MessageBus

from otp_bridge.desktop.base import BackendError, Popup

log = logging.getLogger(__name__)

BUS_NAME = "io.github.xxx_aria.OtpBridge"
OBJECT_PATH = "/io/github/xxx_aria/OtpBridge"
INTERFACE = "io.github.xxx_aria.OtpBridge.Shell"
EXTENSION_UUID = "otp-bridge@xxx-aria.github.io"
# Versioned separately from the otp command: GNOME loads a changed extension only after
# logging out and in, so bump this only when the extension itself changes.
EXTENSION_VERSION = "0.2.1"

_DBUS = dict(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
             interface="org.freedesktop.DBus")


async def name_has_owner(bus: MessageBus, name: str) -> bool:
    reply = await bus.call(Message(member="NameHasOwner", signature="s", body=[name], **_DBUS))
    return reply.message_type == MessageType.METHOD_RETURN and bool(reply.body[0])


class GnomeShellBackend:
    name = "GNOME extension"

    def __init__(self, bus: MessageBus) -> None:
        self._bus = bus
        self._on_copied: Callable[[str], None] = lambda _id: None
        self._on_closed: Callable[[str], None] = lambda _id: None
        self._subscribed = False

    async def available(self) -> bool:
        return await name_has_owner(self._bus, BUS_NAME)

    async def version(self) -> str | None:
        try:
            return (await self._call("Ping"))[0]
        except BackendError:
            return None

    def set_listeners(self, on_copied: Callable[[str], None], on_closed: Callable[[str], None]) -> None:
        self._on_copied, self._on_closed = on_copied, on_closed

    async def copy(self, text: str) -> None:
        await self._call("SetClipboard", "s", [text])

    async def clear_if(self, text: str) -> bool:
        return bool((await self._call("ClearClipboardIf", "s", [text]))[0])

    async def show_popup(self, popup: Popup) -> None:
        await self._subscribe()
        a = popup.appearance
        options = {
            "style": Variant("s", a.style),
            "position": Variant("s", a.position),
            "size": Variant("s", a.size),
            "theme": Variant("s", a.theme),
            "monitor": Variant("s", a.monitor),
            "duration": Variant("u", a.popup_time),
            "clear_after": Variant("u", popup.clear_after),
            "preview": Variant("b", popup.preview),
        }
        await self._call(
            "ShowCode", "sssba{sv}", [popup.id, popup.code, popup.source, popup.copied, options]
        )

    # ── Internals ─────────────────────────────────────────────────────

    async def _call(self, member: str, signature: str = "", body: list | None = None) -> list:
        try:
            reply = await self._bus.call(
                Message(destination=BUS_NAME, path=OBJECT_PATH, interface=INTERFACE,
                        member=member, signature=signature, body=body or [])
            )
        except Exception as exc:  # connection problems
            raise BackendError(f"D-Bus call {member} failed: {exc}") from exc
        if reply.message_type == MessageType.ERROR:
            raise BackendError(f"{member}: {reply.error_name}")
        return reply.body

    async def _subscribe(self) -> None:
        if self._subscribed:
            return
        rule = f"type='signal',sender='{BUS_NAME}',interface='{INTERFACE}',path='{OBJECT_PATH}'"
        await self._bus.call(Message(member="AddMatch", signature="s", body=[rule], **_DBUS))
        self._bus.add_message_handler(self._handle_message)
        self._subscribed = True

    def _handle_message(self, msg: Message) -> None:
        if msg.message_type != MessageType.SIGNAL or msg.interface != INTERFACE:
            return
        if msg.member == "Copied":
            self._on_copied(msg.body[0])
        elif msg.member == "Closed":
            self._on_closed(msg.body[0])
