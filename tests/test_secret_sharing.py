"""Tests for N-Party Additive Secret Sharing (random k in [2..N]), zero accuracy loss, and Share Spot-Check."""

from __future__ import annotations

import httpx
import pytest
import torch
import torch.nn.functional as F

from swarm_lm.client import SwarmClient
from swarm_lm.model_slice import TinyDemoTransformer, TinyEdgeModel, TinyLayerSlice
from swarm_lm.secret_sharing import (
    RING_OUT_SCALE_BITS,
    RING_SCALE_BITS,
    choose_random_share_count,
    encode_fixed_point,
    group_peers_by_quant,
    reconstruct_shares_ring,
    select_diverse_peers,
    split_secret_shares_ring,
    subnet_key,
)
from swarm_lm.seed_node import SeedRuntime, create_seed_app
from swarm_lm.tracker import TrackerState, create_tracker_app
from tests.conftest import MultiAppASGITransport


def test_secret_sharing_math_exact_and_masks_signal():
    torch.manual_seed(7)
    x = torch.randn(1, 5, 128, dtype=torch.float32)
    w = torch.randn(256, 128, dtype=torch.float32) * 0.05
    b = torch.randn(256, dtype=torch.float32) * 0.02
    expected = F.linear(x, w, b)
    w_i64 = encode_fixed_point(w)
    b_i64 = encode_fixed_point(b, scale_bits=RING_OUT_SCALE_BITS)

    # Test k = 2, 3, 5, 9 shares in Z_{2^64}
    for k in (2, 3, 5, 9):
        shares = split_secret_shares_ring(x, k)
        assert len(shares) == k
        assert all(s.dtype == torch.int64 for s in shares)
        # Exact reconstruction of input (fixed-point precision 2^-16)
        assert torch.allclose(reconstruct_shares_ring(shares, scale_bits=RING_SCALE_BITS), x, atol=1e-4)
        # Every single share spans full 64-bit uniform range (zero bias toward x)
        for s in shares:
            assert s.abs().max().item() > (1 << 50)
        # Exact modular int64 linear evaluation on each share (bias only on share 0)
        outs = [
            torch.matmul(s, w_i64.T) + (b_i64 if i == 0 else 0)
            for i, s in enumerate(shares)
        ]
        reconstructed = reconstruct_shares_ring(outs)
        assert torch.allclose(reconstructed, expected, atol=5e-4)


def test_group_peers_by_quant_never_mixes_nf4_and_fp16():
    class _Peer:
        def __init__(self, nid: str, url: str, wq: str) -> None:
            self.node_id = nid
            self.url = url
            self.weight_quant = wq

    peers = [
        _Peer("p1", "http://198.51.100.1:5001", "none"),
        _Peer("p2", "http://198.51.101.1:5001", "none"),
        _Peer("p3", "http://203.0.113.1:5001", "nf4"),
    ]
    grp = group_peers_by_quant(peers)
    assert len(grp) == 2
    assert {p.weight_quant for p in grp} == {"none"}


def test_choose_random_share_count_varies_from_2_to_n():
    # With 5 peers and max_shares=None, random k should span 2..5
    seen = {choose_random_share_count(5, min_shares=2, max_shares=None) for _ in range(120)}
    assert seen.issubset({2, 3, 4, 5})
    assert len(seen) >= 3  # Truly randomized across [2..N]

    # Respects explicit max_shares cap
    capped = {choose_random_share_count(10, min_shares=2, max_shares=3) for _ in range(60)}
    assert capped == {2, 3}

    # Returns 1 when fewer than min_shares peers exist
    assert choose_random_share_count(1, min_shares=2) == 1


