"""ComfyUI-style topological DAG Workflow Engine for Strata (LLM chains, IDE files, GitHub skills & Diffusion)."""

from __future__ import annotations

import asyncio
import base64
import io
import random
import re
from collections import deque
from pathlib import Path
from typing import Any, AsyncIterator

_HF_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

import torch

from swarm_lm.client import SwarmClient
from swarm_lm.model_slice import _model_slug, get_model_cache_dir
from swarm_lm.skills_hub import list_installed_skills


def topological_order(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> list[str]:
    """Return node IDs in valid topological execution order, raising ValueError on cycles."""
    node_ids = [str(n["id"]) for n in nodes]
    id_set = set(node_ids)
    indeg: dict[str, int] = {nid: 0 for nid in node_ids}
    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}

    for edge in edges:
        src = str(edge.get("from_node") or "")
        dst = str(edge.get("to_node") or "")
        if src in id_set and dst in id_set and src != dst:
            adj[src].append(dst)
            indeg[dst] += 1

    queue: deque[str] = deque([nid for nid in node_ids if indeg[nid] == 0])
    order: list[str] = []
    while queue:
        cur = queue.popleft()
        order.append(cur)
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)

    if len(order) != len(node_ids):
        raise ValueError("Workflow graph contains a cycle — remove circular connections before running.")
    return order


def _safe_workspace_path(root_str: str | None, rel: str) -> Path:
    if not root_str:
        raise ValueError("No workspace folder is bound. Bind a project folder in Studio first.")
    raw_root = str(root_str).strip()
    if raw_root.startswith("\\\\") or raw_root.startswith("//"):
        raise ValueError("UNC network paths are not allowed as workspace root.")
    root = Path(raw_root).expanduser().resolve()
    target = (root / rel.strip()).resolve()
    if target != root and root not in target.parents:
        raise ValueError("Path escapes workspace root.")
    return target


