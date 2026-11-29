"""Tests for optional NF4/INT8 weight quantization, seed micro-batching, and NAT-resilient P2P UDP relay."""

from __future__ import annotations

import asyncio
import socket
import struct

import httpx
import pytest
import torch
import torch.nn as nn
import torch.nn.functional as F

from swarm_lm.crypto import (
    deserialize_tensor,
    encrypt_tensor_for_hop,
    peel_return_onion,
    serialize_tensor,
    wrap_onion_with_keys,
)
from swarm_lm.p2p_discovery import (
    STUN_ATTR_XOR_MAPPED_ADDRESS,
    STUN_BINDING_RESPONSE,
    STUN_MAGIC_COOKIE,
    UDPRelayClient,
    UDPRelayServer,
    connect_peer_with_relay_fallback,
    detect_nat_type,
)
from swarm_lm.protocol import OnionForwardRequest
from swarm_lm.quantization import Int8Linear, NF4Linear, quantize_module_weights
from tests.conftest import build_test_swarm


def test_optional_nf4_and_int8_weight_quantization_accuracy_and_compression():
    """Weight quantization is opt-in ('none' no-op); NF4 & INT8 preserve accuracy while shrinking weight memory."""
    torch.manual_seed(123)

    class TwoLayerMLP(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.fc1 = nn.Linear(256, 512, bias=True).half()
            self.fc2 = nn.Linear(512, 256, bias=False).half()

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return self.fc2(F.silu(self.fc1(x)))

    base = TwoLayerMLP()
    x = torch.randn(2, 8, 256, dtype=torch.float16)
    with torch.no_grad():
        ref_out = base(x).float()

    # 1. Default 'none' leaves nn.Linear untouched
    none_stats = quantize_module_weights(base, weight_quant="none")
    assert none_stats["layers_quantized"] == 0
    assert isinstance(base.fc1, nn.Linear)

    # 2. INT8 quantization (~2x smaller than FP16, >0.999 cosine similarity)
    m_int8 = TwoLayerMLP()
    m_int8.load_state_dict(base.state_dict())
    stats_i8 = quantize_module_weights(m_int8, weight_quant="int8")
    assert stats_i8["layers_quantized"] == 2
    assert isinstance(m_int8.fc1, Int8Linear)
    assert stats_i8["compression_ratio"] >= 1.85
    with torch.no_grad():
        out_i8 = m_int8(x).float()
    assert float(F.cosine_similarity(ref_out.reshape(1, -1), out_i8.reshape(1, -1)).item()) > 0.999

    # 3. 4-bit NF4 quantization (~3.5x smaller than FP16, >0.985 cosine similarity)
    m_nf4 = TwoLayerMLP()
    m_nf4.load_state_dict(base.state_dict())
    stats_nf4 = quantize_module_weights(m_nf4, weight_quant="nf4", block_size=64)
    assert stats_nf4["layers_quantized"] == 2
    assert isinstance(m_nf4.fc1, NF4Linear)
    assert stats_nf4["compression_ratio"] >= 3.3
    with torch.no_grad():
        out_nf4 = m_nf4(x).float()
    assert float(F.cosine_similarity(ref_out.reshape(1, -1), out_nf4.reshape(1, -1)).item()) > 0.985


@pytest.mark.asyncio
async def test_seed_node_server_side_micro_batching_coalesces_concurrent_sessions():
    """Concurrent /forward calls hitting a SeedNode coalesce into a micro-batch and expose telemetry in /health."""
    _tracker, runtimes, swarm_client, http_client = await build_test_swarm()
    try:
        rt1 = runtimes["seed-1"]
        # Give a slightly wider window so 4 concurrent in-process requests reliably coalesce
        rt1.batch_scheduler.batch_window_ms = 25.0
        rt1.batch_scheduler.max_batch_size = 8

        async def _send_one(idx: int) -> torch.Tensor:
            hops = [(rt1.url, rt1.keypair.public_key_b64)]
            env, ret_keys = wrap_onion_with_keys(hops, hop_session_ids=[f"batch-sid-{idx}"])
            emb = swarm_client.edge_model.embed([65 + idx, 66 + idx], start_pos=0)
            b64, shape, dtype = serialize_tensor(emb, dtype="float32")
            enc = encrypt_tensor_for_hop(rt1.keypair.public_key_b64, b64, shape, dtype)
            req = OnionForwardRequest(
                session_id="opaque",
                start_pos=0,
                is_prefill=True,
                onion_envelope=env,
                encrypted_tensor=enc,
                tensor_b64="",
                tensor_shape=[],
                tensor_dtype=dtype,
            )
            r = await http_client.post(f"{rt1.url}/forward", json=req.model_dump())
            assert r.status_code == 200
            out_b64, out_shape, out_dtype = peel_return_onion(ret_keys, r.json()["encrypted_tensor"])
            return deserialize_tensor(out_b64, out_shape, out_dtype)

        results = await asyncio.gather(*[_send_one(i) for i in range(4)])
        assert len(results) == 4
        for t in results:
            assert list(t.shape) == [1, 2, 128]
        # Distinct inputs must produce distinct outputs (no cross-session leakage)
        assert not torch.allclose(results[0], results[1])

        health = (await http_client.get(f"{rt1.url}/health")).json()
        assert health["batching"]["enabled"] is True
        assert health["batching"]["batched_requests"] >= 4
        assert health["batching"]["max_observed_batch"] >= 2
    finally:
        await http_client.aclose()


class _FakeStunServer(asyncio.DatagramProtocol):
    def __init__(self, fake_ip: str, fake_port: int) -> None:
        self.fake_ip = fake_ip
        self.fake_port = fake_port
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if len(data) < 20 or self.transport is None:
            return
        tx_id = data[8:20]
        xport = self.fake_port ^ (STUN_MAGIC_COOKIE >> 16)
        xip = struct.unpack("!I", socket.inet_aton(self.fake_ip))[0] ^ STUN_MAGIC_COOKIE
        attr = struct.pack("!HHBBHI", STUN_ATTR_XOR_MAPPED_ADDRESS, 8, 0, 0x01, xport, xip)
        hdr = struct.pack("!HHI12s", STUN_BINDING_RESPONSE, len(attr), STUN_MAGIC_COOKIE, tx_id)
        self.transport.sendto(hdr + attr, addr)


@pytest.mark.asyncio
async def test_detect_nat_type_and_encrypted_udp_relay_fallback():
    """Verify Cone vs Symmetric NAT classification, room-scoped UDP relay isolation, and automatic fallback."""
    loop = asyncio.get_running_loop()

    # 1. Two mock STUN servers returning different ports => symmetric NAT
    t1, _ = await loop.create_datagram_endpoint(
        lambda: _FakeStunServer("203.0.113.10", 41001), local_addr=("127.0.0.1", 0)
    )
    t2, _ = await loop.create_datagram_endpoint(
        lambda: _FakeStunServer("203.0.113.10", 41002), local_addr=("127.0.0.1", 0)
    )
    t3, _ = await loop.create_datagram_endpoint(
        lambda: _FakeStunServer("203.0.113.10", 41001), local_addr=("127.0.0.1", 0)
    )
    try:
        p1 = t1.get_extra_info("sockname")[1]
        p2 = t2.get_extra_info("sockname")[1]
        p3 = t3.get_extra_info("sockname")[1]

        res_sym = await detect_nat_type([("127.0.0.1", p1), ("127.0.0.1", p2)], timeout_sec=1.0)
        assert res_sym.ok is True
        assert res_sym.nat_type == "symmetric"

        res_cone = await detect_nat_type([("127.0.0.1", p1), ("127.0.0.1", p3)], timeout_sec=1.0)
        assert res_cone.ok is True
        assert res_cone.nat_type == "cone"
    finally:
        t1.close()
        t2.close()
        t3.close()

    # 2. Room-scoped opaque UDP relay forwards encrypted payload within same room and blocks cross-room
    relay = UDPRelayServer(host="127.0.0.1", port=0)
    relay_addr = await relay.start()
    peer_a = UDPRelayClient(relay_addr, room_secret="secret-room-alpha")
    peer_b = UDPRelayClient(relay_addr, room_secret="secret-room-alpha")
    intruder = UDPRelayClient(relay_addr, room_secret="other-room-beta")
    try:
        assert await peer_a.connect(timeout_sec=1.0) is True
        assert await peer_b.connect(timeout_sec=1.0) is True
        assert await intruder.connect(timeout_sec=1.0) is True

        opaque_ciphertext = b"\xde\xad\xbe\xef" * 16
        peer_a.send_to_peer(peer_b.peer_id, opaque_ciphertext)
        sender_id, received = await peer_b.recv(timeout_sec=1.0)
        assert sender_id == peer_a.peer_id
        assert received == opaque_ciphertext

        # Cross-room relay attempt is silently dropped
        intruder.send_to_peer(peer_b.peer_id, b"cross-room-spam")
        with pytest.raises(asyncio.TimeoutError):
            await peer_b.recv(timeout_sec=0.2)

        # 3. Automatic fallback from failed direct UDP hole-punching to relay
        dead_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        dead_sock.bind(("127.0.0.1", 0))
        dead_port = dead_sock.getsockname()[1]
        dead_sock.close()

        conn = await connect_peer_with_relay_fallback(
            peer_addr=("127.0.0.1", dead_port),
            room_secret="secret-room-alpha",
            relay_addr=relay_addr,
            punch_timeout_sec=0.25,
        )
        assert conn["connected"] is True
        assert conn["mode"] == "relay"
    finally:
        peer_a.close()
        peer_b.close()
        intruder.close()
        relay.close()
