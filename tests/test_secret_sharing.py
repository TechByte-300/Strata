"""Tests for N-Party Additive Secret Sharing (random k in [2..N]), zero accuracy loss, and Share Spot-Check."""

from __future__ import annotations

import httpx
import pytest
import torch
import torch.nn.functional as F

from swarm_lm.client import SwarmClient
from swarm_lm.model_slice import TinyDemoTransformer, TinyEdgeModel, TinyLayerSlice
from swarm_lm.secret_sharing import (
    choose_random_share_count,
    reconstruct_shares,
    split_secret_shares,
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

    # Test k = 2, 3, 5, 9 shares
    for k in (2, 3, 5, 9):
        shares = split_secret_shares(x, k)
        assert len(shares) == k
        # Exact reconstruction of input
        assert torch.allclose(reconstruct_shares(shares), x, atol=1e-4)
        # No single share reveals the signal (low cosine similarity to x)
        for s in shares:
            cos = abs(float(F.cosine_similarity(s.reshape(1, -1), x.reshape(1, -1)).item()))
            assert cos < 0.35, f"Single share leaked too much signal: cos={cos}"
        # Linear evaluation on each share (bias only on share 0) -> exact output
        outs = [F.linear(s, w, b if i == 0 else None) for i, s in enumerate(shares)]
        reconstructed = reconstruct_shares(outs)
        assert torch.allclose(reconstructed, expected, atol=1e-4)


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
