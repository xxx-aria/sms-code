"""End-to-end test of the GNOME extension in a throwaway headless GNOME Shell.

Opt-in (takes ~20 s):  OTP_BRIDGE_GNOME_IT=1 uv run pytest tests/test_gnome_headless.py
Screenshots of every popup style are left in the test's temporary folder.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# Captured at import time, before the autouse fixture swaps in a (too long) temp runtime dir.
REAL_RUNTIME_DIR = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
SCRIPT = Path(__file__).parent / "gnome" / "run_headless.sh"

pytestmark = [
    pytest.mark.gnome,
    pytest.mark.skipif(os.environ.get("OTP_BRIDGE_GNOME_IT") != "1", reason="set OTP_BRIDGE_GNOME_IT=1"),
    pytest.mark.skipif(shutil.which("gnome-shell") is None, reason="needs gnome-shell"),
]


@pytest.fixture(scope="module")
def results(tmp_path_factory) -> dict:
    out = tmp_path_factory.mktemp("gnome-it")
    env = {**os.environ, "XDG_RUNTIME_DIR": REAL_RUNTIME_DIR, "PYTHON": sys.executable}
    subprocess.run([str(SCRIPT), str(out)], env=env, timeout=180, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"\nScreenshots: {out}")
    return json.loads((out / "results.json").read_text())


def test_extension_loads(results):
    from otp_bridge.desktop.gnome_ids import EXTENSION_VERSION

    assert results["extension_loaded"] and results["helper_loaded"]
    assert results["version"] == EXTENSION_VERSION


def test_clipboard_set_and_clear_only_our_code(results):
    assert results["clipboard_after_copy"] == "482913"
    assert results["clear_other_code"] is False
    assert results["clipboard_after_wrong_clear"] == "482913"
    assert results["clear_our_code"] is True
    assert results["clipboard_after_clear"] == ""


def test_extension_refuses_invalid_codes(results):
    assert results["invalid_code_refused"] is True


def test_every_style_fits_and_digits_are_not_cut(results):
    assert results["layout_sane"] and all(results["layout_sane"].values()), results["layout_sane"]


def test_popup_closes_by_itself_and_reports_it(results):
    assert results["auto_closed"] is True
    assert results["replaced_popups_closed"] >= 5


def test_notification_fallback(results):
    assert results["notification_fallback"] is True


def test_lock_screen_round_trip(results):
    assert "lock_test_error" not in results, results.get("lock_test_error")
    assert results["locked"] is True and results["unlocked"] is True
