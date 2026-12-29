"""`otp setup` (run by install.sh) and `otp uninstall`."""

from __future__ import annotations

import shutil
import subprocess
import time

from otp_bridge import completion, ipc, paths, platform
from otp_bridge.settings import save_settings, load_settings
from otp_bridge.ui import console, fail, hint, ok, warn


def wait_for_daemon(seconds: float = 5) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ipc.is_running():
            return True
        time.sleep(0.2)
    return False


def setup() -> int:
    from otp_bridge.autostart import manager
    from otp_bridge.desktop import gnome_setup as g

    console.print("\n[accent]Setting up OTP Bridge[/]\n")

    if not paths.settings_file().exists():
        save_settings(load_settings())
        ok(f"Settings created  [muted]{paths.settings_file()}[/]")
    else:
        ok("Settings kept")

    if platform.current() == platform.MACOS:
        _setup_macos_helper()
    elif g.is_gnome():
        changed = g.install_files()
        g.enable()
        ok("GNOME extension " + ("installed" if changed else "up to date"))
    else:
        warn("Not a GNOME desktop: popups will use standard notifications")

    if platform.current() == platform.LINUX and completion.install():
        ok("Tab completion installed  [muted](new terminals)[/]")

    m = manager()
    m.install()
    m.set_enabled(True)
    started, error = m.restart()
    if started and wait_for_daemon():
        ok("Background service running, starts automatically at login")
    else:
        fail("The background service did not start.", error or "See: otp logs")
        return 1

    if platform.current() == platform.LINUX and g.is_gnome():
        state = g.state()
        if state is g.ExtState.RUNNING:
            ok("Popup ready")
        elif state in (g.ExtState.NEEDS_RELOGIN, g.ExtState.OUTDATED):
            console.print()
            warn("[bold]One more step:[/] log out and log back in once.")
            hint("GNOME loads extensions at login. Until then codes appear as plain notifications.")
    console.print("\nTry it:  [cmd]otp test[/]      Menu:  [cmd]otp[/]\n")
    return 0


def _setup_macos_helper() -> None:
    from otp_bridge.desktop import macos_setup as mac

    if mac.helper_ready():
        ok("Popup helper up to date")
        return
    if mac.swiftc() is None:
        warn("Popup helper not built: install the Xcode Command Line Tools, then run ./install.sh again.")
        hint("xcode-select --install   (until then codes go to the clipboard, without a popup)")
        return
    try:
        with console.status("Building the popup helper (once)…"):
            mac.build()
        ok("Popup helper built")
    except RuntimeError as exc:
        fail("The popup helper could not be built.", str(exc).splitlines()[0])
        hint("Codes still go to the clipboard. See docs/macos.md.")


def uninstall(assume_yes: bool = False, purge: bool = False) -> int:
    import questionary

    from otp_bridge.autostart import manager
    from otp_bridge.desktop import gnome_setup as g

    if not assume_yes and not questionary.confirm("Remove OTP Bridge from this laptop?", default=False).ask():
        console.print("Nothing changed.")
        return 0

    try:
        manager().uninstall()
        ok("Background service removed")
    except NotImplementedError:
        pass

    if platform.current() == platform.MACOS:
        from otp_bridge.desktop import macos_setup

        macos_setup.remove()
    elif g.install_dir().exists():
        g.disable()
        g.remove_files()
        ok("GNOME extension removed  [muted](fully unloaded after next login)[/]")

    completion.uninstall()

    remove_data = purge or (not assume_yes and questionary.confirm(
        "Also delete your settings (and, from stage b on, keys and paired phones)?", default=False
    ).ask())
    if remove_data:
        for d in (paths.config_dir(), paths.state_dir(), paths.data_dir()):
            shutil.rmtree(d, ignore_errors=True)
        ok("Settings deleted")
    else:
        hint(f"Settings kept in {paths.config_dir()}")

    if shutil.which("uv"):
        subprocess.run(["uv", "tool", "uninstall", "otp-bridge"], capture_output=True)
        ok("The otp command was removed")
    else:
        hint("Remove the command with: uv tool uninstall otp-bridge")
    console.print("\n[accent]OTP Bridge has been removed.[/] Your phone app is not affected.\n")
    return 0
