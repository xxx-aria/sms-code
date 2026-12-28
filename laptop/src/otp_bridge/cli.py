"""The `otp` command."""

from __future__ import annotations

import os
import sys
from typing import Optional

import typer
from rich.table import Table

from otp_bridge import APP_NAME, __version__, actions
from otp_bridge.settings import (
    MODE_HELP,
    MODE_LABELS,
    MODES,
    POSITIONS,
    SPECS,
    STYLES,
    SettingError,
    Settings,
    load_settings,
    reset_settings,
    spec_for,
)
from otp_bridge.ui import console, fail, hint, ok, warn

app = typer.Typer(
    name="otp",
    help=f"{APP_NAME}: one-time codes from your phone, on your laptop.\n\nRun [bold]otp[/] with no arguments for the menu.",
    invoke_without_command=True,
    no_args_is_help=False,
    add_completion=False,
    rich_markup_mode="rich",
    context_settings={"help_option_names": ["-h", "--help"]},
)

EVERYDAY = "Everyday"
LOOK = "Popup look"
SETTINGS = "Settings"
SERVICE = "Service"


def _complete(options: tuple[str, ...]):
    return lambda incomplete: [o for o in options if o.startswith(incomplete)]


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _exit(outcome: actions.Outcome) -> None:
    outcome.show()
    if not outcome.ok:
        raise typer.Exit(1)


