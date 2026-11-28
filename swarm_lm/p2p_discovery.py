"""Zero-server P2P discovery: Google STUN (RFC 5389), BitTorrent Mainline DHT (BEP-05), and UDP Hole Punching."""

from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
import socket
import struct
import time
from dataclasses import dataclass, field
from typing import Any

# Default public Google & Cloudflare STUN servers
DEFAULT_STUN_SERVERS: list[tuple[str, int]] = [
    ("stun.l.google.com", 19302),
    ("stun1.l.google.com", 19302),
    ("stun2.l.google.com", 19302),
    ("stun.cloudflare.com", 3478),
]

# Default public BitTorrent Mainline DHT bootstrap nodes (BEP-05)
DEFAULT_DHT_BOOTSTRAPS: list[tuple[str, int]] = [
    ("router.bittorrent.com", 6881),
    ("dht.transmissionbt.com", 6881),
    ("router.utorrent.com", 6881),
]

STUN_MAGIC_COOKIE = 0x2112A442
STUN_BINDING_REQUEST = 0x0001
STUN_BINDING_RESPONSE = 0x0101
STUN_ATTR_MAPPED_ADDRESS = 0x0001
STUN_ATTR_XOR_MAPPED_ADDRESS = 0x0020

PUNCH_MAGIC = b"STRATA_PUNCH:"
PONG_MAGIC = b"STRATA_PONG:"


# ---------------------------------------------------------------------------
# Minimal Bencode (BEP-03 / BEP-05) for Mainline DHT KRPC messages
# ---------------------------------------------------------------------------

def bencode(obj: Any) -> bytes:
    if isinstance(obj, int):
        return f"i{obj}e".encode("ascii")
    if isinstance(obj, bytes):
        return f"{len(obj)}:".encode("ascii") + obj
    if isinstance(obj, str):
        raw = obj.encode("utf-8")
        return f"{len(raw)}:".encode("ascii") + raw
    if isinstance(obj, list):
        return b"l" + b"".join(bencode(x) for x in obj) + b"e"
    if isinstance(obj, dict):
        items = []
        for k in sorted(obj.keys(), key=lambda x: x.encode("utf-8") if isinstance(x, str) else x):
            kb = k.encode("utf-8") if isinstance(k, str) else k
            items.append(bencode(kb) + bencode(obj[k]))
        return b"d" + b"".join(items) + b"e"
    raise TypeError(f"Unsupported bencode type: {type(obj)}")


def _bdecode_at(data: bytes, idx: int) -> tuple[Any, int]:
    ch = data[idx : idx + 1]
    if ch == b"i":
        end = data.index(b"e", idx + 1)
        return int(data[idx + 1 : end]), end + 1
    if ch == b"l":
        idx += 1
        out: list[Any] = []
        while data[idx : idx + 1] != b"e":
            val, idx = _bdecode_at(data, idx)
            out.append(val)
        return out, idx + 1
    if ch == b"d":
        idx += 1
        out_d: dict[bytes, Any] = {}
        while data[idx : idx + 1] != b"e":
            key, idx = _bdecode_at(data, idx)
            val, idx = _bdecode_at(data, idx)
            out_d[key] = val
        return out_d, idx + 1
    colon = data.index(b":", idx)
    length = int(data[idx:colon])
    start = colon + 1
    return data[start : start + length], start + length


def bdecode(data: bytes) -> Any:
    val, _ = _bdecode_at(data, 0)
    return val


# ---------------------------------------------------------------------------
# Room infohash & invite links
# ---------------------------------------------------------------------------

def room_infohash(room_secret: str) -> bytes:
    """Derive a deterministic 20-byte BEP-05 DHT infohash from a room secret."""
    return hashlib.sha1(f"strata-p2p-room:v1:{room_secret.strip()}".encode("utf-8")).digest()


def generate_p2p_room_invite(room_name: str, secret: str | None = None) -> dict[str, str]:
    """Generate a zero-server invite ticket for DHT + Google STUN discovery."""
    sec = secret.strip() if secret and secret.strip() else secrets.token_urlsafe(12)
    infohash_hex = room_infohash(sec).hex()
    slug = "".join(c if c.isalnum() or c in "-_" else "-" for c in room_name.strip()) or "room"
    return {
        "name": room_name.strip() or "Приватная P2P-сеть",
        "secret": sec,
        "infohash": infohash_hex,
        "invite": f"strata://dht/{slug}#{sec}",
    }


def parse_compact_peers(values: list[bytes]) -> list[tuple[str, int]]:
    peers: list[tuple[str, int]] = []
    for raw in values:
        if len(raw) == 6:
            ip = socket.inet_ntoa(raw[:4])
            port = struct.unpack("!H", raw[4:6])[0]
            if port > 0:
                peers.append((ip, port))
    return peers


def pack_compact_peer(ip: str, port: int) -> bytes:
    return socket.inet_aton(ip) + struct.pack("!H", port)


