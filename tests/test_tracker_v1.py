"""Tests for v1.0 Tracker features: SQLite quota/ban persistence, /recommend_slice, and X-Swarm-Secret."""

from pathlib import Path

import httpx
import pytest

from swarm_lm.model_slice import TinyDemoTransformer
from swarm_lm.protocol import RecommendSliceRequest, SeedRegistration, SpotCheckReport
from swarm_lm.tracker import TrackerState, create_tracker_app


@pytest.mark.asyncio
async def test_sqlite_persistence_survives_restart(tmp_path: Path):
    db_file = tmp_path / "tracker.db"
    manifest = TinyDemoTransformer(seed=42).build_manifest()

    # 1. Start tracker #1, register seed, earn credits, then ban a second seed
    st1 = TrackerState(db_path=db_file)
    app1 = create_tracker_app(st1)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app1), base_url="http://t") as c:
        await c.post("/manifests", json=manifest.model_dump())
        await c.post(
            "/register_seed",
            json=SeedRegistration(
                node_id="good-seed",
                url="http://s1:5001",
                public_key_b64="pk1",
                model_id=manifest.model_id,
                layer_start=0,
                layer_end=3,
            ).model_dump(),
        )
        await c.post("/heartbeat", json={"node_id": "good-seed", "tokens_processed_delta": 100})

        await c.post(
            "/register_seed",
            json=SeedRegistration(
                node_id="bad-seed",
                url="http://s2:5002",
                public_key_b64="pk2",
                model_id=manifest.model_id,
                layer_start=3,
                layer_end=6,
            ).model_dump(),
        )
        await c.post(
            "/spot_check",
            json=SpotCheckReport(
                reporter_id="c1",
                target_node_id="bad-seed",
                reference_node_id="good-seed",
                layer_start=3,
                layer_end=6,
                cosine_similarity=0.12,
            ).model_dump(),
        )
    st1.db.close()

    # 2. Restart tracker #2 on the SAME SQLite DB
    st2 = TrackerState(db_path=db_file)
    app2 = create_tracker_app(st2)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://t") as c:
        await c.post("/manifests", json=manifest.model_dump())
        r_good = await c.post(
            "/register_seed",
            json=SeedRegistration(
                node_id="good-seed",
                url="http://s1:5001",
                public_key_b64="pk1",
                model_id=manifest.model_id,
                layer_start=0,
                layer_end=3,
            ).model_dump(),
        )
        assert r_good.status_code == 200
        assert r_good.json()["credits"] > 0

        # Banned seed must stay banned after restart!
        r_bad = await c.post(
            "/register_seed",
            json=SeedRegistration(
                node_id="bad-seed",
                url="http://s2:5002",
                public_key_b64="pk2",
                model_id=manifest.model_id,
                layer_start=3,
                layer_end=6,
            ).model_dump(),
        )
        assert r_bad.status_code == 403
    st2.db.close()


@pytest.mark.asyncio
async def test_recommend_slice_and_secret_auth():
    manifest = TinyDemoTransformer(seed=42).build_manifest()
    st = TrackerState(secret="top-secret-room")
    app = create_tracker_app(st)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        # Missing secret -> 401
        r_unauth = await c.get("/status")
        assert r_unauth.status_code == 401

        hdr = {"X-Swarm-Secret": "top-secret-room"}
        await c.post("/manifests", json=manifest.model_dump(), headers=hdr)
        # Cover layers [0, 4) -> layers [4, 6) have 0 replicas
        await c.post(
            "/register_seed",
            json=SeedRegistration(
                node_id="s1",
                url="http://s1:5001",
                public_key_b64="pk",
                model_id=manifest.model_id,
                layer_start=0,
                layer_end=4,
            ).model_dump(),
            headers=hdr,
        )
        r_rec = await c.post(
            "/recommend_slice",
            json=RecommendSliceRequest(model_id=manifest.model_id, slice_size=2).model_dump(),
            headers=hdr,
        )
        assert r_rec.status_code == 200
        body = r_rec.json()
        assert body["layer_start"] == 4
        assert body["layer_end"] == 6
        assert body["current_min_replicas"] == 0