@app.callback()
def root(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        if not _interactive():
            console.print(ctx.get_help())
            return
        from otp_bridge import menu

        menu.run()


# ── Everyday ──────────────────────────────────────────────────────────


@app.command(rich_help_panel=EVERYDAY)
def status() -> None:
    """Show whether OTP Bridge is running and how it is set up."""
    from otp_bridge.status import collect, render

    console.print(render(collect()))


@app.command(rich_help_panel=EVERYDAY)
def mode(
    value: Optional[str] = typer.Argument(None, help="copy | popup | both", autocompletion=_complete(MODES)),
) -> None:
    """Choose what happens when a code arrives: [bold]copy[/], [bold]popup[/] or [bold]both[/]."""
    if value is None:
        current = load_settings().mode
        if _interactive():
            from otp_bridge import menu

            value = menu.pick_mode(current)
            if value is None:
                return
        else:
            console.print(f"Mode: [accent]{MODE_LABELS[current]}[/]")
            for m in MODES:
                console.print(f"  [cmd]otp mode {m:<6}[/] [muted]{MODE_HELP[m]}[/]")
            return
    _exit(actions.set_mode(value))


@app.command(rich_help_panel=EVERYDAY)
def pause(
    duration: Optional[str] = typer.Argument(None, help="For how long, e.g. 30m, 2h, 1h30m. Omit to pause until resumed."),
) -> None:
    """Ignore incoming codes for a while (or until [bold]otp resume[/])."""
    _exit(actions.pause(duration))


@app.command(rich_help_panel=EVERYDAY)
def resume() -> None:
    """Stop pausing: codes arrive again."""
    _exit(actions.resume())


@app.command(rich_help_panel=EVERYDAY)
def test(
    code: Optional[str] = typer.Argument(None, help="4–8 digits. A random code if omitted."),
    source: str = typer.Option("Test", "--source", "-s", help="Source name shown in the popup."),
) -> None:
    """Send a made-up code through the current mode to check the popup and clipboard."""
    _exit(actions.send_test(code, source))


# ── Popup look ────────────────────────────────────────────────────────


@app.command(rich_help_panel=LOOK)
def style(
    value: Optional[str] = typer.Argument(None, help=" | ".join(STYLES), autocompletion=_complete(STYLES)),
) -> None:
    """Choose the popup style (with a live preview). Without a value: pick style, position and size."""
    if value is None:
        if not _interactive():
            console.print(f"Style: [accent]{load_settings().style}[/]   Options: {', '.join(STYLES)}")
            return
        from otp_bridge import menu

        menu.appearance_menu()
        return
    _exit(actions.change_setting("style", value))


@app.command(rich_help_panel=LOOK)
def position(
    value: Optional[str] = typer.Argument(None, help=" | ".join(POSITIONS), autocompletion=_complete(POSITIONS)),
) -> None:
    """Choose where the popup appears on the screen."""
    if value is None:
        if not _interactive():
            console.print(f"Position: [accent]{load_settings().position}[/]   Options: {', '.join(POSITIONS)}")
            return
        from otp_bridge import menu

        value = menu.pick_option("position", load_settings().position)
        if value is None:
            return
    _exit(actions.change_setting("position", value))


# ── Settings ──────────────────────────────────────────────────────────


def _settings_table(settings: Settings) -> Table:
    defaults = Settings()
    table = Table(box=None, padding=(0, 2), show_edge=False, header_style="muted")
    table.add_column("Setting", style="bold")
    table.add_column("Value", style="accent")
    table.add_column("Allowed", style="muted")
    table.add_column("Default", style="muted")
    for spec in SPECS:
        table.add_row(spec.key, spec.format(getattr(settings, spec.attr)), spec.allowed,
                      spec.format(getattr(defaults, spec.attr)))
    return table


@app.command(name="set", rich_help_panel=SETTINGS)
def set_(
    key: Optional[str] = typer.Argument(
        None, help="Setting name, or 'defaults' to reset.",
        autocompletion=_complete(tuple(s.key for s in SPECS) + ("defaults",)),
    ),
    value: Optional[str] = typer.Argument(None, help="New value."),
) -> None:
    """Show all settings, or change one: [bold]otp set clear 60[/]."""
    if key is None:
        console.print(_settings_table(load_settings()))
        console.print("\n[muted]Change one with:[/] [cmd]otp set <setting> <value>[/]   e.g. [cmd]otp set clear 60[/]")
        return
    if key == "defaults" and value is None:
        if _interactive():
            import questionary

            if not questionary.confirm("Reset all settings to defaults? (Paired phones are kept.)",
                                       default=False).ask():
                return
        reset_settings()
        ok("Settings reset to defaults.")
        return
    try:
        spec = spec_for(key)
    except SettingError as exc:
        fail(str(exc), "See all settings with: otp set")
        raise typer.Exit(1)
    if value is None:
        current = getattr(load_settings(), spec.attr)
        console.print(f"[bold]{spec.key}[/] = [accent]{spec.format(current)}[/]")
        hint(f"{spec.help}. Allowed: {spec.allowed}")
        return
    _exit(actions.change_setting(spec.key, value))


# ── Service ───────────────────────────────────────────────────────────


def _service():
    from otp_bridge.autostart import manager

    try:
        m = manager()
    except NotImplementedError as exc:
        fail(str(exc))
        raise typer.Exit(1)
    if not m.installed():
        fail("The background service is not installed.", "Run ./install.sh from the project folder.")
        raise typer.Exit(1)
    return m


@app.command(rich_help_panel=SERVICE)
def start() -> None:
    """Start the background service."""
    from otp_bridge.installer import wait_for_daemon

    started, error = _service().start()
    if started and wait_for_daemon():
        ok("Service running.")
    else:
        fail("The service did not start.", error or "See what happened with: otp logs")
        raise typer.Exit(1)


@app.command(rich_help_panel=SERVICE)
def stop() -> None:
    """Stop the background service (codes stop arriving)."""
    stopped, error = _service().stop()
    if stopped:
        warn("Service stopped. Start it again with: otp start")
    else:
        fail("Could not stop the service.", error)
        raise typer.Exit(1)


@app.command(rich_help_panel=SERVICE)
def restart() -> None:
    """Restart the background service."""
    from otp_bridge.installer import wait_for_daemon

    started, error = _service().restart()
    if started and wait_for_daemon():
        ok("Service restarted.")
    else:
        fail("The service did not start.", error or "See what happened with: otp logs")
        raise typer.Exit(1)


@app.command(rich_help_panel=SERVICE)
def autostart(
    state: Optional[str] = typer.Argument(None, help="on | off", autocompletion=_complete(("on", "off"))),
) -> None:
    """Start the service automatically at login: [bold]on[/] or [bold]off[/]."""
    m = _service()
    if state is None:
        console.print(f"Autostart: [accent]{'on' if m.enabled() else 'off'}[/]")
        return
    if state not in ("on", "off"):
        fail(f"'{state}' is not 'on' or 'off'.")
        raise typer.Exit(2)
    done, error = m.set_enabled(state == "on")
    if not done:
        fail("Could not change autostart.", error)
        raise typer.Exit(1)
    ok(f"Autostart {state}.")


@app.command(rich_help_panel=SERVICE)
def logs(
    follow: bool = typer.Option(False, "--follow", "-f", help="Keep showing new lines (Ctrl+C to stop)."),
    lines: int = typer.Option(50, "--lines", "-n", help="How many recent lines."),
) -> None:
    """Show the service log. Codes are never written to it."""
    from otp_bridge.autostart import manager

    try:
        cmd = manager().logs_command(lines, follow)
    except NotImplementedError as exc:
        fail(str(exc))
        raise typer.Exit(1)
    os.execvp(cmd[0], cmd)


@app.command(rich_help_panel=SERVICE)
def doctor() -> None:
    """Check everything and explain how to fix problems."""
    from otp_bridge.doctor import print_report, run_checks

    raise typer.Exit(print_report(run_checks()))


@app.command(rich_help_panel=SERVICE)
def uninstall(
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask for confirmation (keeps settings)."),
    purge: bool = typer.Option(False, "--purge", help="Also delete settings, keys and paired phones."),
) -> None:
    """Remove OTP Bridge from this laptop."""
    from otp_bridge.installer import uninstall as run_uninstall

    raise typer.Exit(run_uninstall(assume_yes=yes, purge=purge))


@app.command(name="help", rich_help_panel=SERVICE)
def help_(ctx: typer.Context) -> None:
    """Show this help."""
    console.print(ctx.parent.get_help() if ctx.parent else "")


@app.command(rich_help_panel=SERVICE)
def version() -> None:
    """Show the version."""
    from otp_bridge.desktop import gnome_setup

    console.print(f"{APP_NAME} [accent]{__version__}[/]")
    ext = gnome_setup.installed_version()
    if ext:
        console.print(f"[muted]GNOME extension {ext}[/]")


# ── Internal ──────────────────────────────────────────────────────────


@app.command(hidden=True)
def daemon() -> None:
    """Run the background service in the foreground (used by systemd)."""
    from otp_bridge.daemon import main as daemon_main

    daemon_main()


@app.command(hidden=True)
def setup() -> None:
    """Install the extension, autostart and completion (used by install.sh)."""
    from otp_bridge.installer import setup as run_setup

    raise typer.Exit(run_setup())


def _enable_tab_completion() -> None:
    # Typer registers its shell support only together with --install-completion,
    # which we hide (completion is installed by `otp setup` instead).
    try:
        from typer._completion_classes import completion_init

        completion_init()
    except ImportError:
        pass


def main() -> None:
    _enable_tab_completion()
    try:
        app(prog_name="otp")
    except KeyboardInterrupt:
        console.print()
        sys.exit(130)
