"""Tests for zero-server P2P discovery: Google STUN (RFC 5389), Mainline DHT (BEP-05), UDP Hole Punching, and UI P2P rooms."""

import asyncio
import socket
import struct

import httpx
import pytest

from swarm_lm.model_slice import TinyEdgeModel
from swarm_lm.p2p_discovery import (
    PONG_MAGIC,
    PUNCH_MAGIC,
    STUN_ATTR_XOR_MAPPED_ADDRESS,
    STUN_BINDING_RESPONSE,
    STUN_MAGIC_COOKIE,
    DHTDiscovery,
    bdecode,
    bencode,
    discover_public_endpoint,
    generate_p2p_room_invite,
    pack_compact_peer,
    punch_udp_hole,
    room_infohash,
)
from swarm_lm.ui.server import create_ui_app
from tests.conftest import build_test_swarm


def test_bencode_roundtrip():
    payload = {
        b"t": b"aa",
        b"y": b"q",
        b"q": b"get_peers",
        b"a": {b"id": b"1" * 20, b"port": 6881, b"list": [1, b"two", 3]},
    }
    encoded = bencode(payload)
    decoded = bdecode(encoded)
    assert decoded == payload


def test_room_infohash_and_invite():
    inv = generate_p2p_room_invite("Друзья Dev", secret="my-secret-123")
    assert inv["invite"] == "strata://dht/Друзья-Dev#my-secret-123"
    assert inv["infohash"] == room_infohash("my-secret-123").hex()
    assert len(room_infohash("my-secret-123")) == 20


class _MockStunServer(asyncio.DatagramProtocol):
    def __init__(self, fake_ip: str = "203.0.113.42", fake_port: int = 49152) -> None:
        self.fake_ip = fake_ip
        self.fake_port = fake_port
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        assert self.transport is not None
        _mtype, _mlen, cookie, tx_id = struct.unpack("!HHI12s", data[:20])
        assert cookie == STUN_MAGIC_COOKIE
        xport = self.fake_port ^ (STUN_MAGIC_COOKIE >> 16)
        xip = struct.unpack("!I", socket.inet_aton(self.fake_ip))[0] ^ STUN_MAGIC_COOKIE
        attr = struct.pack("!HHBBHI", STUN_ATTR_XOR_MAPPED_ADDRESS, 8, 0, 1, xport, xip)
        resp = struct.pack("!HHI12s", STUN_BINDING_RESPONSE, len(attr), STUN_MAGIC_COOKIE, tx_id) + attr
        self.transport.sendto(resp, addr)


class _MockDHTNode(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.peers_by_hash: dict[bytes, set[tuple[str, int]]] = {}

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        assert self.transport is not None
        msg = bdecode(data)
        tx = msg[b"t"]
        q = msg[b"q"]
        a = msg[b"a"]
        ih = a[b"info_hash"]
        if q == b"get_peers":
            vals = [pack_compact_peer(ip, pt) for ip, pt in sorted(self.peers_by_hash.get(ih, set()))]
            r: dict[bytes, object] = {b"id": b"D" * 20, b"token": b"tok123"}
            if vals:
                r[b"values"] = vals
            self.transport.sendto(bencode({b"t": tx, b"y": b"r", b"r": r}), addr)
        elif q == b"announce_peer":
            port = int(a[b"port"])
            self.peers_by_hash.setdefault(ih, set()).add((addr[0], port))
            self.transport.sendto(bencode({b"t": tx, b"y": b"r", b"r": {b"id": b"D" * 20}}), addr)


@pytest.mark.asyncio
async def test_stun_client_discovers_xor_mapped_endpoint():
    loop = asyncio.get_running_loop()
    transport, _proto = await loop.create_datagram_endpoint(
        lambda: _MockStunServer("198.51.100.7", 54321),
        local_addr=("127.0.0.1", 0),
    )
    stun_port = transport.get_extra_info("sockname")[1]
    try:
        res = await discover_public_endpoint(stun_servers=[("127.0.0.1", stun_port)], timeout_sec=1.0)
        assert res.ok is True
        assert res.public_ip == "198.51.100.7"
        assert res.public_port == 54321
    finally:
        transport.close()


@pytest.mark.asyncio
async def test_dht_room_announce_and_peer_discovery():
    loop = asyncio.get_running_loop()
    transport, _proto = await loop.create_datagram_endpoint(
        lambda: _MockDHTNode(),
        local_addr=("127.0.0.1", 0),
    )
    dht_port = transport.get_extra_info("sockname")[1]
    try:
        dht_a = DHTDiscovery(bootstraps=[("127.0.0.1", dht_port)])
        dht_b = DHTDiscovery(bootstraps=[("127.0.0.1", dht_port)])

        # Peer A announces itself in room "secret-room-42" on port 6101
        res_a = await dht_a.find_and_announce("secret-room-42", announce_port=6101, timeout_sec=0.4, max_rounds=1)
        assert res_a.announced is True
        assert res_a.contacted_nodes == 1

        # Peer B queries the same room and discovers Peer A
        res_b = await dht_b.find_and_announce("secret-room-42", announce_port=6102, timeout_sec=0.4, max_rounds=1)
        assert ("127.0.0.1", 6101) in res_b.peers
    finally:
        transport.close()


@pytest.mark.asyncio
async def test_udp_hole_punch_handshake():
    loop = asyncio.get_running_loop()

    class _PeerEcho(asyncio.DatagramProtocol):
        def connection_made(self, transport: asyncio.BaseTransport) -> None:
            self.transport = transport  # type: ignore[assignment]

        def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
            if data.startswith(PUNCH_MAGIC):
                self.transport.sendto(PONG_MAGIC + data[len(PUNCH_MAGIC) :], addr)

    transport, _ = await loop.create_datagram_endpoint(lambda: _PeerEcho(), local_addr=("127.0.0.1", 0))
    peer_port = transport.get_extra_info("sockname")[1]
    try:
        ok = await punch_udp_hole(("127.0.0.1", peer_port), room_secret="punch-room", timeout_sec=0.8)
        assert ok is True
    finally:
        transport.close()


@pytest.mark.asyncio
async def test_ui_create_zero_server_p2p_room():
    _tracker, _runtimes, _swarm_client, http_client = await build_test_swarm()
    try:
        ui_app = create_ui_app(
            tracker_url="http://tracker.local:5000",
            mode="demo",
            edge_model_override=TinyEdgeModel(device="cpu", seed=42),
            http_client_override=http_client,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=ui_app), base_url="http://ui.local"
        ) as ui_client:
            created = (
                await ui_client.post("/api/p2p/create_room", json={"name": "Без сервера", "secret": "p2p-key"})
            ).json()
            assert created["room"]["invite"].startswith("strata://dht/")
            assert created["server"]["transport"] == "dht+stun"

            st = (await ui_client.get("/api/status")).json()
            assert st["online"] is True
            assert st["active_server"]["transport"] == "dht+stun"
            assert "p2p" in st
    finally:
        await http_client.aclose()
