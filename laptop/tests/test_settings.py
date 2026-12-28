from __future__ import annotations

import logging
import time

import pytest

from otp_bridge import paths
from otp_bridge.settings import (
    PauseState,
    SettingError,
    Settings,
    human_duration,
    load_pause,
    load_settings,
    parse_duration,
    save_pause,
    save_settings,
    spec_for,
    update_setting,
)


def test_defaults_match_the_agreed_plan():
    s = Settings()
    assert s.mode == "both"
    assert s.clear_after == 45
    assert s.style == "card"


def test_missing_file_gives_defaults():
    assert load_settings() == Settings()


def test_round_trip():
    s = Settings(mode="popup", clear_after=90, style="bold", relay=False, name="ThinkPad")
    save_settings(s)
    assert load_settings() == s


def test_files_live_outside_the_project(isolated_dirs):
    save_settings(Settings())
    assert paths.settings_file().is_relative_to(isolated_dirs)


def test_invalid_values_fall_back_to_defaults(caplog):
    paths.settings_file().parent.mkdir(parents=True, exist_ok=True)
    paths.settings_file().write_text('mode = "loud"\nclear_after = 3\nstyle = "pill"\nunknown = 1\n')
    with caplog.at_level(logging.WARNING):
        s = load_settings()
    assert s.mode == "both" and s.clear_after == 45
    assert s.style == "pill"
    assert len(caplog.records) == 2


def test_broken_file_gives_defaults():
    paths.settings_file().parent.mkdir(parents=True, exist_ok=True)
    paths.settings_file().write_text("this is = not [toml")
    assert load_settings() == Settings()


@pytest.mark.parametrize(
    "key,value,attr,expected",
    [
        ("mode", "COPY", "mode", "copy"),
        ("clear", "60", "clear_after", 60),
        ("clear", "60s", "clear_after", 60),
        ("popup-time", "10", "popup_time", 10),
        ("position", "bottom-left", "position", "bottom-left"),
        ("relay", "off", "relay", False),
        ("name", "  Work   laptop ", "name", "Work laptop"),
        ("port", "50000", "port", 50000),
    ],
)
def test_update_setting(key, value, attr, expected):
    update_setting(key, value)
    assert getattr(load_settings(), attr) == expected


@pytest.mark.parametrize(
    "key,value",
    [("clear", "5"), ("clear", "abc"), ("mode", "loud"), ("position", "left"), ("relay", "maybe"),
     ("port", "80"), ("name", "")],
)
def test_update_setting_rejects(key, value):
    with pytest.raises(SettingError):
        update_setting(key, value)


def test_unknown_setting_suggests_the_closest():
    with pytest.raises(SettingError, match="position"):
        spec_for("posiiton")


def test_typo_in_value_suggests():
    with pytest.raises(SettingError, match="Did you mean 'copy'"):
        update_setting("mode", "cpy")


@pytest.mark.parametrize("text,seconds", [("30m", 1800), ("2h", 7200), ("1h30m", 5400), ("45s", 45),
                                          ("90", 5400), ("1d", 86400)])
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "abc", "30x", "10m5", "8d", "0m"])
def test_parse_duration_rejects(text):
    with pytest.raises(SettingError):
        parse_duration(text)


def test_human_duration():
    assert human_duration(30) == "30 s"
    assert human_duration(1800) == "30 min"
    assert human_duration(5400) == "1 h 30 min"
    assert human_duration(7200) == "2 h"


def test_pause_state():
    assert not load_pause().active()
    save_pause(PauseState(paused=True, until=None))
    assert load_pause().active()
    save_pause(PauseState(paused=True, until=time.time() - 1))
    assert not load_pause().active()  # timed pause expired by itself
    save_pause(PauseState(paused=True, until=time.time() + 600))
    assert 590 < load_pause().remaining() <= 600
