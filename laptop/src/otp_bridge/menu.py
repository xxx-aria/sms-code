"""The interactive menu shown by `otp` with no arguments."""

from __future__ import annotations

import subprocess

import questionary
from questionary import Choice, Separator, Style

from otp_bridge import actions
from otp_bridge.settings import (
    MODE_HELP,
    MODE_LABELS,
    MODES,
    SPECS,
    SettingError,
    load_pause,
    load_settings,
    spec_for,
)
from otp_bridge.status import collect, render
from otp_bridge.ui import console

Q_STYLE = Style(
    [
        ("qmark", "fg:ansicyan bold"),
        ("question", "bold"),
        ("pointer", "fg:ansicyan bold"),
        ("highlighted", "fg:ansicyan bold"),
        ("selected", "fg:ansicyan"),
        ("answer", "fg:ansicyan bold"),
        ("instruction", "fg:ansibrightblack"),
        ("text", ""),
        ("muted", "fg:ansibrightblack"),
        ("disabled", "fg:ansibrightblack italic"),
    ]
)
HINT = "(↑↓ to move, Enter to choose, Ctrl+C to go back)"


def _ask(question: questionary.Question):
    """Ask, treating Ctrl+C as "go back" without questionary's "Cancelled by user" line."""
    try:
        return question.unsafe_ask()
    except KeyboardInterrupt:
        return None


def _select(message: str, choices: list, default=None):
    return _ask(questionary.select(
        message, choices=choices, default=default, style=Q_STYLE, qmark="›",
        pointer="❯", instruction=HINT,
    ))


def _title(main: str, extra: str = "", width: int = 18) -> list[tuple[str, str]]:
    if not extra:
        return [("class:text", main)]
    return [("class:text", main.ljust(width)), ("class:muted", extra)]


# ── Pickers (also used by the command line) ───────────────────────────


def pick_mode(current: str) -> str | None:
    choices = [
        Choice(title=_title(f"{MODE_LABELS[m]:<14}", MODE_HELP[m] + ("  ← current" if m == current else "")),
               value=m)
        for m in MODES
    ]
    return _select("What should happen when a code arrives?", choices, default=current)


def pick_option(key: str, current: str) -> str | None:
    spec = spec_for(key)
    options = [o.strip() for o in spec.allowed.split("|")]
    choices = [Choice(title=_title(o, "← current" if o == current else ""), value=o) for o in options]
    return _select(f"{spec.help}:", choices, default=current if current in options else None)


def _edit_value(key: str) -> actions.Outcome | None:
    spec = spec_for(key)
    current = getattr(load_settings(), spec.attr)
    if "|" in spec.allowed:
        value = pick_option(key, spec.format(current))
    else:
        def validate(text: str) -> bool | str:
            try:
                spec.parse(text)
                return True
            except SettingError as exc:
                return str(exc)

        value = _ask(questionary.text(
            f"{spec.help} ({spec.allowed}):", default=str(current), validate=validate,
            style=Q_STYLE, qmark="›",
        ))
    if value is None:
        return None
    return actions.change_setting(key, value)


# ── Sub-menus ─────────────────────────────────────────────────────────


def appearance_menu() -> None:
    last: actions.Outcome | None = None
    while True:
        s = load_settings()
        if last:
            last.show()
            last = None
        choice = _select("Popup look", [
            Choice(_title("Style", s.style), "style"),
            Choice(_title("Position", s.position), "position"),
            Choice(_title("Size", s.size), "size"),
            Choice(_title("Theme", s.theme), "theme"),
            Choice(_title("Popup time", f"{s.popup_time} s"), "popup-time"),
            Choice(_title("Screen", s.monitor), "monitor"),
            Separator(" "),
            Choice(_title("Show preview"), "preview"),
            Choice(_title("Back"), "back"),
        ])
        if choice in (None, "back"):
            return
        if choice == "preview":
            last = actions.show_preview()
        else:
            last = _edit_value(choice)


def _pause_menu() -> actions.Outcome | None:
    if load_pause().active():
        return actions.resume()
    choice = _select("Pause for how long?", [
        Choice("15 minutes", "15m"),
        Choice("30 minutes", "30m"),
        Choice("1 hour", "1h"),
        Choice("2 hours", "2h"),
        Choice("Until I resume", "forever"),
    ])
    if choice is None:
        return None
    return actions.pause(None if choice == "forever" else choice)


