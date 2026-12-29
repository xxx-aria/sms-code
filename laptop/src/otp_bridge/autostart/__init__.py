"""Starting the background service automatically at login.

Linux: a systemd user unit (systemd.py). macOS: a launchd LaunchAgent (launchd.py).
"""

from __future__ import annotations

from otp_bridge import platform


def manager():
    if platform.current() == platform.LINUX:
        from otp_bridge.autostart import systemd

        return systemd
    if platform.current() == platform.MACOS:
        from otp_bridge.autostart import launchd

        return launchd
    raise NotImplementedError(f"Autostart is not supported on {platform.current()}.")