def _run_diffusers_generation(
    *,
    repo: str,
    positive: str,
    negative: str,
    steps: int,
    cfg: float,
    width: int,
    height: int,
    seed: int,
    cache_dir: str | Path | None = None,
) -> dict[str, Any]:
    clean_repo = str(repo or "").strip()
    if not _HF_REPO_RE.match(clean_repo):
        raise ValueError("Invalid HuggingFace repository ID (expected 'owner/repo').")
    try:
        from diffusers import AutoPipelineForText2Image  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Image generation requires the optional 'diffusers' package. "
            "Install it in Strata's environment with: pip install diffusers accelerate pillow"
        ) from exc

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    local_cache = get_model_cache_dir(cache_dir) / _model_slug(clean_repo)
    local_cache.mkdir(parents=True, exist_ok=True)

    pipe = AutoPipelineForText2Image.from_pretrained(
        clean_repo,
        torch_dtype=dtype,
        cache_dir=str(local_cache),
        use_safetensors=True,
        trust_remote_code=False,
    )
    pipe = pipe.to(device)

    actual_seed = seed if seed >= 0 else random.randint(0, 2**31 - 1)
    gen = torch.Generator(device=device).manual_seed(actual_seed)

    kwargs: dict[str, Any] = {
        "prompt": positive,
        "num_inference_steps": max(1, min(60, steps)),
        "guidance_scale": max(0.0, min(20.0, cfg)),
        "width": max(256, min(1024, (width // 8) * 8)),
        "height": max(256, min(1024, (height // 8) * 8)),
        "generator": gen,
    }
    if negative.strip():
        kwargs["negative_prompt"] = negative.strip()

    result = pipe(**kwargs)
    img = result.images[0]
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return {"image_b64": b64, "seed": actual_seed, "width": img.width, "height": img.height}


async def execute_workflow_stream(
    *,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    swarm_client: SwarmClient | None,
    workspace_root: str | None = None,
    skills_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    allow_write: bool = True,
) -> AsyncIterator[dict[str, Any]]:
    """Execute a visual node workflow in topological order and stream live per-node progress events."""
    order = topological_order(nodes, edges)
    node_map = {str(n["id"]): n for n in nodes}

    # Build incoming edge lookup: (to_node, to_port) -> (from_node, from_port)
    incoming: dict[tuple[str, str], tuple[str, str]] = {}
    for edge in edges:
        incoming[(str(edge["to_node"]), str(edge["to_port"]))] = (
            str(edge["from_node"]),
            str(edge["from_port"]),
        )

    outputs: dict[str, dict[str, Any]] = {}
    yield {"event": "workflow_start", "order": order}

    def _get_input(nid: str, port: str, default: Any = None) -> Any:
        link = incoming.get((nid, port))
        if not link:
            return default
        src_node, src_port = link
        return outputs.get(src_node, {}).get(src_port, default)

    for nid in order:
        node = node_map[nid]
        ntype = str(node.get("type") or "")
        data = node.get("data") or {}
        yield {"event": "node_start", "node_id": nid, "type": ntype}

        try:
            if ntype == "prompt":
                txt = str(data.get("text") or "")
                out = {"text": txt}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": txt[:200]}

            elif ntype == "model_loader":
                active_name = (
                    swarm_client.edge_model.manifest.name
                    if swarm_client is not None
                    else str(data.get("model_name") or "")
                )
                out = {"model": active_name}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": active_name or "No model"}

            elif ntype == "workspace_file":
                rel = str(data.get("rel_path") or "").strip()
                if not rel:
                    raise ValueError("Specify a relative file path inside your workspace.")
                target = _safe_workspace_path(workspace_root, rel)
                if not target.exists() or not target.is_file():
                    raise FileNotFoundError(f"Workspace file not found: {rel}")
                content = target.read_text(encoding="utf-8", errors="replace")[:12000]
                out = {"text": content}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": f"{rel} ({len(content)} chars)"}

            elif ntype == "github_skill":
                sid = str(data.get("skill_id") or "").strip()
                installed = list_installed_skills(skills_dir=skills_dir)
                chosen = next((s for s in installed if s["id"] == sid), None) if sid else (installed[0] if installed else None)
                if not chosen:
                    raise ValueError("Selected GitHub skill is not installed. Install one in Skills Library first.")
                body = f"# Skill: {chosen['name']}\n{chosen['body']}"
                out = {"conditioning": body}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": chosen["name"]}

            elif ntype == "text_combine":
                a = str(_get_input(nid, "a", "") or "")
                b = str(_get_input(nid, "b", "") or "")
                tmpl = str(data.get("template") or "{{a}}\n\n{{b}}")
                combined = tmpl.replace("{{a}}", a).replace("{{b}}", b).strip()
                out = {"text": combined}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": combined[:240]}

            elif ntype == "llm_sampler":
                if swarm_client is None:
                    raise RuntimeError("No LLM model is loaded. Load a model in the Models tab first.")
                prompt_text = str(_get_input(nid, "prompt", data.get("prompt", "")) or "").strip()
                if not prompt_text:
                    raise ValueError("LLM Sampler received an empty prompt.")
                sys_text = str(_get_input(nid, "conditioning", data.get("system", "")) or "").strip()
                messages: list[dict[str, str]] = []
                if sys_text:
                    messages.append({"role": "system", "content": sys_text})
                messages.append({"role": "user", "content": prompt_text})

                max_tokens = int(data.get("max_tokens", 1024))
                temperature = float(data.get("temperature", 0.7))
                top_p = float(data.get("top_p", 0.9))
                rep_pen = float(data.get("repetition_penalty", 1.15))
                dtype = str(data.get("dtype") or "float16")

                full_text = ""
                async for ev in swarm_client.generate_stream(
                    messages=messages,
                    max_new_tokens=max_tokens,
                    temperature=temperature,
                    top_p=top_p,
                    repetition_penalty=rep_pen,
                    tensor_dtype=dtype,
                ):
                    if ev["event"] == "token":
                        full_text = ev.get("full_text", full_text + ev.get("text", ""))
                        yield {
                            "event": "node_token",
                            "node_id": nid,
                            "text": ev.get("text", ""),
                            "full_text": full_text,
                        }
                    elif ev["event"] == "done":
                        full_text = ev.get("full_text", full_text)

                out = {"text": full_text}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": full_text}

            elif ntype == "output_preview":
                txt = str(_get_input(nid, "text", "") or "")
                out = {"text": txt}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": txt}

            elif ntype == "save_file":
                if not allow_write:
                    raise PermissionError("Workspace is in read-only mode — saving files is blocked.")
                rel = str(data.get("rel_path") or "").strip()
                if not rel:
                    raise ValueError("Specify an output relative file path.")
                txt = str(_get_input(nid, "text", "") or "")
                target = _safe_workspace_path(workspace_root, rel)
                if target.suffix.lower() in {
                    ".exe", ".dll", ".bat", ".cmd", ".ps1", ".psm1", ".psd1",
                    ".vbs", ".vbe", ".js", ".mjs", ".cjs", ".jse", ".wsf", ".wsh",
                    ".lnk", ".py", ".pyw", ".pth", ".scr", ".msi", ".sh", ".reg", ".hta",
                }:
                    raise PermissionError(
                        f"Workflow save_file cannot write executable or script files ({target.suffix.lower()})."
                    )
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(txt, encoding="utf-8")
                out = {"text": txt, "path": str(target)}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": f"Saved {rel} ({len(txt)} chars)"}

            elif ntype == "checkpoint_loader":
                repo = str(data.get("repo") or "stabilityai/sd-turbo").strip()
                out = {"checkpoint": repo}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": repo}

            elif ntype == "clip_encode":
                pos = str(data.get("positive") or "")
                neg = str(data.get("negative") or "")
                out = {"positive": pos, "negative": neg}
                outputs[nid] = out
                yield {"event": "node_done", "node_id": nid, "outputs": out, "preview": pos[:160]}

            elif ntype == "image_ksampler":
                repo = str(_get_input(nid, "checkpoint", data.get("repo", "stabilityai/sd-turbo")) or "stabilityai/sd-turbo")
                pos = str(_get_input(nid, "positive", data.get("positive", "")) or "").strip()
                neg = str(_get_input(nid, "negative", data.get("negative", "")) or "").strip()
                if not pos:
                    raise ValueError("Image KSampler requires a positive prompt.")
                res = await asyncio.to_thread(
                    _run_diffusers_generation,
                    repo=repo,
                    positive=pos,
                    negative=neg,
                    steps=int(data.get("steps", 4)),
                    cfg=float(data.get("cfg", 1.5)),
                    width=int(data.get("width", 512)),
                    height=int(data.get("height", 512)),
                    seed=int(data.get("seed", -1)),
                    cache_dir=cache_dir,
                )
                outputs[nid] = res
                yield {
                    "event": "node_done",
                    "node_id": nid,
                    "outputs": {"seed": res["seed"], "width": res["width"], "height": res["height"]},
                    "image_b64": res["image_b64"],
                    "preview": f"{res['width']}x{res['height']} (seed {res['seed']})",
                }

            elif ntype == "image_preview":
                img_b64 = _get_input(nid, "image_b64", None)
                out = {"image_b64": img_b64}
                outputs[nid] = out
                yield {
                    "event": "node_done",
                    "node_id": nid,
                    "outputs": {},
                    "image_b64": img_b64,
                    "preview": "Image ready" if img_b64 else "No image connected",
                }

            else:
                raise ValueError(f"Unknown workflow node type: {ntype}")

        except Exception as exc:
            yield {"event": "node_error", "node_id": nid, "message": str(exc)}
            return

    yield {"event": "workflow_done", "executed": order}
