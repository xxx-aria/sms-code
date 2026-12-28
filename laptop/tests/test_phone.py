"""otp phone: adb output parsing and error messages, with a pretend adb."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from otp_bridge import phone

DEVICES_OUT = """List of devices attached
adb-R5CX123-abc._adb-tls-connect._tcp device product:e3q model:SM_S948B device:e3q transport_id:2
192.168.0.50:5555 offline
"""

PACKAGE_OUT = """Packages:
  Package [io.github.xxxaria.otpbridge] (1234):
    versionName=0.1.0
    runtime permissions:
      android.permission.POST_NOTIFICATIONS: granted=false, flags=[ USER_SET ]
      android.permission.RECEIVE_SMS: granted=true, flags=[ USER_SET ]
"""


class FakeAdb:
    def __init__(self, responses: dict[str, str]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *args, serial=None, timeout=60, input_text=None):
        self.calls.append(args)
        key = " ".join(args[:2])
        out = next((v for k, v in self.responses.items() if key.startswith(k)), "")
        return subprocess.CompletedProcess(args, 0, out, "")


@pytest.fixture
def fake(monkeypatch):
    def use(responses: dict[str, str]) -> FakeAdb:
        adb = FakeAdb(responses)
        monkeypatch.setattr(phone, "_adb", adb)
        return adb
    return use


def test_parse_hostport():
    assert phone.parse_hostport(" 192.168.0.23:37145 ") == "192.168.0.23:37145"
    for bad in ("192.168.0.23", "phone:123", "1.2.3.4:x"):
        with pytest.raises(phone.PhoneError):
            phone.parse_hostport(bad)


def test_devices_and_ready_device(fake):
    fake({"devices -l": DEVICES_OUT})
    found = phone.devices()
    assert [(d.state, d.model) for d in found] == [("device", "SM S948B"), ("offline", "")]
    assert phone.ready_device().serial.startswith("adb-R5CX123")


def test_pair_validates_and_reports(fake):
    fake({"pair": "Successfully paired to 192.168.0.23:37145 [guid=adb-xyz]"})
    phone.pair("192.168.0.23:37145", "482 913")
    fake({"pair": "Failed: Wrong password or connection was dropped."})
    with pytest.raises(phone.PhoneError, match="Wrong password"):
        phone.pair("192.168.0.23:37145", "482913")
    with pytest.raises(phone.PhoneError, match="6 digits"):
        phone.pair("192.168.0.23:37145", "123")


def test_mdns_targets(fake):
    fake({"mdns services": "List of discovered mdns services\nadb-R5CX-abc\t_adb-tls-connect._tcp\t192.168.0.23:41235\n"})
    assert phone.mdns_connect_targets() == ["192.168.0.23:41235"]


@pytest.mark.parametrize("output,expected", [
    ("Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: signatures do not match]", "signed with another key"),
    ("Failure [INSTALL_FAILED_VERIFICATION_FAILURE]", "Auto Blocker"),
    ("Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]", "INSUFFICIENT_STORAGE"),
])
def test_install_errors_are_explained(fake, output, expected):
    fake({"install -r": output})
    with pytest.raises(phone.PhoneError, match=expected):
        phone.install(phone.Device("s", "device", "m"), Path("/x.apk"))


def test_install_success(fake):
    adb = fake({"install -r": "Performing Streamed Install\nSuccess"})
    phone.install(phone.Device("s", "device", "m"), Path("/x.apk"))
    assert adb.calls[0][:2] == ("install", "-r")


def test_status(fake):
    fake({
        "shell dumpsys": PACKAGE_OUT,
        "shell getprop": "16\n",
        "shell settings": "com.other/.Listener:io.github.xxxaria.otpbridge/io.github.xxxaria.otpbridge.notify.CodeListener\n",
        "shell cmd": "RECEIVE_SENSITIVE_NOTIFICATIONS: allow; time=+2m\n",
    })
    s = phone.status(phone.Device("s", "device", "SM S948B"))
    assert s.installed_version == "0.1.0" and s.sms_granted and not s.notifications_granted
    assert s.notification_access and s.hidden_codes
    assert s.android == "16"


def test_status_without_notification_permissions(fake):
    fake({"shell dumpsys": PACKAGE_OUT, "shell settings": "null\n",
          "shell cmd": "RECEIVE_SENSITIVE_NOTIFICATIONS: default\n"})
    s = phone.status(phone.Device("s", "device", "m"))
    assert not s.notification_access and not s.hidden_codes


def test_allow_hidden_codes_and_notification_access(fake):
    adb = fake({})
    device = phone.Device("s", "device", "m")
    phone.allow_hidden_codes(device)
    phone.enable_notification_access(device)
    assert adb.calls[0] == ("shell", "cmd", "appops", "set", "--user", "0", phone.PACKAGE,
                            "RECEIVE_SENSITIVE_NOTIFICATIONS", "allow")
    # off and on again, so Android re-checks the permission
    assert adb.calls[1][:4] == ("shell", "cmd", "notification", "disallow_listener")
    assert adb.calls[2][:4] == ("shell", "cmd", "notification", "allow_listener")
    assert adb.calls[2][4] == phone.LISTENER


def test_source_dir_memory(tmp_path):
    (tmp_path / "android").mkdir()
    (tmp_path / "android" / "build.sh").write_text("#!/bin/sh\n")
    phone.remember_source(tmp_path)
    assert phone.source_dir() == tmp_path.resolve()
    assert phone.apk_path() is None
    (tmp_path / "android" / "dist").mkdir()
    (tmp_path / "android" / "dist" / "otp-bridge.apk").write_bytes(b"apk")
    assert phone.apk_path().name == "otp-bridge.apk"


def test_connected_device_reconnects_via_mdns(fake, monkeypatch):
    state = {"connected": False}

    def adb(*args, serial=None, timeout=60, input_text=None):
        key = " ".join(args[:2])
        if key == "devices -l":
            out = DEVICES_OUT if state["connected"] else "List of devices attached\n"
        elif key == "mdns services":
            out = "adb-R5CX-abc\t_adb-tls-connect._tcp\t192.168.0.36:41235\n"
        elif key.startswith("connect"):
            state["connected"] = True
            out = "connected to 192.168.0.36:41235"
        else:
            out = ""
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(phone, "_adb", adb)
    monkeypatch.setattr(phone.time, "sleep", lambda s: None)
    device = phone.connected_device(2)
    assert device is not None and device.model == "SM S948B"
