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


def phone_text() -> Text:
    from otp_bridge.identity import DeviceStore, StoreError
    from otp_bridge.pair_ui import ago

    try:
        devices = DeviceStore().list()
    except StoreError:
        return Text("paired phones file is damaged · otp doctor", style="bad")
    if not devices:
        return Text("not paired yet · otp pair", style="muted")
    if len(devices) == 1:
        d = devices[0]
        text = Text(d.name)
        text.append(f"  · last code {ago(d.last_seen)}" if d.last_seen else "  · no codes yet", style="muted")
        return text
    latest = max(devices, key=lambda d: d.last_seen or 0)
    text = Text(f"{len(devices)} phones")
    if latest.last_seen:
        text.append(f"  · last code {ago(latest.last_seen)} from {latest.name}", style="muted")
    return text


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
    grid.add_row("Phone", phone_text())
    if snap.daemon is not None:
        relay = (snap.daemon.get("network") or {}).get("relay") or {}
        server = (relay.get("server") or "").removeprefix("https://")
        if not relay.get("enabled"):
            grid.add_row("Relay", Text("off", style="muted"))
        elif relay.get("connected"):
            grid.add_row("Relay", Text(f"connected · {server}"))
        else:
            grid.add_row("Relay", Text(f"not connected · {relay.get('error') or 'connecting'}", style="warn"))

    return Panel(grid, title=f"[accent]{APP_NAME}[/]", title_align="left",
                 border_style="cyan", box=box.ROUNDED, padding=(0, 1), expand=False)
