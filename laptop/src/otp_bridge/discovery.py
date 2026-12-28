"""Finding each other on the local network with mDNS / DNS-SD ("Bonjour").

The laptop announces `_otpbridge._tcp` with its id, so the phone finds it even after
its IP address changes. The announcement holds no secrets: id, name, port and whether
pairing is open right now.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from dataclasses import dataclass
from typing import Callable

from zeroconf import IPVersion, ServiceBrowser, ServiceInfo, ServiceListener, Zeroconf
from zeroconf.asyncio import AsyncZeroconf

from otp_bridge.identity import Identity
from otp_bridge.netinfo import lan_addresses

log = logging.getLogger(__name__)

SERVICE_TYPE = "_otpbridge._tcp.local."
REFRESH_SECONDS = 30


class Advertiser:
    def __init__(self, identity: Identity, name: Callable[[], str], port: Callable[[], int]) -> None:
        self._identity = identity
        self._name = name
        self._port = port
        self._pairing = False
        self._zc: AsyncZeroconf | None = None
        self._info: ServiceInfo | None = None
        self._task: asyncio.Task | None = None
        self.error: str | None = None

    @property
    def active(self) -> bool:
        return self._info is not None

    def _build(self) -> ServiceInfo | None:
        addresses = lan_addresses()
        if not addresses:
            return None
        return ServiceInfo(
            SERVICE_TYPE,
            f"otp-bridge-{self._identity.id}.{SERVICE_TYPE}",
            addresses=[socket.inet_aton(a) for a in addresses],
            port=self._port(),
            properties={"v": "1", "id": self._identity.id, "name": self._name(),
                        "pairing": "1" if self._pairing else "0"},
            server=f"otpb-{self._identity.id}.local.",
        )

    async def start(self) -> None:
        try:
            self._zc = AsyncZeroconf(ip_version=IPVersion.V4Only)
            await self.refresh()
        except Exception as exc:  # network stack problems must not stop the service
            self.error = str(exc)
            log.error("mDNS announcement failed: %s", exc)
        self._task = asyncio.create_task(self._refresh_loop())

    async def set_pairing(self, active: bool) -> None:
        self._pairing = active
        await self.refresh()

    async def refresh(self) -> None:
        """Re-announce when the address, name, port or pairing state changed."""
        if self._zc is None:
            return
        info = self._build()
        try:
            if info is None:
                if self._info is not None:
                    await self._zc.async_unregister_service(self._info)
                    self._info = None
            elif self._info is None:
                await self._zc.async_register_service(info, allow_name_change=False)
                self._info = info
            elif (info.addresses, info.port, info.properties) != (
                    self._info.addresses, self._info.port, self._info.properties):
                await self._zc.async_update_service(info)
                self._info = info
            self.error = None
        except Exception as exc:
            self.error = str(exc)
            log.warning("mDNS refresh failed: %s", exc)

    async def _refresh_loop(self) -> None:
        while True:
            await asyncio.sleep(REFRESH_SECONDS)
            await self.refresh()

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
        if self._zc is not None:
            try:
                if self._info is not None:
                    await self._zc.async_unregister_service(self._info)
            finally:
                await self._zc.async_close()
            self._zc = None
            self._info = None


# ── Browsing (used by the fake phone; the Android app uses NsdManager) ─


@dataclass(frozen=True)
class Found:
    id: str
    name: str
    addresses: tuple[str, ...]
    port: int
    pairing: bool


def browse(seconds: float = 2.0) -> list[Found]:
    found: dict[str, Found] = {}

    class Listener(ServiceListener):
        def _resolve(self, zc: Zeroconf, type_: str, name: str) -> None:
            info = zc.get_service_info(type_, name, timeout=1500)
            if info is None or not info.properties:
                return
            props = {k.decode(): (v or b"").decode() for k, v in info.properties.items()}
            if "id" in props:
                found[props["id"]] = Found(props["id"], props.get("name", "Laptop"),
                                           tuple(info.parsed_addresses(IPVersion.V4Only)),
                                           info.port or 0, props.get("pairing") == "1")

        def add_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            self._resolve(zc, type_, name)

        def update_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            self._resolve(zc, type_, name)

        def remove_service(self, zc: Zeroconf, type_: str, name: str) -> None:
            pass

    zc = Zeroconf(ip_version=IPVersion.V4Only)
    try:
        ServiceBrowser(zc, SERVICE_TYPE, Listener())
        time.sleep(seconds)
    finally:
        zc.close()
    return list(found.values())