async def _build_replicated_swarm(
    replicas_per_segment: int = 3,
    malicious_nodes: set[str] | None = None,
):
    """Build a 2-segment TinyDemo swarm where each segment has `replicas_per_segment` distinct peers."""
    malicious_nodes = malicious_nodes or set()
    tracker_state = TrackerState()
    tracker_app = create_tracker_app(tracker_state)
    apps = {"http://tracker.local:5000": tracker_app}

    runtimes: dict[str, SeedRuntime] = {}
    segments = [(0, 3), (3, 6)]
    port = 5101
    for seg_i, (ls, le) in enumerate(segments):
        for rep_i in range(replicas_per_segment):
            nid = f"seg{seg_i}-rep{rep_i}"
            url = f"http://seed-{seg_i}-{rep_i}.local:{port}"
            port += 1
            rt = SeedRuntime(
                node_id=nid,
                url=url,
                tracker_url="http://tracker.local:5000",
                layer_slice=TinyLayerSlice(ls, le, device="cpu", seed=42),
                latency_ms=0.0,
                tee_enabled=False,
                malicious=(nid in malicious_nodes),
                max_batch_size=1,
            )
            apps[url] = create_seed_app(rt, enable_background_hb=False)
            runtimes[nid] = rt

    http_client = httpx.AsyncClient(transport=MultiAppASGITransport(apps), timeout=15.0)
    for rt in runtimes.values():
        rt._external_client = http_client
        await rt.register_with_tracker()

    edge = TinyEdgeModel(device="cpu", seed=42, tensor_dtype="float32")
    client = SwarmClient(
        client_id="ss-client",
        tracker_url="http://tracker.local:5000",
        edge_model=edge,
        http_client=http_client,
    )
    return tracker_state, runtimes, client, http_client


@pytest.mark.asyncio
async def test_secret_sharing_end_to_end_exact_equivalence():
    """Distributed N-party Secret Sharing (random k in 2..4) produces the EXACT same tokens as local TinyDemoTransformer."""
    tracker_state, _runtimes, swarm_client, http_client = await _build_replicated_swarm(replicas_per_segment=4)
    try:
        prompt = "Secret sharing test"
        # Ground truth from local monolithic model
        base = TinyDemoTransformer(seed=42)
        toks = swarm_client.edge_model.encode(prompt)
        gt_tokens: list[int] = []
        cur_toks = list(toks)
        for _ in range(5):
            logits = base.full_forward(torch.tensor([cur_toks], dtype=torch.long))[0, -1]
            nxt = int(torch.argmax(logits).item())
            gt_tokens.append(nxt)
            cur_toks.append(nxt)

        # Distributed Secret Sharing with random k in [2..4]
        ss_tokens: list[int] = []
        observed_k: set[int] = set()
        chain_ready_ev = None
        async for ev in swarm_client.generate_stream(
            prompt=prompt,
            max_new_tokens=5,
            temperature=0.0,
            repetition_penalty=1.0,
            spot_check_rate=0.0,
            secret_sharing=True,
            min_shares=2,
            max_shares=None,
        ):
            if ev["event"] == "chain_ready":
                chain_ready_ev = ev
            elif ev["event"] == "secret_shares_step":
                observed_k.add(ev["shares_min"])
                observed_k.add(ev["shares_max"])
            elif ev["event"] == "token":
                ss_tokens.append(ev["token_id"])

        assert chain_ready_ev is not None
        assert chain_ready_ev["secret_sharing"]["enabled"] is True
        assert chain_ready_ev["secret_sharing"]["active_segments"] == 2
        assert ss_tokens == gt_tokens, f"Token mismatch: {ss_tokens} != {gt_tokens}"
        assert any(k >= 2 for k in observed_k)
        assert max(observed_k) <= 4
    finally:
        await http_client.aclose()


@pytest.mark.asyncio
async def test_secret_sharing_spot_check_catches_and_bans_malicious_peer():
    """When a malicious peer injects noise into a secret share, Spot-Check detects & bans it."""
    tracker_state, _runtimes, swarm_client, http_client = await _build_replicated_swarm(
        replicas_per_segment=3,
        malicious_nodes={"seg0-rep0"},
    )
    try:
        spot_events: list[dict] = []
        async for ev in swarm_client.generate_stream(
            prompt="Catch cheater",
            max_new_tokens=2,
            temperature=0.0,
            repetition_penalty=1.0,
            spot_check_rate=1.0,
            secret_sharing=True,
            min_shares=2,
            max_shares=3,
        ):
            if ev["event"] == "spot_check":
                spot_events.append(ev)

        assert len(spot_events) >= 1
        assert any(e.get("secret_share") is True for e in spot_events)
        # Either seg0-rep0 was directly caught or compared against an honest peer -> low cosine similarity recorded
        bad_checks = [e for e in spot_events if e["cosine_similarity"] < 0.98]
        assert len(bad_checks) >= 1
        assert len(tracker_state.audit_log) >= 1
    finally:
        await http_client.aclose()


