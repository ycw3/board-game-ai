"""Finds the address phones should use.

Laptops often have several (VPNs, virtual machines), so likely Wi-Fi ones go first.
"""

import ipaddress
import re

import ifaddr

VIRTUAL = re.compile(
    r"^(docker|br-|veth|virbr|vmnet|vboxnet|utun|tun|tap|wg|tailscale|zt|llw|awdl|bridge)|vEthernet|VirtualBox|VMware|WSL|Hyper-V",
    re.IGNORECASE,
)


def rank(found: list[tuple[str, str]]) -> list[str]:
    """Sort (adapter name, IPv4 address) pairs, best guess first."""

    def score(item: tuple[str, str]) -> int:
        name, address = item
        ip = ipaddress.ip_address(address)
        return (0 if VIRTUAL.search(name) else 4) + (2 if ip.is_private else 0) - (8 if ip.is_link_local else 0)

    usable = [f for f in found if not ipaddress.ip_address(f[1]).is_loopback]
    return [address for _, address in sorted(usable, key=score, reverse=True)]


def addresses() -> list[str]:
    return rank([(a.nice_name, ip.ip) for a in ifaddr.get_adapters() for ip in a.ips if ip.is_IPv4])
