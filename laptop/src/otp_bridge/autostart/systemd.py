"""systemd user service: starts with the graphical session, restarts on failure."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

UNIT_NAME = "otp-bridge.service"


def unit_path() -> Path:
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_home / "systemd" / "user" / UNIT_NAME


def exec_start() -> str:
    exe = shutil.which("otp")
    if exe:
        return f"{exe} daemon"
    return f"{sys.executable} -m otp_bridge daemon"


def unit_content() -> str:
    return f"""\
[Unit]
Description=OTP Bridge: one-time codes from your phone
Documentation=https://github.com/xxx-aria/sms-code
PartOf=graphical-session.target
After=graphical-session.target

[Service]
Type=simple
ExecStart={exec_start()}
Restart=on-failure
RestartSec=3
NoNewPrivileges=yes

[Install]
WantedBy=graphical-session.target
"""


def _systemctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)


def installed() -> bool:
    return unit_path().exists()


def install() -> None:
    path = unit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(unit_content(), encoding="utf-8")
    _systemctl("daemon-reload")


def uninstall() -> None:
    _systemctl("disable", "--now", UNIT_NAME)
    unit_path().unlink(missing_ok=True)
    _systemctl("daemon-reload")


def enabled() -> bool:
    return _systemctl("is-enabled", UNIT_NAME).stdout.strip() == "enabled"


def active() -> bool:
    return _systemctl("is-active", UNIT_NAME).stdout.strip() == "active"


def set_enabled(on: bool) -> tuple[bool, str]:
    r = _systemctl("enable" if on else "disable", UNIT_NAME)
    return r.returncode == 0, r.stderr.strip()


def start() -> tuple[bool, str]:
    r = _systemctl("start", UNIT_NAME)
    return r.returncode == 0, r.stderr.strip()


def stop() -> tuple[bool, str]:
    r = _systemctl("stop", UNIT_NAME)
    return r.returncode == 0, r.stderr.strip()


def restart() -> tuple[bool, str]:
    r = _systemctl("restart", UNIT_NAME)
    return r.returncode == 0, r.stderr.strip()


def logs_command(lines: int, follow: bool) -> list[str]:
    cmd = ["journalctl", "--user", "-u", UNIT_NAME, "-n", str(lines), "--no-pager", "-o", "short"]
    if follow:
        cmd.append("-f")
    return cmd
