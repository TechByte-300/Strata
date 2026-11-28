"""Chaos test: killing seed-2 mid-generation triggers hot-swap to seed-4-backup without losing context."""

import pytest
import torch

from swarm_lm.model_slice import TinyDemoTransformer
from tests.conftest import build_test_swarm


@pytest.mark.asyncio
async def test_mid_generation_hot_swap_recovery():
    _tracker, runtimes, swarm_client, http_client = await build_test_swarm()
    try:
        prompt = "Chaos recovery!"
        max_new = 8

        dist_tokens: list[int] = []
        hot_swaps: list[dict] = []

        async for ev in swarm_client.generate_stream(
            prompt=prompt,
            max_new_tokens=max_new,
            spot_check_rate=0.0,
            temperature=0.0,
        ):
            if ev["event"] == "token":
                dist_tokens.append(ev["token_id"])
                # Kill seed-2 right after token #3!
                if ev["step"] == 3:
                    runtimes["seed-2"].offline = True
            elif ev["event"] == "hot_swap":
                hot_swaps.append(ev)

        assert len(hot_swaps) == 1
        assert hot_swaps[0]["failed_node"] == "seed-2"
        new_hop_ids = [h["node_id"] for h in hot_swaps[0]["new_hops"]]
        assert "seed-4-backup" in new_hop_ids
        assert "seed-2" not in new_hop_ids

        # Verify the recovered tokens still match the monolithic reference model identically!
        ref_model = TinyDemoTransformer(seed=42)
        ref_ids = swarm_client.edge_model.encode(prompt)
        ref_generated: list[int] = []
        for _ in range(max_new):
            logits = ref_model.full_forward(torch.tensor([ref_ids], dtype=torch.long))[0, -1]
            nxt = int(torch.argmax(logits).item())
            ref_generated.append(nxt)
            ref_ids.append(nxt)

        assert dist_tokens == ref_generated
    finally:
        await http_client.aclose()
