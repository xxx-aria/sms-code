"""This laptop's key pair and the list of paired phones.

Stored in the private data folder (mode 0700), files mode 0600, never in the repo.
The phone list holds only public keys, names and counters: no codes.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from otp_bridge import paths
from otp_bridge.crypto import PrivateKey, PublicKey, b64d, b64e, device_id, generate_key, random_bytes
from otp_bridge.fileio import atomic_write, locked

log = logging.getLogger(__name__)

FORMAT_VERSION = 1


class StoreError(RuntimeError):
    """A key or device file exists but cannot be read; never silently replaced."""


def _data_dir() -> Path:
    return paths.ensure_private_dir(paths.data_dir())


def identity_file() -> Path:
    return paths.data_dir() / "identity.json"


def devices_file() -> Path:
    return paths.data_dir() / "devices.json"


def _lock_file() -> Path:
    return paths.data_dir() / ".lock"


# ── This laptop ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class Identity:
    secret_key: PrivateKey
    relay_topic: str  # ntfy topic for stage ґ; random, so it is effectively a password

    @property
    def public_key(self) -> PublicKey:
        return self.secret_key.public_key

    @property
    def id(self) -> str:
        return device_id(self.public_key)

    def __repr__(self) -> str:  # keep the secret key out of logs and tracebacks
        return f"Identity(id={self.id!r})"

    @classmethod
    def load_or_create(cls) -> "Identity":
        _data_dir()
        with locked(_lock_file()):
            path = identity_file()
            if path.exists():
                return cls._load(path)
            identity = cls(generate_key(), "otpb-" + b64e(random_bytes(16)))
            data = {
                "version": FORMAT_VERSION,
                "secret_key": b64e(bytes(identity.secret_key)),
                "relay_topic": identity.relay_topic,
                "created": time.time(),
            }
            atomic_write(path, json.dumps(data).encode())
            log.info("Created a new key pair for this laptop (id %s)", identity.id)
            return identity

    @classmethod
    def _load(cls, path: Path) -> "Identity":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(PrivateKey(b64d(data["secret_key"], 32)), str(data["relay_topic"]))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StoreError(f"The key file {path} is damaged ({exc.__class__.__name__}).") from None


# ── Paired phones ─────────────────────────────────────────────────────


@dataclass
class Device:
    id: str
    name: str
    public_key: str  # base64url
    platform: str = "android"
    paired_at: float = field(default_factory=time.time)
    last_seen: float | None = None
    last_seq: int = 0

    @property
    def key(self) -> PublicKey:
        return PublicKey(b64d(self.public_key, 32))

    @classmethod
    def from_public_key(cls, public_key: bytes, name: str, platform: str = "android") -> "Device":
        return cls(id=device_id(public_key), name=name, public_key=b64e(public_key), platform=platform)


class DeviceStore:
    """Every operation re-reads the file under a lock, so the daemon and the `otp`
    command can both use it safely."""

    def _read(self) -> list[Device]:
        path = devices_file()
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return [Device(**d) for d in data["devices"]]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StoreError(f"The paired devices file {path} is damaged ({exc.__class__.__name__}).") from None

    def _write(self, devices: list[Device]) -> None:
        data = {"version": FORMAT_VERSION, "devices": [asdict(d) for d in devices]}
        atomic_write(devices_file(), json.dumps(data, indent=1).encode())

    def list(self) -> list[Device]:
        _data_dir()
        with locked(_lock_file()):
            return self._read()

    def get(self, device_id_: str) -> Device | None:
        return next((d for d in self.list() if d.id == device_id_), None)

    def add(self, device: Device) -> list[Device]:
        """Add or update a device. A different device with the same name (e.g. the same
        phone after reinstalling the app) is replaced. Returns the replaced devices."""
        _data_dir()
        with locked(_lock_file()):
            devices = self._read()
            existing = next((d for d in devices if d.id == device.id), None)
            if existing is not None:
                device.paired_at, device.last_seen, device.last_seq = (
                    existing.paired_at, existing.last_seen, existing.last_seq)
            replaced = [d for d in devices if d.id != device.id and d.name == device.name]
            devices = [d for d in devices if d.id != device.id and d.name != device.name] + [device]
            self._write(devices)
            return replaced

    def remove(self, device_id_: str) -> Device | None:
        _data_dir()
        with locked(_lock_file()):
            devices = self._read()
            gone = next((d for d in devices if d.id == device_id_), None)
            if gone is not None:
                self._write([d for d in devices if d.id != device_id_])
            return gone

    def accept_seq(self, device_id_: str, seq: int, now: float | None = None) -> bool:
        """Replay protection: accept only a counter higher than any seen before.
        Persisted, so it survives restarts."""
        _data_dir()
        with locked(_lock_file()):
            devices = self._read()
            device = next((d for d in devices if d.id == device_id_), None)
            if device is None or seq <= device.last_seq:
                return False
            device.last_seq = seq
            device.last_seen = now if now is not None else time.time()
            self._write(devices)
            return True
