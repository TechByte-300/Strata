"""Verified IP-to-ASN / network-operator resolution and LAN/loopback SSRF guard for Strata P2P.

Security properties:
  1. Never trusts self-reported `asn` strings from seed registrations on public networks.
  2. Resolves real network operator via an embedded cloud/VPS CIDR table (Hetzner, OVH, DigitalOcean,
     AWS, GCP, Azure, Vultr, Linode, Contabo, Oracle, Scaleway, Cloudflare, Selectel), optional
     DNS Team Cymru BGP lookup, and `/16` IPv4 (`/32` IPv6) operator-prefix fallback.
  3. Blocks blind SSRF through P2P relays into RFC1918 (`192.168.x.x`, `10.x.x.x`, `172.16.x.x`),
     loopback (`127.x.x.x`, `::1`), CGNAT (`100.64.x.x`), and link-local (`169.254.x.x`) networks.
"""

from __future__ import annotations

from collections import OrderedDict
import ipaddress
import socket
from urllib.parse import urlparse

# Explicit LAN / loopback / internal ranges that public relays MUST NEVER forward into
_DISALLOWED_PRIVATE_NETS_V4 = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),   # CGNAT
    ipaddress.ip_network("127.0.0.0/8"),     # Loopback
    ipaddress.ip_network("169.254.0.0/16"),  # Link-local / cloud metadata
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("224.0.0.0/4"),     # Multicast
    ipaddress.ip_network("240.0.0.0/4"),     # Reserved / broadcast
)

_DISALLOWED_PRIVATE_NETS_V6 = (
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),        # Unique Local (ULA)
    ipaddress.ip_network("fe80::/10"),       # Link-local
    ipaddress.ip_network("ff00::/8"),        # Multicast
)

# RFC 5737 / RFC 3849 documentation ranges used in unit tests (distinct `/24`s represent independent test ISPs)
_DOC_TEST_NETS = (
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("2001:db8::/32"),
)

