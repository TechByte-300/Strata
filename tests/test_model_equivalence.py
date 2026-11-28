"""Verify distributed sliced inference with KV-cache matches non-distributed full model."""

import pytest
import torch

from swarm_lm.model_slice import TinyDemoTransformer
from tests.conftest import build_test_swarm


@pytest.mark.asyncio
async def test_distributed_matches_full_model_autoregressive():
    _tracker, _runtimes, swarm_client, http_client = await build_test_swarm()
    try:
        prompt = "SwarmLM test!"
        max_new = 8

        # 1. Run distributed generation through 3 onion-routed seeds
        dist_tokens: list[int] = []
        async for ev in swarm_client.generate_stream(
            prompt=prompt,
            max_new_tokens=max_new,
            spot_check_rate=0.0,
            temperature=0.0,
        ):
            if ev["event"] == "token":
                dist_tokens.append(ev["token_id"])

        # 2. Run reference monolithic model locally
        ref_model = TinyDemoTransformer(seed=42)
        ref_ids = swarm_client.edge_model.encode(prompt)
        ref_generated: list[int] = []
        for _ in range(max_new):
            inp = torch.tensor([ref_ids], dtype=torch.long)
            logits = ref_model.full_forward(inp)[0, -1]
            nxt = int(torch.argmax(logits).item())
            ref_generated.append(nxt)
            ref_ids.append(nxt)

        assert dist_tokens == ref_generated
    finally:
        await http_client.aclose()