def test_anti_sybil_subnet_diversity_blocks_same_subnet_farm():
    """A Sybil farm of 10 nodes on the same /24 subnet can only contribute at most 1 share."""
    class _FakePeer:
        def __init__(self, node_id: str, url: str) -> None:
            self.node_id = node_id
            self.url = url

    farm = [_FakePeer(f"farm-{i}", f"http://203.0.113.{10 + i}:5001") for i in range(10)]
    honest = [
        _FakePeer("honest-a", "http://198.51.100.5:5001"),
        _FakePeer("honest-b", "http://192.0.2.8:5001"),
    ]
    # Pure farm -> only 1 distinct /24 subnet!
    picked_farm_only = select_diverse_peers(farm, 5, strict_subnet_diversity=True)
    assert len(picked_farm_only) == 1
    assert subnet_key(picked_farm_only[0].url) == "v4:203.0.113.0/24"

    # Farm + 2 honest peers -> at most 3 distinct /24 subnets, never 2 from farm!
    picked = select_diverse_peers(farm + honest, 5, strict_subnet_diversity=True)
    assert len(picked) == 3
    subnets = [subnet_key(p.url) for p in picked]
    assert len(set(subnets)) == 3


@pytest.mark.asyncio
async def test_fast_edge_secret_sharing_exact_equivalence_and_fast_middle_hops():
    """Fast Edge mode runs Secret Sharing on boundary layers [0..1) and [5..6) and 1 fast hop for middle layers [1..5)."""
    _tracker, _runtimes, swarm_client, http_client = await _build_replicated_swarm(replicas_per_segment=3)
    try:
        prompt = "Fast edge privacy"
        base = TinyDemoTransformer(seed=42)
        toks = swarm_client.edge_model.encode(prompt)
        gt_tokens: list[int] = []
        cur_toks = list(toks)
        for _ in range(4):
            logits = base.full_forward(torch.tensor([cur_toks], dtype=torch.long))[0, -1]
            nxt = int(torch.argmax(logits).item())
            gt_tokens.append(nxt)
            cur_toks.append(nxt)

        edge_tokens: list[int] = []
        fast_hops_seen: list[int] = []
        ready_ev = None
        async for ev in swarm_client.generate_stream(
            prompt=prompt,
            max_new_tokens=4,
            temperature=0.0,
            repetition_penalty=1.0,
            spot_check_rate=0.0,
            secret_sharing=True,
            secret_sharing_mode="edge",
            edge_layers=1,
            min_shares=2,
            max_shares=3,
        ):
            if ev["event"] == "chain_ready":
                ready_ev = ev
            elif ev["event"] == "secret_shares_step":
                fast_hops_seen.append(ev["fast_middle_hops"])
            elif ev["event"] == "token":
                edge_tokens.append(ev["token_id"])

        assert ready_ev is not None
        assert ready_ev["secret_sharing"]["mode"] == "edge"
        assert edge_tokens == gt_tokens, f"Edge mode token mismatch: {edge_tokens} != {gt_tokens}"
        assert any(fh > 0 for fh in fast_hops_seen), "Expected fast single-hop middle layers in edge mode"
    finally:
        await http_client.aclose()


@pytest.mark.asyncio
async def test_tracker_anti_sybil_per_subnet_registration_cap():
    """Tracker rejects excess registrations from the same public /24 subnet with HTTP 429."""
    from swarm_lm.crypto import NodeKeyPair

    tracker_state = TrackerState(max_seeds_per_subnet=2)
    app = create_tracker_app(tracker_state)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://tracker.local") as client:
        for i in range(3):
            kp = NodeKeyPair.generate()
            r = await client.post(
                "/register_seed",
                json={
                    "node_id": f"sybil-{i}",
                    "url": f"http://203.0.113.{20 + i}:5001",
                    "public_key_b64": kp.public_key_b64,
                    "model_id": "aimodel:test",
                    "layer_start": 0,
                    "layer_end": 2,
                },
            )
            if i < 2:
                assert r.status_code == 200
            else:
                assert r.status_code == 429
                assert "Anti-Sybil" in r.json()["detail"]


