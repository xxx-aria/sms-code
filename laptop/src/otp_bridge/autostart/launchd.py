"""macOS: a launchd LaunchAgent starts the service at login and restarts it if it crashes.

Not testable on the Linux laptop beyond the plist and the commands it runs; see
docs/macos.md for the first run on a Mac.
"""

from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

LABEL = "io.github.xxx-aria.otp-bridge"


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def log_path() -> Path:
    # Only service messages: codes are never logged.
    return Path.home() / "Library" / "Logs" / "otp-bridge.log"


def program() -> list[str]:
    exe = shutil.which("otp")
    return [exe, "daemon"] if exe else [sys.executable, "-m", "otp_bridge", "daemon"]


def plist_content() -> bytes:
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": program(),
        "RunAtLoad": True,
        # Restart after a crash, but not after a clean stop (otp stop).
        "KeepAlive": {"SuccessfulExit": False},
        "ProcessType": "Interactive",
        "StandardOutPath": str(log_path()),
        "StandardErrorPath": str(log_path()),
        "EnvironmentVariables": {"PATH": "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
    })


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _target() -> str:
    return f"{_domain()}/{LABEL}"


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _loaded() -> bool:
    return _launchctl("print", _target()).returncode == 0


def installed() -> bool:
    return plist_path().exists()


def install() -> None:
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    log_path().parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plist_content())
    if _loaded():  # pick up a changed plist
        _launchctl("bootout", _target())


def uninstall() -> None:
    _launchctl("bootout", _target())
    plist_path().unlink(missing_ok=True)


def enabled() -> bool:
    out = _launchctl("print-disabled", _domain()).stdout
    return installed() and f'"{LABEL}" => disabled' not in out and f'"{LABEL}" => true' not in out


def active() -> bool:
    r = _launchctl("print", _target())
    return r.returncode == 0 and "state = running" in r.stdout


def set_enabled(on: bool) -> tuple[bool, str]:
    r = _launchctl("enable" if on else "disable", _target())
    return r.returncode == 0, r.stderr.strip()


def start() -> tuple[bool, str]:
    if not _loaded():
        r = _launchctl("bootstrap", _domain(), str(plist_path()))
        if r.returncode != 0:
            return False, r.stderr.strip()
    r = _launchctl("kickstart", _target())
    return r.returncode == 0, r.stderr.strip()


def stop() -> tuple[bool, str]:
    r = _launchctl("kill", "SIGTERM", _target())
    return r.returncode == 0, r.stderr.strip()


def restart() -> tuple[bool, str]:
    if not _loaded():
        return start()
    r = _launchctl("kickstart", "-k", _target())
    return r.returncode == 0, r.stderr.strip()


def logs_command(lines: int, follow: bool) -> list[str]:
    return ["tail", "-n", str(lines)] + (["-F"] if follow else []) + [str(log_path())]
