"""Thin wrappers around libsodium (via PyNaCl). No home-made cryptography here.

- Keys: X25519 key pairs (`crypto_box_keypair`).
- Messages: `crypto_box` = X25519 + XSalsa20-Poly1305 with a random 24-byte nonce.
  It both encrypts and authenticates: only the holder of the sender's secret key can
  produce a box the recipient accepts.
- Hashes: BLAKE2b (`crypto_generichash`), with a text prefix for domain separation.

The Android app uses the same libsodium functions, so the formats match byte for byte.
"""

from __future__ import annotations

import base64
import binascii

from nacl.encoding import RawEncoder
from nacl.exceptions import CryptoError
from nacl.hash import blake2b
from nacl.public import Box, PrivateKey, PublicKey
from nacl.utils import random as random_bytes

KEY_SIZE = 32
NONCE_SIZE = Box.NONCE_SIZE  # 24
MAC_SIZE = 16  # Poly1305 tag in front of every ciphertext

__all__ = [
    "KEY_SIZE", "NONCE_SIZE", "DecryptError", "PrivateKey", "PublicKey", "b64d", "b64e",
    "box_open", "box_seal", "device_id", "generate_key", "hash_bytes", "random_bytes",
]


class DecryptError(ValueError):
    """The message was not made by the expected sender, or it was altered."""


def b64e(data: bytes) -> str:
    """URL-safe base64 without padding (fits in URLs and QR codes)."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64d(text: object, size: int | None = None, max_size: int = 4096) -> bytes:
    if not isinstance(text, str) or len(text) > max_size * 2:
        raise ValueError("expected base64 text")
    try:
        data = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("invalid base64") from None
    if size is not None and len(data) != size:
        raise ValueError(f"expected {size} bytes, got {len(data)}")
    if len(data) > max_size:
        raise ValueError("too long")
    return data


def generate_key() -> PrivateKey:
    return PrivateKey.generate()


def hash_bytes(*parts: bytes, size: int = 32) -> bytes:
    return blake2b(b"".join(parts), digest_size=size, encoder=RawEncoder)


def device_id(public_key: bytes | PublicKey) -> str:
    """Short, stable identifier of a device: 16 hex chars of BLAKE2b(public key)."""
    raw = bytes(public_key)
    return hash_bytes(b"otp-bridge/v1/id", raw, size=8).hex()


def box_seal(sender: PrivateKey, recipient: PublicKey, plaintext: bytes) -> tuple[bytes, bytes]:
    """Encrypt + authenticate. Returns (nonce, ciphertext); ciphertext = MAC || data."""
    nonce = random_bytes(NONCE_SIZE)
    return nonce, Box(sender, recipient).encrypt(plaintext, nonce).ciphertext


def box_open(recipient: PrivateKey, sender: PublicKey, nonce: bytes, ciphertext: bytes) -> bytes:
    try:
        return Box(recipient, sender).decrypt(ciphertext, nonce)
    except (CryptoError, ValueError, TypeError):
        raise DecryptError("message rejected") from None
