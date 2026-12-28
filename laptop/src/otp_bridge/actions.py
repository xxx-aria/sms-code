"""Actions shared by the command line and the interactive menu.

Each returns an Outcome instead of printing, so both front-ends can show it
their own way.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

from otp_bridge import ipc
from otp_bridge.core import InvalidCode, validate_code
from otp_bridge.settings import (
    MODE_HELP,
    MODE_LABELS,
    PauseState,
    SettingError,
    human_duration,
    load_pause,
    parse_duration,
    save_pause,
    update_setting,
)
from otp_bridge.ui import console, err, format_code

APPEARANCE_KEYS = {"style", "position", "size", "theme", "monitor", "popup-time"}
NOT_RUNNING_HINT = "Start it with: otp start"


@dataclass
class Outcome:
    ok: bool
    message: str
    hint: str | None = None
    warn: bool = False

    def show(self) -> None:
        if self.ok:
            symbol = "[warn]![/]" if self.warn else "[ok]✓[/]"
            console.print(f"{symbol} {self.message}")
            if self.hint:
                console.print(f"  [muted]{self.hint}[/]")
        else:
            err.print(f"[bad]✗[/] {self.message}")
            if self.hint:
                err.print(f"  [muted]{self.hint}[/]")


def set_mode(value: str) -> Outcome:
    try:
        _, mode = update_setting("mode", value)
    except SettingError as exc:
        return Outcome(False, f"Unknown mode. {exc}", "Modes: copy, popup, both")
    return Outcome(True, f"Mode: [accent]{MODE_LABELS[mode]}[/]", MODE_HELP[mode])


def change_setting(key: str, value: str, preview: bool = True) -> Outcome:
    try:
        spec, parsed = update_setting(key, value)
    except SettingError as exc:
        return Outcome(False, str(exc))
    if spec.key == "mode":
        return set_mode(parsed)
    message = f"{spec.key} = [accent]{spec.format(parsed)}[/]"
    hint = None
    if spec.key == "port":
        hint = "Takes effect after: otp restart"
    if preview and spec.key in APPEARANCE_KEYS:
        shown = show_preview()
        hint = "A preview popup is on your screen." if shown.ok else shown.hint
    return Outcome(True, message, hint)


def show_preview(**overrides: object) -> Outcome:
    try:
        reply = ipc.request("preview", appearance=overrides)
    except ipc.DaemonNotRunning:
        return Outcome(False, "Preview needs the service.", NOT_RUNNING_HINT)
    if not reply.get("ok"):
        return Outcome(False, f"Preview failed: {reply.get('error')}")
    return Outcome(True, "Preview shown.")


def pause(duration: str | None = None) -> Outcome:
    if duration is None:
        save_pause(PauseState(paused=True, until=None))
        return Outcome(True, "Paused. Codes are ignored until you resume.", "Resume with: otp resume", warn=True)
    try:
        seconds = parse_duration(duration)
    except SettingError as exc:
        return Outcome(False, str(exc))
    until = time.time() + seconds
    save_pause(PauseState(paused=True, until=until))
    clock = time.strftime("%H:%M", time.localtime(until))
    return Outcome(True, f"Paused for {human_duration(seconds)} (until {clock}).",
                   "Resume earlier with: otp resume", warn=True)


def resume() -> Outcome:
    was = load_pause().active()
    save_pause(PauseState())
    return Outcome(True, "Resumed. Codes will arrive again." if was else "Not paused. Codes arrive as usual.")


def send_test(code: str | None = None, source: str = "Test") -> Outcome:
    if code is None:
        code = f"{secrets.randbelow(1_000_000):06d}"
    try:
        code = validate_code(code)
    except InvalidCode as exc:
        return Outcome(False, str(exc))
    try:
        reply = ipc.request("deliver", code=code, source=source)
    except ipc.DaemonNotRunning:
        return Outcome(False, "The OTP Bridge service is not running.", NOT_RUNNING_HINT)
    if not reply.get("ok"):
        return Outcome(False, f"Test failed: {reply.get('error')}")

    shown = f"[code]{format_code(code)}[/]"
    result = reply["result"]
    if reply.get("backend", "GNOME extension") != "GNOME extension":
        limited = "The full popup and clipboard need the GNOME extension: log out and back in once."
        if result in ("shown", "copied+shown", "copied"):
            return Outcome(True, f"Test code {shown} shown as a plain notification.", limited, warn=True)
        return Outcome(False, "The code could not be copied or shown.", limited)
    if result == "copied+shown":
        return Outcome(True, f"Test code {shown} copied and shown.", "Paste it anywhere with Ctrl+V.")
    if result == "copied":
        return Outcome(True, f"Test code {shown} copied to the clipboard.", "Paste it anywhere with Ctrl+V.")
    if result == "shown":
        return Outcome(True, f"Test code {shown} shown in a popup.", "Click Copy (or the digits) to copy it.")
    if result == "paused":
        return Outcome(True, "OTP Bridge is paused, so the test code was ignored.", "Resume with: otp resume",
                       warn=True)
    return Outcome(False, "The code could not be copied or shown.", "Run: otp doctor")
