"""Picks the right desktop backend for this computer.

Linux: the GNOME extension when it is running, otherwise a plain notification.
macOS: added in stage д (native popup helper + NSPasteboard).
"""

from __future__ import annotations

import sys

from otp_bridge.desktop.base import BackendError, DesktopBackend


class DesktopSelector:
    """Re-checks on every code, so enabling the extension needs no restart."""

    def __init__(self) -> None:
        self._bus = None
        self._gnome = None
        self._fallback = None

    async def _connect(self):
        if self._bus is None or not self._bus.connected:
            from dbus_fast.aio import MessageBus

            try:
                self._bus = await MessageBus().connect()
            except Exception as exc:
                raise BackendError(f"Cannot reach the desktop session bus: {exc}") from exc
            from otp_bridge.desktop.gnome import GnomeShellBackend
            from otp_bridge.desktop.notify import NotificationBackend

            self._gnome = GnomeShellBackend(self._bus)
            self._fallback = NotificationBackend(self._bus)
        return self._bus

    async def get(self) -> DesktopBackend:
        if sys.platform != "linux":
            raise BackendError("This platform is not supported yet (macOS support comes in stage д).")
        await self._connect()
        if await self._gnome.available():
            return self._gnome
        return self._fallback

    async def gnome_extension_version(self) -> str | None:
        if sys.platform != "linux":
            return None
        try:
            await self._connect()
        except BackendError:
            return None
        if not await self._gnome.available():
            return None
        return await self._gnome.version()

    def close(self) -> None:
        if self._bus is not None and self._bus.connected:
            self._bus.disconnect()