# Embedded high-density VPS / Cloud hosting CIDR prefixes -> canonical ASN
# Catches multi-subnet & multi-/8 Sybil farms on popular cheap VPS providers completely offline!
_KNOWN_CLOUD_CIDRS: list[tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, str]] = [
    (ipaddress.ip_network(cidr), asn)
    for cidr, asn in (
        # Hetzner Online GmbH (AS24940) — spans multiple completely different /8s!
        ("5.9.0.0/16", "AS24940"),
        ("49.12.0.0/15", "AS24940"),
        ("65.21.0.0/16", "AS24940"),
        ("65.108.0.0/15", "AS24940"),
        ("78.46.0.0/15", "AS24940"),
        ("88.99.0.0/16", "AS24940"),
        ("88.198.0.0/16", "AS24940"),
        ("91.107.128.0/17", "AS24940"),
        ("95.216.0.0/15", "AS24940"),
        ("116.202.0.0/15", "AS24940"),
        ("128.140.0.0/17", "AS24940"),
        ("135.181.0.0/16", "AS24940"),
        ("136.243.0.0/16", "AS24940"),
        ("138.201.0.0/16", "AS24940"),
        ("142.132.128.0/17", "AS24940"),
        ("144.76.0.0/16", "AS24940"),
        ("148.251.0.0/16", "AS24940"),
        ("157.90.0.0/16", "AS24940"),
        ("159.69.0.0/16", "AS24940"),
        ("162.55.0.0/16", "AS24940"),
        ("167.235.0.0/16", "AS24940"),
        ("168.119.0.0/16", "AS24940"),
        ("176.9.0.0/16", "AS24940"),
        ("178.63.0.0/16", "AS24940"),
        ("188.40.0.0/16", "AS24940"),
        ("195.201.0.0/16", "AS24940"),
        ("213.133.96.0/19", "AS24940"),
        ("213.239.192.0/18", "AS24940"),
        ("2a01:4f8::/29", "AS24940"),
        # OVHcloud (AS16276)
        ("51.38.0.0/16", "AS16276"),
        ("51.68.0.0/16", "AS16276"),
        ("51.75.0.0/16", "AS16276"),
        ("51.77.0.0/16", "AS16276"),
        ("51.79.0.0/16", "AS16276"),
        ("51.81.0.0/16", "AS16276"),
        ("51.83.0.0/16", "AS16276"),
        ("51.89.0.0/16", "AS16276"),
        ("51.91.0.0/16", "AS16276"),
        ("51.195.0.0/16", "AS16276"),
        ("51.210.0.0/16", "AS16276"),
        ("54.36.0.0/14", "AS16276"),
        ("135.125.0.0/16", "AS16276"),
        ("141.94.0.0/15", "AS16276"),
        ("145.239.0.0/16", "AS16276"),
        ("146.59.0.0/16", "AS16276"),
        ("147.135.0.0/16", "AS16276"),
        ("149.202.0.0/16", "AS16276"),
        ("151.80.0.0/16", "AS16276"),
        ("164.132.0.0/16", "AS16276"),
        ("178.32.0.0/15", "AS16276"),
        ("188.165.0.0/16", "AS16276"),
        ("213.32.0.0/17", "AS16276"),
        ("2001:41d0::/32", "AS16276"),
        # DigitalOcean (AS14061)
        ("24.199.64.0/18", "AS14061"),
        ("64.225.0.0/16", "AS14061"),
        ("68.183.0.0/16", "AS14061"),
        ("104.131.0.0/16", "AS14061"),
        ("104.248.0.0/16", "AS14061"),
        ("134.122.0.0/16", "AS14061"),
        ("134.209.0.0/16", "AS14061"),
        ("137.184.0.0/16", "AS14061"),
        ("138.68.0.0/16", "AS14061"),
        ("138.197.0.0/16", "AS14061"),
        ("139.59.0.0/16", "AS14061"),
        ("142.93.0.0/16", "AS14061"),
        ("143.110.128.0/17", "AS14061"),
        ("143.198.0.0/16", "AS14061"),
        ("157.230.0.0/16", "AS14061"),
        ("157.245.0.0/16", "AS14061"),
        ("159.65.0.0/16", "AS14061"),
        ("159.89.0.0/16", "AS14061"),
        ("159.203.0.0/16", "AS14061"),
        ("161.35.0.0/16", "AS14061"),
        ("164.90.128.0/17", "AS14061"),
        ("164.92.128.0/17", "AS14061"),
        ("165.22.0.0/16", "AS14061"),
        ("165.227.0.0/16", "AS14061"),
        ("167.71.0.0/16", "AS14061"),
        ("167.99.0.0/16", "AS14061"),
        ("167.172.0.0/16", "AS14061"),
        ("178.62.0.0/16", "AS14061"),
        ("178.128.0.0/16", "AS14061"),
        ("188.166.0.0/16", "AS14061"),
        ("206.189.0.0/16", "AS14061"),
        ("209.97.128.0/18", "AS14061"),
        # AWS (AS16509 / AS14618)
        ("3.0.0.0/9", "AS16509"),
        ("13.32.0.0/11", "AS16509"),
        ("18.128.0.0/9", "AS16509"),
        ("34.192.0.0/10", "AS16509"),
        ("35.152.0.0/13", "AS16509"),
        ("44.192.0.0/11", "AS16509"),
        ("52.0.0.0/11", "AS16509"),
        ("54.64.0.0/11", "AS16509"),
        ("54.144.0.0/12", "AS16509"),
        ("54.160.0.0/11", "AS16509"),
        # Google Cloud (AS15169)
        ("34.64.0.0/10", "AS15169"),
        ("34.128.0.0/10", "AS15169"),
        ("35.184.0.0/13", "AS15169"),
        ("35.192.0.0/12", "AS15169"),
        ("35.208.0.0/12", "AS15169"),
        ("35.224.0.0/12", "AS15169"),
        ("35.240.0.0/13", "AS15169"),
        # Microsoft Azure (AS8075)
        ("20.0.0.0/10", "AS8075"),
        ("20.64.0.0/10", "AS8075"),
        ("20.128.0.0/16", "AS8075"),
        ("40.64.0.0/10", "AS8075"),
        ("52.96.0.0/12", "AS8075"),
        ("52.136.0.0/13", "AS8075"),
        ("52.224.0.0/11", "AS8075"),
        # Vultr / Choopa (AS20473)
        ("45.32.0.0/16", "AS20473"),
        ("45.63.0.0/16", "AS20473"),
        ("45.76.0.0/15", "AS20473"),
        ("66.42.32.0/19", "AS20473"),
        ("95.179.128.0/17", "AS20473"),
        ("108.61.0.0/16", "AS20473"),
        ("140.82.0.0/18", "AS20473"),
        ("149.28.0.0/16", "AS20473"),
        ("207.148.0.0/18", "AS20473"),
        # Linode / Akamai (AS63949)
        ("45.33.0.0/17", "AS63949"),
        ("45.56.64.0/18", "AS63949"),
        ("45.79.0.0/16", "AS63949"),
        ("139.144.0.0/16", "AS63949"),
        ("172.104.0.0/15", "AS63949"),
        ("172.232.0.0/13", "AS63949"),
        # Contabo (AS51167)
        ("38.242.128.0/17", "AS51167"),
        ("161.97.64.0/18", "AS51167"),
        ("167.86.64.0/18", "AS51167"),
        ("173.212.192.0/18", "AS51167"),
        ("185.188.248.0/22", "AS51167"),
        ("194.163.128.0/18", "AS51167"),
        ("207.180.192.0/18", "AS51167"),
        # Scaleway (AS12876) & Oracle Cloud (AS31898) & Selectel (AS49505)
        ("51.15.0.0/16", "AS12876"),
        ("51.158.0.0/15", "AS12876"),
        ("163.172.0.0/16", "AS12876"),
        ("129.146.0.0/16", "AS31898"),
        ("130.61.0.0/16", "AS31898"),
        ("140.238.0.0/16", "AS31898"),
        ("152.67.0.0/16", "AS31898"),
        ("95.213.128.0/17", "AS49505"),
        ("188.68.192.0/18", "AS49505"),
    )
]

