"""This laptop's addresses on the local network (put into the QR code and mDNS)."""

from __future__ import annotations

import ipaddress

import ifaddr

# Virtual interfaces never reachable from the phone: container/VM bridges (Linux) and
# macOS tunnels, AirDrop/AWDL, Internet Sharing bridges and the like.
_SKIP = ("lo", "docker", "br-", "veth", "virbr", "vmnet", "vboxnet", "lxc", "lxd", "podman", "cni",
         "utun", "awdl", "llw", "anpi", "bridge", "gif", "stf", "ap1")


def _interfaces() -> list[ipaddress.IPv4Interface]:
    found: list[ipaddress.IPv4Interface] = []
    for adapter in ifaddr.get_adapters():
        name = adapter.nice_name or adapter.name
        if name.startswith(_SKIP):
            continue
        for ip in adapter.ips:
            if not isinstance(ip.ip, str):  # IPv6 entries are tuples
                continue
            iface = ipaddress.IPv4Interface(f"{ip.ip}/{ip.network_prefix}")
            addr = iface.ip
            if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_unspecified:
                continue
            if all(f.ip != addr for f in found):
                found.append(iface)
    found.sort(key=lambda i: (not i.ip.is_private, int(i.ip)))
    return found


def lan_addresses() -> list[str]:
    """IPv4 addresses, home-network (private) ones first."""
    return [str(i.ip) for i in _interfaces()]


def lan_networks() -> list[str]:
    """Networks such as 192.168.0.0/24 (used for a narrow firewall rule)."""
    return list(dict.fromkeys(str(i.network) for i in _interfaces() if i.ip.is_private))
