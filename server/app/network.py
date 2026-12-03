"""Student admission by transport peer IP, never client-supplied headers."""
from ipaddress import ip_address, ip_network


def parse_networks(raw):
    networks = []
    for value in raw.split(','):
        if not value.strip():
            continue
        network = ip_network(value.strip(), strict=False)
        if network.prefixlen == 0:
            raise ValueError('Student network must not allow all addresses')
        networks.append(str(network))
    return tuple(networks)


def student_peer_allowed(host, networks):
    try:
        address = ip_address(host)
    except (ValueError, TypeError):
        return False
    mapped = getattr(address, 'ipv4_mapped', None)
    if mapped is not None:
        address = mapped
    # Local relay and local development remain accessible.
    if address.is_loopback:
        return True
    return any(address in ip_network(network) for network in networks)
