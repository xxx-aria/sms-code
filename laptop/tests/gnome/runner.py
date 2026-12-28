"""Runs inside a private D-Bus session (dbus-run-session) with an isolated HOME.

Starts a headless GNOME Shell with the OTP Bridge extension, exercises it via the
real Python backend, takes screenshots, and writes results.json to OUT_DIR.
Usage: python runner.py OUT_DIR
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from dbus_fast import Message, MessageType
from dbus_fast.aio import MessageBus

from otp_bridge import __version__
from otp_bridge.desktop.base import Appearance, BackendError, Popup
from otp_bridge.desktop.gnome import BUS_NAME, EXTENSION_UUID, GnomeShellBackend, name_has_owner
from otp_bridge.desktop.notify import NotificationBackend

HELPER = dict(destination="test.OtpBridge.Helper", path="/test/Helper", interface="test.OtpBridge.Helper")
OUT = Path(sys.argv[1])
results: dict[str, object] = {}


async def helper(bus: MessageBus, member: str, signature: str = "", body=None):
    reply = await bus.call(Message(member=member, signature=signature, body=body or [], **HELPER))
    if reply.message_type == MessageType.ERROR:
        raise RuntimeError(f"helper {member}: {reply.error_name} {reply.body}")
    return reply.body


async def wait_for_name(bus: MessageBus, name: str, timeout: float = 30) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if await name_has_owner(bus, name):
            return True
        await asyncio.sleep(0.2)
    return False


ALLOC_RE = re.compile(r"alloc=(-?\d+),(-?\d+) (\d+)x(\d+) nat=(\d+)x(\d+)")


def layout_is_sane(tree: str) -> bool:
    """The popup fits on the 1280x800 screen and the digits get their full width."""
    lines = tree.splitlines()
    x, y, w, h, _, _ = map(int, ALLOC_RE.search(lines[0]).groups())
    code_line = next(line for line in lines if ".otpb-code " in line)
    _, _, cw, ch, natw, _ = map(int, ALLOC_RE.search(code_line).groups())
    fits = 0 <= x and x + w <= 1280 and 0 <= y and y + h <= 800
    return fits and ch > 20 and cw >= natw - 1


def popup(code: str, style: str, position: str = "top-right", theme: str = "dark",
          copied: bool = True, duration: int = 15, size: str = "normal", source: str = "Viber") -> Popup:
    return Popup(id=f"{style}-{position}-{theme}-{size}", code=code, source=source, copied=copied,
                 clear_after=45, appearance=Appearance(style, position, size, theme, "primary", duration))


async def main() -> None:
    subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions",
                    str([EXTENSION_UUID, "test-helper@otp-bridge.test"])], check=True)
    subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", "prefer-dark"], check=True)

    log = open(OUT / "gnome-shell.log", "w")
    shell = subprocess.Popen(
        ["gnome-shell", "--headless", "--wayland", "--no-x11", "--virtual-monitor", "1280x800",
         "--wayland-display", "wayland-otp-test"],
        stdout=log, stderr=subprocess.STDOUT,
    )
    bus = await MessageBus().connect()
    try:
        results["extension_loaded"] = await wait_for_name(bus, BUS_NAME)
        results["helper_loaded"] = await wait_for_name(bus, "test.OtpBridge.Helper", 10)
        if not (results["extension_loaded"] and results["helper_loaded"]):
            return
        await asyncio.sleep(1.5)  # let the startup animation finish

        backend = GnomeShellBackend(bus)
        events: list[tuple[str, str]] = []
        backend.set_listeners(lambda i: events.append(("copied", i)), lambda i: events.append(("closed", i)))
        results["version"] = await backend.version()

        # Clipboard
        await backend.copy("482913")
        results["clipboard_after_copy"] = (await helper(bus, "GetClipboard"))[0]
        results["clear_other_code"] = await backend.clear_if("000000")
        results["clipboard_after_wrong_clear"] = (await helper(bus, "GetClipboard"))[0]
        results["clear_our_code"] = await backend.clear_if("482913")
        results["clipboard_after_clear"] = (await helper(bus, "GetClipboard"))[0]

        # Invalid code is refused by the extension itself
        try:
            await backend.show_popup(popup("12", "card"))
            results["invalid_code_refused"] = False
        except BackendError:
            results["invalid_code_refused"] = True

        # Screenshots of every style
        shots = [
            ("card-dark", popup("482913", "card")),
            ("pill-dark", popup("482913", "pill", "top")),
            ("bold-dark", popup("48291374", "bold", "center", copied=False, source="SMS")),
            ("minimal-dark", popup("4829", "minimal", "bottom-right", copied=False)),
            ("card-light", popup("482913", "card", theme="light", source="SMS")),
            ("card-large-light", popup("482913", "card", "bottom-left", theme="light", size="large")),
            ("card-alnum-dark", popup("VSJS76-5", "card", source="Steam")),
        ]
        layouts = []
        sane = {}
        for name, p in shots:
            await backend.show_popup(p)
            await asyncio.sleep(0.6)
            await helper(bus, "Screenshot", "s", [str(OUT / f"{name}.png")])
            tree = (await helper(bus, "DescribePopup"))[0]
            layouts.append(f"== {name}\n{tree}")
            sane[name] = layout_is_sane(tree)
        (OUT / "layouts.txt").write_text("\n".join(layouts))
        results["layout_sane"] = sane
        results["screenshots"] = [name for name, _ in shots]
        results["replaced_popups_closed"] = sum(1 for e in events if e[0] == "closed")

        # A popup closes by itself after its duration and reports it
        events.clear()
        await backend.show_popup(popup("135790", "card", duration=3))
        await asyncio.sleep(4.2)
        results["auto_closed"] = ("closed", "card-top-right-dark-normal") in events

        # Privacy: nothing on the lock screen; shown after unlock
        events.clear()
        try:
            await helper(bus, "Lock")
            await asyncio.sleep(1.5)
            results["locked"] = (await helper(bus, "IsLocked"))[0]
            await backend.show_popup(popup("246802", "card"))
            await asyncio.sleep(0.6)
            await helper(bus, "Screenshot", "s", [str(OUT / "locked.png")])
            await helper(bus, "Unlock")
            await asyncio.sleep(1.5)
            results["unlocked"] = not (await helper(bus, "IsLocked"))[0]
            await helper(bus, "Screenshot", "s", [str(OUT / "after-unlock.png")])
        except RuntimeError as exc:
            results["lock_test_error"] = str(exc)

        # Fallback used before the extension is loaded: a transient desktop notification
        try:
            fallback = NotificationBackend(bus)
            fallback.set_listeners(lambda _i: None, lambda _i: None)
            await fallback.show_popup(popup("482913", "card", source="SMS"))
            await asyncio.sleep(0.8)
            await helper(bus, "Screenshot", "s", [str(OUT / "fallback-notification.png")])
            results["notification_fallback"] = True
        except BackendError as exc:
            results["notification_fallback"] = str(exc)
    finally:
        (OUT / "results.json").write_text(json.dumps(results, indent=2))
        bus.disconnect()
        shell.terminate()
        try:
            shell.wait(timeout=10)
        except subprocess.TimeoutExpired:
            shell.kill()
        log.close()


if __name__ == "__main__":
    asyncio.run(main())
    print(json.dumps(results))
    os._exit(0)
