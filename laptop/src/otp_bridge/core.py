"""The heart of OTP Bridge: decide what to do with a code.

Platform independent. Codes live only in memory, only as long as needed
(until the popup closes or the clipboard is cleared), and are never logged.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Awaitable, Callable

from otp_bridge.desktop.base import Appearance, BackendError, DesktopBackend, Popup
from otp_bridge.settings import PauseState, Settings, load_pause, load_settings

log = logging.getLogger(__name__)

# A code is 4–8 digits (sent without separators), or 4–8 ASCII letters and digits with at
# least one digit, possibly joined by hyphens, kept exactly as shown (e.g. X7K9P2, VSJS76-5).
DIGITS_RE = re.compile(r"^[0-9]{4,8}$")
LETTER_CODE_RE = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")
MAX_SOURCE_LEN = 40
# A popup can be kept open by hovering; forget its code after this long regardless.
POPUP_MEMORY_LIMIT = 600


class Result(str, Enum):
    COPIED = "copied"
    SHOWN = "shown"
    COPIED_AND_SHOWN = "copied+shown"
    PAUSED = "paused"
    FAILED = "failed"


class InvalidCode(ValueError):
    pass


def clean_source(source: str) -> str:
    text = "".join(ch for ch in source if unicodedata.category(ch)[0] != "C")
    text = " ".join(text.split())[:MAX_SOURCE_LEN]
    return text or "Unknown"


def validate_code(code: str) -> str:
    raw = code.strip()
    compact = raw.replace(" ", "").replace("-", "")
    if DIGITS_RE.fullmatch(compact):
        return compact
    if (LETTER_CODE_RE.fullmatch(raw) and 4 <= len(compact) <= 8
            and any(c in "0123456789" for c in compact)):
        return raw
    raise InvalidCode("A code must be 4–8 digits, or 4–8 Latin letters and digits.")


@dataclass
class _PendingPopup:
    code: str
    clear_after: int
    expires: float


class Bridge:
    def __init__(
        self,
        backend_provider: Callable[[], Awaitable[DesktopBackend]],
        settings_loader: Callable[[], Settings] = load_settings,
        pause_loader: Callable[[], PauseState] = load_pause,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._backend_provider = backend_provider
        self._settings_loader = settings_loader
        self._pause_loader = pause_loader
        self._clock = clock
        self._clear_tasks: dict[str, asyncio.Task[None]] = {}
        self._popups: dict[str, _PendingPopup] = {}
        self._backend: DesktopBackend | None = None

    # ── Public API ────────────────────────────────────────────────────

    async def deliver(self, code: str, source: str) -> Result:
        code = validate_code(code)
        source = clean_source(source)
        if self._pause_loader().active():
            log.info("Code from %s ignored: paused", source)
            return Result.PAUSED

        settings = self._settings_loader()
        backend = await self._get_backend()
        self._forget_expired_popups()

        copied = shown = False
        if settings.mode in ("copy", "both"):
            try:
                await backend.copy(code)
                self._schedule_clear(backend, code, settings.clear_after)
                copied = True
            except BackendError as exc:
                log.error("Could not copy to the clipboard via %s: %s", backend.name, exc)

        if settings.mode in ("popup", "both"):
            popup = Popup(
                id=secrets.token_hex(8),
                code=code,
                source=source,
                copied=copied,
                clear_after=settings.clear_after,
                appearance=Appearance.from_settings(settings),
            )
            try:
                await backend.show_popup(popup)
                self._popups[popup.id] = _PendingPopup(
                    code, settings.clear_after, self._clock() + POPUP_MEMORY_LIMIT
                )
                shown = True
            except BackendError as exc:
                log.error("Could not show the popup via %s: %s", backend.name, exc)

        result = (
            Result.COPIED_AND_SHOWN if copied and shown
            else Result.COPIED if copied
            else Result.SHOWN if shown
            else Result.FAILED
        )
        log.info("Code from %s: %s (mode %s, via %s)", source, result.value, settings.mode, backend.name)
        return result

    async def preview(self, appearance: Appearance | None = None) -> None:
        """Show a sample popup with a fake code. Never touches the clipboard."""
        settings = self._settings_loader()
        backend = await self._get_backend()
        await backend.show_popup(
            Popup(
                id=secrets.token_hex(8),
                code="482913",
                source="Preview",
                copied=settings.mode != "popup",
                clear_after=settings.clear_after,
                appearance=appearance or Appearance.from_settings(settings),
                preview=True,
            )
        )

    async def backend_name(self) -> str:
        return (await self._get_backend()).name

    async def shutdown(self) -> None:
        """Clear any of our codes still sitting on the clipboard, then forget everything."""
        pending = list(self._clear_tasks.items())
        for _, task in pending:
            task.cancel()
        if pending and self._backend is not None:
            for code, _ in pending:
                try:
                    await self._backend.clear_if(code)
                except BackendError:
                    pass
        self._clear_tasks.clear()
        self._popups.clear()

    # ── Popup events from the desktop ─────────────────────────────────

    def on_popup_copied(self, popup_id: str) -> None:
        pending = self._popups.get(popup_id)
        if pending is None or self._backend is None:
            return
        self._schedule_clear(self._backend, pending.code, pending.clear_after)

    def on_popup_closed(self, popup_id: str) -> None:
        self._popups.pop(popup_id, None)

    # ── Internals ─────────────────────────────────────────────────────

    async def _get_backend(self) -> DesktopBackend:
        backend = await self._backend_provider()
        if backend is not self._backend:
            backend.set_listeners(self.on_popup_copied, self.on_popup_closed)
            self._backend = backend
        return backend

    def _schedule_clear(self, backend: DesktopBackend, code: str, delay: float) -> None:
        previous = self._clear_tasks.pop(code, None)
        if previous is not None:
            previous.cancel()
        self._clear_tasks[code] = asyncio.create_task(self._clear_later(backend, code, delay))

    async def _clear_later(self, backend: DesktopBackend, code: str, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            cleared = await backend.clear_if(code)
            log.info("Clipboard %s", "cleared" if cleared else "left alone (it changed since)")
        except asyncio.CancelledError:
            raise
        except BackendError as exc:
            log.error("Could not check the clipboard: %s", exc)
        finally:
            if self._clear_tasks.get(code) is asyncio.current_task():
                del self._clear_tasks[code]

    def _forget_expired_popups(self) -> None:
        now = self._clock()
        for popup_id in [k for k, v in self._popups.items() if v.expires <= now]:
            del self._popups[popup_id]