def test_gpu_ring_linear_forward_bit_exact_and_cached():
    """`ring_linear_forward` is bit-for-bit identical (`torch.equal`) to Z_{2^64} int64 matmul and caches weights once."""
    from swarm_lm.secret_sharing import prepare_ring_weight, ring_linear_forward

    torch.manual_seed(123)
    x = torch.randn(1, 7, 128, dtype=torch.float32)
    shares = split_secret_shares_ring(x, 4)

    # 1. Standard weight scale (fast single batched float64 GEMM path)
    w = torch.randn(256, 128, dtype=torch.float32) * 0.08
    b = torch.randn(256, dtype=torch.float32) * 0.03
    w_i64 = encode_fixed_point(w)
    b_i64 = encode_fixed_point(b, scale_bits=RING_OUT_SCALE_BITS)
    cached = prepare_ring_weight(w, b, device="cpu")
    assert cached.single_limb_ok is True

    for idx, s in enumerate(shares):
        inc_b = idx == 0
        ref = torch.matmul(s, w_i64.T) + (b_i64 if inc_b else 0)
        got = ring_linear_forward(s, cached, include_bias=inc_b)
        assert torch.equal(got, ref), "Fast limb GEMM must match Z_{2^64} int64 matmul bit-for-bit!"

    # 2. Extreme outlier weights forcing multi-limb fallback path -> still bit-for-bit identical!
    w_huge = torch.randn(64, 128, dtype=torch.float32) * 5000.0
    w_huge_i64 = encode_fixed_point(w_huge)
    cached_huge = prepare_ring_weight(w_huge, None, device="cpu")
    assert cached_huge.single_limb_ok is False
    ref_h = torch.matmul(shares[0], w_huge_i64.T)
    got_h = ring_linear_forward(shares[0], cached_huge, include_bias=False)
    assert torch.equal(got_h, ref_h)

    # 3. Verify TinyLayerSlice caches encoded weights on first call instead of reconverting per token
    sl = TinyLayerSlice(0, 2, device="cpu", seed=42)
    assert len(sl._ring_weight_cache) == 0
    out1 = sl.forward_linear(0, "qkv", shares[0], include_bias=True)
    assert (0, "qkv") in sl._ring_weight_cache
    cached_obj_id = id(sl._ring_weight_cache[(0, "qkv")])
    out2 = sl.forward_linear(0, "qkv", shares[0], include_bias=True)
    assert id(sl._ring_weight_cache[(0, "qkv")]) == cached_obj_id
    assert torch.equal(out1, out2)


def test_anti_sybil_asn_diversity_blocks_multi_subnet_cloud_farm():
    """A Sybil farm across 5 different /24 subnets of the SAME cloud provider (ASN) gets at most 1 share."""
    class _AsnPeer:
        def __init__(self, nid: str, url: str, asn: str) -> None:
            self.node_id = nid
            self.url = url
            self.asn = asn

    # Attacker rents 5 VPS nodes in 5 distinct /24 subnets, all on AS24940
    cloud_farm = [_AsnPeer(f"vps-{i}", f"http://198.{50 + i}.100.10:5001", "AS24940") for i in range(5)]
    honest = [
        _AsnPeer("isp-de", "http://203.0.113.7:5001", "AS3320"),
        _AsnPeer("isp-fi", "http://192.0.2.9:5001", "AS790"),
    ]
    picked = select_diverse_peers(cloud_farm + honest, 4, strict_subnet_diversity=True)
    assert len(picked) == 3
    asns = {p.asn for p in picked}
    assert asns == {"AS24940", "AS3320", "AS790"}


@pytest.mark.asyncio
async def test_strict_privacy_blocks_silent_plaintext_fallback():
    """With `strict_privacy=True`, client refuses to fall back to 1-peer plaintext when < min_shares peers exist."""
    _tracker, _runtimes, swarm_client, http_client = await _build_replicated_swarm(replicas_per_segment=1)
    try:
        with pytest.raises(RuntimeError, match="Strict privacy violation blocked"):
            async for _ in swarm_client.generate_stream(
                prompt="Top secret",
                max_new_tokens=2,
                secret_sharing=True,
                secret_sharing_mode="full",
                min_shares=2,
                strict_privacy=True,
            ):
                pass
    finally:
        await http_client.aclose()


