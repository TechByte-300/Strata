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
RELAY_REG_MAGIC = b"STRATA_RLY_REG:"
RELAY_OK_MAGIC = b"STRATA_RLY_OK:"
RELAY_FWD_MAGIC = b"STRATA_RLY_FWD:"
RELAY_PKT_MAGIC = b"STRATA_RLY_PKT:"

MAX_BENCODE_DEPTH = 16
MAX_BENCODE_ITEMS = 512
MAX_UDP_INBOX = 256
MAX_DHT_PEERS = 128
MAX_DHT_FRONTIER = 128
MAX_RELAY_PEERS_PER_ROOM = 64
MAX_RELAY_PAYLOAD_BYTES = 60_000
_ROOM_KDF_SALT = b"strata-p2p-room:v2:salt"


# ---------------------------------------------------------------------------
# Hardened Bencode (BEP-03 / BEP-05) for Mainline DHT KRPC messages
# ---------------------------------------------------------------------------

def bencode(obj: Any) -> bytes:
    if isinstance(obj, bool):
        raise TypeError("Booleans are not valid bencode values")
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


def _bdecode_at(data: bytes, idx: int, depth: int = 0) -> tuple[Any, int]:
    if depth > MAX_BENCODE_DEPTH:
        raise ValueError("Bencode nesting depth exceeded")
    if idx < 0 or idx >= len(data):
        raise ValueError("Unexpected end of bencode data")

    ch = data[idx : idx + 1]
    if ch == b"i":
        end = data.index(b"e", idx + 1)
        num_bytes = data[idx + 1 : end]
        if not num_bytes or len(num_bytes) > 32:
            raise ValueError("Invalid bencode integer")
        return int(num_bytes), end + 1
    if ch == b"l":
        idx += 1
        out: list[Any] = []
        while idx < len(data) and data[idx : idx + 1] != b"e":
            if len(out) >= MAX_BENCODE_ITEMS:
                raise ValueError("Bencode list too large")
            val, idx = _bdecode_at(data, idx, depth + 1)
            out.append(val)
        if idx >= len(data) or data[idx : idx + 1] != b"e":
            raise ValueError("Unterminated bencode list")
        return out, idx + 1
    if ch == b"d":
        idx += 1
        out_d: dict[bytes, Any] = {}
        while idx < len(data) and data[idx : idx + 1] != b"e":
            if len(out_d) >= MAX_BENCODE_ITEMS:
                raise ValueError("Bencode dict too large")
            key, idx = _bdecode_at(data, idx, depth + 1)
            if not isinstance(key, bytes):
                raise ValueError("Bencode dict key must be bytes")
            val, idx = _bdecode_at(data, idx, depth + 1)
            out_d[key] = val
        if idx >= len(data) or data[idx : idx + 1] != b"e":
            raise ValueError("Unterminated bencode dict")
        return out_d, idx + 1

    colon = data.index(b":", idx)
    len_bytes = data[idx:colon]
    if not len_bytes or not len_bytes.isdigit() or len(len_bytes) > 10:
        raise ValueError("Invalid bencode byte string length")
    length = int(len_bytes)
    start = colon + 1
    end = start + length
    if length < 0 or end > len(data):
        raise ValueError("Bencode byte string length out of bounds")
    return data[start:end], end


def bdecode(data: bytes) -> Any:
    if not isinstance(data, (bytes, bytearray)) or len(data) > 65_536:
        raise ValueError("Invalid or oversized bencode packet")
    val, _ = _bdecode_at(bytes(data), 0, 0)
    return val


# ---------------------------------------------------------------------------
# Room infohash & invite links (KDF-stretched to resist offline brute-force)
# ---------------------------------------------------------------------------

def room_infohash(room_secret: str) -> bytes:
    """Derive a deterministic 20-byte BEP-05 DHT infohash using PBKDF2-HMAC-SHA256 stretching."""
    return hashlib.pbkdf2_hmac(
        "sha256",
        room_secret.strip().encode("utf-8"),
        _ROOM_KDF_SALT,
        100_000,
        dklen=20,
    )


def generate_p2p_room_invite(room_name: str, secret: str | None = None) -> dict[str, str]:
    """Generate a zero-server invite ticket for DHT + Google STUN discovery (192-bit default secret)."""
    sec = secret.strip() if secret and secret.strip() else secrets.token_urlsafe(24)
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
    for raw in values[:MAX_DHT_PEERS]:
        if isinstance(raw, bytes) and len(raw) == 6:
            ip = socket.inet_ntoa(raw[:4])
            port = struct.unpack("!H", raw[4:6])[0]
            if port > 0:
                peers.append((ip, port))
    return peers


