"""Tests for GitHub Releases auto-updater and comprehensive model specs extraction."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from swarm_lm.ui.server import (
    _extract_hf_model_specs,
    _read_local_cached_model_specs,
    create_ui_app,
)
from swarm_lm.updater import (
    check_github_release,
    download_and_verify_release,
    is_newer_version,
    parse_sha256sums,
    parse_version,
)


def test_version_parsing_and_comparison():
    assert parse_version("v1.0.10") == (1, 0, 10)
    assert is_newer_version("v1.0.11", "1.0.10") is True
    assert is_newer_version("1.1.0", "1.0.10") is True
    assert is_newer_version("v1.0.10", "1.0.10") is False
    assert is_newer_version("1.0.9", "1.0.10") is False


def test_parse_sha256sums():
    h = "a" * 64
    sums = f"{h}  StrataSetup-1.0.11.exe\n"
    assert parse_sha256sums(sums, "StrataSetup-1.0.11.exe") == h
    assert parse_sha256sums(sums, "other.exe") is None


@pytest.mark.asyncio
async def test_check_and_download_github_release(tmp_path: Path):
    payload = b"fake-strata-installer-binary-payload"
    good_sha = hashlib.sha256(payload).hexdigest()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/releases/latest"):
            return httpx.Response(
                200,
                json={
                    "tag_name": "v1.2.0",
                    "name": "Strata v1.2.0",
                    "html_url": "https://github.com/TechByte-300/Strata/releases/tag/v1.2.0",
                    "body": "Auto-update & model specs",
                    "published_at": "2026-11-29T12:00:00Z",
                    "assets": [
                        {
                            "name": "StrataSetup-1.2.0.exe",
                            "size": len(payload),
                            "browser_download_url": "https://example.test/StrataSetup-1.2.0.exe",
                        },
                        {
                            "name": "SHA256SUMS.txt",
                            "size": 100,
                            "browser_download_url": "https://example.test/SHA256SUMS.txt",
                        },
                        {
                            "name": "StrataSetup-1.2.0.exe.sigstore.json",
                            "size": 128,
                            "browser_download_url": "https://example.test/StrataSetup-1.2.0.exe.sigstore.json",
                        },
                    ],
                },
            )
        if request.url.path.endswith("SHA256SUMS.txt"):
            return httpx.Response(200, text=f"{good_sha}  StrataSetup-1.2.0.exe\n")
        if request.url.path.endswith(".sigstore.json"):
            return httpx.Response(200, text='{"mediaType":"application/vnd.dev.sigstore.bundle+json;version=0.3"}')
        if request.url.path.endswith("StrataSetup-1.2.0.exe"):
            return httpx.Response(
                200,
                content=payload,
                headers={"content-length": str(len(payload))},
            )
        return httpx.Response(404)

    verified_calls: list[tuple[str, str | None]] = []

    def fake_sigstore_verifier(path: Path, bundle_json: str, repo: str, tag: str | None) -> dict[str, object]:
        assert path.read_bytes() == payload
        assert "sigstore.bundle" in bundle_json
        verified_calls.append((repo, tag))
        return {"verified": True, "backend": "mock", "identity": f"{repo}@{tag}"}

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        info = await check_github_release("1.0.10", repo="TechByte-300/Strata", http_client=client)
        assert info["update_available"] is True
        assert info["latest_version"] == "1.2.0"
        assert info["asset_name"] == "StrataSetup-1.2.0.exe"
        assert info["sigstore_url"] == "https://example.test/StrataSetup-1.2.0.exe.sigstore.json"

        dl = await download_and_verify_release(
            download_url=info["download_url"],
            asset_name=info["asset_name"],
            sha256_url=info["sha256_url"],
            sigstore_url=info["sigstore_url"],
            repo="TechByte-300/Strata",
            tag_name=info["tag_name"],
            dest_dir=tmp_path,
            http_client=client,
            sigstore_verifier=fake_sigstore_verifier,
        )
        assert dl["sha256_verified"] is True
        assert dl["sigstore_verified"] is True
        assert dl["sha256"] == good_sha
        assert verified_calls == [("TechByte-300/Strata", "v1.2.0")]
        assert Path(dl["path"]).read_bytes() == payload


@pytest.mark.asyncio
async def test_check_github_release_falls_back_on_api_rate_limit():
    """When api.github.com returns 403 rate limit, fall back to github.com/releases/latest + expanded_assets."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(403, json={"message": "API rate limit exceeded"})
        if request.url.path == "/TechByte-300/Strata/releases/latest":
            return httpx.Response(
                302,
                headers={"Location": "https://github.com/TechByte-300/Strata/releases/tag/v1.0.99"},
            )
        if request.url.path == "/TechByte-300/Strata/releases/tag/v1.0.99":
            return httpx.Response(200, text="<html>Strata v1.0.99</html>")
        if request.url.path == "/TechByte-300/Strata/releases/expanded_assets/v1.0.99":
            return httpx.Response(
                200,
                text=(
                    '<a href="/TechByte-300/Strata/releases/download/v1.0.99/StrataSetup-1.0.99.exe">exe</a>'
                    '<a href="/TechByte-300/Strata/releases/download/v1.0.99/SHA256SUMS.txt">sums</a>'
                    '<a href="/TechByte-300/Strata/releases/download/v1.0.99/StrataSetup-1.0.99.exe.sigstore.json">sig</a>'
                ),
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        info = await check_github_release("1.0.15", repo="TechByte-300/Strata", http_client=client)
        assert info["update_available"] is True
        assert info["latest_version"] == "1.0.99"
        assert info["tag_name"] == "v1.0.99"
        assert info["asset_name"] == "StrataSetup-1.0.99.exe"
        assert info["download_url"] == "https://github.com/TechByte-300/Strata/releases/download/v1.0.99/StrataSetup-1.0.99.exe"
        assert info["sha256_url"] == "https://github.com/TechByte-300/Strata/releases/download/v1.0.99/SHA256SUMS.txt"
        assert info["sigstore_url"] == "https://github.com/TechByte-300/Strata/releases/download/v1.0.99/StrataSetup-1.0.99.exe.sigstore.json"


@pytest.mark.asyncio
async def test_download_rejects_sha256_mismatch(tmp_path: Path):
    payload = b"corrupted-binary"
    bad_sha = "b" * 64

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("SHA256SUMS.txt"):
            return httpx.Response(200, text=f"{bad_sha}  StrataSetup-1.2.0.exe\n")
        if request.url.path.endswith(".sigstore.json"):
            return httpx.Response(200, text='{"mediaType":"application/vnd.dev.sigstore.bundle+json;version=0.3"}')
        return httpx.Response(200, content=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            await download_and_verify_release(
                download_url="https://example.test/StrataSetup-1.2.0.exe",
                asset_name="StrataSetup-1.2.0.exe",
                sha256_url="https://example.test/SHA256SUMS.txt",
                sigstore_url="https://example.test/StrataSetup-1.2.0.exe.sigstore.json",
                dest_dir=tmp_path,
                http_client=client,
            )


def test_extract_specs_gguf_moe_and_config_fallback():
    # 1. GGUF model with gguf metadata
    gguf_specs = _extract_hf_model_specs(
        {
            "gguf": {"total": 7_200_000_000, "architecture": "qwen2", "context_length": 32768},
            "tags": ["gguf", "qwen2"],
        },
        "bartowski/Qwen2.5-7B-Instruct-GGUF-Q4_K_M",
    )
    assert gguf_specs["params"] == "7.20B"
    assert gguf_specs["precision"] == "Q4_K"
    assert gguf_specs["format"] == "GGUF"
    assert gguf_specs["context_len"] == "32K"
    assert gguf_specs["vram_hint"] != "—"

    # 2. MoE name without safetensors metadata
    moe_specs = _extract_hf_model_specs({"tags": ["safetensors"]}, "mistralai/Mixtral-8x7B-Instruct-v0.1")
    assert moe_specs["params"] == "8x7B"
    assert moe_specs["vram_hint"] != "—"

    # 3. Model without safetensors and without size in repo name -> estimates from config.json
    cfg_specs = _extract_hf_model_specs(
        {
            "config": {
                "architectures": ["LlamaForCausalLM"],
                "num_hidden_layers": 24,
                "hidden_size": 2048,
                "vocab_size": 32000,
                "intermediate_size": 5504,
                "max_position_embeddings": 8192,
                "torch_dtype": "float16",
            },
            "tags": ["safetensors"],
        },
        "org/CustomAssistant-Next",
    )
    assert cfg_specs["layers"] == 24
    assert cfg_specs["context_len"] == "8K"
    assert cfg_specs["precision"] == "FP16"
    assert cfg_specs["params"].startswith("~")
    assert cfg_specs["vram_hint"] != "—"


def test_local_cached_model_specs_reads_config(tmp_path: Path):
    model_dir = tmp_path / "org--LocalModel"
    model_dir.mkdir()
    (model_dir / "config.json").write_text(
        json.dumps(
            {
                "architectures": ["Qwen2ForCausalLM"],
                "num_hidden_layers": 28,
                "hidden_size": 1536,
                "vocab_size": 151936,
                "max_position_embeddings": 32768,
                "torch_dtype": "bfloat16",
            }
        ),
        encoding="utf-8",
    )
    specs = _read_local_cached_model_specs(model_dir, "org/LocalModel", cached_bytes=3 * 1024**3)
    assert specs["layers"] == 28
    assert specs["context_len"] == "32K"
    assert specs["arch"] == "Qwen2ForCausalLM"
    assert specs["weights_human"] == "3.00 GB"
    assert specs["vram_hint"] == "~3.75 GB"
    assert specs["params"].startswith("~")


@pytest.mark.asyncio
async def test_ui_update_check_endpoint_and_search_config_enrichment():
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/releases/latest"):
            return httpx.Response(
                200,
                json={
                    "tag_name": "v1.0.99",
                    "name": "Strata v1.0.99",
                    "html_url": "https://github.com/TechByte-300/Strata/releases/tag/v1.0.99",
                    "assets": [
                        {
                            "name": "StrataSetup-1.0.99.exe",
                            "size": 1024,
                            "browser_download_url": "https://example.test/StrataSetup-1.0.99.exe",
                        }
                    ],
                },
            )
        if request.url.path == "/api/models":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "acme/MysteryChat",
                        "downloads": 500,
                        "likes": 12,
                        "tags": ["safetensors"],
                    }
                ],
            )
        if request.url.path == "/acme/MysteryChat/raw/main/config.json":
            return httpx.Response(
                200,
                json={
                    "architectures": ["Qwen2ForCausalLM"],
                    "num_hidden_layers": 32,
                    "hidden_size": 2048,
                    "vocab_size": 151936,
                    "max_position_embeddings": 65536,
                    "torch_dtype": "bfloat16",
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)) as mock_gh:
        app = create_ui_app(defer_model_load=True, github_http_client_override=mock_gh)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_upd = await client.post("/api/update/check")
            assert r_upd.status_code == 200
            upd = r_upd.json()
            assert upd["update_available"] is True
            assert upd["latest_version"] == "1.0.99"

            r_search = await client.get("/api/models/search?q=MysteryChat")
            assert r_search.status_code == 200
            hf = r_search.json()["huggingface"]
            assert len(hf) == 1
            assert hf[0]["layers"] == 32
            assert hf[0]["context_len"] == "64K"
            assert hf[0]["vram_hint"] != "—"
            assert hf[0]["params"] != "LLM"


