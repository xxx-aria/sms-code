"""A pretend phone for testing without the Android app (`otp dev fake-phone …`).

It speaks exactly the protocol the Android app will speak, so it doubles as the
reference implementation for stage в. Its own key and paired laptops live in a
separate dev file; it never stores codes.
"""

from __future__ import annotations

import json
import secrets
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from otp_bridge import paths
from otp_bridge.crypto import PrivateKey, PublicKey, b64d, b64e, generate_key, random_bytes
from otp_bridge.fileio import atomic_write
from otp_bridge.protocol import (
    SAS_NONCE_SIZE,
    PairLink,
    ProtocolError,
    build_code,
    build_pair_request,
    build_sas_confirm,
    build_sas_start,
    now_ms,
    open_sealed,
    sas_commit_ok,
    sas_words,
)

TIMEOUT = 3
CONFIRM_TIMEOUT = 130
DEFAULT_RELAY = "https://ntfy.sh"


class PhoneError(RuntimeError):
    pass


def state_file() -> Path:
    return paths.data_dir() / "dev-fake-phone.json"


@dataclass
class Laptop:
    id: str
    name: str
    key: str  # base64url
    hosts: list[str]
    port: int
    topic: str
    relay: str = DEFAULT_RELAY

    @property
    def raw_key(self) -> bytes:
        return b64d(self.key, 32)


@dataclass
class Outcome:
    laptop: str
    ok: bool
    detail: str