def pack_compact_peer(ip: str, port: int) -> bytes:
    return socket.inet_aton(ip) + struct.pack("!H", port)


def parse_compact_nodes(raw: bytes) -> list[tuple[bytes, str, int]]:
    nodes: list[tuple[bytes, str, int]] = []
    limit = min(len(raw) - (len(raw) % 26), MAX_DHT_FRONTIER * 26)
    for i in range(0, limit, 26):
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
        if offset + attr_len > end:
            break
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
    nat_type: str = "unknown"
    error: str | None = None


class _UDPMuxProtocol(asyncio.DatagramProtocol):
    """Bounded UDP protocol dispatching STUN, DHT KRPC, and authenticated Hole-Punch probes."""

    def __init__(self, expected_punch_tag: bytes | None = None) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.expected_punch_tag = expected_punch_tag
        self.inbox: asyncio.Queue[tuple[bytes, tuple[str, int]]] = asyncio.Queue(maxsize=MAX_UDP_INBOX)

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        # Never reflect arbitrary payloads (prevents UDP amplification/reflection).
        # Only reply to exact expected 8-byte room punch probes when explicitly listening for one.
        if (
            self.expected_punch_tag is not None
            and self.transport is not None
            and data == PUNCH_MAGIC + self.expected_punch_tag
        ):
            self.transport.sendto(PONG_MAGIC + self.expected_punch_tag, addr)
        try:
            self.inbox.put_nowait((data, addr))
        except asyncio.QueueFull:
            # Drop excess packets to prevent memory exhaustion under UDP flood
            pass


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
                    data, sender = await asyncio.wait_for(protocol.inbox.get(), timeout=rem)
                    if sender != target_addr:
                        continue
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
    """Hardened BEP-05 Mainline DHT client with transaction ID & sender verification."""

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
                # Track exact (tx_id, target_addr) pairs to block off-path spoofed responses
                pending_tx: dict[bytes, tuple[str, int]] = {}
                for addr in batch:
                    queried.add(addr)
                    tx = os.urandom(4)
                    pending_tx[tx] = addr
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
                    resp_tx = resp.get(b"t")
                    if not isinstance(resp_tx, bytes) or pending_tx.get(resp_tx) != sender:
                        continue
                    pending_tx.pop(resp_tx, None)

                    r = resp.get(b"r", {})
                    if not isinstance(r, dict):
                        continue

                    if b"values" in r and isinstance(r[b"values"], list):
                        for p in parse_compact_peers(r[b"values"]):
                            if len(discovered_peers) < MAX_DHT_PEERS:
                                discovered_peers.add(p)

                    if b"nodes" in r and isinstance(r[b"nodes"], bytes):
                        for _nid, nip, nport in parse_compact_nodes(r[b"nodes"]):
                            if (nip, nport) not in queried and len(next_nodes) < MAX_DHT_FRONTIER:
                                next_nodes.append((nip, nport))

                    token = r.get(b"token")
                    if isinstance(token, bytes) and 0 < len(token) <= 64 and 1 <= announce_port <= 65535:
                        ann = bencode(
                            {
                                b"t": os.urandom(4),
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
    """Attempt direct UDP hole punching to a discovered peer (verifies peer address and room tag)."""
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", local_port))
    sock.setblocking(False)
    tag = room_infohash(room_secret)[:8]
    transport, protocol = await loop.create_datagram_endpoint(
        lambda: _UDPMuxProtocol(expected_punch_tag=tag), sock=sock
    )

    try:
        for _ in range(attempts):
            transport.sendto(PUNCH_MAGIC + tag, peer_addr)
            try:
                data, sender = await asyncio.wait_for(protocol.inbox.get(), timeout=timeout_sec / attempts)
                if sender == peer_addr and (data == PONG_MAGIC + tag or data == PUNCH_MAGIC + tag):
                    return True
            except asyncio.TimeoutError:
                continue
        return False
    finally:
        transport.close()


# ---------------------------------------------------------------------------
# Symmetric NAT Detection & Encrypted TURN-Style UDP Relay Fallback
# ---------------------------------------------------------------------------

async def detect_nat_type(
    stun_servers: list[tuple[str, int]] | None = None,
    timeout_sec: float = 2.0,
) -> StunResult:
    """Query two STUN servers from the same UDP socket to classify Cone vs Symmetric NAT.

    - Same external (ip, port) across two distinct STUN endpoints => `"cone"` (direct hole-punching viable).
    - Different external port across two endpoints => `"symmetric"` (CGNAT/symmetric NAT; use relay fallback).
    """
    servers = stun_servers or DEFAULT_STUN_SERVERS
    loop = asyncio.get_running_loop()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 0))
    sock.setblocking(False)
    local_port = sock.getsockname()[1]
    transport, protocol = await loop.create_datagram_endpoint(lambda: _UDPMuxProtocol(), sock=sock)

    mapped_endpoints: list[tuple[str, int, str, float]] = []
    last_err = "No STUN server responded"

    try:
        for host, port in servers:
            if len(mapped_endpoints) >= 2:
                break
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
                    data, sender = await asyncio.wait_for(protocol.inbox.get(), timeout=rem)
                    if sender != target_addr:
                        continue
                    parsed = parse_stun_binding_response(data, tx_id)
                    if parsed is not None:
                        rtt = round((time.perf_counter() - t0) * 1000.0, 1)
                        mapped_endpoints.append((parsed[0], parsed[1], f"{host}:{port}", rtt))
                        break
            except Exception as exc:
                last_err = f"{host}:{port}: {exc}"
                continue

        if not mapped_endpoints:
            return StunResult(ok=False, local_port=local_port, nat_type="unknown", error=last_err)

        ip0, port0, srv0, rtt0 = mapped_endpoints[0]
        if len(mapped_endpoints) == 1:
            nat_type = "unknown"
        elif mapped_endpoints[0][0] == mapped_endpoints[1][0] and mapped_endpoints[0][1] == mapped_endpoints[1][1]:
            nat_type = "cone"
        else:
            nat_type = "symmetric"

        return StunResult(
            ok=True,
            public_ip=ip0,
            public_port=port0,
            local_port=local_port,
            stun_server=srv0,
            rtt_ms=rtt0,
            nat_type=nat_type,
        )
    finally:
        transport.close()


