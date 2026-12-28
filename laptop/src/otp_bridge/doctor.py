"""`otp doctor`: finds what is wrong and says how to fix it."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass

from otp_bridge import __version__, ipc
from otp_bridge.settings import human_duration, load_pause, load_settings
from otp_bridge.ui import console

OK, WARN, BAD, INFO = "ok", "warn", "bad", "info"
SYMBOLS = {OK: "[ok]✓[/]", WARN: "[warn]![/]", BAD: "[bad]✗[/]", INFO: "[accent]i[/]"}


@dataclass
class Check:
    status: str
    title: str
    detail: str = ""
    fix: str = ""


def _session_check() -> Check:
    session = os.environ.get("XDG_SESSION_TYPE", "unknown")
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "unknown")
    version = ""
    if shutil.which("gnome-shell"):
        r = subprocess.run(["gnome-shell", "--version"], capture_output=True, text=True)
        version = r.stdout.strip()
    return Check(INFO, "Desktop session", f"{session}, {desktop}" + (f", {version}" if version else ""))


def _service_checks() -> list[Check]:
    checks: list[Check] = []
    try:
        from otp_bridge.autostart import manager

        m = manager()
    except NotImplementedError as exc:
        return [Check(WARN, "Autostart", str(exc))]

    if not m.installed():
        checks.append(Check(BAD, "Autostart", "The background service is not installed.",
                            "Run ./install.sh from the project folder."))
    elif not m.enabled():
        checks.append(Check(WARN, "Autostart", "The service will not start at login.", "otp autostart on"))
    else:
        checks.append(Check(OK, "Autostart", "Starts automatically at login."))

    try:
        reply = ipc.request("status", timeout=3)
    except ipc.DaemonNotRunning:
        checks.append(Check(BAD, "Service", "Not running.", "otp start   (then otp logs if it stops again)"))
        return checks

    if reply.get("version") != __version__:
        checks.append(Check(WARN, "Service", f"Running an older version ({reply.get('version')}).",
                            "otp restart"))
    else:
        checks.append(Check(OK, "Service", f"Running, version {__version__}."))

    backend = reply.get("backend", "")
    if backend == "GNOME extension":
        checks.append(Check(OK, "Popup and clipboard", "Handled by the GNOME extension."))
    elif backend.startswith("unavailable"):
        checks.append(Check(BAD, "Popup and clipboard", backend, "Is a graphical session running?"))
    else:
        detail = f"Using {backend}: fixed position, clipboard limited."
        if not shutil.which("wl-copy"):
            detail += " Clipboard modes will not work."
        checks.append(Check(WARN, "Popup and clipboard", detail, "See the GNOME extension check above."))
    return checks


def _extension_check() -> Check:
    from otp_bridge.desktop import gnome_setup as g

    state = g.state()
    if state is g.ExtState.RUNNING:
        return Check(OK, "GNOME extension", f"Active, version {g.installed_version()}.")
    if state is g.ExtState.NOT_GNOME:
        return Check(INFO, "GNOME extension", "Not a GNOME desktop: standard notifications are used.")
    if state is g.ExtState.NEEDS_RELOGIN:
        return Check(WARN, "GNOME extension", "Installed, but GNOME has not loaded it yet.",
                     "Log out and log back in once (GNOME loads new extensions at login).")
    if state is g.ExtState.OUTDATED:
        return Check(WARN, "GNOME extension", "A newer version is installed but not loaded yet.",
                     "Log out and log back in once.")
    if state is g.ExtState.DISABLED:
        return Check(BAD, "GNOME extension", "Installed but turned off.",
                     "gnome-extensions enable otp-bridge@xxx-aria.github.io")
    return Check(BAD, "GNOME extension", "Not installed.", "Run ./install.sh from the project folder.")


def _settings_check() -> Check:
    records: list[logging.LogRecord] = []

    class Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = Collector(logging.WARNING)
    logger = logging.getLogger("otp_bridge.settings")
    logger.addHandler(handler)
    try:
        load_settings()
    finally:
        logger.removeHandler(handler)
    if records:
        return Check(WARN, "Settings", "; ".join(r.getMessage() for r in records),
                     "Fix it with otp set …, or reset with otp set defaults")
    return Check(OK, "Settings", "Valid.")


def _pause_check() -> Check | None:
    pause = load_pause()
    if not pause.active():
        return None
    left = pause.remaining()
    detail = f"Codes are ignored for {human_duration(left)} more." if left else "Codes are ignored until resumed."
    return Check(WARN, "Paused", detail, "otp resume")


def run_checks() -> list[Check]:
    checks = [_session_check()]
    if shutil.which("otp"):
        checks.append(Check(OK, "Command", f"otp is available ({shutil.which('otp')})."))
    else:
        checks.append(Check(WARN, "Command", "otp is not on your PATH.",
                            "Open a new terminal, or add ~/.local/bin to PATH."))
    checks.append(_extension_check())
    checks.extend(_service_checks())
    checks.append(_settings_check())
    pause = _pause_check()
    if pause:
        checks.append(pause)
    return checks


def print_report(checks: list[Check]) -> int:
    console.print()
    width = max(len(c.title) for c in checks)
    for c in checks:
        console.print(f" {SYMBOLS[c.status]} [bold]{c.title.ljust(width)}[/]  {c.detail}")
        if c.fix:
            console.print(f"   {' ' * width}  [muted]→ {c.fix}[/]")
    problems = sum(c.status in (WARN, BAD) for c in checks)
    console.print()
    if problems:
        console.print(f" [warn]{problems} thing(s) need attention.[/]")
    else:
        console.print(" [ok]Everything looks good.[/]")
    return 1 if any(c.status == BAD for c in checks) else 0
