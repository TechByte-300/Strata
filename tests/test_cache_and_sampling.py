"""Tests for LRU/TTL SessionCacheManager, repetition_penalty/top_p sampling, and OpenAI /v1/chat/completions."""

import httpx
import pytest
import torch

from swarm_lm.client import sample_next_token
from swarm_lm.model_slice import SessionCacheManager, TinyEdgeModel
from swarm_lm.ui.server import create_ui_app
from tests.conftest import build_test_swarm


def test_session_cache_lru_and_ttl():
    mgr: SessionCacheManager[str] = SessionCacheManager(max_sessions=2, ttl_seconds=10.0)
    mgr.set("s1", "v1", now=0.0)
    mgr.set("s2", "v2", now=1.0)
    # Touch s1 so s2 becomes least recently used
    assert mgr.get("s1", now=2.0) == "v1"
    mgr.set("s3", "v3", now=3.0)
    assert mgr.get("s2", now=3.0) is None
    assert mgr.get("s1", now=3.0) == "v1"
    assert mgr.get("s3", now=3.0) == "v3"

    # After TTL (15s > 10s), everything expires
    assert mgr.get("s1", now=15.0) is None
    assert len(mgr) == 0


def test_repetition_penalty_demotes_seen_token():
    logits = torch.tensor([1.0, 2.0, 1.9, 0.5])
    # Without penalty, argmax is token 1 (2.0)
    assert sample_next_token(logits, seen_tokens=[], temperature=0.0, repetition_penalty=1.0) == 1
    # With repetition_penalty=1.5 on token 1: 2.0 / 1.5 = 1.33 < 1.9 -> picks token 2
    assert sample_next_token(logits, seen_tokens=[1], temperature=0.0, repetition_penalty=1.5) == 2


@pytest.mark.asyncio
async def test_openai_compatible_chat_completions_endpoint():
    _tracker, _runtimes, swarm_client, http_client = await build_test_swarm()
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
            resp = await ui_client.post(
                "/v1/chat/completions",
                json={
                    "model": "swarm-lm",
                    "messages": [
                        {"role": "user", "content": "Hello"},
                        {"role": "assistant", "content": "Hi!"},
                        {"role": "user", "content": "Test multi-turn"},
                    ],
                    "max_tokens": 6,
                    "temperature": 0.0,
                    "stream": False,
                },
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["object"] == "chat.completion"
            assert data["choices"][0]["message"]["role"] == "assistant"
            assert data["usage"]["completion_tokens"] == 6
    finally:
        await http_client.aclose()


@pytest.mark.asyncio
async def test_ui_multi_server_lobby_and_skills():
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
            # 1. Default status has ready model with lobby metadata
            st = (await ui_client.get("/api/status")).json()
            assert st["online"] is True
            assert len(st["models"]) == 1
            assert st["models"][0]["status"] == "ready"
            assert st["models"][0]["covered_layers"] == st["models"][0]["total_layers"]
            assert st["models"][0]["missing_ranges"] == []

            # 2. Announce a new waiting model in lobby
            ann = await ui_client.post(
                "/api/lobby/announce",
                json={
                    "name": "Qwen/Qwen2.5-32B-Instruct",
                    "architecture": "Qwen2ForCausalLM",
                    "num_layers": 16,
                    "host_label": "@alex",
                },
            )
            assert ann.status_code == 200
            waiting_id = ann.json()["model_id"]

            st2 = (await ui_client.get("/api/status")).json()
            waiting_model = next(m for m in st2["models"] if m["manifest"]["model_id"] == waiting_id)
            assert waiting_model["status"] == "waiting"
            assert waiting_model["covered_layers"] == 0
            assert waiting_model["missing_ranges"] == [[0, 16]]
            assert waiting_model["host_label"] == "@alex"

            # 3. Recommend slice for waiting model returns join command
            rec = (
                await ui_client.post(
                    "/api/lobby/recommend",
                    json={"model_id": waiting_id, "slice_size": 8},
                )
            ).json()
            assert rec["layer_start"] == 0
            assert rec["layer_end"] == 8
            assert "--layers 0:8" in rec["join_command"]

            # 4. Add & switch & delete a private server
            added = (
                await ui_client.post(
                    "/api/servers",
                    json={
                        "name": "Lab 4090",
                        "tracker_url": "http://10.0.0.5:5001",
                        "secret": "room-key",
                    },
                )
            ).json()
            srv_id = added["server"]["id"]
            assert added["server"]["has_secret"] is True

            sel = await ui_client.post("/api/servers/select", json={"server_id": "default"})
            assert sel.status_code == 200
            assert sel.json()["active_server"]["id"] == "default"

            deleted = await ui_client.delete(f"/api/servers/{srv_id}")
            assert deleted.status_code == 200
            assert len(deleted.json()["servers"]) == 1

            # 5. /api/chat accepts local skills via system_prompt
            chat_resp = await ui_client.post(
                "/api/chat",
                json={
                    "messages": [{"role": "user", "content": "Hi"}],
                    "system_prompt": "[Без воды]: Отвечай кратко.",
                    "max_new_tokens": 4,
                    "temperature": 0.0,
                },
            )
            assert chat_resp.status_code == 200
            assert '"event": "done"' in chat_resp.text
    finally:
        await http_client.aclose()
