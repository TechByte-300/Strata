"""Tests for GitHub Skills Library, Local IDE Workspace API, Node Resume, and Per-Token INT8 Outlier Resilience."""

from pathlib import Path

import httpx
import pytest
import torch
import torch.nn.functional as F

from swarm_lm.crypto import deserialize_tensor, serialize_tensor
from swarm_lm.model_slice import TinyEdgeModel
from swarm_lm.skills_hub import parse_github_target, parse_skill_markdown
from swarm_lm.ui.server import create_ui_app
from tests.conftest import build_test_swarm


def test_per_token_int8_survives_massive_activation_outlier():
    """Real LLMs (Qwen/Llama/SmolLM) have huge outliers in single tokens (e.g. BOS); per-token INT8 must preserve other tokens."""
    torch.manual_seed(7)
    x = torch.randn(1, 16, 128, dtype=torch.float32) * 0.25
    # Inject a 500x outlier in token 0 (typical LLM BOS/sink activation spike)
    x[0, 0, 5] = 500.0

    b64, shape, dt = serialize_tensor(x, dtype="int8")
    assert dt == "int8"
    rec = deserialize_tensor(b64, shape, dtype="int8")

    # Tokens 1..15 must remain accurate (> 0.998 cosine similarity), NOT crushed to zero!
    orig_rest = x[:, 1:, :].reshape(1, -1)
    rec_rest = rec[:, 1:, :].reshape(1, -1)
    cos_sim = float(F.cosine_similarity(orig_rest, rec_rest).item())
    assert cos_sim > 0.998


def test_parse_github_target_and_skill_markdown():
    t1 = parse_github_target("anthropics/skills")
    assert t1["kind"] == "repo"
    assert t1["owner"] == "anthropics"
    assert t1["repo"] == "skills"

    t2 = parse_github_target("https://github.com/vercel-labs/agent-skills/blob/main/skills/react/SKILL.md")
    assert t2["kind"] == "file"
    assert t2["branch"] == "main"
    assert t2["subpath"] == "skills/react/SKILL.md"

    parsed = parse_skill_markdown(
        "---\nname: Rust Async\ndescription: Clean Tokio patterns\ntags: [rust, async]\n---\n\nAlways cancel tasks cleanly.\n"
    )
    assert parsed["name"] == "Rust Async"
    assert parsed["description"] == "Clean Tokio patterns"
    assert parsed["tags"] == ["rust", "async"]
    assert "Always cancel tasks cleanly." in parsed["body"]


