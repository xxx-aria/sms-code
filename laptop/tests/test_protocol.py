from __future__ import annotations

import pytest

from otp_bridge.crypto import b64e, generate_key
from otp_bridge.identity import Device, DeviceStore, Identity
from otp_bridge.protocol import (
    MAX_AGE_MS,
    PairLink,
    ProtocolError,
    build_code,
    now_ms,
    open_code,
    open_sealed,
    seal,
)
from otp_bridge.sas_words import WORDS


@pytest.fixture
def setup():
    identity = Identity.load_or_create()
    store = DeviceStore()
    phone = generate_key()
    device = Device.from_public_key(bytes(phone.public_key), "Galaxy S26 Ultra")
    store.add(device)
    return identity, store, phone


def send(identity, phone, seq=1, code="482913", ts=None, to=None, source="SMS"):
    return build_code(phone, bytes(identity.public_key), to or identity.id, seq, code, source, ts)


def reason(exc_info) -> str:
    return exc_info.value.reason


def test_valid_code_is_accepted(setup):
    identity, store, phone = setup
    msg = open_code(identity, store, send(identity, phone))
    assert (msg.code, msg.source, msg.seq) == ("482913", "SMS", 1)
    assert "482913" not in repr(msg)
    assert store.get(msg.device.id).last_seen is not None


def test_foreign_device_is_rejected(setup):
    identity, store, _ = setup
    stranger = generate_key()
    with pytest.raises(ProtocolError) as e:
        open_code(identity, store, send(identity, stranger))
    assert reason(e) == "unknown-device" and e.value.status == 403


def test_forged_sender_id_is_rejected(setup):
    """A stranger claiming to be the paired phone cannot make a valid box."""
    identity, store, phone = setup
    stranger = generate_key()
    envelope = send(identity, stranger)
    envelope["from"] = store.list()[0].id
    with pytest.raises(ProtocolError) as e:
        open_code(identity, store, envelope)
    assert reason(e) == "rejected"


def test_tampered_message_is_rejected(setup):
    identity, store, phone = setup
    envelope = send(identity, phone)
    envelope["c"] = envelope["c"][:-2] + ("A" if envelope["c"][-2] != "A" else "B") + envelope["c"][-1]
    with pytest.raises(ProtocolError) as e:
        open_code(identity, store, envelope)
    assert reason(e) == "rejected"


def test_message_for_another_laptop_is_rejected(setup):
    identity, store, phone = setup
    with pytest.raises(ProtocolError) as e:
        open_code(identity, store, send(identity, phone, to="0123456789abcdef"))
    assert reason(e) == "wrong-recipient"


def test_replay_is_rejected(setup):
    identity, store, phone = setup
    envelope = send(identity, phone, seq=5)
    open_code(identity, store, envelope)
    with pytest.raises(ProtocolError) as e:
        open_code(identity, store, envelope)
    assert reason(e) == "replay"
    with pytest.raises(ProtocolError):  # an older counter, freshly encrypted
        open_code(identity, store, send(identity, phone, seq=4))
    assert open_code(identity, store, send(identity, phone, seq=6)).seq == 6


def test_old_and_future_codes_are_rejected(setup):
    identity, store, phone = setup
    now = now_ms()
    with pytest.raises(ProtocolError) as e:
        open_code(identity, store, send(identity, phone, seq=1, ts=now - MAX_AGE_MS - 1000), now=now)
    assert reason(e) == "stale" and e.value.extra["now"] == now
    with pytest.raises(ProtocolError):
        open_code(identity, store, send(identity, phone, seq=2, ts=now + 60_000), now=now)
    # a stale message does not burn the counter
    assert open_code(identity, store, send(identity, phone, seq=1, ts=now - 90_000), now=now).seq == 1


def test_code_with_letters_is_accepted(setup):
    identity, store, phone = setup
    assert open_code(identity, store, send(identity, phone, code="X7K9P2")).code == "X7K9P2"


def test_invalid_code_inside_is_rejected(setup):
    identity, store, phone = setup
    with pytest.raises(ProtocolError) as e:
        open_code(identity, store, send(identity, phone, code="12"))
    assert e.value.status == 400


@pytest.mark.parametrize("broken", [
    {}, {"v": 2}, {"v": 1, "from": 5}, {"v": 1, "from": "zz"},
])
def test_malformed_envelopes(setup, broken):
    identity, store, _ = setup
    with pytest.raises(ProtocolError):
        open_code(identity, store, broken)


def test_seal_round_trip():
    a, b = generate_key(), generate_key()
    assert open_sealed(b, a.public_key, seal(a, b.public_key, {"x": 1})) == {"x": 1}
    with pytest.raises(ProtocolError):
        open_sealed(b, generate_key().public_key, seal(a, b.public_key, {"x": 1}))


def test_pair_link_round_trip():
    identity = Identity.load_or_create()
    link = PairLink(identity.id, bytes(identity.public_key), b"\x01" * 16, "ThinkPad & Co",
                    ("192.168.0.215",), 47390, identity.relay_topic)
    uri = link.to_uri()
    assert uri.startswith("otpbridge://pair?")
    assert PairLink.parse(uri) == link


@pytest.mark.parametrize("mutate", [
    lambda u: u.replace("otpbridge://", "https://"),
    lambda u: u.replace("v=1", "v=9"),
    lambda u: u.replace("&p=47390", "&p=99999"),
])
def test_pair_link_rejects_damage(mutate):
    identity = Identity.load_or_create()
    uri = PairLink(identity.id, bytes(identity.public_key), b"\x01" * 16, "L", (), 47390,
                   identity.relay_topic).to_uri()
    with pytest.raises(ValueError):
        PairLink.parse(mutate(uri))


def test_pair_link_fits_a_small_qr_code():
    import segno

    identity = Identity.load_or_create()
    uri = PairLink(identity.id, bytes(identity.public_key), b"\x01" * 16, "My ThinkPad laptop",
                   ("192.168.100.215", "10.0.0.5"), 47390, identity.relay_topic).to_uri()
    assert segno.make(uri, error="l").version <= 9


def test_word_list():
    assert len(WORDS) == 256 and len(set(WORDS)) == 256
    assert all(w.isalpha() and w.islower() and 3 <= len(w) <= 8 for w in WORDS)
