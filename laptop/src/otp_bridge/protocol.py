"""OTP Bridge wire protocol, version 1. Specification: docs/protocol.md.

Both sides live here: the laptop functions (open/verify) and the phone functions
(build), which the fake phone uses and the Android app mirrors.
All binary values are URL-safe base64 without padding; JSON is UTF-8.
"""

from __future__ import annotations

import hmac
import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

from otp_bridge.core import InvalidCode, clean_source, validate_code
from otp_bridge.crypto import (
    KEY_SIZE,
    NONCE_SIZE,
    DecryptError,
    PrivateKey,
    PublicKey,
    b64d,
    b64e,
    box_open,
    box_seal,
    device_id,
    hash_bytes,
)
from otp_bridge.identity import Device, DeviceStore, Identity
from otp_bridge.sas_words import words_for

VERSION = 1
MAX_AGE_MS = 120_000  # codes older than 2 minutes are ignored
MAX_FUTURE_MS = 30_000  # tolerance for a phone clock that runs ahead
MAX_CIPHERTEXT = 2048
SECRET_SIZE = 16
SAS_NONCE_SIZE = 32
URI_SCHEME = "otpbridge"

_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ProtocolError(ValueError):
    """A request was refused. `status` is the HTTP status, `reason` a short machine word."""

    def __init__(self, status: int, reason: str, **extra: Any) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason
        self.extra = extra


def now_ms() -> int:
    return int(time.time() * 1000)


