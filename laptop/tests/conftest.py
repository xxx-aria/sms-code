from __future__ import annotations

import pytest

from otp_bridge.desktop.base import BackendError, Popup


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Every test gets its own config/state/data/runtime dirs: the real ones are never touched."""
    for var, sub in (
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_STATE_HOME", "state"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_RUNTIME_DIR", "run"),
    ):
        path = tmp_path / sub
        path.mkdir(mode=0o700)
        path.chmod(0o700)  # platformdirs ignores a runtime dir that is not private
        monkeypatch.setenv(var, str(path))
    return tmp_path


@pytest.fixture(autouse=True)
def never_touch_real_runtime_dir(isolated_dirs):
    from otp_bridge import paths

    assert paths.runtime_dir().is_relative_to(isolated_dirs), paths.runtime_dir()


class FakeBackend:
    name = "fake"

    def __init__(self) -> None:
        self.clipboard = ""
        self.copies: list[str] = []
        self.clears: list[str] = []
        self.popups: list[Popup] = []
        self.fail_copy = False
        self.fail_popup = False
        self.on_copied = lambda _id: None
        self.on_closed = lambda _id: None

    async def available(self) -> bool:
        return True

    def set_listeners(self, on_copied, on_closed) -> None:
        self.on_copied, self.on_closed = on_copied, on_closed

    async def copy(self, text: str) -> None:
        if self.fail_copy:
            raise BackendError("copy failed")
        self.clipboard = text
        self.copies.append(text)

    async def clear_if(self, text: str) -> bool:
        self.clears.append(text)
        if self.clipboard == text:
            self.clipboard = ""
            return True
        return False

    async def show_popup(self, popup: Popup) -> None:
        if self.fail_popup:
            raise BackendError("popup failed")
        self.popups.append(popup)

    # What the GNOME extension does when Copy is clicked in the popup.
    def click_copy(self, popup: Popup) -> None:
        self.clipboard = popup.code
        self.on_copied(popup.id)


class FakeSelector:
    def __init__(self, backend: FakeBackend | None = None) -> None:
        self.backend = backend or FakeBackend()

    async def get(self) -> FakeBackend:
        return self.backend

    async def gnome_extension_version(self) -> str | None:
        return None

    def close(self) -> None:
        pass


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()