@pytest.mark.asyncio
async def test_full_secret_sharing_with_blind_relay_and_speculative_decoding():
    """Full Secret Sharing across ALL layers + blind Guard Relay + local Speculative Decoding:
    1) Produces 100% identical tokens to local monolithic model (zero middle-layer leakage, zero accuracy loss).
    2) Drastically reduces swarm forward passes per generated token via batched verification."""
    from swarm_lm.model_slice import LocalCausalDraftModel

    _tracker, _runtimes, swarm_client, http_client = await _build_replicated_swarm(replicas_per_segment=4)
    try:
        prompt = "Full MPC + Speculative speedup"
        base = TinyDemoTransformer(seed=42)
        toks = swarm_client.edge_model.encode(prompt)
        gt_tokens: list[int] = []
        cur_toks = list(toks)
        for _ in range(10):
            logits = base.full_forward(torch.tensor([cur_toks], dtype=torch.long))[0, -1]
            nxt = int(torch.argmax(logits).item())
            gt_tokens.append(nxt)
            cur_toks.append(nxt)

        # Local draft model (even when partially mismatched on some steps, verification is 100% lossless!)
        drafter = LocalCausalDraftModel(TinyDemoTransformer(seed=42))

        ss_tokens: list[int] = []
        spec_events: list[dict] = []
        ss_step_events: list[dict] = []
        async for ev in swarm_client.generate_stream(
            prompt=prompt,
            max_new_tokens=10,
            temperature=0.0,
            repetition_penalty=1.0,
            spot_check_rate=0.0,
            secret_sharing=True,
            secret_sharing_mode="full",
            min_shares=3,
            max_shares=4,
            strict_privacy=True,
            relay_privacy=True,
            draft_model=drafter,
            speculative_steps=4,
        ):
            if ev["event"] == "token":
                ss_tokens.append(ev["token_id"])
            elif ev["event"] == "speculative_step":
                spec_events.append(ev)
            elif ev["event"] == "secret_shares_step":
                ss_step_events.append(ev)

        assert ss_tokens == gt_tokens, f"Speculative Full-SS mismatch: {ss_tokens} != {gt_tokens}"
        assert all(ev["fast_middle_hops"] == 0 for ev in ss_step_events), "All middle layers must be secret-shared!"
        assert all(ev["shares_min"] >= 3 for ev in ss_step_events)
        assert sum(ev["accepted"] for ev in spec_events) >= 6
        # 10 tokens generated in <= 4 swarm passes (1 prefill + <= 3 speculative batch passes) instead of 10!
        assert len(ss_step_events) <= 4

        # Also verify imperfect draft model (different random seed -> frequent rejections) STILL produces 100% exact tokens!
        imperfect_drafter = LocalCausalDraftModel(TinyDemoTransformer(seed=999))
        ss_tokens_imp: list[int] = []
        async for ev in swarm_client.generate_stream(
            prompt=prompt,
            max_new_tokens=6,
            temperature=0.0,
            repetition_penalty=1.0,
            spot_check_rate=0.0,
            secret_sharing=True,
            secret_sharing_mode="full",
            min_shares=2,
            strict_privacy=True,
            draft_model=imperfect_drafter,
            speculative_steps=3,
        ):
            if ev["event"] == "token":
                ss_tokens_imp.append(ev["token_id"])
        assert ss_tokens_imp == gt_tokens[:6]
    finally:
        await http_client.aclose()