def _dumps(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()


def _loads(data: bytes) -> dict:
    try:
        obj = json.loads(data)
    except ValueError:
        raise ProtocolError(400, "malformed") from None
    if not isinstance(obj, dict):
        raise ProtocolError(400, "malformed")
    return obj


def _field(obj: dict, name: str, kind: type) -> Any:
    value = obj.get(name)
    if not isinstance(value, kind) or isinstance(value, bool) and kind is int:
        raise ProtocolError(400, "malformed", field=name)
    return value


def field_bytes(obj: dict, name: str, size: int | None = None, max_size: int = MAX_CIPHERTEXT) -> bytes:
    try:
        return b64d(obj.get(name), size, max_size)
    except ValueError:
        raise ProtocolError(400, "malformed", field=name) from None


def check_version(obj: dict) -> None:
    if obj.get("v") != VERSION:
        raise ProtocolError(400, "unsupported-version", supported=VERSION)


def clean_name(name: object, fallback: str = "Phone") -> str:
    return clean_source(name)[:40] if isinstance(name, str) and name.strip() else fallback


# ── Boxed payloads (used in both directions) ──────────────────────────


def seal(sender: PrivateKey, recipient: PublicKey, payload: dict) -> dict:
    nonce, ct = box_seal(sender, recipient, _dumps(payload))
    return {"v": VERSION, "n": b64e(nonce), "c": b64e(ct)}


def open_sealed(recipient: PrivateKey, sender: PublicKey, envelope: dict) -> dict:
    nonce = field_bytes(envelope, "n", NONCE_SIZE)
    ct = field_bytes(envelope, "c")
    try:
        return _loads(box_open(recipient, sender, nonce, ct))
    except DecryptError:
        raise ProtocolError(403, "rejected") from None


# ── Pairing link (the QR code) ────────────────────────────────────────


@dataclass(frozen=True)
class PairLink:
    laptop_id: str
    laptop_key: bytes
    secret: bytes
    name: str
    hosts: tuple[str, ...]
    port: int
    topic: str

    def to_uri(self) -> str:
        query = urllib.parse.urlencode({
            "v": VERSION,
            "id": self.laptop_id,
            "k": b64e(self.laptop_key),
            "s": b64e(self.secret),
            "n": self.name,
            "h": ",".join(self.hosts),
            "p": self.port,
            "t": self.topic,
        })
        return f"{URI_SCHEME}://pair?{query}"

    @classmethod
    def parse(cls, uri: str) -> "PairLink":
        parsed = urllib.parse.urlsplit(uri.strip())
        if parsed.scheme != URI_SCHEME or parsed.netloc != "pair":
            raise ValueError("not an OTP Bridge pairing link")
        q = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        if q.get("v") != str(VERSION):
            raise ValueError("unsupported pairing link version")
        key = b64d(q.get("k"), KEY_SIZE)
        laptop_id = q.get("id", "")
        if not _ID_RE.match(laptop_id) or device_id(key) != laptop_id:
            raise ValueError("pairing link is damaged (id does not match key)")
        topic = q.get("t", "")
        if not _TOPIC_RE.match(topic):
            raise ValueError("pairing link has an invalid relay topic")
        port = int(q.get("p", "0"))
        if not 1 <= port <= 65535:
            raise ValueError("pairing link has an invalid port")
        hosts = tuple(h for h in q.get("h", "").split(",") if h)
        return cls(laptop_id, key, b64d(q.get("s"), SECRET_SIZE), clean_name(q.get("n"), "Laptop"),
                   hosts, port, topic)


# ── Phone side: build requests (fake phone now, Android app later) ────


def build_pair_request(phone: PrivateKey, link: PairLink, phone_name: str, platform: str = "android") -> dict:
    envelope = seal(phone, PublicKey(link.laptop_key),
                    {"secret": b64e(link.secret), "name": phone_name, "platform": platform})
    envelope["pk"] = b64e(bytes(phone.public_key))
    return envelope


def build_code(phone: PrivateKey, laptop_key: bytes, laptop_id: str, seq: int, code: str,
               source: str, ts: int | None = None) -> dict:
    envelope = seal(phone, PublicKey(laptop_key), {
        "to": laptop_id,
        "seq": seq,
        "ts": ts if ts is not None else now_ms(),
        "code": code,
        "src": source,
    })
    envelope["from"] = device_id(phone.public_key)
    return envelope


def sas_commitment(laptop_key: bytes, phone_key: bytes, laptop_nonce: bytes) -> bytes:
    return hash_bytes(b"otp-bridge/v1/sas-commit", laptop_key, phone_key, laptop_nonce)


def build_sas_start(phone: PrivateKey, code: str, phone_name: str) -> dict:
    return {"v": VERSION, "code": code, "pk": b64e(bytes(phone.public_key)), "name": phone_name}


def sas_commit_ok(laptop_key: bytes, phone_key: bytes, laptop_nonce: bytes, commit: bytes) -> bool:
    """Phone side: the laptop's revealed nonce must match what it committed to earlier."""
    return hmac.compare_digest(sas_commitment(laptop_key, phone_key, laptop_nonce), commit)


def build_sas_confirm(phone: PrivateKey, laptop_key: bytes, session: str, confirm: bool = True) -> dict:
    envelope = seal(phone, PublicKey(laptop_key), {"confirm": confirm})
    envelope["session"] = session
    return envelope


def sas_words(phone_key: bytes, laptop_key: bytes, phone_nonce: bytes, laptop_nonce: bytes) -> list[str]:
    return words_for(hash_bytes(b"otp-bridge/v1/sas", phone_key, laptop_key, phone_nonce, laptop_nonce, size=4))


# ── Laptop side: verify incoming codes ────────────────────────────────


@dataclass(frozen=True)
class CodeMessage:
    device: Device
    seq: int
    ts: int
    code: str
    source: str = field(default="")

    def __repr__(self) -> str:
        return f"CodeMessage(device={self.device.name!r}, seq={self.seq}, source={self.source!r})"


def open_code(identity: Identity, store: DeviceStore, envelope: dict, now: int | None = None) -> CodeMessage:
    """Verify and decrypt a code. Order matters: authenticity first, the counter last
    (it is only advanced for a message that passed every other check)."""
    check_version(envelope)
    sender_id = _field(envelope, "from", str)
    device = store.get(sender_id) if _ID_RE.match(sender_id) else None
    if device is None:
        raise ProtocolError(403, "unknown-device")

    inner = open_sealed(identity.secret_key, device.key, envelope)
    if inner.get("to") != identity.id:
        raise ProtocolError(403, "wrong-recipient")
    seq = _field(inner, "seq", int)
    ts = _field(inner, "ts", int)
    try:
        code = validate_code(_field(inner, "code", str))
    except InvalidCode:
        raise ProtocolError(400, "malformed", field="code") from None
    source = clean_source(inner.get("src") if isinstance(inner.get("src"), str) else "Phone")

    now = now if now is not None else now_ms()
    if ts < now - MAX_AGE_MS or ts > now + MAX_FUTURE_MS:
        raise ProtocolError(422, "stale", now=now)
    if not store.accept_seq(device.id, seq, now / 1000):
        raise ProtocolError(409, "replay")
    return CodeMessage(device, seq, ts, code, source)


# ── Laptop side: pairing request from a QR scan ───────────────────────


def open_pair_request(identity: Identity, envelope: dict) -> tuple[bytes, dict]:
    check_version(envelope)
    phone_key = field_bytes(envelope, "pk", KEY_SIZE)
    inner = open_sealed(identity.secret_key, PublicKey(phone_key), envelope)
    return phone_key, inner


def secret_matches(expected: bytes, inner: dict) -> bool:
    try:
        given = b64d(inner.get("secret"), SECRET_SIZE)
    except ValueError:
        return False
    return hmac.compare_digest(given, expected)