@pytest.mark.asyncio
async def test_github_skills_library_and_workspace_ide_api(tmp_path: Path):
    _tracker, runtimes, _swarm_client, http_client = await build_test_swarm()

    def github_mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.github.com/search/repositories" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "full_name": "acme/dev-skills",
                            "name": "dev-skills",
                            "description": "Real engineering SKILL.md pack",
                            "topics": ["python", "skills"],
                            "stargazers_count": 420,
                            "default_branch": "main",
                            "html_url": "https://github.com/acme/dev-skills",
                        }
                    ]
                },
            )
        if url.endswith("/repos/acme/dev-skills"):
            return httpx.Response(
                200,
                json={
                    "full_name": "acme/dev-skills",
                    "description": "Real engineering SKILL.md pack",
                    "stargazers_count": 420,
                    "default_branch": "main",
                },
            )
        if "/repos/acme/dev-skills/git/trees/main" in url:
            return httpx.Response(
                200,
                json={
                    "tree": [
                        {"path": "skills/python-perf/SKILL.md", "type": "blob"},
                        {"path": "README.md", "type": "blob"},
                    ]
                },
            )
        if "raw.githubusercontent.com/acme/dev-skills/main/skills/python-perf/SKILL.md" in url:
            return httpx.Response(
                200,
                text="---\nname: Python Perf\ndescription: Profile before optimizing\ntags: [python, perf]\n---\n\nUse cProfile first.\n",
            )
        return httpx.Response(404, json={"message": "Not Found"})

    gh_client = httpx.AsyncClient(transport=httpx.MockTransport(github_mock_handler))
    skills_dir = tmp_path / "skills"
    ws_dir = tmp_path / "project"
    ws_dir.mkdir()
    (ws_dir / "main.py").write_text("print('hello strata')\n", encoding="utf-8")

    try:
        ui_app = create_ui_app(
            tracker_url="http://tracker.local:5000",
            mode="demo",
            edge_model_override=TinyEdgeModel(device="cpu", seed=42),
            http_client_override=http_client,
            cache_dir=tmp_path / "cache",
            skills_dir=skills_dir,
            github_http_client_override=gh_client,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=ui_app), base_url="http://ui.local"
        ) as ui_client:
            # 1. Search GitHub skills library
            sr = (await ui_client.get("/api/skills/search", params={"q": "python"})).json()
            assert any(r["repo"] == "acme/dev-skills" for r in sr["github"])

            # 2. Inspect repo discovers SKILL.md
            insp = (
                await ui_client.post("/api/skills/inspect_github", json={"source": "https://github.com/acme/dev-skills"})
            ).json()
            assert len(insp["skills"]) == 1
            sk_info = insp["skills"][0]
            assert sk_info["path"] == "skills/python-perf/SKILL.md"

            # 3. Install skill to disk
            inst = (
                await ui_client.post(
                    "/api/skills/install",
                    json={
                        "source_repo": "acme/dev-skills",
                        "source_path": sk_info["path"],
                        "branch": "main",
                        "raw_url": sk_info["raw_url"],
                        "stars": 420,
                    },
                )
            ).json()
            skill_id = inst["skill"]["id"]
            assert inst["skill"]["name"] == "Python Perf"
            assert (skills_dir / skill_id / "SKILL.md").exists()

            # 4. Toggle & uninstall
            tog = (await ui_client.post(f"/api/skills/{skill_id}/toggle", json={"enabled": False})).json()
            assert tog["skill"]["enabled"] is False
            rem = (await ui_client.delete(f"/api/skills/{skill_id}")).json()
            assert rem["deleted"] is True

            # 5. Workspace IDE tree, read, save, and path traversal block
            tree = (await ui_client.get("/api/workspace/tree", params={"path": str(ws_dir)})).json()
            assert any(e["rel"] == "main.py" for e in tree["entries"])

            fget = (await ui_client.get("/api/workspace/file", params={"root": str(ws_dir), "rel": "main.py"})).json()
            assert "hello strata" in fget["content"]

            # Workspace defaults to readonly; explicitly enable writes and confirm script extension
            await ui_client.post("/api/workspace/permissions", json={"mode": "auto"})
            fsave = (
                await ui_client.post(
                    "/api/workspace/save_file",
                    json={
                        "root": str(ws_dir),
                        "rel": "main.py",
                        "content": "print('updated')\n",
                        "confirm_executable": True,
                    },
                )
            ).json()
            assert fsave["saved"] is True
            assert (ws_dir / "main.py").read_text(encoding="utf-8") == "print('updated')\n"

            escape_resp = await ui_client.get("/api/workspace/file", params={"root": str(ws_dir), "rel": "../secret.txt"})
            assert escape_resp.status_code == 403

            # 6. Node stop & resume roundtrip
            await ui_client.post("/api/node/stop", json={"delete_weights": False, "seed_urls": ["http://seed1.local:5001"]})
            assert runtimes["seed-1"].offline is True
            res = (await ui_client.post("/api/node/resume", json={"seed_urls": ["http://seed1.local:5001"]})).json()
            assert res["resumed"] is True
            assert runtimes["seed-1"].offline is False
    finally:
        await gh_client.aclose()
        await http_client.aclose()


@pytest.mark.asyncio
async def test_real_mode_starts_idle_with_zero_auto_downloads(tmp_path: Path):
    """Startup in real mode must NOT auto-download any model until POST /api/models/load is called."""
    loaded_requests: list[tuple[str, str | None]] = []

    async def fake_loader(model_name: str, dtype: str | None) -> dict[str, object]:
        loaded_requests.append((model_name, dtype))
        return {"status": "loading", "model_name": model_name, "progress": 5, "message": "Starting", "error": None}

    ui_app = create_ui_app(
        tracker_url="http://127.0.0.1:59999",
        mode="real",
        hf_model="",
        cache_dir=tmp_path / "cache",
        defer_model_load=True,
        on_load_model=fake_loader,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=ui_app), base_url="http://ui.local"
    ) as ui_client:
        st = (await ui_client.get("/api/status")).json()
        assert st["loading"]["status"] == "idle"
        assert st["active_model"] is None
        assert loaded_requests == []

        cat = (await ui_client.get("/api/models/catalog")).json()
        assert len(cat["models"]) >= 3
        assert all(m["cached"] is False for m in cat["models"])

        load_resp = await ui_client.post(
            "/api/models/load",
            json={"model_name": "Qwen/Qwen2.5-0.5B-Instruct", "dtype": "float16"},
        )
        assert load_resp.status_code == 200
        assert loaded_requests == [("Qwen/Qwen2.5-0.5B-Instruct", "float16")]