def test_binary_ws_linear_channel_end_to_end():
    """Persistent binary AEAD WebSocket `/ws/linear` computes exact int64 shares without JSON or Base64."""
    import struct
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from fastapi.testclient import TestClient
    from swarm_lm.crypto import pack_binary_tensor, unpack_binary_tensor, wrap_onion_with_keys

    sl = TinyLayerSlice(0, 2, device="cpu", seed=42)
    rt = SeedRuntime(
        node_id="ws-seed",
        url="http://ws-seed.local:5200",
        tracker_url="http://tracker.local:5000",
        layer_slice=sl,
        latency_ms=0.0,
        secret="room-key",
    )
    app = create_seed_app(rt, enable_background_hb=False)
    x = torch.randn(1, 4, 128, dtype=torch.float32)
    shares = split_secret_shares_ring(x, 2)

    with TestClient(app) as tc:
        envelope, ret_keys = wrap_onion_with_keys([(rt.url, rt.keypair.public_key_b64)])
        aead = AESGCM(ret_keys[0])
        with tc.websocket_connect("/ws/linear", headers={"X-Swarm-Secret": "room-key"}) as ws:
            ws.send_text(envelope)
            assert ws.receive_bytes() == b"OK"

            outs = []
            for seq_no, sh in enumerate(shares):
                proj_b = b"qkv"
                hdr = struct.pack("<HBB", 0, 1 if seq_no == 0 else 0, len(proj_b))
                plain = hdr + proj_b + pack_binary_tensor(sh, dtype="int64")
                ct = aead.encrypt(struct.pack("<IQ", 1, seq_no), plain, b"swarmlm-ws-v1")
                ws.send_bytes(struct.pack("<Q", seq_no) + ct)

                raw_resp = ws.receive_bytes()
                (r_seq,) = struct.unpack("<Q", raw_resp[:8])
                assert r_seq == seq_no
                out_plain = aead.decrypt(struct.pack("<IQ", 2, seq_no), raw_resp[8:], b"swarmlm-ws-v1")
                out_t, dt = unpack_binary_tensor(out_plain, device="cpu")
                assert dt == "int64"
                outs.append(out_t)

    rec = reconstruct_shares_ring(outs)
    expected = sl.forward_linear(0, "qkv", x, include_bias=True)
    assert torch.allclose(rec, expected, atol=5e-4)


def test_int8_ring_backend_bit_exact_and_compact_vram():
    """8x3 balanced signed `int8` ring engine (`backend='int8'`) is 100% bit-exact (`torch.equal`) across
    multi-chunk dimensions (`K=1536 > 512`) and int64 boundary values (`-2^63`, `2^63-1`, `-1`), using 3 bytes/weight."""
    from swarm_lm.secret_sharing import prepare_ring_weight, ring_linear_forward

    torch.manual_seed(2026)
    x = torch.randn(1, 5, 1536, dtype=torch.float32)
    shares = split_secret_shares_ring(x, 3)
    # Inject exact two's-complement extreme edge cases into share 0
    shares[0][0, 0, 0] = -(1 << 63)
    shares[0][0, 0, 1] = (1 << 63) - 1
    shares[0][0, 0, 2] = -1
    shares[0][0, 0, 3] = 0

    w = torch.randn(384, 1536, dtype=torch.float32) * 0.25
    b = torch.randn(384, dtype=torch.float32) * 0.05
    w_i64 = encode_fixed_point(w)
    b_i64 = encode_fixed_point(b, scale_bits=RING_OUT_SCALE_BITS)

    cached_i8 = prepare_ring_weight(w, b, device="cpu", backend="int8")
    assert cached_i8.backend == "int8"
    assert cached_i8.w_t_i8_packed is not None
    assert cached_i8.w_t_i8_packed.dtype == torch.int8
    # 3 bytes per weight vs 8 bytes in float64 -> 2.67x smaller in VRAM!
    assert cached_i8.w_t_i8_packed.numel() == 3 * w.numel()

    for idx, sh in enumerate(shares):
        inc_b = idx == 0
        ref = torch.matmul(sh, w_i64.T) + (b_i64 if inc_b else 0)
        got = ring_linear_forward(sh, cached_i8, include_bias=inc_b)
        assert torch.equal(got, ref), f"INT8 ring engine mismatch on share {idx}!"


