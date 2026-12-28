"""Pairing a phone with this laptop (laptop side). Started by `otp pair`.

Two ways, both one-time and valid for 5 minutes:

1. QR code: the phone scans the laptop's public key and a random secret, then sends
   its own public key in a box that proves it knows the secret.
2. Backup code (typed by hand, same Wi-Fi): a short code finds the pairing session;
   security comes from comparing four words on both screens. The laptop commits to
   its random nonce before seeing the phone's, so an attacker in the middle gets a
   single 1-in-4-billion guess (the numeric-comparison idea used by Bluetooth).
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from otp_bridge.crypto import KEY_SIZE, PublicKey, b64e, random_bytes
from otp_bridge.identity import Device, DeviceStore, Identity
from otp_bridge.protocol import (
    SAS_NONCE_SIZE,
    SECRET_SIZE,
    PairLink,
    ProtocolError,
    field_bytes,
    check_version,
    clean_name,
    open_pair_request,
    open_sealed,
    sas_commitment,
    sas_words,
    seal,
    secret_matches,
)

log = logging.getLogger(__name__)

PAIR_TTL = 300  # seconds
MAX_ATTEMPTS = 5  # wrong secrets / codes before the session is closed
CONFIRM_TIMEOUT = 120  # how long the phone waits for the laptop's answer


class State(str, Enum):
    WAITING = "waiting"  # showing QR + code
    CONFIRM = "confirm"  # backup-code pairing: words shown, waiting for decisions
    PAIRED = "paired"
    FAILED = "failed"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


def format_code(code: str) -> str:
    return f"{code[:3]}-{code[3:]}"


@dataclass
class SasRun:
    session: str
    phone_key: bytes
    phone_name: str
    laptop_nonce: bytes
    phone_nonce: bytes | None = None
    words: list[str] | None = None
    phone_confirmed: bool = False
    laptop_accepted: bool | None = None
    decided: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass
class Session:
    secret: bytes
    code: str  # 6 digits
    expires: float
    id: str = field(default_factory=lambda: secrets.token_hex(4))  # lets a window notice a restart
    state: State = State.WAITING
    attempts_left: int = MAX_ATTEMPTS
    sas: SasRun | None = None
    paired: Device | None = None
    replaced: list[str] = field(default_factory=list)
    error: str | None = None


class PairingManager:
    def __init__(
        self,
        identity: Identity,
        store: DeviceStore,
        name: Callable[[], str],
        hosts: Callable[[], list[str]],
        port: Callable[[], int],
        on_change: Callable[[bool], None] = lambda _active: None,
        clock: Callable[[], float] = time.monotonic,
        relay_server: Callable[[], str] = lambda: "https://ntfy.sh",
    ) -> None:
        self._identity = identity
        self._store = store
        self._name = name
        self._hosts = hosts
        self._port = port
        self._on_change = on_change
        self._clock = clock
        self._relay_server = relay_server
        self._session: Session | None = None

    # ── Control (from the `otp pair` command via the control socket) ───

    @property
    def active(self) -> bool:
        s = self._current()
        return s is not None and s.state in (State.WAITING, State.CONFIRM)

    def start(self) -> dict:
        self.cancel()
        self._session = Session(
            secret=random_bytes(SECRET_SIZE),
            code=f"{secrets.randbelow(1_000_000):06d}",
            expires=self._clock() + PAIR_TTL,
        )
        self._on_change(True)
        log.info("Pairing started")
        return self.status()

    def link(self) -> PairLink:
        s = self._require()
        return PairLink(self._identity.id, bytes(self._identity.public_key), s.secret, self._name(),
                        tuple(self._hosts()), self._port(), self._identity.relay_topic)

    def status(self) -> dict:
        s = self._current()
        if s is None:
            return {"state": "none"}
        out: dict = {
            "session": s.id,
            "state": s.state.value,
            "remaining": max(0, int(s.expires - self._clock())),
            "attempts_left": s.attempts_left,
        }
        if s.state in (State.WAITING, State.CONFIRM):
            out["code"] = format_code(s.code)
            out["uri"] = self.link().to_uri()
        if s.sas is not None:
            out["phone_name"] = s.sas.phone_name
            if s.sas.words:
                out["words"] = s.sas.words
            out["phone_confirmed"] = s.sas.phone_confirmed
            out["laptop_accepted"] = s.sas.laptop_accepted
        if s.paired is not None:
            out["paired"] = {"name": s.paired.name, "id": s.paired.id}
            out["replaced"] = s.replaced
        if s.error:
            out["error"] = s.error
        return out

    def decide(self, accept: bool) -> dict:
        """The laptop user's answer to "do the words match?"."""
        s = self._current()
        if s is None or s.state is not State.CONFIRM or s.sas is None:
            return self.status()
        s.sas.laptop_accepted = accept
        if not accept:
            self._fail(s, "You said the words did not match. Pairing was stopped.")
        elif s.sas.phone_confirmed:
            self._complete_sas(s)
        s.sas.decided.set()
        return self.status()

    def cancel(self) -> None:
        s = self._session
        if s is not None and s.state in (State.WAITING, State.CONFIRM):
            s.state = State.CANCELLED
            if s.sas is not None:
                s.sas.decided.set()
            self._on_change(False)
            log.info("Pairing cancelled")

    # ── Network: QR pairing ───────────────────────────────────────────

    def handle_qr(self, envelope: dict) -> dict:
        s = self._require_state(State.WAITING)
        phone_key, inner = open_pair_request(self._identity, envelope)
        if not secret_matches(s.secret, inner):
            self._wrong_attempt(s)
            raise ProtocolError(403, "rejected")
        device = Device.from_public_key(phone_key, clean_name(inner.get("name")),
                                        clean_name(inner.get("platform"), "android"))
        self._finish(s, device)
        return seal(self._identity.secret_key, PublicKey(phone_key), self._welcome())

    # ── Network: backup-code pairing with word check ──────────────────

    def handle_sas_start(self, body: dict) -> dict:
        check_version(body)
        s = self._require_state(State.WAITING)
        if s.sas is not None:
            raise ProtocolError(409, "busy")
        given = "".join(ch for ch in str(body.get("code", "")) if ch.isdigit())
        if not hmac.compare_digest(given.encode(), s.code.encode()):
            self._wrong_attempt(s)
            raise ProtocolError(403, "wrong-code", attempts_left=s.attempts_left)
        phone_key = field_bytes(body, "pk", KEY_SIZE)
        s.sas = SasRun(session=secrets.token_hex(8), phone_key=phone_key,
                       phone_name=clean_name(body.get("name")), laptop_nonce=random_bytes(SAS_NONCE_SIZE))
        laptop_key = bytes(self._identity.public_key)
        return {
            "v": 1,
            "session": s.sas.session,
            "pk": b64e(laptop_key),
            "commit": b64e(sas_commitment(laptop_key, phone_key, s.sas.laptop_nonce)),
        }

    def handle_sas_reveal(self, body: dict) -> dict:
        s, run = self._sas_run(body)
        if run.phone_nonce is not None:
            raise ProtocolError(409, "busy")
        run.phone_nonce = field_bytes(body, "nonce", SAS_NONCE_SIZE)
        run.words = sas_words(run.phone_key, bytes(self._identity.public_key), run.phone_nonce, run.laptop_nonce)
        s.state = State.CONFIRM
        return {"v": 1, "nonce": b64e(run.laptop_nonce)}

    async def handle_sas_confirm(self, body: dict) -> dict:
        s, run = self._sas_run(body, need_words=True)
        inner = open_sealed(self._identity.secret_key, PublicKey(run.phone_key), body)
        if inner.get("confirm") is not True:
            self._fail(s, "The phone said the words did not match. Pairing was stopped.")
            run.decided.set()
            raise ProtocolError(403, "rejected")
        run.phone_confirmed = True
        if run.laptop_accepted:
            self._complete_sas(s)
        else:
            timeout = max(1.0, min(CONFIRM_TIMEOUT, s.expires - self._clock()))
            try:
                await asyncio.wait_for(run.decided.wait(), timeout)
            except asyncio.TimeoutError:
                raise ProtocolError(408, "timeout") from None
        if s.state is not State.PAIRED:
            raise ProtocolError(403, "rejected")
        return seal(self._identity.secret_key, PublicKey(run.phone_key), self._welcome())

    def handle_sas_cancel(self, body: dict) -> dict:
        s, run = self._sas_run(body)
        self._fail(s, "The phone cancelled pairing.")
        run.decided.set()
        return {"v": 1, "ok": True}

    # ── Internals ─────────────────────────────────────────────────────

    def _current(self) -> Session | None:
        s = self._session
        if s is not None and s.state in (State.WAITING, State.CONFIRM) and self._clock() > s.expires:
            s.state = State.EXPIRED
            if s.sas is not None:
                s.sas.decided.set()
            self._on_change(False)
        return s

    def _require(self) -> Session:
        s = self._current()
        if s is None:
            raise ProtocolError(409, "not-pairing")
        return s

    def _require_state(self, state: State) -> Session:
        s = self._current()
        if s is None or s.state is not state:
            raise ProtocolError(409, "not-pairing")
        return s

    def _sas_run(self, body: dict, need_words: bool = False) -> tuple[Session, SasRun]:
        s = self._current()
        if s is not None and s.sas is not None and s.state is State.FAILED:
            raise ProtocolError(403, "rejected")
        if s is None or s.state not in (State.WAITING, State.CONFIRM) or s.sas is None:
            raise ProtocolError(409, "not-pairing")
        if not hmac.compare_digest(str(body.get("session", "")), s.sas.session):
            raise ProtocolError(403, "rejected")
        if need_words and s.sas.words is None:
            raise ProtocolError(409, "not-ready")
        return s, s.sas

    def _wrong_attempt(self, s: Session) -> None:
        s.attempts_left -= 1
        log.warning("Pairing attempt rejected (%d left)", s.attempts_left)
        if s.attempts_left <= 0:
            self._fail(s, "Too many wrong attempts. Pairing was stopped for safety.")

    def _fail(self, s: Session, message: str) -> None:
        s.state = State.FAILED
        s.error = message
        self._on_change(False)

    def _complete_sas(self, s: Session) -> None:
        run = s.sas
        self._finish(s, Device.from_public_key(run.phone_key, run.phone_name))

    def _finish(self, s: Session, device: Device) -> None:
        s.replaced = [d.name for d in self._store.add(device)]
        s.paired = device
        s.state = State.PAIRED
        self._on_change(False)
        log.info("Paired with %s (id %s)", device.name, device.id)

    def _welcome(self) -> dict:
        return {"ok": True, "id": self._identity.id, "name": self._name(),
                "topic": self._identity.relay_topic, "relay": self._relay_server(), "port": self._port()}

