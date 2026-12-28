"""Collects the current state for `otp status` and the menu header."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rich import box
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from otp_bridge import APP_NAME, ipc
from otp_bridge.settings import MODE_LABELS, PauseState, Settings, human_duration, load_pause, load_settings


@dataclass
class Snapshot:
    settings: Settings
    pause: PauseState
    daemon: dict[str, Any] | None  # None when the service is not running
    service_installed: bool
    autostart: bool


def collect() -> Snapshot:
    try:
        daemon = ipc.request("status", timeout=3)
    except ipc.DaemonNotRunning:
        daemon = None
    installed = autostart = False
    try:
        from otp_bridge.autostart import manager

        m = manager()
        installed = m.installed()
        autostart = installed and m.enabled()
    except NotImplementedError:
        pass
    return Snapshot(load_settings(), load_pause(), daemon, installed, autostart)


def state_text(snap: Snapshot) -> Text:
    if snap.daemon is None:
        if not snap.service_installed:
            return Text("● Not installed", style="bad")
        return Text("● Stopped", style="bad")
    if snap.pause.active():
        left = snap.pause.remaining()
        return Text(f"● Paused · {human_duration(left)} left" if left else "● Paused", style="warn")
    return Text("● Running", style="ok")


def render(snap: Snapshot) -> Panel:
    s = snap.settings
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="muted", no_wrap=True)
    grid.add_column()

    mode = Text(MODE_LABELS[s.mode], style="accent")
    if s.mode != "popup":
        mode.append(f"  · clears after {s.clear_after} s", style="muted")
    grid.add_row(state_text(snap), mode)

    if s.mode == "copy":
        popup = Text("not used in this mode", style="muted")
    else:
        popup = Text(f"{s.style.capitalize()} · {s.position} · {s.size}")
    grid.add_row("Popup", popup)

    if snap.daemon is not None:
        backend = snap.daemon.get("backend", "?")
        style = "" if backend == "GNOME extension" else "warn"
        grid.add_row("Desktop", Text(backend, style=style))
    grid.add_row("Phone", Text("not paired yet", style="muted"))

    return Panel(grid, title=f"[accent]{APP_NAME}[/]", title_align="left",
                 border_style="cyan", box=box.ROUNDED, padding=(0, 1), expand=False)
