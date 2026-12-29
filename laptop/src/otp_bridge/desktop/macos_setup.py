"""Building the macOS popup helper (OTPPopup) from its Swift source.

Needs the Xcode Command Line Tools (`xcode-select --install`), which provide `swiftc`.
The binary lives in the private data folder; a stamp file holds the hash of the source
it was built from, so `otp setup` rebuilds it only when the source changed.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
from importlib import resources
from pathlib import Path

from otp_bridge import paths


def source_text() -> str:
    return resources.files("otp_bridge.desktop").joinpath("macos_helper", "OTPPopup.swift").read_text(encoding="utf-8")


def source_hash() -> str:
    return hashlib.sha256(source_text().encode()).hexdigest()


def helper_path() -> Path:
    return paths.data_dir() / "OTPPopup"


def _stamp() -> Path:
    return helper_path().with_suffix(".stamp")


def swiftc() -> str | None:
    return shutil.which("swiftc")


def helper_ready() -> bool:
    """Built, and built from the current source."""
    try:
        return helper_path().exists() and _stamp().read_text().strip() == source_hash()
    except OSError:
        return False


def build() -> None:
    compiler = swiftc()
    if compiler is None:
        raise RuntimeError("swiftc not found. Install the Xcode Command Line Tools: xcode-select --install")
    paths.ensure_private_dir(paths.data_dir())
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "OTPPopup.swift"
        src.write_text(source_text(), encoding="utf-8")
        out = Path(tmp) / "OTPPopup"
        result = subprocess.run([compiler, "-O", "-o", str(out), str(src), "-framework", "AppKit"],
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError("Building the popup helper failed:\n" + (result.stderr or result.stdout).strip())
        shutil.move(str(out), helper_path())
    helper_path().chmod(0o700)
    _stamp().write_text(source_hash())


def remove() -> None:
    helper_path().unlink(missing_ok=True)
    _stamp().unlink(missing_ok=True)
