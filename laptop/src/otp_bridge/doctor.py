"""`otp doctor`: finds what is wrong and says how to fix it."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass

from otp_bridge import __version__, ipc, platform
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
    if platform.current() == platform.MACOS:
        r = subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True)
        return Check(INFO, "System", f"macOS {r.stdout.strip() or '?'}")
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
    elif backend == "macOS popup helper":
        checks.append(Check(OK, "Popup and clipboard", "Handled by the popup helper."))
    elif backend.startswith("unavailable"):
        checks.append(Check(BAD, "Popup and clipboard", backend, "Is a graphical session running?"))
    else:
        detail = f"Using {backend}: fixed position, clipboard limited."
        if not shutil.which("wl-copy"):
            detail += " Clipboard modes will not work."
        checks.append(Check(WARN, "Popup and clipboard", detail, "See the GNOME extension check above."))
    checks.extend(_network_checks(reply.get("network") or {}))
    return checks


def _network_checks(net: dict) -> list[Check]:
    checks: list[Check] = []
    port = net.get("port")
    if not net.get("listening"):
        checks.append(Check(BAD, "Wi-Fi receiver", net.get("error") or "Not listening.",
                            "Try another port: otp set port 47391 && otp restart"))
        return checks
    addresses = ", ".join(net.get("addresses") or []) or "no network"
    checks.append(Check(OK, "Wi-Fi receiver", f"Listening on port {port} ({addresses})."))

    if net.get("mdns"):
        checks.append(Check(OK, "Discovery", "The phone can find this laptop automatically (mDNS)."))
    else:
        checks.append(Check(WARN, "Discovery", net.get("mdns_error") or "Not announced (no network?).",
                            "The phone falls back to the last known address."))

    firewall = _firewall_check(port, net.get("last_remote_ok"))
    if firewall:
        checks.append(firewall)
    checks.append(_relay_check(net.get("relay") or {}))
    return checks


def _relay_check(relay: dict) -> Check:
    server = (relay.get("server") or "").removeprefix("https://")
    if not relay.get("enabled"):
        return Check(INFO, "Relay", "Off: codes arrive only when the phone is on the same Wi-Fi.", "otp set relay on")
    if relay.get("connected"):
        return Check(OK, "Relay", f"Connected to {server}: codes also arrive when the phone is elsewhere.")
    return Check(WARN, "Relay", f"Not connected to {server} ({relay.get('error') or 'connecting'}).",
                 "Is the laptop online? It retries by itself.")


def _firewall_check(port: int, last_remote_ok: float | None) -> Check | None:
    if platform.current() == platform.MACOS:
        tool = "/usr/libexec/ApplicationFirewall/socketfilterfw"
        r = subprocess.run([tool, "--getglobalstate"], capture_output=True, text=True) if os.path.exists(tool) else None
        if r is None or "enabled" not in r.stdout.lower():
            return None
        if last_remote_ok:
            from otp_bridge.pair_ui import ago

            return Check(OK, "Firewall", f"On, and a phone got through {ago(last_remote_ok)}.")
        return Check(WARN, "Firewall", "The macOS firewall is on: it may ask to allow incoming connections.",
                     "Click Allow when macOS asks about Python / otp.")
    r = subprocess.run(["systemctl", "is-active", "ufw"], capture_output=True, text=True)
    if r.stdout.strip() != "active":
        return None
    if last_remote_ok:
        from otp_bridge.pair_ui import ago

        return Check(OK, "Firewall", f"On, and a phone got through {ago(last_remote_ok)}.")
    from otp_bridge.netinfo import lan_networks

    network = (lan_networks() or ["192.168.0.0/24"])[0]
    return Check(WARN, "Firewall", "ufw is on and may block the phone (nothing has come through yet).",
                 f"sudo ufw allow from {network} to any port {port} proto tcp comment 'OTP Bridge'")


def _keys_check() -> Check:
    import stat

    from otp_bridge.identity import Identity, StoreError, identity_file

    path = identity_file()
    if not path.exists():
        return Check(INFO, "Keys", "Not created yet: the service creates them when it starts.")
    try:
        identity = Identity.load_or_create()
    except StoreError as exc:
        return Check(BAD, "Keys", str(exc), f"Move it away ({path}), run otp restart, then pair again.")
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        return Check(BAD, "Keys", "The key file can be read by other users.", f"chmod 600 {path}")
    return Check(OK, "Keys", f"This laptop's key is private (id {identity.id[:8]}).")


def _phones_check() -> Check:
    from otp_bridge.identity import DeviceStore, StoreError
    from otp_bridge.pair_ui import ago

    try:
        devices = DeviceStore().list()
    except StoreError as exc:
        return Check(BAD, "Phones", str(exc), "Delete that file and pair your phone again.")
    if not devices:
        return Check(INFO, "Phones", "No phone paired yet.", "otp pair")
    names = ", ".join(f"{d.name} (last code {ago(d.last_seen)})" for d in devices)
    return Check(OK, "Phones", names)


def _clock_check() -> Check | None:
    if platform.current() != platform.LINUX or not shutil.which("timedatectl"):
        return None
    r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], capture_output=True, text=True)
    if r.stdout.strip() == "yes":
        return Check(OK, "Clock", "Synchronised (codes older than 2 minutes are refused, so this matters).")
    return Check(WARN, "Clock", "Not synchronised: codes may be refused as too old.",
                 "Settings → System → Date & Time → Automatic Date & Time")


def _macos_helper_check() -> Check:
    from otp_bridge.desktop import macos_setup as mac

    if mac.helper_ready():
        return Check(OK, "Popup helper", "Built and up to date.")
    if mac.helper_path().exists():
        return Check(WARN, "Popup helper", "Built from an older version.", "Run ./install.sh from the project folder.")
    if mac.swiftc() is None:
        return Check(WARN, "Popup helper", "Not built: codes go to the clipboard, without a popup.",
                     "xcode-select --install, then ./install.sh")
    return Check(WARN, "Popup helper", "Not built yet.", "Run ./install.sh from the project folder.")


def _extension_check() -> Check:
    if platform.current() == platform.MACOS:
        return _macos_helper_check()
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
    checks.append(_keys_check())
    checks.append(_phones_check())
    clock = _clock_check()
    if clock:
        checks.append(clock)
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
