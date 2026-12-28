"""User settings (config.toml) and the runtime pause state (state.json).

Settings are read fresh by the daemon for every delivered code, so changes
made with `otp set …` apply immediately without restarting anything.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import socket
import time
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable

import tomli_w

from otp_bridge import paths
from otp_bridge.fileio import atomic_write

log = logging.getLogger(__name__)

MODES = ("copy", "popup", "both")
STYLES = ("card", "pill", "bold", "minimal")
POSITIONS = ("top-left", "top", "top-right", "center", "bottom-left", "bottom", "bottom-right")
SIZES = ("small", "normal", "large")
THEMES = ("auto", "light", "dark")
MONITORS = ("active", "primary")

MODE_LABELS = {"copy": "Copy only", "popup": "Popup only", "both": "Copy + popup"}
MODE_HELP = {
    "copy": "Code goes straight to the clipboard, nothing is shown",
    "popup": "A popup shows the code with a Copy button",
    "both": "Code goes to the clipboard and a popup shows which one",
}


def default_name() -> str:
    return socket.gethostname() or "Laptop"


@dataclass
class Settings:
    mode: str = "both"
    clear_after: int = 45
    popup_time: int = 15
    style: str = "card"
    position: str = "top-right"
    size: str = "normal"
    theme: str = "auto"
    monitor: str = "active"
    name: str = field(default_factory=default_name)
    relay: bool = True
    relay_server: str = "https://ntfy.sh"
    port: int = 47390


class SettingError(ValueError):
    """A user-supplied setting key or value is not valid."""


# ── Parsers ───────────────────────────────────────────────────────────


def _suggest(value: str, options: tuple[str, ...] | list[str]) -> str:
    match = difflib.get_close_matches(value, options, n=1)
    return f" Did you mean '{match[0]}'?" if match else ""


def _choice(options: tuple[str, ...]) -> Callable[[str], str]:
    def parse(raw: str) -> str:
        value = raw.strip().lower()
        if value not in options:
            raise SettingError(
                f"'{raw}' is not one of: {', '.join(options)}.{_suggest(value, options)}"
            )
        return value

    return parse


def _int_range(lo: int, hi: int, unit: str = "") -> Callable[[str], int]:
    def parse(raw: str) -> int:
        text = str(raw).strip().lower().removesuffix("s") if unit == "s" else str(raw).strip()
        try:
            value = int(text)
        except ValueError:
            raise SettingError(f"'{raw}' is not a whole number.") from None
        if not lo <= value <= hi:
            raise SettingError(f"Must be between {lo} and {hi}{unit}.")
        return value

    return parse


def _bool(raw: str) -> bool:
    value = str(raw).strip().lower()
    if value in ("on", "yes", "true", "1"):
        return True
    if value in ("off", "no", "false", "0"):
        return False
    raise SettingError(f"'{raw}' is not 'on' or 'off'.")


def _name(raw: str) -> str:
    value = " ".join(str(raw).split())
    if not 1 <= len(value) <= 40:
        raise SettingError("Name must be 1–40 characters.")
    return value


_SERVER_RE = re.compile(r"^(https://[A-Za-z0-9.-]+(:[0-9]{1,5})?|http://(localhost|127\.0\.0\.1)(:[0-9]{1,5})?)(/[A-Za-z0-9._~-]+)*$")


def _server(raw: str) -> str:
    value = str(raw).strip().rstrip("/")
    if len(value) > 200 or not _SERVER_RE.match(value):
        raise SettingError("Use an https:// address, e.g. https://ntfy.sh")
    return value


@dataclass(frozen=True)
class Spec:
    key: str  # what the user types: `otp set <key> <value>`
    attr: str  # Settings attribute
    parse: Callable[[str], Any]
    allowed: str
    help: str

    def format(self, value: Any) -> str:
        if isinstance(value, bool):
            return "on" if value else "off"
        if self.attr in ("clear_after", "popup_time"):
            return f"{value} s"
        return str(value)


SPECS: tuple[Spec, ...] = (
    Spec("mode", "mode", _choice(MODES), " | ".join(MODES), "What happens when a code arrives"),
    Spec("clear", "clear_after", _int_range(10, 600, "s"), "10–600 seconds",
         "Clear the code from the clipboard after this long (only if it is still there)"),
    Spec("popup-time", "popup_time", _int_range(3, 120, "s"), "3–120 seconds",
         "How long the popup stays (hovering keeps it open)"),
    Spec("style", "style", _choice(STYLES), " | ".join(STYLES), "Popup look"),
    Spec("position", "position", _choice(POSITIONS), " | ".join(POSITIONS), "Popup position"),
    Spec("size", "size", _choice(SIZES), " | ".join(SIZES), "Popup size"),
    Spec("theme", "theme", _choice(THEMES), " | ".join(THEMES), "Popup colours (auto follows the system)"),
    Spec("monitor", "monitor", _choice(MONITORS), " | ".join(MONITORS),
         "Screen for the popup: where you are working, or the primary one"),
    Spec("name", "name", _name, "1–40 characters", "Laptop name shown on the phone"),
    Spec("relay", "relay", _bool, "on | off", "Receive codes via the ntfy relay when the phone is elsewhere"),
    Spec("relay-server", "relay_server", _server, "https:// address", "ntfy server for the relay"),
    Spec("port", "port", _int_range(1024, 65535), "1024–65535", "Port for direct Wi-Fi connections"),
)
SPEC_BY_KEY = {s.key: s for s in SPECS}
SPEC_BY_ATTR = {s.attr: s for s in SPECS}


def spec_for(key: str) -> Spec:
    normalized = key.strip().lower().replace("_", "-")
    aliases = {"clear-after": "clear", "popup": "popup-time", "popuptime": "popup-time"}
    normalized = aliases.get(normalized, normalized)
    if normalized not in SPEC_BY_KEY:
        raise SettingError(f"Unknown setting '{key}'.{_suggest(normalized, list(SPEC_BY_KEY))}")
    return SPEC_BY_KEY[normalized]


# ── Load / save ───────────────────────────────────────────────────────


def load_settings(path: Path | None = None) -> Settings:
    """Read settings; unknown keys are ignored and invalid values fall back to defaults."""
    path = path or paths.settings_file()
    settings = Settings()
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return settings
    except (OSError, tomllib.TOMLDecodeError) as exc:
        log.warning("Settings file is unreadable (%s); using defaults", exc)
        return settings

    for f in fields(Settings):
        if f.name not in raw:
            continue
        spec = SPEC_BY_ATTR[f.name]
        value = raw[f.name]
        try:
            setattr(settings, f.name, spec.parse(str(value).lower() if isinstance(value, bool) else str(value)))
        except SettingError as exc:
            log.warning("Ignoring invalid setting %s: %s", spec.key, exc)
    return settings


def save_settings(settings: Settings, path: Path | None = None) -> None:
    path = path or paths.settings_file()
    header = b"# OTP Bridge settings. Edit with `otp set` or by hand.\n"
    atomic_write(path, header + tomli_w.dumps(asdict(settings)).encode(), mode=0o644)


def update_setting(key: str, raw_value: str) -> tuple[Spec, Any]:
    """Validate and persist one setting. Returns the spec and the parsed value."""
    spec = spec_for(key)
    value = spec.parse(raw_value)
    settings = load_settings()
    setattr(settings, spec.attr, value)
    save_settings(settings)
    return spec, value


def reset_settings() -> Settings:
    settings = Settings()
    save_settings(settings)
    return settings


# ── Pause state ───────────────────────────────────────────────────────


@dataclass
class PauseState:
    paused: bool = False
    until: float | None = None  # unix time; None with paused=True means "until resumed"

    def active(self, now: float | None = None) -> bool:
        if not self.paused:
            return False
        if self.until is None:
            return True
        return (now if now is not None else time.time()) < self.until

    def remaining(self, now: float | None = None) -> float | None:
        if not self.active(now) or self.until is None:
            return None
        return self.until - (now if now is not None else time.time())


def load_pause(path: Path | None = None) -> PauseState:
    path = path or paths.state_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return PauseState(paused=bool(raw.get("paused")), until=raw.get("until"))
    except (FileNotFoundError, ValueError, OSError, AttributeError):
        return PauseState()


def save_pause(state: PauseState, path: Path | None = None) -> None:
    path = path or paths.state_file()
    atomic_write(path, json.dumps(asdict(state)).encode())


_DURATION_RE = re.compile(r"(\d+)\s*([smhd])")
_UNIT_SECONDS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(text: str) -> int:
    """'30m', '2h', '1h30m', '45s', or a bare number of minutes → seconds."""
    value = text.strip().lower().replace(" ", "")
    if value.isdigit():
        seconds = int(value) * 60
    else:
        parts = _DURATION_RE.findall(value)
        if not parts or "".join(n + u for n, u in parts) != value:
            raise SettingError(f"'{text}' is not a duration. Try 30m, 2h or 1h30m.")
        seconds = sum(int(n) * _UNIT_SECONDS[u] for n, u in parts)
    if not 1 <= seconds <= 7 * 86400:
        raise SettingError("Pause must be between 1 second and 7 days.")
    return seconds


def human_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes, _ = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours and minutes:
        return f"{hours} h {minutes} min"
    if hours:
        return f"{hours} h"
    return f"{minutes} min"