@dataclass
class FakePhone:
    secret_key: str
    name: str = "Fake phone"
    seq: int = 0
    laptops: list[Laptop] = field(default_factory=list)

    # ── Storage ───────────────────────────────────────────────────────

    @classmethod
    def load(cls) -> "FakePhone":
        try:
            data = json.loads(state_file().read_text(encoding="utf-8"))
            data["laptops"] = [Laptop(**laptop) for laptop in data.get("laptops", [])]
            return cls(**data)
        except FileNotFoundError:
            return cls(secret_key=b64e(bytes(generate_key())))

    def save(self) -> None:
        paths.ensure_private_dir(paths.data_dir())
        atomic_write(state_file(), json.dumps(asdict(self), indent=1).encode())

    @staticmethod
    def forget() -> None:
        state_file().unlink(missing_ok=True)

    @property
    def key(self) -> PrivateKey:
        return PrivateKey(b64d(self.secret_key, 32))

    def _remember(self, laptop: Laptop) -> None:
        self.laptops = [l for l in self.laptops if l.id != laptop.id] + [laptop]
        self.save()

    # ── Pairing ───────────────────────────────────────────────────────

    def pair_qr(self, uri: str, host: str | None = None) -> Laptop:
        link = PairLink.parse(uri)
        hosts = [host] if host else list(link.hosts)
        status, body, used = _post_any(hosts, link.port, "/v1/pair", build_pair_request(self.key, link, self.name))
        if status != 200:
            raise PhoneError(_explain(status, body))
        welcome = open_sealed(self.key, PublicKey(link.laptop_key), body)
        laptop = Laptop(link.laptop_id, welcome.get("name", link.name), b64e(link.laptop_key),
                        _hosts_first(used, link.hosts), link.port, welcome.get("topic", link.topic),
                        welcome.get("relay", DEFAULT_RELAY))
        self._remember(laptop)
        return laptop

    def pair_code(self, code: str, host: str, port: int, confirm: Callable[[list[str]], bool]) -> Laptop:
        base = f"http://{host}:{port}"
        status, started = _post(f"{base}/v1/pair/sas/start", build_sas_start(self.key, code, self.name))
        if status != 200:
            raise PhoneError(_explain(status, started))
        laptop_key = b64d(started["pk"], 32)
        nonce = random_bytes(SAS_NONCE_SIZE)
        status, reveal = _post(f"{base}/v1/pair/sas/reveal",
                               {"v": 1, "session": started["session"], "nonce": b64e(nonce)})
        if status != 200:
            raise PhoneError(_explain(status, reveal))
        laptop_nonce = b64d(reveal["nonce"], SAS_NONCE_SIZE)
        if not sas_commit_ok(laptop_key, bytes(self.key.public_key), laptop_nonce, b64d(started["commit"], 32)):
            raise PhoneError("The laptop broke its commitment: possible attack. Pairing stopped.")
        words = sas_words(bytes(self.key.public_key), laptop_key, nonce, laptop_nonce)

        matches = confirm(words)
        envelope = build_sas_confirm(self.key, laptop_key, started["session"], matches)
        status, body = _post(f"{base}/v1/pair/sas/confirm", envelope, timeout=CONFIRM_TIMEOUT)
        if not matches:
            raise PhoneError("You said the words did not match. Pairing stopped.")
        if status != 200:
            raise PhoneError(_explain(status, body))
        welcome = open_sealed(self.key, PublicKey(laptop_key), body)
        laptop = Laptop(welcome["id"], welcome.get("name", "Laptop"), b64e(laptop_key), [host],
                        int(welcome.get("port", port)), welcome.get("topic", ""), welcome.get("relay", DEFAULT_RELAY))
        self._remember(laptop)
        return laptop

    # ── Sending codes ─────────────────────────────────────────────────

    def next_seq(self) -> int:
        self.seq += 1
        self.save()
        return self.seq

    def envelope_for(self, laptop: Laptop, code: str, source: str, age: int = 0) -> dict:
        return build_code(self.key, laptop.raw_key, laptop.id, self.next_seq(), code, source,
                          ts=now_ms() - age * 1000)

    def deliver(self, laptop: Laptop, envelope: dict, extra_hosts: list[str] = ()) -> Outcome:
        hosts = list(dict.fromkeys([*extra_hosts, *laptop.hosts]))
        try:
            status, body, _ = _post_any(hosts, laptop.port, "/v1/code", envelope)
        except PhoneError as exc:
            return Outcome(laptop.name, False, str(exc))
        if status == 200:
            try:
                ack = open_sealed(self.key, PublicKey(laptop.raw_key), body)
            except ProtocolError:
                return Outcome(laptop.name, False, "the answer was not signed by this laptop")
            return Outcome(laptop.name, True, f"accepted ({ack.get('result')})")
        return Outcome(laptop.name, False, _explain(status, body))

    def deliver_relay(self, laptop: Laptop, envelope: dict) -> Outcome:
        """Post the same encrypted envelope to the laptop's ntfy topic (no receipt comes back)."""
        if not laptop.topic:
            return Outcome(laptop.name, False, "no relay topic known for this laptop")
        request = urllib.request.Request(
            f"{laptop.relay}/{laptop.topic}", data=json.dumps(envelope, separators=(",", ":")).encode(),
            headers={"Firebase": "no", "User-Agent": "otp-bridge-fake-phone"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                ok = resp.status == 200
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return Outcome(laptop.name, False, f"relay unreachable ({getattr(exc, 'reason', exc)})")
        return Outcome(laptop.name, ok, "sent via the relay (no receipt)" if ok else "relay refused it")

    def send(self, code: str, source: str, age: int = 0, discovered: dict[str, list[str]] | None = None,
             via: str = "auto") -> list[Outcome]:
        """via: "auto" (direct, then the relay if that fails), "lan" or "relay"."""
        if not self.laptops:
            raise PhoneError("This fake phone is not paired with any laptop yet.")
        discovered = discovered or {}
        outcomes = []
        for laptop in self.laptops:
            envelope = self.envelope_for(laptop, code, source, age)
            if via == "relay":
                outcomes.append(self.deliver_relay(laptop, envelope))
                continue
            outcome = self.deliver(laptop, envelope, discovered.get(laptop.id, []))
            if via == "auto" and not outcome.ok and outcome.detail.startswith("cannot reach"):
                outcome = self.deliver_relay(laptop, envelope)
            outcomes.append(outcome)
        return outcomes


def random_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


# ── HTTP helpers ──────────────────────────────────────────────────────


def _post(url: str, body: dict, timeout: float = TIMEOUT) -> tuple[int, dict]:
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except ValueError:
            return exc.code, {}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise PhoneError(f"cannot reach {url.split('/v1')[0]} ({getattr(exc, 'reason', exc)})") from None


def _post_any(hosts: list[str], port: int, path: str, body: dict) -> tuple[int, dict, str]:
    errors = []
    for host in hosts:
        try:
            status, reply = _post(f"http://{host}:{port}{path}", body)
            return status, reply, host
        except PhoneError as exc:
            errors.append(str(exc))
    raise PhoneError("; ".join(errors) or "no address known for this laptop")


def _hosts_first(first: str, hosts: tuple[str, ...]) -> list[str]:
    return list(dict.fromkeys([first, *hosts]))


_EXPLAIN = {
    "unknown-device": "the laptop does not know this phone (not paired, or unpaired)",
    "rejected": "refused by the laptop (bad signature or wrong secret)",
    "wrong-recipient": "the message was meant for another laptop",
    "stale": "refused: the code is older than 2 minutes (or the clocks differ)",
    "replay": "refused: this message was already received (replay protection)",
    "not-pairing": "the laptop is not in pairing mode (run otp pair there)",
    "wrong-code": "wrong pairing code",
    "busy": "another phone is pairing right now",
    "timeout": "the laptop did not answer in time",
    "rate-limited": "too many refused requests, wait a minute",
}


def _explain(status: int, body: dict) -> str:
    reason = body.get("error", f"HTTP {status}")
    text = _EXPLAIN.get(reason, reason)
    if reason == "wrong-code" and "attempts_left" in body:
        text += f" ({body['attempts_left']} attempts left)"
    return text