@pytest.mark.asyncio
async def test_model_search_and_comfyui_workflow_execution(tmp_path: Path):
    """Test HuggingFace model search (no errors) and ComfyUI-style DAG workflow execution."""
    _tracker, _runtimes, _swarm_client, http_client = await build_test_swarm()

    def hf_mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "huggingface.co/api/models/google/gemma-3-4b-it" in url_str:
            return httpx.Response(
                200,
                json={
                    "id": "google/gemma-3-4b-it",
                    "downloads": 1200000,
                    "likes": 5100,
                    "pipeline_tag": "image-text-to-text",
                    "tags": ["safetensors", "gemma3"],
                    "safetensors": {"parameters": {"BF16": 4300000000}, "total": 4300000000},
                    "config": {
                        "architectures": ["Gemma3ForConditionalGeneration"],
                        "text_config": {"num_hidden_layers": 34, "hidden_size": 2560, "max_position_embeddings": 131072},
                    },
                    "private": False,
                    "gated": False,
                },
            )
        if "huggingface.co/api/models" in url_str:
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "mistralai/Mistral-7B-Instruct-v0.3",
                        "downloads": 950000,
                        "likes": 4200,
                        "tags": ["safetensors", "mistral"],
                        "safetensors": {"parameters": {"BF16": 7248023552}, "total": 7248023552},
                        "config": {"architectures": ["MistralForCausalLM"], "num_hidden_layers": 32, "max_position_embeddings": 32768},
                        "private": False,
                        "gated": False,
                    }
                ],
            )
        return httpx.Response(404)

    hf_client = httpx.AsyncClient(transport=httpx.MockTransport(hf_mock_handler))
    ws_dir = tmp_path / "proj"
    ws_dir.mkdir()
    (ws_dir / "notes.txt").write_text("Strata P2P workflow test", encoding="utf-8")

    try:
        ui_app = create_ui_app(
            tracker_url="http://tracker.local:5000",
            mode="demo",
            edge_model_override=TinyEdgeModel(device="cpu", seed=42),
            http_client_override=http_client,
            cache_dir=tmp_path / "cache",
            github_http_client_override=hf_client,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=ui_app), base_url="http://ui.local"
        ) as ui_client:
            # 1. Search models returns both curated & mocked HF Hub with real weights/specs
            sr = (await ui_client.get("/api/models/search", params={"q": "mistral"})).json()
            assert sr["error"] is None
            m_hit = next(m for m in sr["huggingface"] if m["repo"] == "mistralai/Mistral-7B-Instruct-v0.3")
            assert m_hit["params"] == "7.25B"
            assert "GB" in m_hit["weights_human"]
            assert m_hit["precision"] == "BF16"
            assert m_hit["layers"] == 32
            assert m_hit["context_len"] == "32K"

            # 1b. Bundled official AI brand SVG logo serves cleanly
            av = await ui_client.get("/api/models/avatar/nvidia")
            assert av.status_code == 200
            assert "image/svg+xml" in av.headers.get("content-type", "")
            assert b"<svg" in av.content

            # 1c. Search & inspect by full HuggingFace URL (including multimodal text_config layers!)
            insp = (
                await ui_client.get(
                    "/api/models/inspect",
                    params={"source": "https://huggingface.co/google/gemma-3-4b-it/tree/main"},
                )
            ).json()
            assert insp["model"]["repo"] == "google/gemma-3-4b-it"
            assert insp["model"]["layers"] == 34
            assert insp["model"]["context_len"] == "128K"

            url_search = (
                await ui_client.get(
                    "/api/models/search",
                    params={"q": "https://huggingface.co/google/gemma-3-4b-it"},
                )
            ).json()
            assert url_search["parsed_repo"] == "google/gemma-3-4b-it"
            assert any(m["repo"] == "google/gemma-3-4b-it" for m in url_search["huggingface"])

            # 2. Run a real 4-node DAG: workspace_file + prompt -> text_combine -> llm_sampler -> output_preview
            wf_resp = await ui_client.post(
                "/api/workflows/run",
                json={
                    "workspace_root": str(ws_dir),
                    "nodes": [
                        {"id": "n1", "type": "workspace_file", "data": {"rel_path": "notes.txt"}},
                        {"id": "n2", "type": "prompt", "data": {"text": "Summarize:"}},
                        {"id": "n3", "type": "text_combine", "data": {"template": "{{b}} {{a}}"}},
                        {"id": "n4", "type": "llm_sampler", "data": {"max_tokens": 4, "temperature": 0.0}},
                        {"id": "n5", "type": "output_preview", "data": {}},
                    ],
                    "edges": [
                        {"id": "e1", "from_node": "n1", "from_port": "text", "to_node": "n3", "to_port": "a"},
                        {"id": "e2", "from_node": "n2", "from_port": "text", "to_node": "n3", "to_port": "b"},
                        {"id": "e3", "from_node": "n3", "from_port": "text", "to_node": "n4", "to_port": "prompt"},
                        {"id": "e4", "from_node": "n4", "from_port": "text", "to_node": "n5", "to_port": "text"},
                    ],
                },
            )
            assert wf_resp.status_code == 200
            assert '"event": "workflow_done"' in wf_resp.text
            assert '"node_id": "n5"' in wf_resp.text

            # 3. Cycle detection returns clean workflow_error event
            cyc = await ui_client.post(
                "/api/workflows/run",
                json={
                    "nodes": [
                        {"id": "a", "type": "text_combine", "data": {}},
                        {"id": "b", "type": "text_combine", "data": {}},
                    ],
                    "edges": [
                        {"id": "e1", "from_node": "a", "from_port": "text", "to_node": "b", "to_port": "a"},
                        {"id": "e2", "from_node": "b", "from_port": "text", "to_node": "a", "to_port": "a"},
                    ],
                },
            )
            assert '"event": "workflow_error"' in cyc.text
    finally:
        await hf_client.aclose()
        await http_client.aclose()