@pytest.mark.asyncio
async def test_spoofed_asn_defeated_by_server_and_client_verified_operator():
    """Defeats self-reported ASN spoofing:
    1) Tracker ignores fake `asn` sent by registering seed and overwrites it with IP-verified operator.
    2) Client blocks a Hetzner farm spanning 5 completely different /8 blocks even when each node lies with a distinct ASN."""
    from swarm_lm.crypto import NodeKeyPair

    class _SpoofPeer:
        def __init__(self, nid: str, url: str, fake_asn: str) -> None:
            self.node_id = nid
            self.url = url
            self.asn = fake_asn

    # 1. Attacker rents 5 Hetzner servers in 5 different /8s and lies with 5 distinct fake ASNs
    hetzner_ips = ["95.216.10.5", "65.108.20.9", "135.181.30.1", "49.12.40.2", "159.69.50.3"]
    spoof_farm = [_SpoofPeer(f"hz-{i}", f"http://{ip}:5001", f"AS9000{i}") for i, ip in enumerate(hetzner_ips)]
    picked_hz = select_diverse_peers(spoof_farm, 5, strict_subnet_diversity=True)
    assert len(picked_hz) == 1, "Multi-/8 Hetzner farm with spoofed ASNs must get at most 1 share!"

    # 2. Attacker rents 4 VPSes in 4 distinct /24s of the same /16 datacenter with 4 fake ASNs
    dc16_farm = [_SpoofPeer(f"dc-{i}", f"http://198.50.{10 + i}.7:5001", f"AS8000{i}") for i in range(4)]
    picked_dc = select_diverse_peers(dc16_farm, 4, strict_subnet_diversity=True)
    assert len(picked_dc) == 1, "Same-/16 datacenter farm with spoofed ASNs must get at most 1 share!"

    # 3. Tracker `/register_seed` discards self-reported `asn="AS_FAKE_999"` and sets verified `AS24940`
    tracker_state = TrackerState()
    app = create_tracker_app(tracker_state)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://tracker.local") as client:
        kp = NodeKeyPair.generate()
        r = await client.post(
            "/register_seed",
            json={
                "node_id": "liar-seed",
                "url": "http://95.216.42.10:5001",
                "public_key_b64": kp.public_key_b64,
                "model_id": "aimodel:test",
                "layer_start": 0,
                "layer_end": 2,
                "asn": "AS_FAKE_999",
            },
        )
        assert r.status_code == 200
        peers_resp = await client.get("/peers", params={"model_id": "aimodel:test"})
        peers = peers_resp.json()
        assert len(peers) == 1
        assert peers[0]["asn"] == "AS24940"


@pytest.mark.asyncio
async def test_relay_blocks_private_lan_and_loopback_ssrf_in_public_room():
    """In a non-local room, relays refuse to forward to registered RFC1918 / router / loopback addresses (`HTTP 403`)."""
    from fastapi import HTTPException

    sl = TinyLayerSlice(0, 2, device="cpu", seed=42)
    rt = SeedRuntime(
        node_id="public-relay",
        url="http://198.51.100.10:5001",
        tracker_url="http://203.0.113.1:5000",  # Public tracker (not loopback/.local)
        layer_slice=sl,
        allow_private_relay=False,
    )
    # Even if an attacker managed to register private/home-router URLs in `_known_peer_urls`:
    evil_targets = [
        "http://192.168.1.1:80",
        "http://10.0.0.1:8080",
        "http://172.16.5.4:5000",
        "http://127.0.0.1:8080",
        "http://localhost:8080",
        "http://100.64.1.5:5001",
    ]
    rt._known_peer_urls = set(evil_targets) | {"http://192.0.2.55:5001"}
    rt._peers_refreshed_at = 1e12

    for bad_url in evil_targets:
        with pytest.raises(HTTPException) as exc_info:
            await rt.authorize_next_url(bad_url)
        assert exc_info.value.status_code == 403
        assert "private/local" in str(exc_info.value.detail)

    # Legitimate public peer succeeds
    ok = await rt.authorize_next_url("http://192.0.2.55:5001")
    assert ok == "http://192.0.2.55:5001"


@pytest.mark.asyncio
async def test_privacy_defaults_full_relay_and_explicit_fallback_warning():
    """`secret_sharing=True` defaults to `mode='full'` + `relay_privacy=True`, and emits explicit `privacy_warning`
    instead of silent fallback when only 1 peer is online (`strict_privacy=False`)."""
    _tracker, _runtimes, swarm_client, http_client = await _build_replicated_swarm(replicas_per_segment=1)
    try:
        ready_ev = None
        warnings: list[dict] = []
        async for ev in swarm_client.generate_stream(
            prompt="Warn me",
            max_new_tokens=2,
            secret_sharing=True,
        ):
            if ev["event"] == "chain_ready":
                ready_ev = ev
            elif ev["event"] == "privacy_warning":
                warnings.append(ev)

        assert ready_ev is not None
        ss_info = ready_ev["secret_sharing"]
        assert ss_info["mode"] == "full"
        assert ss_info["relay_privacy"] is True
        assert ss_info["degraded_fallback"] is True
        assert len(warnings) >= 1
        assert warnings[0]["reason"] == "single_peer_fallback"
    finally:
        await http_client.aclose()
