"""This laptop's addresses on the local network (put into the QR code and mDNS)."""

from __future__ import annotations

import ipaddress

import ifaddr

# Virtual bridges of containers and VMs: never reachable from the phone.
_SKIP = ("lo", "docker", "br-", "veth", "virbr", "vmnet", "vboxnet", "lxc", "lxd", "podman", "cni")


def lan_addresses() -> list[str]:
    """IPv4 addresses, home-network (private) ones first."""
    found: list[ipaddress.IPv4Address] = []
    for adapter in ifaddr.get_adapters():
        name = adapter.nice_name or adapter.name
        if name.startswith(_SKIP):
            continue
        for ip in adapter.ips:
            if not isinstance(ip.ip, str):  # IPv6 entries are tuples
                continue
            addr = ipaddress.IPv4Address(ip.ip)
            if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
                continue
            if addr not in found:
                found.append(addr)
    found.sort(key=lambda a: (not a.is_private, int(a)))
    return [str(a) for a in found]
