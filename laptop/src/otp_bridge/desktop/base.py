"""The platform layer: the only things that differ between Linux and macOS.

A backend knows how to put text on the clipboard, clear it again (only if it
still holds our text) and show a popup. Everything else lives in the core.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from otp_bridge.settings import Settings


@dataclass(frozen=True)
class Appearance:
    style: str = "card"
    position: str = "top-right"
    size: str = "normal"
    theme: str = "auto"
    monitor: str = "active"
    popup_time: int = 15

    @classmethod
    def from_settings(cls, s: Settings) -> "Appearance":
        return cls(s.style, s.position, s.size, s.theme, s.monitor, s.popup_time)


@dataclass(frozen=True)
class Popup:
    id: str
    code: str
    source: str
    copied: bool  # True when the code is already on the clipboard
    clear_after: int
    appearance: Appearance
    preview: bool = False

    def __repr__(self) -> str:  # never let the code leak into logs or tracebacks
        return f"Popup(id={self.id!r}, source={self.source!r}, copied={self.copied})"


class BackendError(RuntimeError):
    pass


class DesktopBackend(Protocol):
    name: str

    async def available(self) -> bool: ...

    async def copy(self, text: str) -> None: ...

    async def clear_if(self, text: str) -> bool:
        """Clear the clipboard only if it still contains `text`. Returns True if cleared."""
        ...

    async def show_popup(self, popup: Popup) -> None: ...

    def set_listeners(
        self, on_copied: Callable[[str], None], on_closed: Callable[[str], None]
    ) -> None:
        """Register callbacks for popup events (popup id only, never the code)."""
        ...
