"""Screens for `otp phone setup | update | check`."""

from __future__ import annotations

import questionary
from rich.panel import Panel

from otp_bridge import phone
from otp_bridge.ui import console, fail, hint, ok, warn

Q = dict(qmark="›")

PREPARE = """[bold]On the phone, once:[/]
 1. Settings → About phone → Software information → tap [bold]Build number[/] 7 times
    (unlocks “Developer options”).
 2. Settings → Security and privacy → [bold]Auto Blocker[/] → turn off for now
    (it blocks installing apps from the laptop).
 3. Settings → Developer options → [bold]Wireless debugging[/] → turn on → allow on this Wi-Fi.
 4. Tap [bold]Pair device with pairing code[/]: the phone shows an address and a 6-digit code.
[muted]The phone and this laptop must be on the same Wi-Fi.[/]"""

AFTER = """[bold]On the phone, in OTP Bridge:[/]
 • Setup → allow [bold]Read incoming SMS[/] and [bold]Work in the background[/].
 • Samsung: App info → Battery → [bold]Unrestricted[/].
 • [bold]Code sources[/] → tick the apps that send you codes (Viber, Messages, Gmail…).
 • Not paired yet? Run [cmd]otp pair[/] here and tap [bold]Pair a laptop[/] in the app.

[bold]When done:[/] turn [bold]Wireless debugging[/] off and [bold]Auto Blocker[/] back on."""


def _ask(question) -> str | None:
    try:
        return question.unsafe_ask()
    except KeyboardInterrupt:
        return None


def _connect_interactively() -> phone.Device | None:
    with console.status("Looking for the phone…"):
        device = phone.connected_device()
    # Paired before? Then it only needs Wireless debugging switched on: wait for it.
    while device is None and phone.paired_before():
        warn("The phone is not visible. Is [bold]Wireless debugging[/] on? (Developer options → Wireless debugging)")
        hint("Samsung turns it off by itself after a while or when the screen locks.")
        choice = _ask(questionary.select(
            "What now?",
            choices=[
                questionary.Choice("I turned it on: look again", "wait"),
                questionary.Choice("Pair again with a code", "pair"),
                questionary.Choice("Cancel", "cancel"),
            ],
            **Q,
        ))
        if choice in (None, "cancel"):
            return None
        if choice == "pair":
            break
        with console.status("Looking for the phone (up to 20 s)…"):
            device = phone.connected_device(20)
    if device:
        ok(f"Phone connected: [bold]{device.model or device.serial}[/]")
        return device

    console.print(Panel(PREPARE, title="[accent]Connect the phone[/]", title_align="left",
                        border_style="cyan", expand=False))
    while True:
        address = _ask(questionary.text("Address shown under the pairing code (e.g. 192.168.0.23:37145):", **Q))
        if address is None:
            return None
        code = _ask(questionary.text("6-digit Wi-Fi pairing code:", **Q))
        if code is None:
            return None
        try:
            with console.status("Pairing with the phone…"):
                phone.pair(address, code)
        except phone.PhoneError as exc:
            fail(str(exc), "The code changes each time; open “Pair device with pairing code” again.")
            continue
        ok("Paired with the phone for debugging.")
        break

    with console.status("Connecting…"):
        device = phone.wait_for_device()
    while device is None:
        console.print("On the phone, the [bold]Wireless debugging[/] screen shows “IP address & Port”.")
        address = _ask(questionary.text("That address (e.g. 192.168.0.23:41235):", **Q))
        if address is None:
            return None
        try:
            phone.connect(address)
        except phone.PhoneError as exc:
            fail(str(exc))
            continue
        device = phone.wait_for_device(5)
    ok(f"Phone connected: [bold]{device.model or device.serial}[/]")
    return device


def _get_apk(rebuild: bool):
    apk = phone.apk_path()
    if apk is None or rebuild:
        console.print("[accent]Building the app[/] [muted](the first time takes a few minutes)…[/]")
        apk = phone.build_apk()
    return apk