def _settings_menu() -> actions.Outcome | None:
    s = load_settings()
    choices = [Choice(_title(f"{spec.key:<11}", spec.format(getattr(s, spec.attr))), spec.key) for spec in SPECS]
    choices += [Separator(" "), Choice("Reset to defaults", "defaults"), Choice("Back", "back")]
    choice = _select("Which setting?", choices)
    if choice in (None, "back"):
        return None
    if choice == "defaults":
        if _ask(questionary.confirm("Reset all settings to defaults?", default=False, style=Q_STYLE)):
            from otp_bridge.settings import reset_settings

            reset_settings()
            return actions.Outcome(True, "Settings reset to defaults.")
        return None
    return _edit_value(choice)


def _service_menu() -> actions.Outcome | None:
    from otp_bridge.autostart import manager
    from otp_bridge.installer import wait_for_daemon

    try:
        m = manager()
    except NotImplementedError as exc:
        return actions.Outcome(False, str(exc))
    if not m.installed():
        return actions.Outcome(False, "The background service is not installed.", "Run ./install.sh")
    autostart_on = m.enabled()
    choice = _select("Background service", [
        Choice("Restart", "restart"),
        Choice("Start", "start"),
        Choice("Stop", "stop"),
        Choice(_title("Autostart at login", "on" if autostart_on else "off"), "autostart"),
        Choice("Show recent log", "logs"),
        Choice("Back", "back"),
    ])
    if choice in (None, "back"):
        return None
    if choice == "autostart":
        done, error = m.set_enabled(not autostart_on)
        return actions.Outcome(done, f"Autostart {'off' if autostart_on else 'on'}." if done else error)
    if choice == "logs":
        subprocess.run(m.logs_command(30, False))
        _ask(questionary.press_any_key_to_continue(style=Q_STYLE))
        return None
    done, error = getattr(m, choice)()
    if choice == "stop":
        return actions.Outcome(done, "Service stopped." if done else error, warn=True)
    if done and wait_for_daemon():
        return actions.Outcome(True, "Service running.")
    return actions.Outcome(False, "The service did not start.", error or "See the log for details.")


def _doctor() -> None:
    from otp_bridge.doctor import print_report, run_checks

    with console.status("Checking…"):
        checks = run_checks()
    print_report(checks)
    console.print()
    _ask(questionary.press_any_key_to_continue(style=Q_STYLE))


def _pair() -> None:
    from otp_bridge.pair_ui import pair

    console.clear()
    pair()
    _ask(questionary.press_any_key_to_continue(style=Q_STYLE))


def _phones_menu() -> actions.Outcome | None:
    from otp_bridge.identity import DeviceStore
    from otp_bridge.pair_ui import ago, devices_table, load_devices

    devices = load_devices()
    if not devices:
        return actions.Outcome(True, "No phone is paired yet. Choose “Pair a phone”.", warn=True)
    console.print(devices_table(devices))
    console.print()
    choices = [Choice(_title(f"Remove {d.name}", ago(d.last_seen)), d.id) for d in devices]
    choice = _select("Phones", choices + [Choice("Back", "back")])
    if choice in (None, "back"):
        return None
    device = next(d for d in devices if d.id == choice)
    if not _ask(questionary.confirm(f"Remove {device.name}? Its codes will be refused.", default=False,
                                    style=Q_STYLE)):
        return None
    DeviceStore().remove(device.id)
    return actions.Outcome(True, f"{device.name} was removed.", "Pair it again any time with “Pair a phone”.")


# ── Main loop ─────────────────────────────────────────────────────────


def run() -> None:
    last: actions.Outcome | None = None
    while True:
        console.clear()
        snap = collect()
        console.print(render(snap))
        if last:
            last.show()
        console.print()
        last = None

        paused = snap.pause.active()
        choice = _select("What would you like to do?", [
            Choice(_title("Switch mode", MODE_LABELS[snap.settings.mode]), "mode"),
            Choice(_title("Popup look", f"{snap.settings.style} · {snap.settings.position}"), "look"),
            Choice(_title("Send a test code"), "test"),
            Choice(_title("Resume" if paused else "Pause"), "pause"),
            Choice(_title("Pair a phone"), "pair"),
            Choice(_title("Phones", "paired devices"), "phones"),
            Choice(_title("Settings"), "settings"),
            Choice(_title("Service"), "service"),
            Choice(_title("Doctor", "check everything"), "doctor"),
            Separator(" "),
            Choice(_title("Quit"), "quit"),
        ])

        if choice in (None, "quit"):
            return
        if choice == "mode":
            value = pick_mode(snap.settings.mode)
            last = actions.set_mode(value) if value else None
        elif choice == "look":
            appearance_menu()
        elif choice == "test":
            last = actions.send_test()
        elif choice == "pause":
            last = _pause_menu()
        elif choice == "settings":
            last = _settings_menu()
        elif choice == "service":
            last = _service_menu()
        elif choice == "doctor":
            _doctor()
        elif choice == "pair":
            _pair()
        elif choice == "phones":
            last = _phones_menu()
