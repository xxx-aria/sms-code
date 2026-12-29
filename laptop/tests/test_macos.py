"""macOS support, tested on Linux with pretend macOS tools (pbcopy/pbpaste, launchctl,
swiftc and the OTPPopup helper). The real AppKit helper can only be built on a Mac."""

from __future__ import annotations

import asyncio
import plistlib
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from otp_bridge import platform
from otp_bridge.autostart import launchd, manager
from otp_bridge.core import Bridge, Result
from otp_bridge.desktop import DesktopSelector, macos_setup
from otp_bridge.desktop.base import Appearance, BackendError, Popup
from otp_bridge.desktop.macos import MacHelperBackend, MacPasteboardBackend
from otp_bridge.settings import PauseState, Settings

HERE = Path(__file__).parent


@pytest.fixture
def macos(monkeypatch):
    monkeypatch.setattr(platform, "current", lambda: platform.MACOS)


def script(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


# ── Platform selection ────────────────────────────────────────────────


def test_platform_names(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert platform.current() == platform.MACOS and platform.supported()
    monkeypatch.setattr(sys, "platform", "linux")
    assert platform.current() == platform.LINUX
    monkeypatch.setattr(sys, "platform", "win32")
    assert not platform.supported()


def test_autostart_picks_launchd_on_macos(macos):
    assert manager() is launchd


async def test_desktop_backend_on_macos(macos):
    selector = DesktopSelector()
    assert isinstance(await selector.get(), MacPasteboardBackend)  # helper not built
    macos_setup.helper_path().parent.mkdir(parents=True, exist_ok=True)
    macos_setup.helper_path().write_text("binary")
    assert isinstance(await selector.get(), MacHelperBackend)
    assert await selector.gnome_extension_version() is None


def test_modules_load_without_dbus():
    """On macOS dbus-fast is not installed: setup, doctor, CLI and the service must still load."""
    code = (
        "import sys, importlib.abc\n"
        "class Block(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path, target=None):\n"
        "        if name.split('.')[0] == 'dbus_fast': raise ImportError('no dbus_fast on macOS')\n"
        "sys.meta_path.insert(0, Block())\n"
        "import otp_bridge.cli, otp_bridge.installer, otp_bridge.doctor, otp_bridge.daemon, "
        "otp_bridge.desktop.gnome_setup, otp_bridge.desktop.macos\n"
        "print('ok')\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.stdout.strip() == "ok", result.stderr


# ── Clipboard without the helper (pbcopy/pbpaste) ─────────────────────


async def test_pasteboard_backend(tmp_path, monkeypatch):
    clip = tmp_path / "clipboard"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script(bin_dir / "pbcopy", f'cat > "{clip}"\n')
    script(bin_dir / "pbpaste", f'cat "{clip}" 2>/dev/null\n')
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")

    backend = MacPasteboardBackend()
    assert await backend.available()
    await backend.copy("482913")
    assert clip.read_text() == "482913"
    clip.write_text("something else")
    assert await backend.clear_if("482913") is False and clip.read_text() == "something else"
    await backend.copy("482913")
    assert await backend.clear_if("482913") is True and clip.read_text() == ""
    with pytest.raises(BackendError, match="helper"):
        await backend.show_popup(Popup("1", "482913", "SMS", True, 45, Appearance()))


# ── The helper protocol ───────────────────────────────────────────────


@pytest.fixture
def fake_helper(tmp_path) -> Path:
    return script(tmp_path / "OTPPopup", f'exec "{sys.executable}" "{HERE / "fake_mac_helper.py"}"\n')


async def test_helper_backend_protocol(fake_helper):
    backend = MacHelperBackend(fake_helper)
    events = []
    backend.set_listeners(lambda i: events.append(("copied", i)), lambda i: events.append(("closed", i)))
    assert await backend.version() == "1"
    await backend.copy("X7K9P2")
    assert await backend._request({"cmd": "dump"}) == "X7K9P2"
    assert await backend.clear_if("000000") is False
    assert await backend.clear_if("X7K9P2") is True
    assert await backend._request({"cmd": "dump"}) == ""
    await backend.show_popup(Popup("p1", "482913", "SMS", False, 45, Appearance()))
    await asyncio.sleep(0.3)
    assert events == [("copied", "p1"), ("closed", "p1")]
    await backend.close()


async def test_bridge_with_helper_clears_after_copy(fake_helper):
    backend = MacHelperBackend(fake_helper)

    async def provider():
        return backend

    s = Settings(mode="popup", clear_after=0.2)
    bridge = Bridge(provider, settings_loader=lambda: s, pause_loader=lambda: PauseState())
    assert await bridge.deliver("482913", "SMS") is Result.SHOWN
    await asyncio.sleep(0.1)
    assert await backend._request({"cmd": "dump"}) == "482913"  # "clicked" Copy
    await asyncio.sleep(0.4)
    assert await backend._request({"cmd": "dump"}) == ""  # cleared because it was still ours
    await backend.close()


async def test_helper_missing_is_a_clear_error(tmp_path):
    backend = MacHelperBackend(tmp_path / "nope")
    with pytest.raises(BackendError, match="cannot start"):
        await backend.copy("1234")


# ── launchd ───────────────────────────────────────────────────────────


def test_launch_agent_plist(monkeypatch):
    monkeypatch.setattr(launchd.shutil, "which", lambda _: "/Users/me/.local/bin/otp")
    data = plistlib.loads(launchd.plist_content())
    assert data["Label"] == launchd.LABEL
    assert data["ProgramArguments"] == ["/Users/me/.local/bin/otp", "daemon"]
    assert data["RunAtLoad"] is True and data["KeepAlive"] == {"SuccessfulExit": False}
    assert data["StandardOutPath"].endswith("Library/Logs/otp-bridge.log")


def test_launchctl_commands(monkeypatch, tmp_path):
    monkeypatch.setattr(launchd.Path, "home", lambda: tmp_path)
    calls: list[tuple[str, ...]] = []
    loaded = {"value": False}

    def fake(*args):
        calls.append(args)
        rc = 0 if (args[0] != "print" or loaded["value"]) else 113
        out = "state = running" if args[0] == "print" and loaded["value"] else ""
        if args[0] == "bootstrap":
            loaded["value"] = True
        return subprocess.CompletedProcess(args, rc, out, "")

    monkeypatch.setattr(launchd, "_launchctl", fake)
    launchd.install()
    assert launchd.installed() and launchd.plist_path().is_relative_to(tmp_path)
    assert launchd.start() == (True, "")
    assert [c[0] for c in calls if c[0] != "print"] == ["bootstrap", "kickstart"]
    assert launchd.active()
    calls.clear()
    launchd.restart()
    assert ("kickstart", "-k", launchd._target()) in calls
    assert launchd.logs_command(20, True)[:4] == ["tail", "-n", "20", "-F"]
    launchd.uninstall()
    assert not launchd.installed()


# ── Building the helper ───────────────────────────────────────────────


def test_build_helper_with_swiftc(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # Pretend swiftc: writes the -o target.
    script(bin_dir / "swiftc", 'while [ "$1" != "-o" ]; do shift; done; echo binary > "$2"\n')
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    assert not macos_setup.helper_ready()
    macos_setup.build()
    assert macos_setup.helper_ready()
    assert stat.S_IMODE(macos_setup.helper_path().stat().st_mode) == 0o700
    monkeypatch.setattr(macos_setup, "source_text", lambda: "// changed")
    assert not macos_setup.helper_ready()  # rebuilt when the source changes
    macos_setup.remove()
    assert not macos_setup.helper_path().exists()


def test_build_without_swiftc(monkeypatch):
    monkeypatch.setattr(macos_setup, "swiftc", lambda: None)
    with pytest.raises(RuntimeError, match="xcode-select"):
        macos_setup.build()


def test_swift_source_matches_the_protocol():
    src = macos_setup.source_text()
    for word in ('"show"', '"set_clipboard"', '"clear_if"', '"ping"', '"copied"', '"closed"', '"reply"',
                 "org.nspasteboard.ConcealedType", ".currentHostOnly", "CGSSessionScreenIsLocked",
                 "setActivationPolicy(.accessory)"):
        assert word in src, word
    assert "print(" not in src and "NSLog(" not in src  # never logs codes
