"""Which operating system OTP Bridge runs on, decided in one place.

Everything that differs between systems lives behind three seams:

| Seam                    | Linux (GNOME)                        | macOS                              |
|-------------------------|--------------------------------------|------------------------------------|
| Popup + clipboard       | desktop/gnome.py (+ extension/),     | desktop/macos.py (+ macos/         |
|                         | desktop/notify.py (fallback)         | OTPPopup.swift helper)             |
| Autostart + logs        | autostart/systemd.py                 | autostart/launchd.py               |
| Setup + doctor checks   | installer.py / doctor.py (branches)  | installer.py / doctor.py           |

The rest (protocol, crypto, pairing, network, relay, CLI, menu) is shared.
"""

from __future__ import annotations

import sys

LINUX = "linux"
MACOS = "macos"


def current() -> str:
    if sys.platform == "darwin":
        return MACOS
    if sys.platform.startswith("linux"):
        return LINUX
    return sys.platform


def supported() -> bool:
    return current() in (LINUX, MACOS)
