"""Picks the right desktop backend (popup + clipboard) for this computer.

Linux: the GNOME extension when it is running, otherwise a plain notification.
macOS: the OTPPopup helper when it is built, otherwise clipboard only.
See otp_bridge/platform.py for the overview of the platform layer.
"""

from __future__ import annotations

from otp_bridge import platform
from otp_bridge.desktop.base import BackendError, DesktopBackend


class DesktopSelector:
    """Re-checks on every code, so enabling the extension or building the helper needs no restart."""

    def __init__(self) -> None:
        self._bus = None
        self._gnome = None
        self._fallback = None
        self._mac_helper = None
        self._mac_clipboard = None

    # ── Linux ─────────────────────────────────────────────────────────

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

    # ── macOS ─────────────────────────────────────────────────────────

    def _mac(self) -> DesktopBackend:
        from otp_bridge.desktop import macos_setup
        from otp_bridge.desktop.macos import MacHelperBackend, MacPasteboardBackend

        if macos_setup.helper_path().exists():
            if self._mac_helper is None:
                self._mac_helper = MacHelperBackend(macos_setup.helper_path())
            return self._mac_helper
        if self._mac_clipboard is None:
            self._mac_clipboard = MacPasteboardBackend()
        return self._mac_clipboard

    # ── Public ────────────────────────────────────────────────────────

    async def get(self) -> DesktopBackend:
        current = platform.current()
        if current == platform.MACOS:
            return self._mac()
        if current != platform.LINUX:
            raise BackendError(f"This system ({current}) is not supported.")
        await self._connect()
        if await self._gnome.available():
            return self._gnome
        return self._fallback

    async def gnome_extension_version(self) -> str | None:
        if platform.current() != platform.LINUX:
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
        if self._mac_helper is not None:
            import asyncio

            try:
                asyncio.get_running_loop().create_task(self._mac_helper.close())
            except RuntimeError:
                pass
