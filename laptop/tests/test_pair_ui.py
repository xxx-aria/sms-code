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


def test_qr_fits_depends_on_window_size():
    from otp_bridge import pair_ui

    uri = "otpbridge://pair?v=1&k=" + "A" * 43 + "&s=" + "B" * 22 + "&n=linux&h=192.168.0.215&p=47390&t=otpb-x"
    cols, lines = qr_size(uri)
    saved = pair_ui.console.size
    try:
        pair_ui.console.size = (cols + 4, lines + 3)
        assert pair_ui.qr_fits(uri)[0]
        pair_ui.console.size = (100, 24)
        fits, note = pair_ui.qr_fits(uri)
        assert not fits and "now 100×24" in note
    finally:
        pair_ui.console.size = saved


def test_waiting_window_notices_restart_elsewhere(monkeypatch):
    from otp_bridge import pair_ui

    first = {"state": "waiting", "session": "aaaa", "remaining": 300, "uri": "otpbridge://pair?v=1", "code": "1"}
    monkeypatch.setattr(pair_ui, "qr_fits", lambda uri: (True, ""))
    monkeypatch.setattr(pair_ui, "POLL", 0)
    monkeypatch.setattr(pair_ui, "_call", lambda cmd, **a: {**first, "session": "bbbb"})
    assert pair_ui._wait(first) == 1


def test_qr_appears_when_window_grows(monkeypatch):
    from otp_bridge import pair_ui

    uri = "otpbridge://pair?v=1&k=" + "A" * 43
    states = iter([{"state": "waiting"}, {"state": "waiting"}, {"state": "expired"}])
    fits = iter([False, False, True, True, True])
    printed = []
    monkeypatch.setattr(pair_ui, "qr_fits", lambda u: (next(fits), ""))
    monkeypatch.setattr(pair_ui, "POLL", 0)
    monkeypatch.setattr(pair_ui, "_call",
                        lambda cmd, **a: {"session": "s", "remaining": 1, "uri": uri, **next(states)})
    monkeypatch.setattr(pair_ui.console, "print", lambda *a, **k: printed.append(a))
    pair_ui._wait({"state": "waiting", "session": "s", "remaining": 300, "uri": uri})
    assert any(isinstance(a[0], pair_ui.Panel) for a in printed if a)
