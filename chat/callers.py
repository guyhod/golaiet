"""Where a request came from, for the limits on what strangers may try."""
import ipaddress


def address(cloudflare_says: str, direct: str) -> str:
    """The caller's address. Cloudflare writes its header (CF-Connecting-IP) itself, over whatever the caller
    sent, and the ports are open to this machine alone."""
    try:
        return str(ipaddress.ip_address(cloudflare_says))
    except ValueError:
        return direct


def network(address: str) -> str:
    """The address, and of an IPv6 one its /64: whoever has one address of those has them all."""
    known = ipaddress.ip_address(address)
    return str(ipaddress.ip_network(f"{known}/64", strict=False).network_address) if known.version == 6 else str(known)
