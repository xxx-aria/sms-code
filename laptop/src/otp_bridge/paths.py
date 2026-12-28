"""Where OTP Bridge keeps its files.

Uses the platform conventions (XDG on Linux, ~/Library on macOS), so nothing
ever lands inside the project folder or the git repository.
"""

from __future__ import annotations

from pathlib import Path

from platformdirs import PlatformDirs

from otp_bridge import APP_ID


def _dirs() -> PlatformDirs:
    # Created on every call so environment overrides (tests) are honoured.
    return PlatformDirs(APP_ID, appauthor=False)


def config_dir() -> Path:
    return Path(_dirs().user_config_dir)


def state_dir() -> Path:
    return Path(_dirs().user_state_dir)


def data_dir() -> Path:
    """Private data such as keys (added in stage b). Mode 0700."""
    return Path(_dirs().user_data_dir)


def runtime_dir() -> Path:
    return Path(_dirs().user_runtime_dir)


def settings_file() -> Path:
    return config_dir() / "config.toml"


def state_file() -> Path:
    return state_dir() / "state.json"


def socket_path() -> Path:
    return runtime_dir() / "daemon.sock"


def ensure_private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path