def parse_compact_nodes(raw: bytes) -> list[tuple[bytes, str, int]]:
    nodes: list[tuple[bytes, str, int]] = []
    for i in range(0, len(raw) - (len(raw) % 26), 26):
        chunk = raw[i : i + 26]
        nid = chunk[:20]
        ip = socket.inet_ntoa(chunk[20:24])
        port = struct.unpack("!H", chunk[24:26])[0]
        if port > 0:
            nodes.append((nid, ip, port))
    return nodes


# ---------------------------------------------------------------------------
# RFC 5389 STUN Client (Google STUN / Cloudflare STUN)
# ---------------------------------------------------------------------------

def build_stun_binding_request(tx_id: bytes | None = None) -> tuple[bytes, bytes]:
    tid = tx_id if tx_id is not None else os.urandom(12)
    header = struct.pack("!HHI12s", STUN_BINDING_REQUEST, 0, STUN_MAGIC_COOKIE, tid)
    return header, tid


def parse_stun_binding_response(packet: bytes, expected_tx_id: bytes) -> tuple[str, int] | None:
    if len(packet) < 20:
        return None
    msg_type, msg_len, cookie, tx_id = struct.unpack("!HHI12s", packet[:20])
    if msg_type != STUN_BINDING_RESPONSE or cookie != STUN_MAGIC_COOKIE or tx_id != expected_tx_id:
        return None

    offset = 20
    end = min(len(packet), 20 + msg_len)
    mapped: tuple[str, int] | None = None
    while offset + 4 <= end:
        attr_type, attr_len = struct.unpack("!HH", packet[offset : offset + 4])
        offset += 4
        attr_val = packet[offset : offset + attr_len]
        offset += (attr_len + 3) & ~3  # 4-byte padding

        if attr_type == STUN_ATTR_XOR_MAPPED_ADDRESS and len(attr_val) >= 8:
            family = attr_val[1]
            if family == 0x01:  # IPv4
                xport = struct.unpack("!H", attr_val[2:4])[0] ^ (STUN_MAGIC_COOKIE >> 16)
                xip = struct.unpack("!I", attr_val[4:8])[0] ^ STUN_MAGIC_COOKIE
                return socket.inet_ntoa(struct.pack("!I", xip)), xport
        elif attr_type == STUN_ATTR_MAPPED_ADDRESS and len(attr_val) >= 8:
            family = attr_val[1]
            if family == 0x01:
                port = struct.unpack("!H", attr_val[2:4])[0]
                ip = socket.inet_ntoa(attr_val[4:8])
                mapped = (ip, port)
    return mapped


@dataclass
class StunResult:
    ok: bool
    public_ip: str | None = None
    public_port: int | None = None
    local_port: int | None = None
    stun_server: str | None = None
    rtt_ms: float | None = None
    error: str | None = None


class _UDPMuxProtocol(asyncio.DatagramProtocol):
    """Lightweight UDP protocol dispatching STUN, DHT KRPC, and Hole-Punch packets on one socket."""

    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.inbox: asyncio.Queue[tuple[bytes, tuple[str, int]]] = asyncio.Queue()

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        # Auto-reply to incoming hole-punch probes
        if data.startswith(PUNCH_MAGIC) and self.transport is not None:
            self.transport.sendto(PONG_MAGIC + data[len(PUNCH_MAGIC) :], addr)
        self.inbox.put_nowait((data, addr))


async def discover_public_endpoint(
    stun_servers: list[tuple[str, int]] | None = None,
    timeout_sec: float = 2.0,
    sock: socket.socket | None = None,
) -> StunResult:
    """Query Google/Cloudflare STUN over UDP to discover this node's external IP:port."""
    servers = stun_servers or DEFAULT_STUN_SERVERS
    loop = asyncio.get_running_loop()
    own_sock = sock is None
    if sock is None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", 0))
        sock.setblocking(False)

    local_port = sock.getsockname()[1]
    transport, protocol = await loop.create_datagram_endpoint(lambda: _UDPMuxProtocol(), sock=sock)
    last_err = "No STUN server responded"

    try:
        for host, port in servers:
            try:
                infos = await loop.getaddrinfo(host, port, family=socket.AF_INET, type=socket.SOCK_DGRAM)
                if not infos:
                    continue
                target_addr = (infos[0][4][0], infos[0][4][1])
                req, tx_id = build_stun_binding_request()
                t0 = time.perf_counter()
                transport.sendto(req, target_addr)

                deadline = time.perf_counter() + timeout_sec
                while time.perf_counter() < deadline:
                    rem = max(0.05, deadline - time.perf_counter())
                    data, _addr = await asyncio.wait_for(protocol.inbox.get(), timeout=rem)
                    parsed = parse_stun_binding_response(data, tx_id)
                    if parsed is not None:
                        rtt = round((time.perf_counter() - t0) * 1000.0, 1)
                        return StunResult(
                            ok=True,
                            public_ip=parsed[0],
                            public_port=parsed[1],
                            local_port=local_port,
                            stun_server=f"{host}:{port}",
                            rtt_ms=rtt,
                        )
            except Exception as exc:
                last_err = f"{host}:{port}: {exc}"
                continue
        return StunResult(ok=False, local_port=local_port, error=last_err)
    finally:
        if own_sock:
            transport.close()