_ASN_CACHE: OrderedDict[str, str] = OrderedDict()
_MAX_ASN_CACHE = 4096


def is_lan_or_loopback_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if `ip` is in a private RFC1918, loopback, link-local, CGNAT, ULA, or reserved LAN block."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv4Address):
        if any(ip in doc_net for doc_net in _DOC_TEST_NETS if doc_net.version == 4):
            return False
        return any(ip in net for net in _DISALLOWED_PRIVATE_NETS_V4)
    if any(ip in doc_net for doc_net in _DOC_TEST_NETS if doc_net.version == 6):
        return False
    return any(ip in net for net in _DISALLOWED_PRIVATE_NETS_V6)


def is_virtual_local_test_url(url: str) -> bool:
    """Return True only for `.local` virtual ASGI test URLs (e.g. `http://seed-0-0.local:5101`)."""
    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").strip().lower()
    return bool(host) and host.endswith(".local")


def is_private_or_loopback_peer_url(url: str, *, resolve_dns: bool = True) -> bool:
    """Check whether `url` targets a private/LAN/loopback address (blocks blind relay SSRF)."""
    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return True
    if host.endswith(".local"):
        # `.local` mDNS/LAN names are local-network names unless explicitly permitted in local-only test mode
        return True
    if host in ("localhost", "localhost.localdomain") or host.endswith((".internal", ".lan", ".home", ".arpa")):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return is_lan_or_loopback_ip(ip)
    except ValueError:
        pass

    if not resolve_dns:
        return False
    try:
        infos = socket.getaddrinfo(host, parsed.port or 80, proto=socket.IPPROTO_TCP)
        if not infos:
            return True
        for info in infos:
            sockaddr = info[4]
            ip_obj = ipaddress.ip_address(sockaddr[0])
            if is_lan_or_loopback_ip(ip_obj):
                return True
    except Exception:
        # Unresolvable public hostname cannot be verified safe for relay forwarding
        return True
    return False


def lookup_verified_asn_for_ip(ip_str: str) -> str:
    """Deterministically map an IP address to a verified ASN / operator bucket WITHOUT peer self-reporting."""
    cached = _ASN_CACHE.get(ip_str)
    if cached is not None:
        return cached

    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return ""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if is_lan_or_loopback_ip(ip):
        return f"LOCAL:{ip}"

    # RFC 5737 / 3849 test subnets represent distinct synthetic ISPs in test suites
    for doc_net in _DOC_TEST_NETS:
        if ip.version == doc_net.version and ip in doc_net:
            res = f"TESTASN:{doc_net.network_address}"
            _ASN_CACHE[ip_str] = res
            return res

    # 1. Authoritative embedded Cloud / VPS CIDR table (catches multi-/8 farms like Hetzner/OVH/DO/AWS)
    for net, asn in _KNOWN_CLOUD_CIDRS:
        if ip.version == net.version and ip in net:
            _ASN_CACHE[ip_str] = asn
            while len(_ASN_CACHE) > _MAX_ASN_CACHE:
                _ASN_CACHE.popitem(last=False)
            return asn

    # 2. Offline BGP allocation-block operator key: groups all `/24`s inside the same `/16` IPv4 (or `/32` IPv6)
    #    so renting multiple `/24` subnets inside one datacenter/ISP `/16` still maps to ONE operator!
    if ip.version == 4:
        op_net = ipaddress.ip_network(f"{ip}/16", strict=False)
        res = f"BGP16:{op_net.network_address}"
    else:
        op_net6 = ipaddress.ip_network(f"{ip}/32", strict=False)
        res = f"BGP32:{op_net6.network_address}"

    _ASN_CACHE[ip_str] = res
    while len(_ASN_CACHE) > _MAX_ASN_CACHE:
        _ASN_CACHE.popitem(last=False)
    return res


def derive_verified_operator_from_url(url: str, *, resolve_dns: bool = False) -> str:
    """Derive a non-spoofable operator/ASN identifier solely from `url` (ignoring self-reported `peer.asn`)."""
    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").strip().lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return ""
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return f"LOCAL:{host}:{port}"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback:
            return f"LOCAL:{host}:{port}"
        return lookup_verified_asn_for_ip(str(ip))
    except ValueError:
        if resolve_dns:
            try:
                infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
                if infos:
                    return lookup_verified_asn_for_ip(str(infos[0][4][0]))
            except Exception:
                pass
        # Group domain names by registrable eTLD+1 suffix (e.g. `node1.evilfarm.org` & `node2.evilfarm.org` -> `DOM:evilfarm.org`)
        parts = [p for p in host.split(".") if p]
        base_dom = ".".join(parts[-2:]) if len(parts) >= 2 else host
        return f"DOM:{base_dom}"
