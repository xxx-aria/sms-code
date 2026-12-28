from __future__ import annotations

from otp_bridge.identity import Device
from otp_bridge.pair_ui import ago, find_device
from otp_bridge.qr import qr_size, qr_text


def test_ago():
    now = 1_000_000.0
    assert ago(None) == "never"
    assert ago(now - 10, now) == "just now"
    assert ago(now - 300, now) == "5 min ago"
    assert ago(now - 7200, now) == "2 h ago"
    assert ago(now - 86400, now) == "1 day ago"
    assert ago(now - 3 * 86400, now) == "3 days ago"


def test_qr_is_black_on_white_and_sized():
    uri = "otpbridge://pair?v=1&k=" + "A" * 43
    cols, lines = qr_size(uri)
    text = qr_text(uri)
    rows = text.plain.rstrip("\n").split("\n")
    assert len(rows) == lines and all(len(r) == cols for r in rows)
    assert all(str(span.style) == "black on white" for span in text.spans)


def _dev(name: str, id_: str) -> Device:
    return Device(id=id_, name=name, public_key="x")


def test_find_device():
    devices = [_dev("Galaxy S26 Ultra", "aaaa111122223333"), _dev("Pixel 9", "bbbb111122223333")]
    assert find_device(devices, "galaxy s26 ultra").id.startswith("aaaa")
    assert find_device(devices, "pixel").id.startswith("bbbb")
    assert find_device(devices, "bbbb").id.startswith("bbbb")
    assert find_device(devices, "1111") is None  # ambiguous
    assert find_device(devices, "iphone") is None
