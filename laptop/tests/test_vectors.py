"""The committed shared test vectors must match the current Python implementation."""

from __future__ import annotations

import json

from otp_bridge.crypto import PrivateKey, b64d
from otp_bridge.protocol import open_sealed

import vectors


def test_committed_vectors_are_up_to_date():
    committed = json.loads(vectors.OUT.read_text(encoding="utf-8"))
    fresh = vectors.build()
    # Sealed objects use random nonces; compare everything else exactly …
    for key in ("phone_pk", "laptop_pk", "phone_id", "laptop_id", "box", "sas", "pair_link", "words_digest"):
        assert committed[key] == fresh[key], f"{key} changed: run `uv run python tests/vectors.py`"
    # … and check the committed sealed objects still open.
    phone = PrivateKey(vectors._seeded("phone").encode())
    laptop_pk = PrivateKey(vectors._seeded("laptop").encode()).public_key
    assert open_sealed(phone, laptop_pk, committed["welcome"])["name"] == "linux"
    assert open_sealed(phone, laptop_pk, committed["ack"])["ack"] == 7
    assert b64d(committed["box"]["nonce"], 24) == bytes(range(24))