@pytest.mark.asyncio
async def test_hardware_detection_resource_limits_file_preview_and_token_defaults(tmp_path: Path):
    """Verify real hardware detection, persistent VRAM/RAM/CPU limits, file preview APIs, and 2048 default tokens."""
    from swarm_lm.hardware import get_hardware_snapshot, save_resource_limits
    from swarm_lm.ui.server import ChatRequest, OpenAIChatRequest

    # 1. Default max tokens raised from tiny 256 -> 2048
    assert ChatRequest().max_new_tokens == 2048
    assert OpenAIChatRequest(messages=[{"role": "user", "content": "hi"}]).max_tokens == 2048

    # 2. Hardware snapshot detects real CPU, RAM, and limits
    cfg_file = tmp_path / "resources.json"
    hw = get_hardware_snapshot(include_limits=True, config_path=cfg_file)
    assert hw["cpu"]["logical_cores"] >= 1
    assert hw["cpu"]["name"]
    assert hw["ram"]["total_gb"] > 0
    assert hw["limits"]["cpu_threads"] >= 1
    assert hw["limits"]["ram_limit_gb"] >= 0.5

    saved = save_resource_limits({"cpu_threads": 2, "ram_limit_gb": 4.0, "power_limit_pct": 60}, config_path=cfg_file)
    assert saved["limits"]["cpu_threads"] == min(2, hw["cpu"]["logical_cores"])
    assert saved["limits"]["power_limit_pct"] == 60
    assert cfg_file.exists()

    # 3. API endpoints for hardware + workspace file/raw preview (image, markdown, code, binary)
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir()
    (ws_dir / "README.md").write_text("# Hello\n\n- item 1\n", encoding="utf-8")
    (ws_dir / "logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>', encoding="utf-8")
    (ws_dir / "blob.bin").write_bytes(b"\x00\x01\x02\x03binary")

    ui_app = create_ui_app(
        tracker_url="http://127.0.0.1:59999",
        mode="real",
        hf_model="",
        cache_dir=tmp_path / "cache",
        defer_model_load=True,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=ui_app), base_url="http://ui.local"
    ) as ui_client:
        hw_resp = await ui_client.get("/api/system/hardware")
        assert hw_resp.status_code == 200
        hw_json = hw_resp.json()
        assert "cpu" in hw_json and "ram" in hw_json and "gpus" in hw_json and "limits" in hw_json

        md_resp = (await ui_client.get("/api/workspace/file", params={"root": str(ws_dir), "rel": "README.md"})).json()
        assert md_resp["kind"] == "markdown"
        assert md_resp["editable"] is True
        assert "# Hello" in md_resp["content"]

        svg_resp = (await ui_client.get("/api/workspace/file", params={"root": str(ws_dir), "rel": "logo.svg"})).json()
        assert svg_resp["kind"] == "image"
        assert svg_resp["raw_url"].startswith("/api/workspace/raw?")

        raw_resp = await ui_client.get(svg_resp["raw_url"])
        assert raw_resp.status_code == 200
        assert b"<svg" in raw_resp.content

        bin_resp = (await ui_client.get("/api/workspace/file", params={"root": str(ws_dir), "rel": "blob.bin"})).json()
        assert bin_resp["kind"] == "binary"
        assert bin_resp["editable"] is False