@pytest.mark.asyncio
async def test_unload_model_removes_manifest_and_clears_active_model():
    from swarm_lm.model_slice import TinyEdgeModel
    from swarm_lm.tracker import TrackerState, create_tracker_app

    tracker_state = TrackerState()
    tracker_app = create_tracker_app(tracker_state)
    tracker_transport = httpx.ASGITransport(app=tracker_app)

    edge = TinyEdgeModel(device="cpu", tensor_dtype="float32")
    tracker_state.manifests[edge.manifest.model_id] = edge.manifest

    async with httpx.AsyncClient(transport=tracker_transport, base_url="http://tracker.local") as tracker_client:
        ui_app = create_ui_app(
            tracker_url="http://tracker.local",
            mode="demo",
            edge_model_override=edge,
            http_client_override=tracker_client,
        )
        ui_transport = httpx.ASGITransport(app=ui_app)
        async with httpx.AsyncClient(transport=ui_transport, base_url="http://ui.local") as ui_client:
            st_before = (await ui_client.get("/api/status")).json()
            assert st_before["active_model"] is not None
            assert len(st_before["models"]) == 1

            r = await ui_client.post(
                "/api/models/unload",
                json={"model_id": edge.manifest.model_id, "model_name": edge.manifest.name},
            )
            assert r.status_code == 200
            body = r.json()
            assert body["unloaded_active"] is True
            assert edge.manifest.model_id in body["removed_model_ids"]
            assert edge.manifest.model_id not in tracker_state.manifests

            st_after = (await ui_client.get("/api/status")).json()
            assert st_after["active_model"] is None
            assert st_after["models"] == []
            assert st_after["loading"]["status"] == "idle"

