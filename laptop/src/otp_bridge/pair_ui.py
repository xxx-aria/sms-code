"""`otp pair`, `otp devices` and `otp unpair` in the terminal."""

from __future__ import annotations

import time

import questionary
from rich.align import Align
from rich.console import Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from otp_bridge import ipc
from otp_bridge.identity import Device, DeviceStore, StoreError
from otp_bridge.qr import qr_size, qr_text
from otp_bridge.ui import console, fail, hint, ok, warn

POLL = 0.4


def ago(ts: float | None, now: float | None = None) -> str:
    if ts is None:
        return "never"
    seconds = max(0, (now or time.time()) - ts)
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    days = int(seconds // 86400)
    return f"{days} day{'s' if days != 1 else ''} ago"


def _countdown(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def qr_fits(uri: str) -> tuple[bool, str]:
    """Whether the whole QR code fits on screen at once (needed to scan it)."""
    cols, lines = qr_size(uri)
    need_w, need_h = cols + 4, lines + 3
    width, height = console.size
    return width >= need_w and height >= need_h, f"needs {need_w}×{need_h}, now {width}×{height}"


def _qr_parts(uri: str) -> list:
    return [Align.center(qr_text(uri)),
            Text("Scan this with the OTP Bridge app on your phone.", justify="center")]


def _panel(status: dict) -> Panel:
    fits, note = qr_fits(status["uri"])
    if fits:
        parts = _qr_parts(status["uri"])
    else:
        parts = [
            Text(f"Make the terminal window bigger to see the QR code ({note}).", style="warn", justify="center"),
            Text("It appears here as soon as the window is big enough.", style="muted", justify="center"),
        ]
    parts.append(Text(""))
    code = Text("No camera? In the app choose “Enter code” and type  ", justify="center")
    code.append(status["code"], style="bold cyan")
    parts.append(code)
    parts.append(Text("The phone and this laptop must be on the same Wi-Fi.", style="muted", justify="center"))
    return Panel(Group(*parts), title="[accent]Pair a phone[/]", title_align="left", border_style="cyan",
                 padding=(1, 2), expand=False)


def _words(words: list[str]) -> Text:
    text = Text("    ")
    for w in words:
        text.append(f" {w} ", style="bold black on cyan")
        text.append("  ")
    return text


def _call(cmd: str, **args) -> dict:
    reply = ipc.request(cmd, timeout=5, **args)
    if not reply.get("ok"):
        raise RuntimeError(reply.get("error") or "unknown error")
    return reply


def pair(show_uri: bool = False) -> int:
    try:
        status = _call("pair_start")
    except ipc.DaemonNotRunning:
        fail("The OTP Bridge service is not running.", "Start it with: otp start")
        return 1
    except RuntimeError as exc:
        fail(f"Pairing is not possible right now: {exc}", "Run: otp doctor")
        return 1

    console.print(_panel(status))
    if show_uri:
        # soft_wrap: the terminal may wrap it visually, but copying gives one unbroken line
        console.print(f"\n[muted]Link (for testing):[/] {status['uri']}", soft_wrap=True)
    console.print()

    try:
        return _wait(status)
    except KeyboardInterrupt:
        try:
            _call("pair_cancel")
        except (ipc.DaemonNotRunning, RuntimeError):
            pass
        console.print()
        warn("Pairing cancelled.")
        return 1


def _wait(status: dict) -> int:
    asked = False
    session = status.get("session")
    qr_shown = qr_fits(status["uri"])[0]
    while True:
        show_qr_now = False
        with Live(console=console, refresh_per_second=4, transient=True) as live:
            while status["state"] == "waiting" or (status["state"] == "confirm" and asked):
                if status["state"] == "waiting":
                    line = f"[accent]⠿[/] Waiting for your phone…  [muted]{_countdown(status['remaining'])} left · Ctrl+C to cancel[/]"
                    if not qr_shown and qr_fits(status["uri"])[0]:
                        show_qr_now = True
                        break
                else:
                    line = "[accent]⠿[/] Waiting for the phone to confirm too…  [muted]Ctrl+C to cancel[/]"
                live.update(Text.from_markup(line))
                time.sleep(POLL)
                status = _call("pair_status")
                if status.get("session") != session:
                    break

        if status.get("session") != session:
            warn("Pairing was restarted from another window, so this one stopped.")
            hint("Use the window where otp pair was started last.")
            return 1
        if show_qr_now:
            qr_shown = True
            console.print(Panel(Group(*_qr_parts(status["uri"])), border_style="cyan", padding=(1, 2), expand=False))
            continue

        state = status["state"]
        if state == "confirm" and not asked:
            asked = True
            console.print(f"[bold]{status.get('phone_name', 'A phone')}[/] wants to pair with this laptop.")
            console.print("Check that the phone shows exactly these words:\n")
            console.print(_words(status["words"]))
            console.print()
            match = questionary.confirm("Do the words match?", default=False, qmark="›").unsafe_ask()
            status = _call("pair_decide", accept=bool(match))
            continue
        if state == "paired":
            paired = status["paired"]["name"]
            ok(f"Paired with [bold]{paired}[/]. Codes from it will now appear here.")
            for name in status.get("replaced", []):
                hint(f"It replaces the older pairing with the same name ({name}).")
            return 0
        if state == "expired":
            fail("Pairing time is over (5 minutes).", "Run otp pair again.")
        elif state == "failed":
            fail(status.get("error") or "Pairing failed.", "Run otp pair to try again.")
        elif state == "cancelled":
            warn("Pairing was cancelled.")
        return 1


# ── Devices ───────────────────────────────────────────────────────────


def load_devices() -> list[Device] | None:
    try:
        return DeviceStore().list()
    except StoreError as exc:
        fail(str(exc), "Delete that file and pair your phone again.")
        return None


def devices_table(devices: list[Device]) -> Table:
    table = Table(box=None, padding=(0, 2), show_edge=False, header_style="muted")
    table.add_column("Phone", style="bold")
    table.add_column("Paired")
    table.add_column("Last code")
    table.add_column("Id", style="muted")
    for d in sorted(devices, key=lambda d: d.paired_at):
        table.add_row(d.name, time.strftime("%d %b %Y", time.localtime(d.paired_at)), ago(d.last_seen), d.id[:8])
    return table


def show_devices() -> int:
    devices = load_devices()
    if devices is None:
        return 1
    if not devices:
        console.print("No phone is paired yet. Pair one with: [cmd]otp pair[/]")
        return 0
    console.print(devices_table(devices))
    console.print("\n[muted]Remove one with:[/] [cmd]otp unpair[/]")
    return 0


def find_device(devices: list[Device], query: str) -> Device | None:
    q = query.strip().lower()
    exact = [d for d in devices if d.name.lower() == q or d.id == q]
    if len(exact) == 1:
        return exact[0]
    partial = [d for d in devices if d.id.startswith(q) or q in d.name.lower()]
    return partial[0] if len(partial) == 1 else None


def unpair(query: str | None, assume_yes: bool, interactive: bool) -> int:
    devices = load_devices()
    if devices is None:
        return 1
    if not devices:
        console.print("No phone is paired.")
        return 0
    if query:
        device = find_device(devices, query)
        if device is None:
            fail(f"No single paired phone matches '{query}'.", "See them with: otp devices")
            return 1
    elif len(devices) == 1:
        device = devices[0]
    elif interactive:
        choice = questionary.select(
            "Which phone should be removed?",
            choices=[questionary.Choice(f"{d.name}  ({ago(d.last_seen)})", d.id) for d in devices],
            qmark="›",
        ).unsafe_ask()
        device = next((d for d in devices if d.id == choice), None)
        if device is None:
            return 1
    else:
        fail("Several phones are paired; say which one.", "otp unpair \"<name>\"")
        return 1

    if not assume_yes:
        if not interactive:
            fail("Add --yes to confirm.", f"otp unpair \"{device.name}\" --yes")
            return 1
        if not questionary.confirm(f"Remove {device.name}? It will no longer be able to send codes here.",
                                   default=False, qmark="›").unsafe_ask():
            console.print("Nothing changed.")
            return 0
    DeviceStore().remove(device.id)
    ok(f"{device.name} was removed. Codes from it are now refused.")
    hint("To use it again, pair it with: otp pair")
    return 0