# ---------------------------------------------------------------------------
# BitTorrent Mainline DHT (BEP-05) Room Discovery + UDP Hole Punching
# ---------------------------------------------------------------------------

@dataclass
class DHTDiscoveryResult:
    infohash_hex: str
    peers: list[tuple[str, int]] = field(default_factory=list)
    contacted_nodes: int = 0
    announced: bool = False
    error: str | None = None


class DHTDiscovery:
    """Minimal BEP-05 Mainline DHT client for serverless room peer discovery."""

    def __init__(
        self,
        bootstraps: list[tuple[str, int]] | None = None,
        node_id: bytes | None = None,
    ) -> None:
        self.bootstraps = bootstraps or DEFAULT_DHT_BOOTSTRAPS
        self.node_id = node_id or os.urandom(20)

    async def find_and_announce(
        self,
        room_secret: str,
        announce_port: int,
        timeout_sec: float = 2.5,
        max_rounds: int = 2,
    ) -> DHTDiscoveryResult:
        infohash = room_infohash(room_secret)
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", 0))
        sock.setblocking(False)
        transport, protocol = await loop.create_datagram_endpoint(lambda: _UDPMuxProtocol(), sock=sock)

        discovered_peers: set[tuple[str, int]] = set()
        queried: set[tuple[str, int]] = set()
        frontier: list[tuple[str, int]] = []
        announced = False

        try:
            for host, port in self.bootstraps:
                try:
                    infos = await loop.getaddrinfo(host, port, family=socket.AF_INET, type=socket.SOCK_DGRAM)
                    if infos:
                        frontier.append((infos[0][4][0], infos[0][4][1]))
                except Exception:
                    continue

            if not frontier:
                return DHTDiscoveryResult(
                    infohash_hex=infohash.hex(),
                    error="Could not resolve any DHT bootstrap nodes",
                )

            for _round in range(max_rounds):
                batch = [addr for addr in frontier if addr not in queried][:8]
                if not batch:
                    break
                for addr in batch:
                    queried.add(addr)
                    tx = os.urandom(2)
                    msg = bencode(
                        {
                            b"t": tx,
                            b"y": b"q",
                            b"q": b"get_peers",
                            b"a": {b"id": self.node_id, b"info_hash": infohash},
                        }
                    )
                    transport.sendto(msg, addr)

                deadline = time.perf_counter() + (timeout_sec / max_rounds)
                next_nodes: list[tuple[str, int]] = []
                while time.perf_counter() < deadline:
                    rem = max(0.05, deadline - time.perf_counter())
                    try:
                        data, sender = await asyncio.wait_for(protocol.inbox.get(), timeout=rem)
                    except asyncio.TimeoutError:
                        break
                    try:
                        resp = bdecode(data)
                    except Exception:
                        continue
                    if not isinstance(resp, dict) or resp.get(b"y") != b"r":
                        continue
                    r = resp.get(b"r", {})
                    if not isinstance(r, dict):
                        continue

                    if b"values" in r and isinstance(r[b"values"], list):
                        for p in parse_compact_peers(r[b"values"]):
                            discovered_peers.add(p)

                    if b"nodes" in r and isinstance(r[b"nodes"], bytes):
                        for _nid, nip, nport in parse_compact_nodes(r[b"nodes"]):
                            if (nip, nport) not in queried:
                                next_nodes.append((nip, nport))

                    token = r.get(b"token")
                    if isinstance(token, bytes) and announce_port > 0:
                        ann = bencode(
                            {
                                b"t": os.urandom(2),
                                b"y": b"q",
                                b"q": b"announce_peer",
                                b"a": {
                                    b"id": self.node_id,
                                    b"implied_port": 0,
                                    b"info_hash": infohash,
                                    b"port": announce_port,
                                    b"token": token,
                                },
                            }
                        )
                        transport.sendto(ann, sender)
                        announced = True

                frontier = next_nodes

            return DHTDiscoveryResult(
                infohash_hex=infohash.hex(),
                peers=sorted(discovered_peers),
                contacted_nodes=len(queried),
                announced=announced,
            )
        finally:
            transport.close()


async def punch_udp_hole(
    peer_addr: tuple[str, int],
    room_secret: str,
    local_port: int = 0,
    attempts: int = 4,
    timeout_sec: float = 1.5,
) -> bool:
    """Attempt direct UDP hole punching to a discovered peer."""
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", local_port))
    sock.setblocking(False)
    transport, protocol = await loop.create_datagram_endpoint(lambda: _UDPMuxProtocol(), sock=sock)
    tag = room_infohash(room_secret)[:8]

    try:
        for _ in range(attempts):
            transport.sendto(PUNCH_MAGIC + tag, peer_addr)
            try:
                data, _addr = await asyncio.wait_for(protocol.inbox.get(), timeout=timeout_sec / attempts)
                if data == PONG_MAGIC + tag or data == PUNCH_MAGIC + tag:
                    return True
            except asyncio.TimeoutError:
                continue
        return False
    finally:
        transport.close()
