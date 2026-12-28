from __future__ import annotations

import asyncio
import logging

import pytest

from otp_bridge.core import Bridge, InvalidCode, Result, clean_source, validate_code
from otp_bridge.settings import PauseState, Settings

CODE = "482913"


def make_bridge(backend, paused: bool = False, **settings) -> Bridge:
    s = Settings(**settings)

    async def provider():
        return backend

    return Bridge(provider, settings_loader=lambda: s, pause_loader=lambda: PauseState(paused=paused))


async def test_copy_mode_copies_then_clears(backend):
    bridge = make_bridge(backend, mode="copy", clear_after=0.05)
    assert await bridge.deliver(CODE, "SMS") is Result.COPIED
    assert backend.clipboard == CODE
    assert backend.popups == []
    await asyncio.sleep(0.1)
    assert backend.clipboard == ""


async def test_clear_leaves_clipboard_alone_if_it_changed(backend):
    bridge = make_bridge(backend, mode="copy", clear_after=0.05)
    await bridge.deliver(CODE, "SMS")
    backend.clipboard = "something the user copied"
    await asyncio.sleep(0.1)
    assert backend.clipboard == "something the user copied"
    assert backend.clears == [CODE]


async def test_popup_mode_does_not_touch_clipboard_until_copy_clicked(backend):
    bridge = make_bridge(backend, mode="popup", clear_after=0.05)
    assert await bridge.deliver(CODE, "Viber") is Result.SHOWN
    assert backend.clipboard == ""
    assert backend.copies == []
    popup = backend.popups[0]
    assert popup.copied is False and popup.source == "Viber"

    await asyncio.sleep(0.1)
    assert backend.clears == []  # nothing to clear yet

    backend.click_copy(popup)
    assert backend.clipboard == CODE
    await asyncio.sleep(0.1)
    assert backend.clipboard == ""


async def test_both_mode_copies_and_shows(backend):
    bridge = make_bridge(backend, mode="both", clear_after=45, style="pill", position="top")
    assert await bridge.deliver(CODE, "SMS") is Result.COPIED_AND_SHOWN
    popup = backend.popups[0]
    assert popup.copied is True
    assert popup.clear_after == 45
    assert popup.appearance.style == "pill" and popup.appearance.position == "top"
    await bridge.shutdown()


async def test_paused_ignores_codes(backend):
    bridge = make_bridge(backend, paused=True, mode="both")
    assert await bridge.deliver(CODE, "SMS") is Result.PAUSED
    assert backend.clipboard == "" and backend.popups == []


async def test_copying_again_restarts_the_timer(backend):
    bridge = make_bridge(backend, mode="both", clear_after=0.3)
    await bridge.deliver(CODE, "SMS")
    await asyncio.sleep(0.2)
    backend.click_copy(backend.popups[0])  # copy again from the popup
    await asyncio.sleep(0.2)  # 0.4 s after delivery: the original timer would have fired
    assert backend.clipboard == CODE
    await asyncio.sleep(0.2)
    assert backend.clipboard == ""


async def test_copy_failure_still_shows_popup(backend):
    backend.fail_copy = True
    bridge = make_bridge(backend, mode="both")
    assert await bridge.deliver(CODE, "SMS") is Result.SHOWN
    assert backend.popups[0].copied is False


async def test_total_failure_is_reported(backend):
    backend.fail_copy = backend.fail_popup = True
    bridge = make_bridge(backend, mode="both")
    assert await bridge.deliver(CODE, "SMS") is Result.FAILED


async def test_shutdown_clears_pending_codes(backend):
    bridge = make_bridge(backend, mode="copy", clear_after=600)
    await bridge.deliver(CODE, "SMS")
    await bridge.shutdown()
    assert backend.clipboard == ""


async def test_closed_popup_is_forgotten(backend):
    bridge = make_bridge(backend, mode="popup", clear_after=0.05)
    await bridge.deliver(CODE, "SMS")
    popup = backend.popups[0]
    backend.on_closed(popup.id)
    backend.on_copied(popup.id)  # late signal for a closed popup: ignored
    await asyncio.sleep(0.1)
    assert backend.clears == []


async def test_preview_never_touches_clipboard(backend):
    bridge = make_bridge(backend, mode="both")
    await bridge.preview()
    assert backend.copies == []
    assert backend.popups[0].preview is True


@pytest.mark.parametrize("raw,expected", [("482913", "482913"), ("482 913", "482913"),
                                          ("482-913", "482913"), ("1234", "1234"), ("12345678", "12345678"),
                                          ("X7K9P2", "X7K9P2"), ("a8f3k2", "a8f3k2"), ("F3K9P", "F3K9P"),
                                          ("12ab56", "12ab56"), ("VSJS76-5", "VSJS76-5"),
                                          ("AB-1234", "AB-1234"), (" 482-913 ", "482913")])
def test_validate_code_accepts(raw, expected):
    assert validate_code(raw) == expected


@pytest.mark.parametrize("raw", ["123", "123456789", "", "١٢٣٤٥٦", "abcdef", "АБ1234", "X7K9P2Z9Q", "ab_12",
                                 "x1", "VSJS76-", "-AB12", "AB--12", "ABCD-EFGH-1234", "AB 12CD"])
def test_validate_code_rejects(raw):
    with pytest.raises(InvalidCode):
        validate_code(raw)


def test_clean_source():
    assert clean_source("  Viber\n\x00 ") == "Viber"
    assert len(clean_source("x" * 100)) == 40
    assert clean_source("\x07") == "Unknown"


def test_popup_repr_hides_code(backend):
    from otp_bridge.desktop.base import Appearance, Popup

    popup = Popup("id1", CODE, "SMS", True, 45, Appearance())
    assert CODE not in repr(popup)
    assert CODE not in str(popup)


async def test_codes_never_reach_the_logs(backend, caplog):
    caplog.set_level(logging.DEBUG)
    bridge = make_bridge(backend, mode="both", clear_after=0.05)
    await bridge.deliver(CODE, "SMS")
    backend.click_copy(backend.popups[0])
    await asyncio.sleep(0.1)
    backend.fail_copy = True
    await bridge.deliver("135790", "SMS")
    await bridge.shutdown()
    assert caplog.records, "expected some log lines"
    for record in caplog.records:
        text = record.getMessage()
        assert CODE not in text and "135790" not in text