def _notification_permissions(device: phone.Device, ask: bool) -> None:
    """Allow hidden codes (adb-only app-op), then (re)enable notification access so Android
    re-checks it. Asks first when notification access is not on yet."""
    phone.allow_hidden_codes(device)
    ok("Android will no longer hide codes in notifications from OTP Bridge.")
    if phone.notification_access_enabled(device):
        phone.enable_notification_access(device)  # off and on: Android re-checks the permission
        ok("Notification access refreshed.")
        return
    if not ask:
        hint("Notification access is off: codes from apps (Viber, Gmail…) are not read. Run otp phone setup.")
        return
    console.print("\nTo read codes from apps like Viber or Gmail, OTP Bridge needs [bold]notification access[/].")
    hint("Only the code and the app name leave the phone. You can turn it off later in the phone settings.")
    if _ask(questionary.confirm("Turn on notification access now?", default=True, **Q)):
        phone.enable_notification_access(device)
        ok("Notification access is on.")
    else:
        hint("Skipped. Codes from apps will not be read; SMS still works.")


def setup() -> int:
    if phone.adb_path() is None:
        fail("adb was not found.", "It is part of the Android SDK: ~/Android/Sdk/platform-tools/adb")
        return 1
    try:
        device = _connect_interactively()
        if device is None:
            warn("Setup cancelled.")
            return 1
        apk = _get_apk(rebuild=False)
        with console.status("Installing OTP Bridge on the phone…"):
            phone.install(device, apk)
        ok("OTP Bridge is installed on the phone.")
        _notification_permissions(device, ask=True)
        phone.launch(device)
    except phone.PhoneError as exc:
        fail(str(exc))
        return 1
    console.print()
    console.print(Panel(AFTER, title="[accent]Next[/]", title_align="left", border_style="cyan", expand=False))
    return 0


def update(rebuild: bool) -> int:
    try:
        with console.status("Looking for the phone…"):
            device = phone.connected_device()
        if device is None:
            fail("No phone is connected.", "Turn on Wireless debugging on the phone, then run otp phone setup.")
            return 1
        apk = _get_apk(rebuild)
        with console.status("Installing the new version…"):
            phone.install(device, apk)
        ok(f"Updated OTP Bridge on {device.model or device.serial}. Pairings are kept.")
        _notification_permissions(device, ask=False)
        hint("Turn Wireless debugging off again when you are done.")
        return 0
    except phone.PhoneError as exc:
        fail(str(exc))
        return 1


def check() -> int:
    try:
        with console.status("Looking for the phone…"):
            device = phone.connected_device()
        if device is None:
            fail("No phone is connected.", "Turn on Wireless debugging on the phone, then run otp phone setup.")
            return 1
        with console.status("Asking the phone…"):
            s = phone.status(device)
    except phone.PhoneError as exc:
        fail(str(exc))
        return 1

    console.print(f"[bold]{device.model or device.serial}[/]  [muted]Android {s.android}[/]\n")
    problems = 0

    def line(good: bool, text: str, fix: str = "") -> None:
        nonlocal problems
        if good:
            ok(text)
        else:
            problems += 1
            warn(text)
            if fix:
                hint(fix)

    line(s.installed_version is not None, f"App installed (version {s.installed_version})"
         if s.installed_version else "App not installed", "otp phone setup")
    if s.installed_version:
        line(s.sms_granted, "Can read incoming SMS", "In the app: Setup → Read incoming SMS → Allow")
        line(s.battery_exempt, "Allowed to work in the background",
             "In the app: Setup → Work in the background → Allow")
        line(s.notification_access, "Can read notifications (for Viber, Gmail…)", "otp phone setup")
        line(s.hidden_codes, "Android shows it the codes it hides in notifications", "otp phone setup")
        line(s.notifications_granted, "Can report delivery problems (optional)",
             "In the app: Setup → Tell me about delivery problems → Allow")
    console.print()
    if problems:
        console.print(f"[warn]{problems} thing(s) to fix on the phone.[/]")
    else:
        console.print("[ok]The phone is ready.[/]")
    return 0
