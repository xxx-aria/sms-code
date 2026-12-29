"""Installing, enabling and inspecting the GNOME Shell extension."""

from __future__ import annotations

import ast
import asyncio
import json
import os
import shutil
import subprocess
from enum import Enum
from importlib import resources
from pathlib import Path

from otp_bridge.desktop.gnome_ids import BUS_NAME, EXTENSION_UUID

EXTENSION_FILES = ("metadata.json", "extension.js", "stylesheet.css")


class ExtState(str, Enum):
    NOT_GNOME = "not-gnome"
    NOT_INSTALLED = "not-installed"
    DISABLED = "disabled"
    NEEDS_RELOGIN = "needs-relogin"  # files present and enabled, but the shell has not loaded them yet
    OUTDATED = "outdated"  # shell runs an older version than the installed files
    RUNNING = "running"


def is_gnome() -> bool:
    return "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")


def install_dir() -> Path:
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return data_home / "gnome-shell" / "extensions" / EXTENSION_UUID


def bundled_version() -> str:
    src = resources.files("otp_bridge.desktop").joinpath("extension", "metadata.json")
    return json.loads(src.read_text(encoding="utf-8"))["version-name"]


def installed_version() -> str | None:
    try:
        return json.loads((install_dir() / "metadata.json").read_text(encoding="utf-8"))["version-name"]
    except (OSError, ValueError, KeyError):
        return None


def install_files() -> bool:
    """Copy the bundled extension into place. Returns True if anything changed."""
    target = install_dir()
    target.mkdir(parents=True, exist_ok=True)
    changed = False
    src_dir = resources.files("otp_bridge.desktop").joinpath("extension")
    for name in EXTENSION_FILES:
        data = src_dir.joinpath(name).read_bytes()
        dest = target / name
        if not dest.exists() or dest.read_bytes() != data:
            dest.write_bytes(data)
            changed = True
    return changed


def remove_files() -> None:
    shutil.rmtree(install_dir(), ignore_errors=True)


def _gsettings_list(key: str) -> list[str]:
    r = subprocess.run(["gsettings", "get", "org.gnome.shell", key], capture_output=True, text=True)
    text = r.stdout.strip().removeprefix("@as ")
    try:
        return list(ast.literal_eval(text)) if text else []
    except (ValueError, SyntaxError):
        return []


def _gsettings_set_list(key: str, values: list[str]) -> None:
    subprocess.run(["gsettings", "set", "org.gnome.shell", key, str(values)], capture_output=True)


def enabled_in_settings() -> bool:
    return EXTENSION_UUID in _gsettings_list("enabled-extensions")


def enable() -> None:
    # Works on a running shell that already knows the extension…
    subprocess.run(["gnome-extensions", "enable", EXTENSION_UUID], capture_output=True)
    # …and this covers a freshly installed one (picked up at next login).
    enabled = _gsettings_list("enabled-extensions")
    if EXTENSION_UUID not in enabled:
        _gsettings_set_list("enabled-extensions", enabled + [EXTENSION_UUID])
    disabled = _gsettings_list("disabled-extensions")
    if EXTENSION_UUID in disabled:
        _gsettings_set_list("disabled-extensions", [u for u in disabled if u != EXTENSION_UUID])


def disable() -> None:
    subprocess.run(["gnome-extensions", "disable", EXTENSION_UUID], capture_output=True)
    enabled = _gsettings_list("enabled-extensions")
    if EXTENSION_UUID in enabled:
        _gsettings_set_list("enabled-extensions", [u for u in enabled if u != EXTENSION_UUID])


async def _running_version() -> str | None:
    from dbus_fast.aio import MessageBus

    from otp_bridge.desktop.gnome import GnomeShellBackend, name_has_owner

    try:
        bus = await MessageBus().connect()
    except Exception:
        return None
    try:
        if not await name_has_owner(bus, BUS_NAME):
            return None
        return await GnomeShellBackend(bus).version()
    finally:
        bus.disconnect()


def running_version() -> str | None:
    return asyncio.run(_running_version())


def state() -> ExtState:
    if not is_gnome():
        return ExtState.NOT_GNOME
    running = running_version()
    if running is not None:
        return ExtState.RUNNING if running == installed_version() else ExtState.OUTDATED
    if installed_version() is None:
        return ExtState.NOT_INSTALLED
    if not enabled_in_settings():
        return ExtState.DISABLED
    return ExtState.NEEDS_RELOGIN