class _UDPRelayServerProtocol(asyncio.DatagramProtocol):
    """Room-scoped opaque UDP circuit relay (TURN-style fallback for symmetric NAT / CGNAT).

    Security properties:
    - Never inspects or decrypts payloads (forwards opaque E2E onion-encrypted bytes).
    - Requires both sender and target to be registered in the exact same 8-byte room_tag
      (prevents open-relay abuse and amplification to arbitrary IPs).
    - Enforces per-room peer cap and max payload size.
    """

    def __init__(self, ttl_sec: float = 120.0) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.ttl_sec = ttl_sec
        # room_tag (8B) -> {peer_id (16B): (addr, last_seen)}
        self.rooms: dict[bytes, dict[bytes, tuple[tuple[str, int], float]]] = {}
        # (addr, room_tag) -> peer_id (for sender verification)
        self._addr_to_peer: dict[tuple[tuple[str, int], bytes], bytes] = {}
        self.packets_relayed: int = 0

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def _prune(self, room_tag: bytes, now: float) -> None:
        peers = self.rooms.get(room_tag)
        if not peers:
            return
        stale = [pid for pid, (_addr, ts) in peers.items() if (now - ts) > self.ttl_sec]
        for pid in stale:
            addr, _ = peers.pop(pid)
            self._addr_to_peer.pop((addr, room_tag), None)
        if not peers:
            self.rooms.pop(room_tag, None)

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if self.transport is None:
            return
        now = time.time()

        if data.startswith(RELAY_REG_MAGIC):
            body = data[len(RELAY_REG_MAGIC) :]
            if len(body) != 24:  # 16B peer_id + 8B room_tag
                return
            peer_id = body[:16]
            room_tag = body[16:24]
            self._prune(room_tag, now)
            room = self.rooms.setdefault(room_tag, {})
            if peer_id not in room and len(room) >= MAX_RELAY_PEERS_PER_ROOM:
                return
            room[peer_id] = (addr, now)
            self._addr_to_peer[(addr, room_tag)] = peer_id
            self.transport.sendto(RELAY_OK_MAGIC + peer_id, addr)
            return

        if data.startswith(RELAY_FWD_MAGIC):
            body = data[len(RELAY_FWD_MAGIC) :]
            if len(body) < 25 or len(body) - 24 > MAX_RELAY_PAYLOAD_BYTES:
                return
            target_peer_id = body[:16]
            room_tag = body[16:24]
            payload = body[24:]
            sender_peer_id = self._addr_to_peer.get((addr, room_tag))
            if sender_peer_id is None:
                return  # Unregistered sender cannot relay packets
            room = self.rooms.get(room_tag)
            if not room or target_peer_id not in room:
                return
            target_addr, _ = room[target_peer_id]
            room[sender_peer_id] = (addr, now)
            self.packets_relayed += 1
            self.transport.sendto(RELAY_PKT_MAGIC + sender_peer_id + payload, target_addr)


