from __future__ import annotations

import stat

import pytest

from otp_bridge import paths
from otp_bridge.crypto import (
    DecryptError,
    b64d,
    b64e,
    box_open,
    box_seal,
    device_id,
    generate_key,
)
from otp_bridge.identity import Device, DeviceStore, Identity, StoreError, devices_file, identity_file


def test_box_round_trip_and_authentication():
    phone, laptop, stranger = generate_key(), generate_key(), generate_key()
    nonce, ct = box_seal(phone, laptop.public_key, b"hello")
    assert box_open(laptop, phone.public_key, nonce, ct) == b"hello"
    with pytest.raises(DecryptError):  # someone else's key
        box_open(laptop, stranger.public_key, nonce, ct)
    with pytest.raises(DecryptError):  # tampered
        box_open(laptop, phone.public_key, nonce, ct[:-1] + bytes([ct[-1] ^ 1]))
    with pytest.raises(DecryptError):  # wrong nonce
        box_open(laptop, phone.public_key, bytes(24), ct)


def test_nonces_are_random():
    a, b = generate_key(), generate_key()
    assert box_seal(a, b.public_key, b"x")[0] != box_seal(a, b.public_key, b"x")[0]


def test_b64_helpers():
    assert b64d(b64e(b"\x00\xff" * 20), 40) == b"\x00\xff" * 20
    for bad in ("!!!", 123, None, "a" * 20000):
        with pytest.raises(ValueError):
            b64d(bad)
    with pytest.raises(ValueError):
        b64d(b64e(b"short"), 32)


def test_device_id_is_short_and_stable():
    key = generate_key().public_key
    assert device_id(key) == device_id(bytes(key))
    assert len(device_id(key)) == 16 and int(device_id(key), 16) >= 0


def test_identity_is_created_once_and_private():
    first = Identity.load_or_create()
    second = Identity.load_or_create()
    assert bytes(first.secret_key) == bytes(second.secret_key)
    assert first.relay_topic == second.relay_topic and first.relay_topic.startswith("otpb-")
    assert stat.S_IMODE(identity_file().stat().st_mode) == 0o600
    assert stat.S_IMODE(paths.data_dir().stat().st_mode) == 0o700
    assert b64e(bytes(first.secret_key)) not in repr(first)


def test_damaged_identity_is_not_silently_replaced():
    Identity.load_or_create()
    identity_file().write_text("{broken")
    with pytest.raises(StoreError):
        Identity.load_or_create()


def _device(name: str = "Galaxy S26 Ultra") -> Device:
    return Device.from_public_key(bytes(generate_key().public_key), name)


def test_device_store_add_list_remove():
    store = DeviceStore()
    assert store.list() == []
    phone = _device()
    assert store.add(phone) == []
    assert [d.id for d in store.list()] == [phone.id]
    assert stat.S_IMODE(devices_file().stat().st_mode) == 0o600
    assert store.get(phone.id).key == phone.key
    assert store.remove(phone.id).id == phone.id
    assert store.list() == [] and store.remove(phone.id) is None


def test_same_name_replaces_old_device():
    store = DeviceStore()
    old, new, other = _device(), _device(), _device("Pixel")
    store.add(old)
    store.add(other)
    replaced = store.add(new)
    assert [d.id for d in replaced] == [old.id]
    assert {d.id for d in store.list()} == {new.id, other.id}


def test_readding_same_device_keeps_counter():
    store = DeviceStore()
    phone = _device()
    store.add(phone)
    assert store.accept_seq(phone.id, 5)
    store.add(Device.from_public_key(b64d(phone.public_key, 32), "Renamed"))
    assert store.get(phone.id).last_seq == 5 and store.get(phone.id).name == "Renamed"


def test_counter_only_moves_forward_and_survives_restart():
    phone = _device()
    DeviceStore().add(phone)
    assert DeviceStore().accept_seq(phone.id, 1, now=100.0)
    assert DeviceStore().accept_seq(phone.id, 7)
    assert not DeviceStore().accept_seq(phone.id, 7)  # replay
    assert not DeviceStore().accept_seq(phone.id, 3)  # older
    assert not DeviceStore().accept_seq("unknown", 99)
    assert DeviceStore().get(phone.id).last_seq == 7


def test_damaged_device_file_raises():
    DeviceStore().add(_device())
    devices_file().write_text("nope")
    with pytest.raises(StoreError):
        DeviceStore().list()
