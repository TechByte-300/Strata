"""Tests for selective safetensors shard downloading, Strata model cache stats/clear, and node-stop weight cleanup."""

import json
import sys
import types
from pathlib import Path

import httpx
import pytest

from swarm_lm.model_slice import (
    TinyEdgeModel,
    _download_file_parallel,
    clear_model_cache,
    download_hf_shards,
    get_cache_stats,
    select_required_shards,
)
from swarm_lm.ui.server import create_ui_app
from tests.conftest import build_test_swarm


def test_select_required_shards_only_picks_matching_files():
    weight_map = {
        "model.embed_tokens.weight": "model-00001-of-00004.safetensors",
        "model.layers.0.self_attn.q_proj.weight": "model-00001-of-00004.safetensors",
        "model.layers.4.self_attn.q_proj.weight": "model-00002-of-00004.safetensors",
        "model.layers.5.mlp.down_proj.weight": "model-00002-of-00004.safetensors",
        "model.layers.12.self_attn.q_proj.weight": "model-00003-of-00004.safetensors",
        "model.norm.weight": "model-00004-of-00004.safetensors",
        "lm_head.weight": "model-00004-of-00004.safetensors",
    }

    # Seed serving layers [4, 6) should ONLY download shard 2
    layer_keys = [k for k in weight_map if k.startswith(("model.layers.4.", "model.layers.5."))]
    assert select_required_shards(weight_map, layer_keys) == ["model-00002-of-00004.safetensors"]

    # Client edge model should ONLY download shards 1 and 4 (skipping middle shards 2 & 3)
    edge_keys = [k for k in weight_map if k.startswith(("model.embed_tokens.", "model.norm.", "lm_head."))]
    assert select_required_shards(weight_map, edge_keys) == [
        "model-00001-of-00004.safetensors",
        "model-00004-of-00004.safetensors",
    ]


def test_download_hf_shards_fetches_only_needed_shard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    downloaded_files: list[str] = []

    index_payload = {
        "weight_map": {
            "model.embed_tokens.weight": "model-00001-of-00004.safetensors",
            "model.layers.0.weight": "model-00001-of-00004.safetensors",
            "model.layers.8.weight": "model-00002-of-00004.safetensors",
            "model.layers.9.weight": "model-00002-of-00004.safetensors",
            "model.layers.20.weight": "model-00003-of-00004.safetensors",
            "lm_head.weight": "model-00004-of-00004.safetensors",
        }
    }

    def fake_hf_hub_download(repo_id: str, filename: str, local_dir: str, **_kwargs):
        downloaded_files.append(filename)
        dst = Path(local_dir) / filename
        dst.parent.mkdir(parents=True, exist_ok=True)
        if filename == "model.safetensors.index.json":
            dst.write_text(json.dumps(index_payload), encoding="utf-8")
        elif filename == "config.json":
            dst.write_text("{}", encoding="utf-8")
        else:
            dst.write_bytes(b"FAKE_SHARD_DATA" * 64)
        return str(dst)

    fake_hub = types.ModuleType("huggingface_hub")
    fake_hub.hf_hub_download = fake_hf_hub_download  # type: ignore[attr-defined]
    fake_hub.snapshot_download = lambda **_kw: (_ for _ in ()).throw(AssertionError("snapshot_download must not be called"))  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hub)

    local_dir, resolved = download_hf_shards(
        model_name="Qwen/Qwen2.5-32B-Instruct",
        key_prefixes=["model.layers.8.", "model.layers.9."],
        include_tokenizer=False,
        cache_dir=tmp_path,
    )

    assert local_dir.name == "Qwen--Qwen2.5-32B-Instruct"
    assert downloaded_files == [
        "config.json",
        "model.safetensors.index.json",
        "model-00002-of-00004.safetensors",
    ]
    assert resolved is not None
    assert set(resolved.keys()) == {"model.layers.8.weight", "model.layers.9.weight"}


def test_cache_stats_and_clear(tmp_path: Path):
    m1 = tmp_path / "Qwen--Qwen2.5-32B-Instruct"
    m2 = tmp_path / "meta-llama--Llama-3.3-70B"
    m1.mkdir(parents=True)
    m2.mkdir(parents=True)
    (m1 / "model-00002-of-00004.safetensors").write_bytes(b"x" * 2048)
    (m2 / "model-00001-of-00008.safetensors").write_bytes(b"y" * 4096)

    stats = get_cache_stats(tmp_path)
    assert stats["total_bytes"] == 6144
    assert len(stats["models"]) == 2

    # Clear only one model
    res1 = clear_model_cache(tmp_path, model_name="Qwen/Qwen2.5-32B-Instruct")
    assert res1["freed_bytes"] == 2048
    assert res1["cache"]["total_bytes"] == 4096
    assert len(res1["cache"]["models"]) == 1

    # Clear remaining cache
    res2 = clear_model_cache(tmp_path)
    assert res2["freed_bytes"] == 4096
    assert res2["cache"]["total_bytes"] == 0
    assert res2["cache"]["models"] == []