class UDPRelayServer:
    """Async context-managed UDP relay server for symmetric NAT / CGNAT fallback."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0, ttl_sec: float = 120.0) -> None:
        self.host = host
        self.port = port
        self.ttl_sec = ttl_sec
        self.transport: asyncio.DatagramTransport | None = None
        self.protocol: _UDPRelayServerProtocol | None = None

    async def start(self) -> tuple[str, int]:
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((self.host, self.port))
        sock.setblocking(False)
        self.port = sock.getsockname()[1]
        self.transport, self.protocol = await loop.create_datagram_endpoint(
            lambda: _UDPRelayServerProtocol(ttl_sec=self.ttl_sec),
            sock=sock,
        )
        return self.host, self.port

    def close(self) -> None:
        if self.transport is not None:
            self.transport.close()
            self.transport = None


class UDPRelayClient:
    """Client for room-scoped encrypted UDP circuit relay."""

    def __init__(
        self,
        relay_addr: tuple[str, int],
        room_secret: str,
        peer_id: bytes | None = None,
    ) -> None:
        self.relay_addr = relay_addr
        self.room_tag = room_infohash(room_secret)[:8]
        self.peer_id = peer_id if (peer_id and len(peer_id) == 16) else os.urandom(16)
        self.transport: asyncio.DatagramTransport | None = None
        self.protocol: _UDPMuxProtocol | None = None

    async def connect(self, timeout_sec: float = 2.0) -> bool:
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", 0))
        sock.setblocking(False)
        self.transport, self.protocol = await loop.create_datagram_endpoint(
            lambda: _UDPMuxProtocol(), sock=sock
        )
        self.transport.sendto(RELAY_REG_MAGIC + self.peer_id + self.room_tag, self.relay_addr)
        deadline = time.perf_counter() + timeout_sec
        while time.perf_counter() < deadline:
            rem = max(0.05, deadline - time.perf_counter())
            try:
                data, sender = await asyncio.wait_for(self.protocol.inbox.get(), timeout=rem)
            except asyncio.TimeoutError:
                return False
            if sender == self.relay_addr and data == RELAY_OK_MAGIC + self.peer_id:
                return True
        return False

    def send_to_peer(self, target_peer_id: bytes, opaque_payload: bytes) -> None:
        if self.transport is None:
            raise RuntimeError("Relay client is not connected")
        if len(target_peer_id) != 16:
            raise ValueError("target_peer_id must be 16 bytes")
        if len(opaque_payload) > MAX_RELAY_PAYLOAD_BYTES:
            raise ValueError("Payload exceeds MAX_RELAY_PAYLOAD_BYTES")
        self.transport.sendto(
            RELAY_FWD_MAGIC + target_peer_id + self.room_tag + opaque_payload,
            self.relay_addr,
        )

    async def recv(self, timeout_sec: float = 2.0) -> tuple[bytes, bytes]:
        if self.protocol is None:
            raise RuntimeError("Relay client is not connected")
        deadline = time.perf_counter() + timeout_sec
        while time.perf_counter() < deadline:
            rem = max(0.05, deadline - time.perf_counter())
            data, sender = await asyncio.wait_for(self.protocol.inbox.get(), timeout=rem)
            if sender == self.relay_addr and data.startswith(RELAY_PKT_MAGIC) and len(data) > len(RELAY_PKT_MAGIC) + 16:
                body = data[len(RELAY_PKT_MAGIC) :]
                return body[:16], body[16:]
        raise asyncio.TimeoutError("Timed out waiting for relayed packet")

    def close(self) -> None:
        if self.transport is not None:
            self.transport.close()
            self.transport = None


async def connect_peer_with_relay_fallback(
    peer_addr: tuple[str, int],
    room_secret: str,
    *,
    relay_addr: tuple[str, int] | None = None,
    local_peer_id: bytes | None = None,
    punch_timeout_sec: float = 0.8,
) -> dict[str, Any]:
    """Attempt direct UDP hole punching first, automatically falling back to encrypted UDP relay if blocked."""
    direct_ok = await punch_udp_hole(
        peer_addr=peer_addr,
        room_secret=room_secret,
        attempts=2,
        timeout_sec=punch_timeout_sec,
    )
    if direct_ok:
        return {"connected": True, "mode": "direct", "peer_addr": peer_addr}

    if relay_addr is None:
        return {"connected": False, "mode": "none", "error": "Direct UDP hole punch failed and no relay configured"}

    client = UDPRelayClient(relay_addr=relay_addr, room_secret=room_secret, peer_id=local_peer_id)
    try:
        relay_ok = await client.connect(timeout_sec=1.5)
        if relay_ok:
            return {
                "connected": True,
                "mode": "relay",
                "relay_addr": relay_addr,
                "peer_id_hex": client.peer_id.hex(),
            }
        return {"connected": False, "mode": "relay_failed", "error": "Relay registration timed out"}
    finally:
        client.close()
