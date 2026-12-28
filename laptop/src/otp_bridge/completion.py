"""Tab completion for bash, loaded on demand by bash-completion (no ~/.bashrc edits)."""

from __future__ import annotations

import os
from pathlib import Path


def bash_completion_file() -> Path:
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return data_home / "bash-completion" / "completions" / "otp"


def install() -> bool:
    try:
        from typer._completion_shared import get_completion_script
    except ImportError:  # Typer moved its private helper; completion is a nicety, not essential
        return False
    script = get_completion_script(prog_name="otp", complete_var="_OTP_COMPLETE", shell="bash")
    path = bash_completion_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script + "\n", encoding="utf-8")
    return True


def uninstall() -> None:
    bash_completion_file().unlink(missing_ok=True)
