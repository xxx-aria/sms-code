"""Shared test vectors: the laptop (Python) and the Android app (Kotlin) must agree.

    uv run python tests/vectors.py        # rewrites docs/test-vectors.json

The keys come from public, fixed seeds. They are TEST KEYS ONLY: anyone can derive
them, so they must never be used for anything real. test_vectors.py checks that the
committed file still matches this code; the Kotlin tests read the same file.
"""

from __future__ import annotations

import json
from pathlib import Path

from otp_bridge.crypto import PrivateKey, b64e, device_id, hash_bytes
from otp_bridge.protocol import PairLink, sas_commitment, sas_words, seal
from otp_bridge.sas_words import WORDS

OUT = Path(__file__).resolve().parents[2] / "docs" / "test-vectors.json"


def _seeded(label: str) -> PrivateKey:
    # crypto_box_seed_keypair with a public seed: deterministic and NOT secret.
    return PrivateKey.from_seed(hash_bytes(f"otp-bridge test seed: {label}".encode(), size=32))


def build() -> dict:
    phone, laptop = _seeded("phone"), _seeded("laptop")
    phone_pk, laptop_pk = bytes(phone.public_key), bytes(laptop.public_key)
    nonce = bytes(range(24))
    plaintext = '{"to":"x","seq":1,"ts":1766890000000,"code":"482913","src":"SMS"}'

    from nacl.public import Box

    raw_box = Box(phone, laptop.public_key).encrypt(plaintext.encode(), nonce).ciphertext
    welcome = seal(laptop, phone.public_key, {"ok": True, "id": device_id(laptop_pk), "name": "linux",
                                              "topic": "otpb-test", "port": 47390})
    ack = seal(laptop, phone.public_key, {"ack": 7, "result": "copied+shown", "ts": 1766890000000})
    phone_nonce, laptop_nonce = bytes([1] * 32), bytes([2] * 32)
    link = PairLink(device_id(laptop_pk), laptop_pk, bytes(range(16)), "My laptop & co",
                    ("192.168.0.215", "10.0.0.5"), 47390, "otpb-test_Topic-1")
    return {
        "_note": "TEST VECTORS ONLY. Keys are derived from public seeds; never use them for anything real.",
        "phone_seed": b64e(hash_bytes(b"otp-bridge test seed: phone", size=32)),
        "laptop_seed": b64e(hash_bytes(b"otp-bridge test seed: laptop", size=32)),
        "phone_pk": b64e(phone_pk),
        "laptop_pk": b64e(laptop_pk),
        "phone_id": device_id(phone_pk),
        "laptop_id": device_id(laptop_pk),
        "box": {"nonce": b64e(nonce), "plaintext": plaintext, "ciphertext": b64e(raw_box)},
        "welcome": welcome,
        "ack": ack,
        "sas": {
            "phone_nonce": b64e(phone_nonce),
            "laptop_nonce": b64e(laptop_nonce),
            "commit": b64e(sas_commitment(laptop_pk, phone_pk, laptop_nonce)),
            "words": sas_words(phone_pk, laptop_pk, phone_nonce, laptop_nonce),
        },
        "pair_link": {"uri": link.to_uri(), "name": link.name, "hosts": list(link.hosts), "port": link.port,
                      "topic": link.topic, "secret": b64e(link.secret)},
        "words_digest": hash_bytes(" ".join(WORDS).encode(), size=16).hex(),
    }


def render() -> str:
    return json.dumps(build(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.write_text(render(), encoding="utf-8")
    print(OUT)
