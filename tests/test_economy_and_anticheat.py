"""Tests for uptime quota multipliers, credit cap/decay, and Spot-Check malicious seed banning."""

import pytest

from swarm_lm.tracker import QuotaLedger, SeedRecord
from tests.conftest import build_test_swarm


def test_quota_uptime_multiplier_cap_and_decay():
    ledger = QuotaLedger(credit_cap=1000.0, daily_decay_rate=0.10)
    assert ledger.uptime_multiplier(100) == 1.0
    assert ledger.uptime_multiplier(4000) == 1.25
    assert ledger.uptime_multiplier(20000) == 1.6
    assert ledger.uptime_multiplier(50000) == 2.0

    rec = SeedRecord(
        node_id="s1",
        url="http://s1",
        public_key_b64="pk",
        model_id="m1",
        layer_start=0,
        layer_end=2,
        registered_at=0.0,
        last_credit_update=0.0,
    )
    # After 12h uptime (2.0x) with 1 replica (scarcity 1.5x) and 2 layers: 100 * 2 * 2.0 * 1.5 = 600
    c1 = ledger.award(rec, tokens_delta=100, replicas=1, now=43_200.0)
    assert c1 == pytest.approx(600.0)

    # Cap enforcement
    c2 = ledger.award(rec, tokens_delta=10_000, replicas=1, now=43_200.0)
    assert c2 == pytest.approx(1000.0)

    # 1 full day of idle decay (-10%) -> 900.0
    decayed = ledger.apply_decay(rec.credits, elapsed_seconds=86_400.0)
    assert decayed == pytest.approx(900.0)


@pytest.mark.asyncio
async def test_spot_check_detects_and_bans_malicious_seed():
    tracker_state, _runtimes, swarm_client, http_client = await build_test_swarm(malicious_seed2=True)
    try:
        spot_events = []
        hot_swaps = []
        async for ev in swarm_client.generate_stream(
            prompt="Check honesty!",
            max_new_tokens=4,
            spot_check_rate=1.0,
            temperature=0.0,
        ):
            if ev["event"] == "spot_check":
                spot_events.append(ev)
            elif ev["event"] == "hot_swap":
                hot_swaps.append(ev)

        assert len(spot_events) >= 1
        assert spot_events[0]["target"] == "seed-2"
        assert spot_events[0]["cosine_similarity"] < 0.90
        assert spot_events[0]["action"] == "banned"

        # Tracker must have permanently banned seed-2 and wiped its credits
        assert tracker_state.seeds["seed-2"].banned is True
        assert tracker_state.seeds["seed-2"].credits == 0.0

        # Client must have swapped away from seed-2 to seed-4-backup
        assert len(hot_swaps) == 1
        assert hot_swaps[0]["reason"] == "spot_check_failed"
    finally:
        await http_client.aclose()
