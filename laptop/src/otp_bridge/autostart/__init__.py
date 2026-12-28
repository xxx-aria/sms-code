"""Starting the background service automatically at login.

Linux: a systemd user unit. macOS (stage д): a launchd LaunchAgent.
"""

from __future__ import annotations

import sys


def manager():
    if sys.platform == "linux":
        from otp_bridge.autostart import systemd

        return systemd
    raise NotImplementedError("Autostart for this platform comes in stage д (macOS).")
