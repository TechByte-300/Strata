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