def test_parallel_range_download_reassembles_exact_file(tmp_path: Path):
    payload = bytes((i * 37) % 256 for i in range(100_000))
    range_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(
                200,
                headers={"Content-Length": str(len(payload)), "Accept-Ranges": "bytes"},
            )
        rng = request.headers.get("Range")
        assert rng is not None and rng.startswith("bytes=")
        range_calls.append(rng)
        s_str, e_str = rng.removeprefix("bytes=").split("-")
        start, end = int(s_str), int(e_str)
        return httpx.Response(206, content=payload[start : end + 1])

    dest = tmp_path / "shard.safetensors"
    out = _download_file_parallel(
        url="https://mock.hf.local/model-00001.safetensors",
        dest=dest,
        workers=4,
        chunk_size=16_384,
        transport=httpx.MockTransport(handler),
    )

    assert out == dest
    assert dest.read_bytes() == payload
    assert len(range_calls) == 7  # 100_000 bytes / 16_384 chunk_size -> 7 parallel range chunks


def test_parallel_download_uses_x_linked_etag_over_xethub_cdn_etag(tmp_path: Path):
    """Regression test: HF 302 carries true SHA-256 in x-linked-etag while CDN 200 has XetHub Merkle hash in etag."""
    import hashlib

    payload = b"REAL_SAFETENSORS_BYTES_" * 2048
    true_sha = hashlib.sha256(payload).hexdigest()
    xet_merkle_hash = "b" * 64  # Different 64-hex hash returned by XetHub CDN in ETag

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "huggingface.co":
            return httpx.Response(
                302,
                headers={
                    "Location": "https://us.aws.cdn.hf.co/xet-bridge-us/abc/def",
                    "X-Linked-Etag": f'"{true_sha}"',
                },
            )
        if request.method == "HEAD":
            return httpx.Response(
                200,
                headers={
                    "Content-Length": str(len(payload)),
                    "Accept-Ranges": "bytes",
                    "ETag": f'"{xet_merkle_hash}"',
                },
            )
        return httpx.Response(200, content=payload)

    dest = tmp_path / "model.safetensors"
    out = _download_file_parallel(
        url="https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct/resolve/main/model.safetensors",
        dest=dest,
        workers=2,
        chunk_size=1024 * 1024,
        transport=httpx.MockTransport(handler),
    )
    assert out == dest
    assert dest.read_bytes() == payload


@pytest.mark.asyncio
async def test_ui_cache_and_node_stop_endpoints(tmp_path: Path):
    _tracker, runtimes, _swarm_client, http_client = await build_test_swarm()
    try:
        model_dir = tmp_path / "Qwen--Qwen2.5-7B-Instruct"
        model_dir.mkdir(parents=True)
        (model_dir / "model-00001-of-00002.safetensors").write_bytes(b"z" * 8192)

        ui_app = create_ui_app(
            tracker_url="http://tracker.local:5000",
            mode="demo",
            edge_model_override=TinyEdgeModel(device="cpu", seed=42),
            http_client_override=http_client,
            cache_dir=tmp_path,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=ui_app), base_url="http://ui.local"
        ) as ui_client:
            # 1. Inspect cache
            c1 = (await ui_client.get("/api/cache")).json()
            assert c1["total_bytes"] == 8192
            assert c1["models"][0]["name"] == "Qwen/Qwen2.5-7B-Instruct"

            # 2. Stop node WITHOUT deleting weights -> weights remain
            stop_keep = (
                await ui_client.post(
                    "/api/node/stop",
                    json={"delete_weights": False, "seed_urls": ["http://seed1.local:5001"]},
                )
            ).json()
            assert stop_keep["stopped"] is True
            assert stop_keep["deleted_weights"] is False
            assert stop_keep["cache"]["total_bytes"] == 8192
            assert runtimes["seed-1"].offline is True

            # 3. Stop node WITH delete_weights=True -> weights deleted and freed bytes reported
            stop_del = (
                await ui_client.post(
                    "/api/node/stop",
                    json={"delete_weights": True, "seed_urls": ["http://seed2.local:5002"]},
                )
            ).json()
            assert stop_del["stopped"] is True
            assert stop_del["deleted_weights"] is True
            assert stop_del["freed_bytes"] == 8192
            assert stop_del["cache"]["total_bytes"] == 0
            assert runtimes["seed-2"].offline is True
    finally:
        await http_client.aclose()
