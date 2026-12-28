from __future__ import annotations

import os
import subprocess
import sys

from typer.testing import CliRunner

from otp_bridge import __version__
from otp_bridge.cli import app
from otp_bridge.settings import Settings, load_pause, load_settings, save_settings

runner = CliRunner()


def run(*args: str):
    return runner.invoke(app, list(args))


def test_mode_switch():
    result = run("mode", "popup")
    assert result.exit_code == 0, result.output
    assert load_settings().mode == "popup"
    assert "Popup only" in result.output


def test_mode_typo_suggests():
    result = run("mode", "cpy")
    assert result.exit_code == 1
    assert "Did you mean 'copy'" in result.output
    assert load_settings().mode == "both"


def test_mode_without_value_lists_options():
    result = run("mode")
    assert result.exit_code == 0
    assert "otp mode copy" in result.output


def test_set_shows_table():
    result = run("set")
    assert result.exit_code == 0
    for key in ("mode", "clear", "popup-time", "style", "position", "size", "theme", "monitor", "name"):
        assert key in result.output


def test_set_and_validate():
    assert run("set", "clear", "60").exit_code == 0
    assert load_settings().clear_after == 60
    bad = run("set", "clear", "5")
    assert bad.exit_code == 1 and "between 10 and 600" in bad.output
    assert load_settings().clear_after == 60


def test_set_single_key_shows_value():
    result = run("set", "clear")
    assert result.exit_code == 0 and "45 s" in result.output


def test_set_unknown_key():
    result = run("set", "posiiton", "top")
    assert result.exit_code == 1 and "position" in result.output


def test_set_defaults():
    save_settings(Settings(mode="copy", clear_after=120))
    assert run("set", "defaults").exit_code == 0
    assert load_settings() == Settings()


def test_style_and_position_save_even_without_service():
    result = run("style", "pill")
    assert result.exit_code == 0, result.output
    assert "otp start" in result.output  # preview needs the service
    assert run("position", "top").exit_code == 0
    s = load_settings()
    assert (s.style, s.position) == ("pill", "top")


def test_pause_and_resume():
    assert run("pause", "30m").exit_code == 0
    assert load_pause().active()
    assert run("resume").exit_code == 0
    assert not load_pause().active()
    assert run("pause").exit_code == 0
    assert load_pause().until is None and load_pause().active()
    assert run("pause", "soon").exit_code == 1


def test_test_without_service_explains():
    result = run("test")
    assert result.exit_code == 1
    assert "not running" in result.output and "otp start" in result.output


def test_test_rejects_bad_code():
    result = run("test", "12")
    assert result.exit_code == 1 and "4–8 digits" in result.output


def test_version():
    result = run("version")
    assert result.exit_code == 0 and __version__ in result.output


def _complete(words: str, cword: int) -> list[str]:
    env = {**os.environ, "COMP_WORDS": words, "COMP_CWORD": str(cword), "_OTP_COMPLETE": "complete_bash"}
    proc = subprocess.run([sys.executable, "-m", "otp_bridge"], env=env, capture_output=True, text=True)
    return proc.stdout.split()


def test_tab_completion():
    assert _complete("otp mo", 1) == ["mode"]
    assert _complete("otp mode p", 2) == ["popup"]
    assert _complete("otp position b", 2) == ["bottom-left", "bottom", "bottom-right"]
    assert "defaults" in _complete("otp set ", 2)


def test_no_args_without_terminal_prints_help():
    result = run()
    assert result.exit_code == 0 and "Everyday" in result.output
