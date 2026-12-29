"""`otp phone setup | update | check`: install and inspect the Android app via adb.

adb talks to the phone over Wi-Fi ("Wireless debugging"), so no cable is needed.
Everything here is read-only on the phone except installing the app itself.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from otp_bridge import paths

PACKAGE = "io.github.xxxaria.otpbridge"
ACTIVITY = f"{PACKAGE}/.ui.MainActivity"
LISTENER = f"{PACKAGE}/{PACKAGE}.notify.CodeListener"
HIDDEN_CODES_OP = "RECEIVE_SENSITIVE_NOTIFICATIONS"


class PhoneError(RuntimeError):
    pass


# ── Locations ─────────────────────────────────────────────────────────


def sdk_dirs() -> list[Path]:
    """Where the Android SDK usually lives: ANDROID_HOME, then the Linux and macOS defaults."""
    dirs = [Path(os.environ["ANDROID_HOME"])] if os.environ.get("ANDROID_HOME") else []
    return dirs + [Path.home() / "Android" / "Sdk", Path.home() / "Library" / "Android" / "sdk"]


def adb_path() -> str | None:
    found = shutil.which("adb")
    if found:
        return found
    for sdk in sdk_dirs():
        candidate = sdk / "platform-tools" / "adb"
        if candidate.exists():
            return str(candidate)
    return None


def source_file() -> Path:
    return paths.state_dir() / "source-dir"


def remember_source(path: Path) -> None:
    source_file().parent.mkdir(parents=True, exist_ok=True)
    source_file().write_text(str(path.resolve()), encoding="utf-8")


def source_dir() -> Path | None:
    try:
        path = Path(source_file().read_text(encoding="utf-8").strip())
    except OSError:
        return None
    return path if (path / "android" / "build.sh").exists() else None


def apk_path() -> Path | None:
    src = source_dir()
    if src is None:
        return None
    apk = src / "android" / "dist" / "otp-bridge.apk"
    return apk if apk.exists() else None


def build_apk() -> Path:
    src = source_dir()
    if src is None:
        raise PhoneError("The project folder is unknown. Run ./install.sh from it once.")
    result = subprocess.run([str(src / "android" / "build.sh")], cwd=src / "android")
    if result.returncode != 0:
        raise PhoneError("Building the app failed (see the output above).")
    apk = apk_path()
    if apk is None:
        raise PhoneError("The build finished but no APK was found.")
    return apk


# ── adb ───────────────────────────────────────────────────────────────


@dataclass
class Device:
    serial: str
    state: str
    model: str

    @property
    def ready(self) -> bool:
        return self.state == "device"


def _adb(*args: str, serial: str | None = None, timeout: float = 60, input_text: str | None = None
         ) -> subprocess.CompletedProcess[str]:
    adb = adb_path()
    if adb is None:
        raise PhoneError("adb was not found. It comes with the Android SDK (~/Android/Sdk/platform-tools).")
    cmd = [adb] + (["-s", serial] if serial else []) + list(args)
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=input_text)
    except subprocess.TimeoutExpired:
        raise PhoneError(f"adb {' '.join(args[:2])} did not finish in time.") from None


def devices() -> list[Device]:
    out = _adb("devices", "-l", timeout=15).stdout
    found = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        model = next((p.split(":", 1)[1] for p in parts[2:] if p.startswith("model:")), "")
        found.append(Device(parts[0], parts[1], model.replace("_", " ")))
    return found


def ready_device() -> Device | None:
    ready = [d for d in devices() if d.ready]
    return ready[0] if ready else None


_HOSTPORT = re.compile(r"^\s*(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})\s*$")


def parse_hostport(text: str) -> str:
    m = _HOSTPORT.match(text)
    if not m:
        raise PhoneError("Expected an address like 192.168.0.23:37145.")
    return f"{m.group(1)}:{m.group(2)}"


def pair(hostport: str, code: str) -> None:
    code = re.sub(r"\D", "", code)
    if len(code) != 6:
        raise PhoneError("The Wi-Fi pairing code has 6 digits.")
    result = _adb("pair", parse_hostport(hostport), code, timeout=30)
    if "Successfully paired" not in result.stdout:
        raise PhoneError((result.stdout + result.stderr).strip() or "Pairing with the phone failed.")


def connect(hostport: str) -> None:
    result = _adb("connect", parse_hostport(hostport), timeout=20)
    text = (result.stdout + result.stderr).strip()
    if "connected to" not in text:
        raise PhoneError(text or "Could not connect to the phone.")


def mdns_connect_targets() -> list[str]:
    """Addresses the phone announces for Wireless debugging after pairing."""
    out = _adb("mdns", "services", timeout=10).stdout
    return re.findall(r"_adb-tls-connect\._tcp\S*\s+(\d{1,3}(?:\.\d{1,3}){3}:\d+)", out)


def wait_for_device(seconds: float = 12) -> Device | None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        device = ready_device()
        if device:
            return device
        for target in mdns_connect_targets():
            try:
                connect(target)
            except PhoneError:
                pass
        time.sleep(1)
    return ready_device()


def paired_before() -> bool:
    """adb remembers phones it was paired with (Wireless debugging) in ~/.android/adb_known_hosts.pb."""
    return (Path.home() / ".android" / "adb_known_hosts.pb").exists()


def connected_device(seconds: float = 4) -> Device | None:
    """A ready phone, reconnecting automatically to one paired before (Wireless debugging on)."""
    return ready_device() or wait_for_device(seconds)


def install(device: Device, apk: Path) -> None:
    result = _adb("install", "-r", str(apk), serial=device.serial, timeout=180)
    text = (result.stdout + result.stderr).strip()
    if "Success" not in text:
        if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in text:
            raise PhoneError("The phone has a version signed with another key. Remove the app on the phone "
                             "first (you will need to pair again), then retry.")
        if "INSTALL_FAILED_VERIFICATION_FAILURE" in text or "blocked" in text.lower():
            raise PhoneError("The phone blocked the installation. Turn off Auto Blocker "
                             "(Settings → Security and privacy → Auto Blocker) and retry.")
        raise PhoneError(text or "Installation failed.")


def allow_hidden_codes(device: Device) -> None:
    """Android 15+ hides codes in notifications from apps like ours unless this app-op is
    allowed. Only adb can allow it. It survives reboots and app updates."""
    result = _adb("shell", "cmd", "appops", "set", "--user", "0", PACKAGE, HIDDEN_CODES_OP, "allow",
                  serial=device.serial, timeout=20)
    if result.returncode != 0 or result.stderr.strip():
        raise PhoneError(result.stderr.strip() or "Could not allow hidden codes.")


def hidden_codes_allowed(device: Device) -> bool:
    out = _adb("shell", "cmd", "appops", "get", PACKAGE, HIDDEN_CODES_OP, serial=device.serial, timeout=20).stdout
    return f"{HIDDEN_CODES_OP}: allow" in out


def enable_notification_access(device: Device) -> None:
    """Turn on "notification access" for OTP Bridge. Turning it off and on again makes
    Android re-check the hidden-codes permission (it is only checked at that moment)."""
    _adb("shell", "cmd", "notification", "disallow_listener", LISTENER, serial=device.serial, timeout=20)
    result = _adb("shell", "cmd", "notification", "allow_listener", LISTENER, serial=device.serial, timeout=20)
    if result.returncode != 0 or result.stderr.strip():
        raise PhoneError(result.stderr.strip() or "Could not turn on notification access.")


def notification_access_enabled(device: Device) -> bool:
    out = _adb("shell", "settings", "get", "secure", "enabled_notification_listeners",
               serial=device.serial, timeout=20).stdout
    return any(item.strip() in (LISTENER, f"{PACKAGE}/.notify.CodeListener") for item in out.split(":"))


def launch(device: Device) -> None:
    _adb("shell", "am", "start", "-n", ACTIVITY, serial=device.serial, timeout=20)


# ── Checks ────────────────────────────────────────────────────────────


@dataclass
class PhoneStatus:
    device: Device
    installed_version: str | None
    sms_granted: bool
    notifications_granted: bool
    battery_exempt: bool
    notification_access: bool
    hidden_codes: bool
    android: str


def status(device: Device) -> PhoneStatus:
    pkg = _adb("shell", "dumpsys", "package", PACKAGE, serial=device.serial, timeout=30).stdout
    version = re.search(r"versionName=(\S+)", pkg)
    whitelist = _adb("shell", "dumpsys", "deviceidle", "whitelist", serial=device.serial, timeout=20).stdout
    android = _adb("shell", "getprop", "ro.build.version.release", serial=device.serial, timeout=10).stdout.strip()
    return PhoneStatus(
        device=device,
        installed_version=version.group(1) if version else None,
        sms_granted="android.permission.RECEIVE_SMS: granted=true" in pkg,
        notifications_granted="android.permission.POST_NOTIFICATIONS: granted=true" in pkg,
        battery_exempt=PACKAGE in whitelist,
        notification_access=notification_access_enabled(device),
        hidden_codes=hidden_codes_allowed(device),
        android=android,
    )
