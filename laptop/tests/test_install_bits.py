"""Systemd unit, GNOME extension files and their consistency with the Python side."""

from __future__ import annotations

import json
import re
from importlib import resources

from otp_bridge import completion
from otp_bridge.autostart import systemd
from otp_bridge.desktop import gnome, gnome_setup


def _extension_source() -> str:
    return resources.files("otp_bridge.desktop").joinpath("extension", "extension.js").read_text()


def test_unit_starts_with_the_session(monkeypatch):
    monkeypatch.setattr(systemd.shutil, "which", lambda _: "/home/u/.local/bin/otp")
    unit = systemd.unit_content()
    assert "ExecStart=/home/u/.local/bin/otp daemon" in unit
    assert "WantedBy=graphical-session.target" in unit
    assert "Restart=on-failure" in unit


def test_unit_path_is_in_user_config(isolated_dirs):
    assert systemd.unit_path().is_relative_to(isolated_dirs)


def test_extension_versions_match():
    meta = json.loads(resources.files("otp_bridge.desktop").joinpath("extension", "metadata.json").read_text())
    assert meta["version-name"] == gnome.EXTENSION_VERSION
    assert meta["uuid"] == gnome.EXTENSION_UUID
    assert f"const VERSION = '{gnome.EXTENSION_VERSION}';" in _extension_source()
    assert "50" in meta["shell-version"]


def test_extension_dbus_names_match_the_python_side():
    js = _extension_source()
    assert f"const BUS_NAME = '{gnome.BUS_NAME}';" in js
    assert f"const OBJECT_PATH = '{gnome.OBJECT_PATH}';" in js
    assert f'<interface name="{gnome.INTERFACE}">' in js


def test_stylesheet_has_no_negative_margins():
    # St (GNOME Shell's toolkit) breaks layouts with negative margins.
    css = resources.files("otp_bridge.desktop").joinpath("extension", "stylesheet.css").read_text()
    assert not re.search(r"margin[^;{}]*-\d", css)


def test_extension_has_no_logging_of_codes():
    js = _extension_source()
    assert not re.search(r"\b(log|console\.\w+|print)\s*\(", js)


def test_install_extension_files(isolated_dirs):
    assert gnome_setup.install_files() is True
    for name in gnome_setup.EXTENSION_FILES:
        assert (gnome_setup.install_dir() / name).exists()
    assert gnome_setup.install_files() is False  # nothing changed the second time
    assert gnome_setup.installed_version() == gnome_setup.bundled_version() == gnome.EXTENSION_VERSION
    gnome_setup.remove_files()
    assert gnome_setup.installed_version() is None


def test_completion_file(isolated_dirs):
    assert completion.install()
    text = completion.bash_completion_file().read_text()
    assert "_OTP_COMPLETE" in text and "complete" in text
    completion.uninstall()
    assert not completion.bash_completion_file().exists()
