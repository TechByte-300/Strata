"""FastAPI server for Strata Desktop: P2P Swarm UI, GitHub Skills Library, Local IDE Workspace, and OpenAI API."""

from __future__ import annotations

import asyncio
import gc
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import time
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import quote, urlparse

import httpx
import torch
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from swarm_lm import __version__ as APP_VERSION
from swarm_lm.client import SwarmClient
from swarm_lm.hardware import (
    apply_resource_limits,
    get_hardware_snapshot,
    load_resource_limits,
    save_resource_limits,
)
from swarm_lm.model_slice import (
    EdgeModelInterface,
    HFEdgeModel,
    TinyEdgeModel,
    clear_model_cache,
    get_cache_stats,
)
from swarm_lm.p2p_discovery import (
    DEFAULT_DHT_BOOTSTRAPS,
    DEFAULT_STUN_SERVERS,
    DHTDiscovery,
    discover_public_endpoint,
    generate_p2p_room_invite,
    room_infohash,
)
from swarm_lm.protocol import ChatMessage, LayerBlock, ModelManifest
from swarm_lm.skills_hub import (
    create_local_skill,
    delete_installed_skill,
    inspect_github_source,
    install_github_skill,
    list_installed_skills,
    search_github_skills,
    toggle_installed_skill,
    update_installed_skill,
)
from swarm_lm.updater import (
    DEFAULT_GITHUB_REPO,
    check_github_release,
    download_and_verify_release,
    launch_installer,
)
from swarm_lm.workflow_engine import execute_workflow_stream

STATIC_DIR = Path(__file__).parent / "static"
DEFAULT_HF_MODEL = "Qwen/Qwen2.5-0.5B-Instruct"

# Curated on-demand open-weight safetensors models (never downloaded automatically!)
ON_DEMAND_MODEL_CATALOG: list[dict[str, Any]] = [
    {
        "repo": "Qwen/Qwen2.5-0.5B-Instruct",
        "title": "Qwen2.5 0.5B Instruct",
        "params": "0.49B",
        "size_hint": "0.99 GB",
        "weights_human": "0.99 GB",
        "vram_hint": "~1.4 GB",
        "precision": "BF16",
        "format": "safetensors",
        "arch": "Qwen2ForCausalLM",
        "context_len": "32K",
        "layers": 24,
        "tags": ["RU / EN", "Fast", "CPU friendly"],
        "desc_en": "Compact multilingual chat & coding model. Runs smoothly on any CPU or GPU.",
        "desc_ru": "Компактная мультиязычная модель (RU/EN/код). Быстро работает даже на обычном CPU.",
    },
    {
        "repo": "Qwen/Qwen2.5-1.5B-Instruct",
        "title": "Qwen2.5 1.5B Instruct",
        "params": "1.54B",
        "size_hint": "3.09 GB",
        "weights_human": "3.09 GB",
        "vram_hint": "~3.9 GB",
        "precision": "BF16",
        "format": "safetensors",
        "arch": "Qwen2ForCausalLM",
        "context_len": "32K",
        "layers": 28,
        "tags": ["RU / EN", "Balanced"],
        "desc_en": "Strong general reasoning and fluent Russian/English responses.",
        "desc_ru": "Сбалансированная модель с высоким качеством ответов на русском и английском.",
    },
    {
        "repo": "Qwen/Qwen2.5-Coder-1.5B-Instruct",
        "title": "Qwen2.5 Coder 1.5B",
        "params": "1.54B",
        "size_hint": "3.09 GB",
        "weights_human": "3.09 GB",
        "vram_hint": "~3.9 GB",
        "precision": "BF16",
        "format": "safetensors",
        "arch": "Qwen2ForCausalLM",
        "context_len": "32K",
        "layers": 28,
        "tags": ["Code", "IDE"],
        "desc_en": "Specialized code generation, debugging, and refactoring assistant for Strata Studio.",
        "desc_ru": "Специализированная модель для генерации кода, рефакторинга и отладки в IDE.",
    },
    {
        "repo": "Qwen/Qwen2.5-3B-Instruct",
        "title": "Qwen2.5 3B Instruct",
        "params": "3.09B",
        "size_hint": "6.17 GB",
        "weights_human": "6.17 GB",
        "vram_hint": "~7.6 GB",
        "precision": "BF16",
        "format": "safetensors",
        "arch": "Qwen2ForCausalLM",
        "context_len": "32K",
        "layers": 36,
        "tags": ["RU / EN", "High Quality"],
        "desc_en": "High-accuracy assistant ideal for multi-node P2P sharing or 8 GB+ VRAM.",
        "desc_ru": "Высокоточная модель для распределённого запуска на нескольких ПК или GPU 8+ ГБ.",
    },
    {
        "repo": "deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B",
        "title": "DeepSeek R1 Distill 1.5B",
        "params": "1.78B",
        "size_hint": "3.55 GB",
        "weights_human": "3.55 GB",
        "vram_hint": "~4.4 GB",
        "precision": "BF16",
        "format": "safetensors",
        "arch": "Qwen2ForCausalLM",
        "context_len": "128K",
        "layers": 28,
        "tags": ["Reasoning", "RU / EN"],
        "desc_en": "Distilled DeepSeek-R1 reasoning model with chain-of-thought problem solving.",
        "desc_ru": "Дистиллированная рассуждающая модель DeepSeek-R1 для сложных задач и кода.",
    },
    {
        "repo": "HuggingFaceTB/SmolLM2-360M-Instruct",
        "title": "SmolLM2 360M Instruct",
        "params": "362M",
        "size_hint": "724 MB",
        "weights_human": "724 MB",
        "vram_hint": "~1.0 GB",
        "precision": "BF16",
        "format": "safetensors",
        "arch": "LlamaForCausalLM",
        "context_len": "8K",
        "layers": 32,
        "tags": ["EN", "Ultra-Light"],
        "desc_en": "Ultra-lightweight English model for instant launch on low-RAM devices.",
        "desc_ru": "Сверхлёгкая англоязычная модель для мгновенного запуска на слабых ПК.",
    },
]

_DTYPE_BYTES = {
    "F64": 8.0,
    "I64": 8.0,
    "F32": 4.0,
    "I32": 4.0,
    "BF16": 2.0,
    "F16": 2.0,
    "I16": 2.0,
    "F8_E4M3": 1.0,
    "F8_E5M2": 1.0,
    "I8": 1.0,
    "U8": 1.0,
    "I4": 0.5,
    "U4": 0.5,
}


def _format_params_count(total: int) -> str:
    if total >= 1_000_000_000:
        val = total / 1_000_000_000
        return f"{val:.1f}B" if val >= 10 else f"{val:.2f}B"
    if total >= 1_000_000:
        return f"{round(total / 1_000_000)}M"
    return f"{round(total / 1_000)}K"


def _format_gb(num_bytes: float) -> str:
    gb = num_bytes / (1024**3)
    if gb >= 1.0:
        return f"{gb:.2f} GB" if gb < 10 else f"{gb:.1f} GB"
    mb = num_bytes / (1024**2)
    return f"{round(mb)} MB"


def _detect_precision_and_bpp(
    repo_id: str,
    raw_tags: list[str],
    cfg: dict[str, Any],
) -> tuple[str, float]:
    """Infer precision label and bytes-per-parameter from config, repo name, or tags."""
    qcfg = cfg.get("quantization_config") if isinstance(cfg.get("quantization_config"), dict) else {}
    bits = qcfg.get("bits")
    qmethod = str(qcfg.get("quant_method") or "").upper()
    if bits == 4 or qmethod in {"AWQ", "GPTQ"}:
        return (qmethod if qmethod in {"AWQ", "GPTQ"} else "INT4"), 0.55
    if bits == 8 or qmethod in {"FP8", "F8"}:
        return ("FP8" if "FP8" in qmethod or "F8" in qmethod else "INT8"), 1.0

    hay = f"{repo_id} {' '.join(raw_tags)}".upper()
    quant_patterns: list[tuple[str, str, float]] = [
        (r"\bQ2_K[A-Z_]*\b", "Q2_K", 0.35),
        (r"\bQ3_K[A-Z_]*\b", "Q3_K", 0.45),
        (r"\bQ4_K[A-Z_]*\b|\bQ4_0\b|\bIQ4_[A-Z]+\b", "Q4_K", 0.56),
        (r"\bQ5_K[A-Z_]*\b|\bQ5_0\b", "Q5_K", 0.69),
        (r"\bQ6_K\b", "Q6_K", 0.82),
        (r"\bQ8_0\b", "Q8_0", 1.05),
        (r"\bAWQ\b", "AWQ 4-bit", 0.55),
        (r"\bGPTQ\b", "GPTQ 4-bit", 0.55),
        (r"\b(INT4|4BIT|4-BIT|NF4|BNB-4BIT)\b", "INT4", 0.55),
        (r"\b(FP8|F8_E4M3)\b", "FP8", 1.0),
        (r"\b(INT8|8BIT|8-BIT)\b", "INT8", 1.0),
        (r"\bFP32\b|\bF32\b", "FP32", 4.0),
        (r"\bFP16\b|\bF16\b", "FP16", 2.0),
        (r"\bBF16\b", "BF16", 2.0),
    ]
    for pat, label, bpp in quant_patterns:
        if re.search(pat, hay):
            return label, bpp

    td = str(cfg.get("torch_dtype") or cfg.get("dtype") or "").lower()
    if "bfloat16" in td or td == "bf16":
        return "BF16", 2.0
    if "float16" in td or td == "fp16" or td == "f16":
        return "FP16", 2.0
    if "float32" in td or td == "fp32" or td == "f32":
        return "FP32", 4.0
    if "float8" in td or "fp8" in td:
        return "FP8", 1.0
    if "int8" in td:
        return "INT8", 1.0
    if "int4" in td:
        return "INT4", 0.55

    if "GGUF" in hay:
        return "GGUF", 0.6
    return "BF16", 2.0


def _extract_config_fields(cfg: dict[str, Any]) -> dict[str, Any]:
    """Extract architecture, layers, hidden_size, vocab_size, intermediate_size & context_len from HF config."""
    sub = (
        cfg.get("text_config")
        if isinstance(cfg.get("text_config"), dict)
        else (
            cfg.get("llm_config")
            if isinstance(cfg.get("llm_config"), dict)
            else (cfg.get("language_config") if isinstance(cfg.get("language_config"), dict) else {})
        )
    )

    def _pick(*keys: str) -> Any:
        for k in keys:
            val = cfg.get(k)
            if val not in (None, "", 0, []):
                return val
            val2 = sub.get(k)
            if val2 not in (None, "", 0, []):
                return val2
        return None

    archs = _pick("architectures") or []
    if isinstance(archs, list) and archs:
        arch = str(archs[0])
    else:
        arch = str(_pick("model_type") or "")
    layers = int(_pick("num_hidden_layers", "n_layer", "num_layers") or 0)
    hidden_size = int(_pick("hidden_size", "n_embd", "d_model") or 0)
    vocab_size = int(_pick("vocab_size") or 0)
    intermediate_size = int(_pick("intermediate_size", "n_inner", "ffn_dim") or 0)
    max_pos = int(_pick("max_position_embeddings", "n_positions", "max_seq_len", "seq_length", "n_ctx") or 0)
    ctx_str = f"{max_pos // 1024}K" if max_pos >= 1024 else (str(max_pos) if max_pos > 0 else "")
    return {
        "arch": arch,
        "layers": layers,
        "hidden_size": hidden_size,
        "vocab_size": vocab_size,
        "intermediate_size": intermediate_size,
        "context_len": ctx_str,
    }


def _estimate_params_from_config(layers: int, hidden_size: int, vocab_size: int, intermediate_size: int = 0) -> int:
    """Estimate transformer parameter count when safetensors/gguf totals are unavailable."""
    if layers <= 0 or hidden_size <= 0:
        return 0
    inter = intermediate_size if intermediate_size > 0 else int(hidden_size * 3.5)
    emb = (vocab_size if vocab_size > 0 else 32000) * hidden_size * 2
    per_layer = (4 * hidden_size * hidden_size) + (3 * hidden_size * inter)
    return int(emb + layers * per_layer)


def _apply_raw_config_to_card(card: dict[str, Any], raw_cfg: dict[str, Any]) -> None:
    """Enrich an existing model card dict in-place with fields from config.json."""
    if not isinstance(raw_cfg, dict):
        return
    cf = _extract_config_fields(raw_cfg)
    if cf["layers"] > 0 and not card.get("layers"):
        card["layers"] = cf["layers"]
    if cf["hidden_size"] > 0 and not card.get("hidden_size"):
        card["hidden_size"] = cf["hidden_size"]
    if cf["vocab_size"] > 0 and not card.get("vocab_size"):
        card["vocab_size"] = cf["vocab_size"]
    if cf["context_len"] and not card.get("context_len"):
        card["context_len"] = cf["context_len"]
    if cf["arch"] and not card.get("arch"):
        card["arch"] = cf["arch"]

    # Upgrade precision if still default and config specifies torch_dtype / quantization_config
    prec, bpp = _detect_precision_and_bpp(card.get("repo", ""), card.get("tags") or [], raw_cfg)
    if (not card.get("precision") or card.get("precision") == "BF16") and prec != "BF16":
        card["precision"] = prec

    # Estimate params & weights/VRAM if still missing
    if card.get("params") in (None, "", "LLM", "Cached", "Custom"):
        est = _estimate_params_from_config(
            int(card.get("layers") or 0),
            int(card.get("hidden_size") or 0),
            int(card.get("vocab_size") or 0),
            cf["intermediate_size"],
        )
        if est > 0:
            card["params"] = f"~{_format_params_count(est)}"
            if card.get("vram_hint") in (None, "", "—"):
                w_bytes = float(est) * bpp
                card["weights_human"] = f"~{_format_gb(w_bytes)}"
                card["size_hint"] = card["weights_human"]
                card["vram_hint"] = f"~{_format_gb(w_bytes * 1.25)}"


def _extract_hf_model_specs(item: dict[str, Any], repo_id: str) -> dict[str, Any]:
    """Extract real parameter count, weight size, precision, architecture, layers & context from HF API item."""
    st = item.get("safetensors") or {}
    gguf = item.get("gguf") if isinstance(item.get("gguf"), dict) else {}
    cfg = item.get("config") if isinstance(item.get("config"), dict) else {}
    raw_tags = [str(t) for t in (item.get("tags") or [])]

    params_map = st.get("parameters") or {}
    total_params = int(st.get("total") or gguf.get("total") or 0)

    precision, bpp = _detect_precision_and_bpp(repo_id, raw_tags, cfg)
    weights_bytes = 0.0
    if isinstance(params_map, dict) and params_map:
        dominant = max(params_map.items(), key=lambda kv: int(kv[1] or 0))[0]
        precision_map = {
            "BF16": "BF16",
            "F16": "FP16",
            "F32": "FP32",
            "F8_E4M3": "FP8",
            "F8_E5M2": "FP8",
            "I8": "INT8",
            "U8": "INT8",
            "I4": "INT4",
            "U4": "INT4",
        }
        precision = precision_map.get(str(dominant).upper(), str(dominant).upper())
        for dt_key, cnt in params_map.items():
            weights_bytes += float(cnt or 0) * _DTYPE_BYTES.get(str(dt_key).upper(), 2.0)
        if total_params <= 0:
            total_params = sum(int(v or 0) for v in params_map.values())

    params_str = _format_params_count(total_params) if total_params > 0 else ""
    if not params_str:
        # Handle MoE names like 8x7B, 16x2.8B
        moe = re.search(r"(\d+)\s*[xX]\s*(\d+(?:\.\d+)?)\s*([BM])\b", repo_id, re.IGNORECASE)
        if moe:
            experts = int(moe.group(1))
            per_exp = float(moe.group(2))
            unit = moe.group(3).upper()
            mult = 1_000_000_000 if unit == "B" else 1_000_000
            total_params = int(experts * per_exp * mult)
            params_str = f"{experts}x{moe.group(2)}{unit}"
        else:
            m = re.search(r"(\d+(?:\.\d+)?)\s*([BM])\b", repo_id, re.IGNORECASE)
            if m:
                params_str = f"{m.group(1)}{m.group(2).upper()}"
                num = float(m.group(1))
                mult = 1_000_000_000 if m.group(2).upper() == "B" else 1_000_000
                total_params = int(num * mult)

    cf = _extract_config_fields(cfg)
    arch = cf["arch"] or str(gguf.get("architecture") or "")
    layers = cf["layers"]
    hidden_size = cf["hidden_size"]
    vocab_size = cf["vocab_size"]
    ctx_str = cf["context_len"]
    if not ctx_str and gguf.get("context_length"):
        g_ctx = int(gguf.get("context_length") or 0)
        ctx_str = f"{g_ctx // 1024}K" if g_ctx >= 1024 else (str(g_ctx) if g_ctx > 0 else "")

    if total_params <= 0:
        est = _estimate_params_from_config(layers, hidden_size, vocab_size, cf["intermediate_size"])
        if est > 0:
            total_params = est
            params_str = f"~{_format_params_count(est)}"

    # Fall back to summing weight file sizes from siblings if present
    if weights_bytes <= 0:
        siblings = item.get("siblings") or []
        if isinstance(siblings, list):
            st_sum = sum(
                float(s.get("size") or 0)
                for s in siblings
                if isinstance(s, dict) and str(s.get("rfilename") or "").lower().endswith(".safetensors")
            )
            if st_sum > 0:
                weights_bytes = st_sum
            else:
                bin_sum = sum(
                    float(s.get("size") or 0)
                    for s in siblings
                    if isinstance(s, dict)
                    and str(s.get("rfilename") or "").lower().endswith((".bin", ".gguf"))
                )
                if bin_sum > 0:
                    weights_bytes = bin_sum

    if weights_bytes <= 0 and total_params > 0:
        weights_bytes = float(total_params) * bpp

    has_safetensors = bool(st) or any(t.lower() == "safetensors" for t in raw_tags)
    fmt_label = "safetensors" if has_safetensors else ("GGUF" if (bool(gguf) or any(t.lower() == "gguf" for t in raw_tags)) else "weights")

    weights_human = _format_gb(weights_bytes) if weights_bytes > 0 else fmt_label
    vram_hint = f"~{_format_gb(weights_bytes * 1.25)}" if weights_bytes > 0 else "—"

    return {
        "params": params_str or "LLM",
        "weights_human": weights_human,
        "size_hint": weights_human,
        "vram_hint": vram_hint,
        "precision": precision,
        "format": fmt_label,
        "has_safetensors": has_safetensors,
        "pipeline_tag": str(item.get("pipeline_tag") or ""),
        "arch": arch,
        "layers": layers,
        "hidden_size": hidden_size,
        "vocab_size": vocab_size,
        "context_len": ctx_str,
    }


def _read_local_cached_model_specs(model_dir: Path, repo_name: str, cached_bytes: int) -> dict[str, Any]:
    """Build full specs for a locally cached model by reading its cached config.json."""
    raw_cfg: dict[str, Any] = {}
    cfg_candidates = [model_dir / "config.json"]
    snapshots_dir = model_dir / "snapshots"
    if snapshots_dir.exists() and snapshots_dir.is_dir():
        for snap in sorted(snapshots_dir.iterdir(), reverse=True):
            cfg_candidates.append(snap / "config.json")
    for cand in cfg_candidates:
        if cand.exists() and cand.is_file():
            try:
                raw_cfg = json.loads(cand.read_text(encoding="utf-8"))
                break
            except Exception:
                pass

    specs = _extract_hf_model_specs({"config": raw_cfg, "tags": ["safetensors"]}, repo_name)
    if cached_bytes > 0:
        specs["weights_human"] = _format_gb(float(cached_bytes))
        specs["size_hint"] = specs["weights_human"]
        specs["vram_hint"] = f"~{_format_gb(float(cached_bytes) * 1.25)}"
    return specs


def _parse_hf_repo_input(raw: str) -> str | None:
    """Extract 'owner/repo' from a HuggingFace URL or direct 'owner/repo' string."""
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.match(
        r"^(?:https?://)?(?:www\.)?(?:huggingface\.co|hf\.co)/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)(?:[/?#].*)?$",
        s,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).strip("/")
    if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", s):
        return s
    return None

_IGNORED_WORKSPACE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".hf_cache",
    "dist",
    "build",
    ".next",
    "target",
}


class ChatRequest(BaseModel):
    prompt: str | None = None
    messages: list[ChatMessage] | None = None
    system_prompt: str | None = None
    max_new_tokens: int = 2048
    require_tee: bool = False
    spot_check_rate: float = 0.25
    temperature: float = 0.7
    top_p: float = 0.9
    repetition_penalty: float = 1.15
    tensor_dtype: str | None = None
    secret_sharing: bool = True
    secret_sharing_mode: str = "full"  # "full" (all layers, default), "edge" (fast boundary layers), "off"
    edge_layers: int = 2
    min_shares: int = 2
    max_shares: int | None = 4
    strict_privacy: bool = False
    relay_privacy: bool = True
    speculative_steps: int = 0


class OpenAIChatRequest(BaseModel):
    model: str = "strata"
    messages: list[ChatMessage]
    max_tokens: int = 2048
    temperature: float = 0.7
    top_p: float = 0.9
    repetition_penalty: float = 1.15
    stream: bool = False


class ResourceLimitsRequest(BaseModel):
    device: str | None = None
    vram_limit_gb: float | None = None
    ram_limit_gb: float | None = None
    cpu_threads: int | None = None
    power_limit_pct: int | None = None


class SeedConfigRequest(BaseModel):
    url: str
    power_limit_pct: int | None = None


class ServerCreateRequest(BaseModel):
    name: str
    tracker_url: str
    secret: str | None = None
    server_type: str = "private"


class ServerSelectRequest(BaseModel):
    server_id: str


class LobbyAnnounceUIRequest(BaseModel):
    name: str
    architecture: str = "Qwen2ForCausalLM"
    num_layers: int = 24
    hidden_size: int = 896
    vocab_size: int = 151936
    host_label: str = "@you"


class LobbyRecommendUIRequest(BaseModel):
    model_id: str
    slice_size: int = 8


class P2PCreateRoomRequest(BaseModel):
    name: str
    secret: str | None = None


class P2PProbeRequest(BaseModel):
    room_secret: str | None = None
    announce_port: int = 5001
    timeout_sec: float = 2.0


class CacheClearRequest(BaseModel):
    model_name: str | None = None


class NodeStopRequest(BaseModel):
    delete_weights: bool = False
    model_name: str | None = None
    seed_urls: list[str] | None = None


class NodeResumeRequest(BaseModel):
    seed_urls: list[str] | None = None


class ModelLoadRequest(BaseModel):
    model_name: str
    dtype: str | None = None


class ModelUnloadRequest(BaseModel):
    model_id: str | None = None
    model_name: str | None = None
    delete_weights: bool = False


class WorkflowRunRequest(BaseModel):
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    workspace_root: str | None = None


class SkillInspectRequest(BaseModel):
    source: str


class SkillInstallRequest(BaseModel):
    source_repo: str
    source_path: str
    branch: str = "main"
    raw_url: str | None = None
    stars: int | None = None


class SkillCreateRequest(BaseModel):
    name: str
    description: str = ""
    content: str
    tags: list[str] = []


class SkillToggleRequest(BaseModel):
    enabled: bool


class WorkspacePathRequest(BaseModel):
    path: str
    create_if_missing: bool = False


class WorkspaceSaveFileRequest(BaseModel):
    root: str
    rel: str
    content: str
    confirm_executable: bool = False


class WorkspacePermissionsRequest(BaseModel):
    mode: str


_ALLOWED_AVATAR_HOSTS = {
    "huggingface.co",
    "cdn-avatars.huggingface.co",
    "cdn-uploads.huggingface.co",
    "aeiljuispo.cloudimg.io",
}
_ALLOWED_AVATAR_MIMES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "image/avif",
}
_MAX_AVATAR_BYTES = 2 * 1024 * 1024
_MEM_CACHE_MAX = 256
_APP_INSTALL_DIR = Path(__file__).resolve().parents[2]
_BLOCKED_SYSTEM_PATH_MARKERS = (
    "\\windows\\system32",
    "\\windows\\syswow64",
    "\\start menu\\programs",
    "\\windowspowershell",
    "\\documents\\powershell",
)
_BLOCKED_DOTFILES = {
    ".bashrc",
    ".profile",
    ".bash_profile",
    ".zshrc",
    ".zprofile",
    ".cshrc",
    ".kshrc",
}
_EXECUTABLE_SCRIPT_EXTS = {
    ".exe",
    ".dll",
    ".bat",
    ".cmd",
    ".ps1",
    ".psm1",
    ".psd1",
    ".vbs",
    ".vbe",
    ".js",
    ".mjs",
    ".cjs",
    ".jse",
    ".wsf",
    ".wsh",
    ".lnk",
    ".py",
    ".pyw",
    ".pth",
    ".scr",
    ".msi",
    ".sh",
    ".reg",
    ".hta",
}


def _is_safe_http_url(raw_url: str, *, require_https: bool = False, block_private: bool = False) -> str | None:
    url = str(raw_url or "").strip()
    parsed = urlparse(url)
    allowed_schemes = ("https",) if require_https else ("http", "https")
    if parsed.scheme not in allowed_schemes:
        return None
    if not parsed.hostname or parsed.username or parsed.password:
        return None
    host = parsed.hostname.lower()
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            return None
        if block_private and (ip.is_private or ip.is_loopback or ip.is_reserved):
            return None
    except ValueError:
        if block_private and host in ("localhost", "localhost.localdomain"):
            return None
    return url


def _is_allowed_avatar_url(raw_url: str) -> str | None:
    url = _is_safe_http_url(raw_url, require_https=True, block_private=True)
    if not url:
        return None
    host = (urlparse(url).hostname or "").lower()
    if host in _ALLOWED_AVATAR_HOSTS or host.endswith(".huggingface.co") or host.endswith(".hf.co"):
        return url
    return None


def _is_blocked_system_path(raw: str | Path) -> bool:
    s = str(raw or "").strip()
    if s.startswith("\\\\") or s.startswith("//"):
        return True
    resolved = Path(s).expanduser().resolve()
    if resolved == _APP_INSTALL_DIR or _APP_INSTALL_DIR in resolved.parents:
        return True
    if resolved.name.lower() in _BLOCKED_DOTFILES:
        return True
    low = str(resolved).lower().replace("/", "\\")
    return any(marker in low for marker in _BLOCKED_SYSTEM_PATH_MARKERS)


def _safe_resolve_under(root: Path, rel: str) -> Path:
    if _is_blocked_system_path(root):
        raise HTTPException(status_code=403, detail="Access to system or network path is blocked")
    root_resolved = root.expanduser().resolve()
    target = (root_resolved / rel).resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise HTTPException(status_code=403, detail="Path escapes workspace root")
    if _is_blocked_system_path(target):
        raise HTTPException(status_code=403, detail="Access to system or startup path is blocked")
    return target


def _scan_workspace_tree(root: Path, max_entries: int = 250) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    if not root.exists() or not root.is_dir():
        return entries

    def _walk(cur: Path, depth: int) -> None:
        if depth > 4 or len(entries) >= max_entries:
            return
        try:
            children = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for child in children:
            if len(entries) >= max_entries:
                return
            if child.name in _IGNORED_WORKSPACE_DIRS:
                continue
            rel = child.relative_to(root).as_posix()
            if child.is_dir():
                entries.append({"name": child.name, "rel": rel, "type": "dir", "depth": depth})
                _walk(child, depth + 1)
            else:
                try:
                    size = child.stat().st_size
                except OSError:
                    size = 0
                entries.append({"name": child.name, "rel": rel, "type": "file", "depth": depth, "size": size})

    _walk(root, 0)
    return entries


def create_ui_app(
    tracker_url: str = "http://127.0.0.1:5000",
    mode: str = "real",
    hf_model: str = DEFAULT_HF_MODEL,
    tensor_dtype: str = "float16",
    secret: str | None = None,
    edge_model_override: EdgeModelInterface | None = None,
    http_client_override: httpx.AsyncClient | None = None,
    cache_dir: str | Path | None = None,
    skills_dir: str | Path | None = None,
    github_http_client_override: httpx.AsyncClient | None = None,
    defer_model_load: bool = False,
    loading_state: dict[str, Any] | None = None,
    on_load_model: Callable[[str, str | None], Awaitable[dict[str, Any]]] | None = None,
    on_unload_model: Callable[[str | None, str | None], Awaitable[dict[str, Any]]] | None = None,
    api_token: str | None = None,
    local_seed_admin_token: str | None = None,
    tracker_admin_token: str | None = None,
    strict_workspace_roots: bool = False,
    enforce_localhost_host: bool = False,
) -> FastAPI:
    app = FastAPI(title="Strata Desktop")
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    _LOCALHOST_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
    allowed_workspace_roots: set[Path] = set()
    workspace_state: dict[str, str] = {"permission_mode": "readonly"}

    def _is_authenticated_request(request: Request) -> bool:
        if not api_token:
            return True
        presented = request.headers.get("x-strata-token")
        if not presented:
            auth = request.headers.get("authorization") or ""
            if auth.lower().startswith("bearer "):
                presented = auth[7:].strip()
        if not presented:
            presented = request.cookies.get("strata_session")
        return bool(presented and hmac.compare_digest(presented, api_token))

    @app.middleware("http")
    async def _security_middleware(request: Request, call_next):
        host_header = (request.headers.get("host") or "").strip().lower()
        host_only = host_header.rsplit(":", 1)[0] if (":" in host_header and not host_header.startswith("[")) else host_header
        if host_only.startswith("[") and "]:" in host_header:
            host_only = host_header.split("]:", 1)[0] + "]"

        # 1. DNS Rebinding protection: enforce localhost Host header in local desktop mode
        if enforce_localhost_host and host_only not in _LOCALHOST_HOSTS:
            return JSONResponse({"detail": "Forbidden host header"}, status_code=403)

        # 2. CSRF / Cross-Origin protection: verify Origin matches Host on API endpoints
        path = request.url.path
        origin = request.headers.get("origin")
        if origin and (path.startswith("/api/") or path.startswith("/v1/")):
            origin_netloc = (urlparse(origin).netloc or "").lower()
            if origin_netloc and host_header and origin_netloc != host_header:
                return JSONResponse({"detail": "Cross-origin request blocked"}, status_code=403)

        # 3. Local API token auth (protects all sensitive reads, writes, workflows, updater, OpenAI API)
        is_public_path = (
            path == "/"
            or path.startswith("/static/")
            or path.startswith("/api/models/avatar/")
            or (path == "/api/status" and request.method == "GET")
        )
        if api_token and not is_public_path and not _is_authenticated_request(request):
            return JSONResponse({"detail": "Missing or invalid X-Strata-Token"}, status_code=401)

        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        ct = (response.headers.get("content-type") or "").lower()
        if "text/html" in ct and "content-security-policy" not in {k.lower() for k in response.headers}:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "img-src 'self' data: blob:; "
                "style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; "
                "connect-src 'self'; "
                "frame-src 'self' blob: data:; "
                "object-src 'none'; "
                "base-uri 'self'; "
                "form-action 'self'"
            )
        return response

    def _authorize_workspace_root(root_str: str) -> Path:
        if _is_blocked_system_path(root_str):
            raise HTTPException(status_code=403, detail="Access to system or network path is blocked")
        resolved = Path(root_str).expanduser().resolve()
        if strict_workspace_roots:
            allowed = any(
                resolved == base or base in resolved.parents
                for base in allowed_workspace_roots
            )
            if not allowed:
                raise HTTPException(
                    status_code=403,
                    detail="Workspace folder is not registered. Bind it via /api/workspace/validate first.",
                )
        return resolved

    def _tracker_admin_headers() -> dict[str, str]:
        hdrs = _active_headers()
        if tracker_admin_token:
            hdrs["X-Tracker-Admin-Token"] = tracker_admin_token
        return hdrs

    def _seed_admin_headers(seed_url: str) -> dict[str, str]:
        hdrs = _active_headers()
        host = (urlparse(seed_url).hostname or "").lower()
        if local_seed_admin_token and host in ("127.0.0.1", "localhost", "::1"):
            hdrs["X-Seed-Admin-Token"] = local_seed_admin_token
        return hdrs

    async def _get_known_seed_urls() -> set[str]:
        srv = _active_server()
        if srv.get("transport") == "dht+stun":
            return set()
        try:
            r = await _get_http().get(f"{srv['tracker_url']}/status", headers=_active_headers(), timeout=4.0)
            if r.status_code == 200:
                return {
                    str(s.get("url") or "").strip().rstrip("/")
                    for s in (r.json().get("seeds") or [])
                    if s.get("url")
                }
        except Exception:
            pass
        return set()

    edge_holder: dict[str, EdgeModelInterface | None] = {"model": None}
    client_holder: dict[str, SwarmClient | None] = {"client": None}
    shared_http: dict[str, httpx.AsyncClient | None] = {"client": http_client_override}
    model_status = loading_state if loading_state is not None else {
        "status": "idle" if defer_model_load else "ready",
        "model_name": None if defer_model_load else (hf_model if mode == "real" else "TinyDemo-6L-Byte"),
        "message": "" if defer_model_load else "Ready",
        "progress": 0 if defer_model_load else 100,
        "error": None,
    }

    def _set_edge_model(model: EdgeModelInterface) -> None:
        edge_holder["model"] = model
        if client_holder["client"] is None:
            client_holder["client"] = SwarmClient(
                client_id="local-user-client",
                tracker_url=tracker_url,
                edge_model=model,
                secret=secret,
                http_client=http_client_override,
            )
        else:
            client_holder["client"].edge_model = model

    def _clear_edge_model() -> None:
        edge_holder["model"] = None
        client_holder["client"] = None
        gc.collect()
        if torch.cuda.is_available():
            try:
                torch.cuda.empty_cache()
            except Exception:
                pass

    app.state.set_edge_model = _set_edge_model
    app.state.clear_edge_model = _clear_edge_model

    if edge_model_override is not None:
        _set_edge_model(edge_model_override)
    elif not defer_model_load:
        device = "cuda" if (mode == "real" and torch.cuda.is_available()) else "cpu"
        if mode == "real":
            _set_edge_model(HFEdgeModel(hf_model, device=device, tensor_dtype=tensor_dtype, cache_dir=cache_dir))
        else:
            _set_edge_model(TinyEdgeModel(device="cpu", tensor_dtype="float32"))

    def _get_http() -> httpx.AsyncClient:
        if client_holder["client"] is not None:
            return client_holder["client"]._get_client()
        if shared_http["client"] is None:
            shared_http["client"] = httpx.AsyncClient(
                timeout=20.0,
                limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
            )
        return shared_http["client"]

    servers: list[dict[str, Any]] = [
        {
            "id": "default",
            "name": "Private Swarm" if secret else "Main Swarm",
            "tracker_url": tracker_url.rstrip("/"),
            "secret": secret,
            "server_type": "private" if secret else "public",
            "transport": "tracker",
            "invite": f"strata://{tracker_url.rstrip('/')}",
            "builtin": True,
        }
    ]
    active_server_state = {"id": "default"}
    p2p_state: dict[str, Any] = {
        "stun": None,
        "dht": None,
        "stun_servers": [f"{h}:{p}" for h, p in DEFAULT_STUN_SERVERS],
        "dht_bootstraps": [f"{h}:{p}" for h, p in DEFAULT_DHT_BOOTSTRAPS],
    }

    def _active_server() -> dict[str, Any]:
        for srv in servers:
            if srv["id"] == active_server_state["id"]:
                return srv
        return servers[0]

    def _active_headers() -> dict[str, str]:
        srv = _active_server()
        return {"X-Swarm-Secret": srv["secret"]} if srv.get("secret") else {}

    def _public_server_view(srv: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": srv["id"],
            "name": srv["name"],
            "tracker_url": srv["tracker_url"],
            "has_secret": bool(srv.get("secret")),
            "server_type": srv["server_type"],
            "transport": srv.get("transport", "tracker"),
            "invite": srv.get("invite") or f"strata://{srv['tracker_url']}",
            "builtin": bool(srv.get("builtin", False)),
            "active": srv["id"] == active_server_state["id"],
        }

    def _require_swarm_client() -> SwarmClient:
        sc = client_holder["client"]
        if sc is None:
            detail = model_status.get("error") or model_status.get("message") or "Model is still loading"
            raise HTTPException(status_code=503, detail=detail)
        srv = _active_server()
        if srv.get("transport") != "dht+stun":
            sc.tracker_url = srv["tracker_url"]
            sc.secret = srv["secret"]
        return sc

    @app.get("/")
    async def index() -> Response:
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(content=html)

    @app.post("/api/auth/session")
    async def api_auth_session() -> Response:
        """Bind an HttpOnly SameSite=Strict session cookie after authenticating via X-Strata-Token."""
        resp = JSONResponse({"authenticated": True})
        if api_token:
            resp.set_cookie(
                key="strata_session",
                value=api_token,
                httponly=True,
                samesite="strict",
                path="/",
            )
        return resp

    @app.get("/api/servers")
    async def api_list_servers() -> dict[str, Any]:
        return {
            "active_server_id": active_server_state["id"],
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.post("/api/servers")
    async def api_add_server(req: ServerCreateRequest) -> dict[str, Any]:
        name = req.name.strip()
        url = req.tracker_url.strip().rstrip("/")
        if not name or not url:
            raise HTTPException(status_code=422, detail="name and tracker_url are required")
        is_dht = url.startswith("dht://") or url.startswith("strata://dht/")
        if not is_dht and not _is_safe_http_url(url):
            raise HTTPException(status_code=422, detail="Invalid or disallowed tracker URL")
        sec = req.secret.strip() if req.secret and req.secret.strip() else None
        srv_id = f"srv-{uuid.uuid4().hex[:8]}"
        if is_dht:
            info = generate_p2p_room_invite(name, secret=sec)
            srv = {
                "id": srv_id,
                "name": name,
                "tracker_url": f"dht://{info['infohash'][:16]}",
                "secret": info["secret"],
                "server_type": "private",
                "transport": "dht+stun",
                "invite": info["invite"],
                "builtin": False,
            }
        else:
            srv = {
                "id": srv_id,
                "name": name,
                "tracker_url": url,
                "secret": sec,
                "server_type": "private" if (sec or req.server_type == "private") else "public",
                "transport": "tracker",
                "invite": f"strata://{url}#{sec}" if sec else f"strata://{url}",
                "builtin": False,
            }
            if client_holder["client"] is not None:
                client_holder["client"].tracker_url = srv["tracker_url"]
                client_holder["client"].secret = srv["secret"]
        servers.append(srv)
        active_server_state["id"] = srv_id
        return {
            "server": _public_server_view(srv),
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.get("/api/p2p/status")
    async def api_p2p_status() -> dict[str, Any]:
        srv = _active_server()
        room_sec = srv.get("secret") or "public-swarm"
        return {
            "room_infohash": room_infohash(room_sec).hex(),
            "stun": p2p_state["stun"],
            "dht": p2p_state["dht"],
            "stun_servers": p2p_state["stun_servers"],
            "dht_bootstraps": p2p_state["dht_bootstraps"],
        }

    @app.post("/api/p2p/create_room")
    async def api_p2p_create_room(req: P2PCreateRoomRequest) -> dict[str, Any]:
        info = generate_p2p_room_invite(req.name, secret=req.secret)
        srv_id = f"dht-{uuid.uuid4().hex[:8]}"
        srv = {
            "id": srv_id,
            "name": info["name"],
            "tracker_url": f"dht://{info['infohash'][:16]}",
            "secret": info["secret"],
            "server_type": "private",
            "transport": "dht+stun",
            "invite": info["invite"],
            "builtin": False,
        }
        servers.append(srv)
        active_server_state["id"] = srv_id
        return {
            "room": info,
            "server": _public_server_view(srv),
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.post("/api/p2p/probe")
    async def api_p2p_probe(req: P2PProbeRequest) -> dict[str, Any]:
        srv = _active_server()
        room_sec = req.room_secret or srv.get("secret") or "public-swarm"
        stun_res = await discover_public_endpoint(timeout_sec=min(req.timeout_sec, 3.0))
        announce_port = stun_res.public_port or req.announce_port
        dht = DHTDiscovery()
        dht_res = await dht.find_and_announce(
            room_secret=room_sec,
            announce_port=announce_port,
            timeout_sec=min(req.timeout_sec, 3.0),
        )
        p2p_state["stun"] = {
            "ok": stun_res.ok,
            "public_ip": stun_res.public_ip,
            "public_port": stun_res.public_port,
            "local_port": stun_res.local_port,
            "stun_server": stun_res.stun_server,
            "rtt_ms": stun_res.rtt_ms,
            "error": stun_res.error,
        }
        p2p_state["dht"] = {
            "infohash_hex": dht_res.infohash_hex,
            "peers": [f"{ip}:{pt}" for ip, pt in dht_res.peers],
            "contacted_nodes": dht_res.contacted_nodes,
            "announced": dht_res.announced,
            "error": dht_res.error,
        }
        return {"stun": p2p_state["stun"], "dht": p2p_state["dht"]}

    @app.post("/api/servers/select")
    async def api_select_server(req: ServerSelectRequest) -> dict[str, Any]:
        target = next((s for s in servers if s["id"] == req.server_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Server not found")
        active_server_state["id"] = target["id"]
        if client_holder["client"] is not None:
            client_holder["client"].tracker_url = target["tracker_url"]
            client_holder["client"].secret = target["secret"]
        return {
            "active_server": _public_server_view(target),
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.delete("/api/servers/{server_id}")
    async def api_delete_server(server_id: str) -> dict[str, Any]:
        target = next((s for s in servers if s["id"] == server_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Server not found")
        if target.get("builtin"):
            raise HTTPException(status_code=400, detail="Cannot delete default server")
        servers.remove(target)
        if active_server_state["id"] == server_id:
            active_server_state["id"] = servers[0]["id"]
            if client_holder["client"] is not None:
                client_holder["client"].tracker_url = servers[0]["tracker_url"]
                client_holder["client"].secret = servers[0]["secret"]
        return {
            "active_server_id": active_server_state["id"],
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.get("/api/status")
    async def api_status(request: Request) -> dict[str, Any]:
        authed = _is_authenticated_request(request)
        srv = _active_server()
        if srv.get("transport") == "dht+stun":
            dht_info = p2p_state.get("dht") or {}
            data: dict[str, Any] = {
                "online": True,
                "error": None,
                "models": [],
                "seeds": [],
                "audit_log": [],
                "p2p": {
                    "stun": p2p_state["stun"],
                    "dht": dht_info,
                    "room_infohash": room_infohash(srv.get("secret") or "public-swarm").hex(),
                },
                "server_info": {
                    "requires_secret": True,
                    "online_seeds": len(dht_info.get("peers", [])),
                    "total_seeds": len(dht_info.get("peers", [])),
                },
            }
        else:
            client = _get_http()
            try:
                r = await client.get(f"{srv['tracker_url']}/status", headers=_active_headers())
                r.raise_for_status()
                data = r.json()
                data["online"] = True
                data["error"] = None
            except Exception as exc:
                data = {
                    "online": False,
                    "error": str(exc),
                    "models": [],
                    "seeds": [],
                    "audit_log": [],
                    "server_info": {
                        "requires_secret": bool(srv.get("secret")),
                        "online_seeds": 0,
                        "total_seeds": 0,
                    },
                }

        edge_m = edge_holder["model"]
        data["version"] = APP_VERSION
        data["default_dtype"] = edge_m.tensor_dtype if edge_m is not None else tensor_dtype
        data["loading"] = dict(model_status)
        data["active_model"] = edge_m.manifest.model_dump() if edge_m is not None else None
        if authed:
            data["active_server"] = _public_server_view(srv)
            data["servers"] = [_public_server_view(s) for s in servers]
            data["cwd"] = str(Path.cwd())
        else:
            pub_srv = {k: v for k, v in _public_server_view(srv).items() if k != "invite"}
            data["active_server"] = pub_srv
            data["servers"] = [{k: v for k, v in _public_server_view(s).items() if k != "invite"} for s in servers]
            data["cwd"] = ""
        data["permission_mode"] = workspace_state["permission_mode"]
        data["update"] = {
            "status": update_state["status"],
            "current_version": update_state["current_version"],
            "latest_version": update_state["latest_version"],
            "update_available": update_state["update_available"],
            "progress": update_state["progress"],
            "message": update_state["message"],
            "release_url": update_state["release_url"],
            "asset_name": update_state["asset_name"],
            "sha256_verified": update_state["sha256_verified"],
            "sigstore_verified": update_state["sigstore_verified"],
            "error": update_state["error"],
        }
        return data

    update_state: dict[str, Any] = {
        "status": "idle",
        "repo": DEFAULT_GITHUB_REPO,
        "current_version": APP_VERSION,
        "latest_version": APP_VERSION,
        "tag_name": f"v{APP_VERSION}",
        "update_available": False,
        "release_url": f"https://github.com/{DEFAULT_GITHUB_REPO}/releases",
        "release_name": "",
        "release_notes": "",
        "published_at": None,
        "asset_name": None,
        "asset_size": 0,
        "download_url": None,
        "sha256_url": None,
        "sigstore_url": None,
        "progress": 0,
        "message": "",
        "downloaded_path": None,
        "sha256_verified": False,
        "sigstore_verified": False,
        "checked_at": None,
        "error": None,
    }
    update_task_holder: dict[str, asyncio.Task[Any] | None] = {"task": None}

    @app.get("/api/update/status")
    async def api_update_status() -> dict[str, Any]:
        return dict(update_state)

    @app.post("/api/update/check")
    async def api_update_check() -> dict[str, Any]:
        if update_state["status"] in ("downloading", "installing"):
            return dict(update_state)
        update_state["status"] = "checking"
        update_state["error"] = None
        update_state["message"] = "Checking GitHub Releases..."
        try:
            res = await check_github_release(
                current_version=APP_VERSION,
                repo=update_state["repo"],
                http_client=github_http_client_override,
            )
            update_state.update(res)
            if res.get("update_available"):
                update_state["status"] = "available"
                update_state["message"] = f"Strata v{res['latest_version']} is available"
            else:
                update_state["status"] = "up_to_date"
                update_state["message"] = f"Strata v{APP_VERSION} is up to date"
        except Exception as exc:
            update_state["status"] = "error"
            update_state["error"] = str(exc)
            update_state["message"] = f"Update check failed: {exc}"
        return dict(update_state)

    @app.post("/api/update/install")
    async def api_update_install() -> dict[str, Any]:
        if update_state["status"] == "downloading":
            return dict(update_state)

        # Refresh release info if not checked yet
        if not update_state.get("download_url"):
            try:
                res = await check_github_release(
                    current_version=APP_VERSION,
                    repo=update_state["repo"],
                    http_client=github_http_client_override,
                )
                update_state.update(res)
            except Exception as exc:
                update_state["status"] = "error"
                update_state["error"] = str(exc)
                raise HTTPException(status_code=502, detail=f"Update check failed: {exc}") from exc

        download_url = update_state.get("download_url")
        asset_name = update_state.get("asset_name")
        if not download_url or not asset_name:
            raise HTTPException(
                status_code=404,
                detail="No Windows installer asset found in the latest GitHub release.",
            )

        update_state["status"] = "downloading"
        update_state["progress"] = 5
        update_state["error"] = None
        update_state["message"] = f"Downloading {asset_name}..."

        async def _run_download_and_launch() -> None:
            def _on_progress(pct: int, msg: str) -> None:
                update_state["progress"] = pct
                update_state["message"] = msg

            try:
                dl = await download_and_verify_release(
                    download_url=download_url,
                    asset_name=asset_name,
                    sha256_url=update_state.get("sha256_url"),
                    sigstore_url=update_state.get("sigstore_url"),
                    repo=update_state["repo"],
                    tag_name=update_state.get("tag_name"),
                    http_client=github_http_client_override,
                    progress_cb=_on_progress,
                    require_sha256=True,
                    require_sigstore=True,
                )
                update_state["downloaded_path"] = dl["path"]
                update_state["sha256_verified"] = dl["sha256_verified"]
                update_state["sigstore_verified"] = dl["sigstore_verified"]
                update_state["status"] = "installing"
                update_state["progress"] = 100
                update_state["message"] = f"Launching {asset_name}..."
                launched = launch_installer(dl["path"])
                if not launched:
                    update_state["status"] = "ready_to_install"
                    update_state["message"] = f"Downloaded to {dl['path']}"
            except Exception as exc:
                update_state["status"] = "error"
                update_state["error"] = str(exc)
                update_state["message"] = f"Update failed: {exc}"

        update_task_holder["task"] = asyncio.create_task(_run_download_and_launch())
        return dict(update_state)

    avatar_mem_cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()

    @app.get("/api/models/avatar/{owner}")
    async def api_model_avatar(owner: str) -> Response:
        """Serve real official organization/user avatar from local HF bundle or live HuggingFace Hub."""
        clean_owner = re.sub(r"[^a-zA-Z0-9._-]+", "", owner.strip())
        if not clean_owner or clean_owner in (".", "..") or ".." in clean_owner:
            return FileResponse(STATIC_DIR / "strata-icon.svg", media_type="image/svg+xml")

        key = clean_owner.lower()
        # 1. Check bundled official AI brand SVG logos first, then webp/png fallbacks
        logos_dir = STATIC_DIR / "logos"
        alias_map = {
            "deepseek-ai": "deepseek",
            "meta-llama": "meta",
            "mistralai": "mistral",
            "huggingfacetb": "huggingface",
            "huggingfaceh4": "huggingface",
            "stabilityai": "stability",
            "black-forest-labs": "bfl",
            "moonshotai": "kimi",
            "zai-org": "zai",
            "thudm": "zhipu",
            "01-ai": "yi",
            "ibm-granite": "ibm",
            "tiiuae": "tii",
            "ai21labs": "ai21",
            "cohereforai": "cohere",
            "coherelabs": "cohere",
            "liquidai": "liquid",
            "comfy-org": "comfyui",
            "xai-org": "xai",
            "baichuan-inc": "baichuan",
            "stepfun-ai": "stepfun",
            "minimaxai": "minimax",
            "bytedance-seed": "bytedance",
            "mlx-community": "apple",
            "kandinskylab": "kandinsky",
            "kandinsky-community": "kandinsky",
            "ai-forever": "kandinsky",
        }
        lookup_keys = [key]
        if key in alias_map:
            lookup_keys.insert(0, alias_map[key])
        for lk in lookup_keys:
            for ext, mime in (("svg", "image/svg+xml"), ("webp", "image/webp"), ("png", "image/png"), ("jpg", "image/jpeg")):
                bundled = logos_dir / f"{lk}.{ext}"
                if bundled.exists():
                    return FileResponse(bundled, media_type=mime, headers={"Cache-Control": "public, max-age=86400"})

        # 2. Check bounded LRU in-memory cache
        if key in avatar_mem_cache:
            avatar_mem_cache.move_to_end(key)
            raw_bytes, mime = avatar_mem_cache[key]
            return Response(
                content=raw_bytes,
                media_type=mime,
                headers={
                    "Cache-Control": "public, max-age=86400",
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                    "X-Content-Type-Options": "nosniff",
                },
            )

        # 3. Fetch real avatar directly from HuggingFace API (strict SSRF & MIME allowlist)
        own_client = github_http_client_override is None
        client = github_http_client_override or httpx.AsyncClient(timeout=6.0, follow_redirects=False)
        try:
            avatar_url: str | None = None
            for endpoint in (
                f"https://huggingface.co/api/organizations/{clean_owner}/avatar",
                f"https://huggingface.co/api/users/{clean_owner}/avatar",
            ):
                r = await client.get(endpoint, headers={"User-Agent": "Strata-Desktop/1.0"})
                if r.status_code == 200:
                    avatar_url = r.json().get("avatarUrl")
                    if avatar_url:
                        break
            if avatar_url:
                if avatar_url.startswith("/"):
                    avatar_url = f"https://huggingface.co{avatar_url}"
                safe_avatar_url = _is_allowed_avatar_url(avatar_url)
                if safe_avatar_url:
                    img_resp = await client.get(safe_avatar_url, headers={"User-Agent": "Strata-Desktop/1.0"})
                    if img_resp.status_code == 200 and img_resp.content and len(img_resp.content) <= _MAX_AVATAR_BYTES:
                        mime = img_resp.headers.get("content-type", "image/webp").split(";")[0].strip().lower()
                        if mime in _ALLOWED_AVATAR_MIMES:
                            avatar_mem_cache[key] = (img_resp.content, mime)
                            while len(avatar_mem_cache) > _MEM_CACHE_MAX:
                                avatar_mem_cache.popitem(last=False)
                            return Response(
                                content=img_resp.content,
                                media_type=mime,
                                headers={
                                    "Cache-Control": "public, max-age=86400",
                                    "Content-Security-Policy": "default-src 'none'; sandbox",
                                    "X-Content-Type-Options": "nosniff",
                                },
                            )
        except Exception:
            pass
        finally:
            if own_client:
                await client.aclose()

        return FileResponse(STATIC_DIR / "strata-icon.svg", media_type="image/svg+xml")

    @app.get("/api/models/catalog")
    async def api_models_catalog() -> dict[str, Any]:
        stats = get_cache_stats(cache_dir=cache_dir)
        cached_by_name = {m["name"].lower(): m for m in stats.get("models", [])}
        active_name = (
            edge_holder["model"].manifest.name
            if edge_holder["model"] is not None
            else (model_status.get("model_name") if model_status.get("status") == "loading" else None)
        )
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in ON_DEMAND_MODEL_CATALOG:
            key = entry["repo"].lower()
            seen.add(key)
            c = cached_by_name.get(key)
            items.append(
                {
                    **entry,
                    "cached": bool(c and c.get("bytes", 0) > 1024 * 1024),
                    "cached_human": c["human"] if c else None,
                    "active": bool(active_name and active_name.lower() == key),
                }
            )
        # Also list any extra models already cached on disk (with full specs from local config.json)
        for m in stats.get("models", []):
            key = m["name"].lower()
            if key in seen or m.get("bytes", 0) <= 1024 * 1024:
                continue
            local_specs = _read_local_cached_model_specs(Path(m["path"]), m["name"], int(m.get("bytes") or 0))
            items.append(
                {
                    "repo": m["name"],
                    "title": m["name"].split("/")[-1],
                    **local_specs,
                    "tags": ["Local Cache", local_specs.get("format") or "safetensors"],
                    "desc_en": "Downloaded locally in Strata cache.",
                    "desc_ru": "Модель уже скачана в локальный кэш Strata.",
                    "cached": True,
                    "cached_human": m["human"],
                    "active": bool(active_name and active_name.lower() == key),
                }
            )
        return {"models": items, "loading": dict(model_status)}

    hf_config_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()

    async def _enrich_card_from_hf_config(client: httpx.AsyncClient, card: dict[str, Any]) -> None:
        repo = card.get("repo") or ""
        if not repo or card.get("gated"):
            return
        needs = (
            not card.get("layers")
            or not card.get("context_len")
            or card.get("vram_hint") in (None, "", "—")
            or card.get("params") in (None, "", "LLM")
        )
        if not needs:
            return
        key = repo.lower()
        if key in hf_config_cache:
            hf_config_cache.move_to_end(key)
            _apply_raw_config_to_card(card, hf_config_cache[key])
            return
        try:
            cfg_r = await client.get(
                f"https://huggingface.co/{repo}/raw/main/config.json",
                headers={"User-Agent": f"Strata-Desktop/{APP_VERSION}"},
                timeout=2.8,
            )
            if cfg_r.status_code == 200:
                raw_cfg = cfg_r.json()
                if isinstance(raw_cfg, dict):
                    hf_config_cache[key] = raw_cfg
                    while len(hf_config_cache) > _MEM_CACHE_MAX:
                        hf_config_cache.popitem(last=False)
                    _apply_raw_config_to_card(card, raw_cfg)
        except Exception:
            pass

    def _build_hf_model_card(item: dict[str, Any], cached_by_name: dict[str, Any]) -> dict[str, Any] | None:
        repo_id = str(item.get("id") or item.get("modelId") or "").strip()
        if not repo_id or item.get("private"):
            return None
        c = cached_by_name.get(repo_id.lower())
        specs = _extract_hf_model_specs(item, repo_id)
        keep_tags = {
            "safetensors",
            "gguf",
            "conversational",
            "text-generation",
            "image-text-to-text",
            "text-to-image",
            "qwen2",
            "qwen3",
            "llama",
            "mistral",
            "gemma",
            "gemma2",
            "gemma3",
            "deepseek",
            "phi",
            "code",
            "vision",
        }
        tags = [t for t in (item.get("tags") or []) if str(t).lower() in keep_tags][:4]
        pt = specs.get("pipeline_tag")
        if pt and pt not in tags and len(tags) < 4:
            tags.append(pt)
        dl = int(item.get("downloads") or 0)
        lk = int(item.get("likes") or 0)
        return {
            "repo": repo_id,
            "title": repo_id.split("/")[-1],
            **specs,
            "tags": tags or [specs.get("format") or "model"],
            "desc_en": f"HuggingFace Hub · {dl:,} downloads · {lk:,} likes",
            "desc_ru": f"HuggingFace Hub · {dl:,} скачиваний · {lk:,} лайков",
            "downloads": dl,
            "likes": lk,
            "gated": bool(item.get("gated")),
            "cached": bool(c and c.get("bytes", 0) > 1024 * 1024),
            "cached_human": c["human"] if c else None,
        }

    @app.get("/api/models/inspect")
    async def api_models_inspect(source: str = Query(...)) -> dict[str, Any]:
        """Inspect a specific HuggingFace model by full URL or owner/repo for the Launch modal."""
        repo = _parse_hf_repo_input(source)
        if not repo:
            raise HTTPException(
                status_code=422,
                detail="Enter a HuggingFace URL (https://huggingface.co/owner/repo) or model ID (owner/repo).",
            )
        stats = get_cache_stats(cache_dir=cache_dir)
        cached_by_name = {m["name"].lower(): m for m in stats.get("models", [])}

        # Check curated catalog first as fallback metadata
        curated_hit = next((m for m in ON_DEMAND_MODEL_CATALOG if m["repo"].lower() == repo.lower()), None)

        own_client = github_http_client_override is None
        client = github_http_client_override or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
        try:
            resp = await client.get(
                f"https://huggingface.co/api/models/{repo}",
                params=[
                    ("expand[]", "safetensors"),
                    ("expand[]", "gguf"),
                    ("expand[]", "config"),
                    ("expand[]", "downloads"),
                    ("expand[]", "likes"),
                    ("expand[]", "tags"),
                    ("expand[]", "gated"),
                    ("expand[]", "pipeline_tag"),
                ],
                headers={"User-Agent": f"Strata-Desktop/{APP_VERSION}"},
            )
            if resp.status_code == 200:
                card = _build_hf_model_card(resp.json(), cached_by_name)
                if card is not None:
                    await _enrich_card_from_hf_config(client, card)
                    return {"model": card}
            if curated_hit is not None:
                c = cached_by_name.get(repo.lower())
                return {
                    "model": {
                        **curated_hit,
                        "cached": bool(c and c.get("bytes", 0) > 1024 * 1024),
                        "cached_human": c["human"] if c else None,
                    }
                }
            raise HTTPException(status_code=404, detail=f"Model not found on HuggingFace: {repo}")
        except HTTPException:
            raise
        except Exception as exc:
            if curated_hit is not None:
                return {"model": curated_hit}
            raise HTTPException(status_code=502, detail=f"HuggingFace inspect failed: {exc}") from exc
        finally:
            if own_client:
                await client.aclose()

    @app.get("/api/models/search")
    async def api_models_search(q: str = Query(default=""), limit: int = Query(default=28, ge=4, le=50)) -> dict[str, Any]:
        """Search local catalog + HuggingFace Hub broadly (URL, exact owner/repo, popularity + relevance)."""
        raw_query = q.strip()
        parsed_repo = _parse_hf_repo_input(raw_query)
        search_term = parsed_repo or raw_query
        q_low = search_term.lower()

        stats = get_cache_stats(cache_dir=cache_dir)
        cached_by_name = {m["name"].lower(): m for m in stats.get("models", [])}

        # Filter curated catalog first
        local_matches = [
            {
                **entry,
                "cached": bool(cached_by_name.get(entry["repo"].lower(), {}).get("bytes", 0) > 1024 * 1024),
                "cached_human": cached_by_name.get(entry["repo"].lower(), {}).get("human"),
                "downloads": None,
                "likes": None,
            }
            for entry in ON_DEMAND_MODEL_CATALOG
            if not q_low
            or q_low in entry["repo"].lower()
            or q_low in entry["title"].lower()
            or q_low in entry["desc_en"].lower()
            or q_low in entry["desc_ru"].lower()
            or any(q_low in tg.lower() for tg in entry["tags"])
        ]

        hf_matches: list[dict[str, Any]] = []
        hf_error: str | None = None
        if search_term:
            own_client = github_http_client_override is None
            client = github_http_client_override or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
            expand_params = [
                ("expand[]", "safetensors"),
                ("expand[]", "gguf"),
                ("expand[]", "config"),
                ("expand[]", "downloads"),
                ("expand[]", "likes"),
                ("expand[]", "tags"),
                ("expand[]", "gated"),
                ("expand[]", "pipeline_tag"),
            ]
            seen = {m["repo"].lower() for m in local_matches}
            try:
                # 1. Exact repo lookup if user pasted URL or owner/repo
                if parsed_repo:
                    try:
                        exact_resp = await client.get(
                            f"https://huggingface.co/api/models/{parsed_repo}",
                            params=expand_params,
                            headers={"User-Agent": "Strata-Desktop/1.0"},
                        )
                        if exact_resp.status_code == 200:
                            card = _build_hf_model_card(exact_resp.json(), cached_by_name)
                            if card is not None:
                                seen.add(card["repo"].lower())
                                hf_matches.append(card)
                    except Exception:
                        pass

                # 2. Broad search without restrictive pipeline_tag/safetensors filters (finds ALL models: VL, Gemma3/4, Qwen3, FLUX, etc.)
                search_queries = [
                    [("search", search_term), ("sort", "downloads"), ("direction", "-1"), ("limit", str(limit)), *expand_params],
                    [("search", search_term), ("limit", str(min(20, limit))), *expand_params],
                ]
                any_ok = False
                last_status: int | None = None
                for params in search_queries:
                    resp = await client.get(
                        "https://huggingface.co/api/models",
                        params=params,
                        headers={"User-Agent": "Strata-Desktop/1.0"},
                    )
                    if resp.status_code == 200:
                        any_ok = True
                        for item in resp.json():
                            card = _build_hf_model_card(item, cached_by_name)
                            if card is None or card["repo"].lower() in seen:
                                continue
                            seen.add(card["repo"].lower())
                            hf_matches.append(card)
                            if len(hf_matches) >= limit:
                                break
                    else:
                        last_status = resp.status_code
                    if len(hf_matches) >= limit:
                        break

                if not any_ok and not hf_matches and last_status is not None:
                    hf_error = f"HuggingFace Hub returned HTTP {last_status}"

                # 3. Enrich cards missing layers/context/VRAM from raw config.json concurrently (cached in-memory)
                to_enrich = [
                    c
                    for c in hf_matches[:15]
                    if not c.get("gated")
                    and (
                        not c.get("layers")
                        or not c.get("context_len")
                        or c.get("vram_hint") in (None, "", "—")
                        or c.get("params") in (None, "", "LLM")
                    )
                ]
                if to_enrich:
                    sem = asyncio.Semaphore(6)

                    async def _bounded_enrich(card_item: dict[str, Any]) -> None:
                        async with sem:
                            await _enrich_card_from_hf_config(client, card_item)

                    await asyncio.gather(*(_bounded_enrich(c) for c in to_enrich), return_exceptions=True)
            except Exception as exc:
                if not hf_matches:
                    hf_error = f"HuggingFace search unavailable: {exc}"
            finally:
                if own_client:
                    await client.aclose()

        return {
            "query": search_term,
            "parsed_repo": parsed_repo,
            "curated": local_matches,
            "huggingface": hf_matches[:limit],
            "error": hf_error,
        }

    @app.post("/api/models/load")
    async def api_models_load(req: ModelLoadRequest) -> dict[str, Any]:
        if on_load_model is None:
            raise HTTPException(status_code=400, detail="On-demand model loading requires local InProcessCluster")
        clean_repo = _parse_hf_repo_input(req.model_name) or req.model_name.strip()
        if "/" not in clean_repo:
            raise HTTPException(
                status_code=422,
                detail="Enter a HuggingFace URL (https://huggingface.co/owner/repo) or repo ID like 'Qwen/Qwen2.5-0.5B-Instruct'.",
            )
        try:
            st = await on_load_model(clean_repo, req.dtype)
            return {"status": "started", "loading": st}
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/models/unload")
    async def api_models_unload(req: ModelUnloadRequest) -> dict[str, Any]:
        """Remove a model from active work (unload from memory/seeds and remove from tracker lobby)."""
        model_id = (req.model_id or "").strip() or None
        model_name = (req.model_name or "").strip() or None
        result: dict[str, Any] = {"status": "unloaded", "unloaded_active": False, "removed_model_ids": []}

        if on_unload_model is not None:
            result = await on_unload_model(model_id, model_name)
        else:
            cur_model = edge_holder["model"]
            cur_name = cur_model.manifest.name if cur_model is not None else (model_status.get("model_name") or "")
            cur_id = cur_model.manifest.model_id if cur_model is not None else ""
            matches_active = (
                (not model_id and not model_name)
                or (bool(model_id) and cur_id == model_id)
                or (bool(model_name) and bool(cur_name) and cur_name.lower() == model_name.lower())
            )
            if matches_active:
                _clear_edge_model()
                model_status.update(status="idle", model_name=None, progress=0, message="", error=None)
                result["unloaded_active"] = True

        # Also remove from active tracker lobby if model_id is provided (works for remote/standalone trackers too)
        if model_id:
            srv = _active_server()
            if srv.get("transport") != "dht+stun":
                try:
                    client = _get_http()
                    r = await client.delete(
                        f"{srv['tracker_url']}/manifests/{quote(model_id, safe='')}",
                        headers=_tracker_admin_headers(),
                        timeout=4.0,
                    )
                    if r.status_code == 200 and r.json().get("removed"):
                        if model_id not in result.get("removed_model_ids", []):
                            result.setdefault("removed_model_ids", []).append(model_id)
                except Exception:
                    pass

        if req.delete_weights and model_name:
            result["cache"] = clear_model_cache(cache_dir=cache_dir, model_name=model_name)

        result["loading"] = dict(model_status)
        return result

    @app.post("/api/workflows/run")
    async def api_workflows_run(req: WorkflowRunRequest) -> StreamingResponse:
        sc = client_holder["client"]
        safe_ws_root: str | None = None
        if req.workspace_root:
            safe_ws_root = str(_authorize_workspace_root(req.workspace_root))
        allow_write = workspace_state["permission_mode"] != "readonly"

        async def _stream():
            try:
                async for ev in execute_workflow_stream(
                    nodes=req.nodes,
                    edges=req.edges,
                    swarm_client=sc,
                    workspace_root=safe_ws_root,
                    skills_dir=skills_dir,
                    cache_dir=cache_dir,
                    allow_write=allow_write,
                ):
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            except Exception as exc:
                yield f"data: {json.dumps({'event': 'workflow_error', 'message': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(_stream(), media_type="text/event-stream")

    @app.post("/api/lobby/announce")
    async def api_lobby_announce(req: LobbyAnnounceUIRequest) -> dict[str, Any]:
        srv = _active_server()
        client = _get_http()
        digest = hashlib.sha256(f"{req.name}:{req.architecture}:{req.num_layers}".encode("utf-8")).hexdigest()
        manifest = ModelManifest(
            model_id=f"aimodel:{digest[:16]}",
            name=req.name.strip(),
            architecture=req.architecture.strip(),
            num_layers=max(1, req.num_layers),
            hidden_size=max(64, req.hidden_size),
            vocab_size=max(256, req.vocab_size),
            edge_sha256=digest,
            blocks=[
                LayerBlock(index=i, sha256=hashlib.sha256(f"{digest}:{i}".encode()).hexdigest(), size_bytes=0)
                for i in range(max(1, req.num_layers))
            ],
        )
        r = await client.post(
            f"{srv['tracker_url']}/lobby/announce",
            json={"manifest": manifest.model_dump(), "host_label": req.host_label},
            headers=_active_headers(),
        )
        r.raise_for_status()
        return r.json()

    @app.post("/api/lobby/recommend")
    async def api_lobby_recommend(req: LobbyRecommendUIRequest) -> dict[str, Any]:
        srv = _active_server()
        client = _get_http()
        r = await client.post(
            f"{srv['tracker_url']}/recommend_slice",
            json={"model_id": req.model_id, "slice_size": req.slice_size},
            headers=_active_headers(),
        )
        r.raise_for_status()
        data = r.json()
        secret_prefix = "STRATA_SWARM_SECRET=<your-room-secret> " if srv.get("secret") else ""
        model_name = hf_model
        try:
            st_r = await client.get(f"{srv['tracker_url']}/status", headers=_active_headers())
            if st_r.status_code == 200:
                for m in st_r.json().get("models", []):
                    if m.get("manifest", {}).get("model_id") == req.model_id:
                        model_name = m["manifest"]["name"]
                        break
        except Exception:
            pass
        data["join_command"] = (
            f"{secret_prefix}python -m swarm_lm.seed_node --mode real --hf-model {model_name} "
            f"--tracker {srv['tracker_url']} --layers {data['layer_start']}:{data['layer_end']}"
        )
        return data

    # ------------------------------------------------------------------
    # GitHub Skills Library API
    # ------------------------------------------------------------------

    @app.get("/api/skills/installed")
    async def api_skills_installed() -> dict[str, Any]:
        items = list_installed_skills(skills_dir=skills_dir)
        return {"skills": items, "skills_dir": str(Path(skills_dir) if skills_dir else (Path.home() / ".strata" / "skills"))}

    @app.get("/api/skills/search")
    async def api_skills_search(q: str = Query(default="")) -> dict[str, Any]:
        return await search_github_skills(query=q, http_client=github_http_client_override)

    @app.post("/api/skills/inspect_github")
    async def api_skills_inspect_github(req: SkillInspectRequest) -> dict[str, Any]:
        try:
            return await inspect_github_source(req.source, http_client=github_http_client_override)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            raise HTTPException(status_code=exc.response.status_code, detail=f"GitHub returned {exc.response.status_code}") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"GitHub fetch failed: {exc}") from exc

    @app.post("/api/skills/install")
    async def api_skills_install(req: SkillInstallRequest) -> dict[str, Any]:
        try:
            skill = await install_github_skill(
                source_repo=req.source_repo,
                source_path=req.source_path,
                branch=req.branch,
                raw_url=req.raw_url,
                stars=req.stars,
                skills_dir=skills_dir,
                http_client=github_http_client_override,
            )
            return {"skill": skill}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Skill installation failed: {exc}") from exc

    @app.post("/api/skills/create")
    async def api_skills_create(req: SkillCreateRequest) -> dict[str, Any]:
        try:
            skill = create_local_skill(
                name=req.name,
                description=req.description,
                content=req.content,
                tags=req.tags,
                skills_dir=skills_dir,
            )
            return {"skill": skill}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/skills/{skill_id}/toggle")
    async def api_skills_toggle(skill_id: str, req: SkillToggleRequest) -> dict[str, Any]:
        try:
            skill = toggle_installed_skill(skill_id, enabled=req.enabled, skills_dir=skills_dir)
            return {"skill": skill}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/skills/{skill_id}/update")
    async def api_skills_update(skill_id: str) -> dict[str, Any]:
        try:
            skill = await update_installed_skill(
                skill_id,
                skills_dir=skills_dir,
                http_client=github_http_client_override,
            )
            return {"skill": skill}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.delete("/api/skills/{skill_id}")
    async def api_skills_delete(skill_id: str) -> dict[str, Any]:
        ok = delete_installed_skill(skill_id, skills_dir=skills_dir)
        if not ok:
            raise HTTPException(status_code=404, detail="Skill not found")
        return {"deleted": True, "id": skill_id}

    # ------------------------------------------------------------------
    # Local Workspace IDE API (Project folders, file explorer, code viewer)
    # ------------------------------------------------------------------

    @app.get("/api/workspace/permissions")
    async def api_workspace_permissions_get() -> dict[str, str]:
        return {"mode": workspace_state["permission_mode"]}

    @app.post("/api/workspace/permissions")
    async def api_workspace_permissions_set(req: WorkspacePermissionsRequest) -> dict[str, str]:
        mode = str(req.mode or "").strip().lower()
        if mode not in ("auto", "review", "readonly"):
            raise HTTPException(status_code=422, detail="Invalid permission mode (expected auto, review, or readonly)")
        workspace_state["permission_mode"] = mode
        return {"mode": mode}

    @app.post("/api/workspace/validate")
    async def api_workspace_validate(req: WorkspacePathRequest) -> dict[str, Any]:
        if _is_blocked_system_path(req.path):
            raise HTTPException(status_code=403, detail="Access to system or network path is blocked")
        p = Path(req.path).expanduser().resolve()
        if not p.exists():
            if req.create_if_missing:
                if workspace_state["permission_mode"] == "readonly":
                    raise HTTPException(status_code=403, detail="Workspace is in read-only mode")
                p.mkdir(parents=True, exist_ok=True)
            else:
                raise HTTPException(status_code=404, detail="Folder does not exist")
        if not p.is_dir():
            raise HTTPException(status_code=422, detail="Path is not a directory")
        allowed_workspace_roots.add(p)
        return {"path": str(p), "name": p.name or str(p)}

    @app.post("/api/workspace/open_folder")
    async def api_workspace_open_folder(req: WorkspacePathRequest) -> dict[str, Any]:
        p = _authorize_workspace_root(req.path)
        if not p.exists() or not p.is_dir():
            raise HTTPException(status_code=404, detail="Folder not found")
        try:
            if sys.platform == "win32":
                os.startfile(str(p))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Could not open folder") from exc
        return {"opened": True, "path": str(p)}

    @app.get("/api/workspace/tree")
    async def api_workspace_tree(path: str = Query(...)) -> dict[str, Any]:
        root = _authorize_workspace_root(path)
        if not root.exists() or not root.is_dir():
            raise HTTPException(status_code=404, detail="Workspace directory not found")
        return {"root": str(root), "entries": _scan_workspace_tree(root)}

    # Apply saved (or auto-computed) hardware resource limits at startup
    try:
        apply_resource_limits(load_resource_limits())
    except Exception:
        pass

    @app.get("/api/system/hardware")
    async def api_system_hardware(refresh: bool = Query(default=False)) -> dict[str, Any]:
        return get_hardware_snapshot(include_limits=True, force_refresh=refresh)

    @app.post("/api/system/resources")
    async def api_system_resources(req: ResourceLimitsRequest) -> dict[str, Any]:
        return save_resource_limits(req.model_dump(exclude_none=True))

    _IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico", ".bmp", ".avif"}
    _EXT_LANG_MAP = {
        ".py": "python",
        ".js": "javascript",
        ".mjs": "javascript",
        ".cjs": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".jsx": "javascript",
        ".html": "html",
        ".htm": "html",
        ".css": "css",
        ".scss": "css",
        ".json": "json",
        ".md": "markdown",
        ".mdx": "markdown",
        ".cs": "csharp",
        ".c": "c",
        ".h": "c",
        ".cpp": "cpp",
        ".hpp": "cpp",
        ".rs": "rust",
        ".go": "go",
        ".java": "java",
        ".sh": "bash",
        ".bash": "bash",
        ".ps1": "powershell",
        ".yml": "yaml",
        ".yaml": "yaml",
        ".toml": "toml",
        ".sql": "sql",
        ".xml": "xml",
        ".csv": "csv",
        ".tsv": "csv",
        ".txt": "text",
        ".ini": "ini",
        ".env": "bash",
        ".iss": "ini",
    }

    def _classify_workspace_file(target: Path) -> tuple[str, str, str]:
        ext = target.suffix.lower()
        mime, _ = mimetypes.guess_type(str(target))
        if ext in _IMAGE_EXTS:
            return "image", ext.lstrip("."), mime or "image/png"
        if ext == ".pdf":
            return "pdf", "pdf", "application/pdf"
        if ext in (".md", ".mdx"):
            return "markdown", "markdown", "text/markdown"
        if ext in (".html", ".htm"):
            return "html", "html", "text/html"
        if ext == ".json":
            return "json", "json", "application/json"
        if ext in (".csv", ".tsv"):
            return "csv", "csv", "text/csv"
        if ext in _EXT_LANG_MAP:
            return "code", _EXT_LANG_MAP[ext], mime or "text/plain"
        return "text", "text", mime or "application/octet-stream"

    @app.get("/api/workspace/raw")
    async def api_workspace_raw(root: str = Query(...), rel: str = Query(...)) -> FileResponse:
        safe_root = _authorize_workspace_root(root)
        target = _safe_resolve_under(safe_root, rel)
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        size = target.stat().st_size
        if size > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds 25 MB raw preview limit")
        mime, _ = mimetypes.guess_type(str(target))
        # Sandbox CSP ensures .html/.svg served from workspace can NEVER execute JS in Strata's origin
        return FileResponse(
            target,
            media_type=mime or "application/octet-stream",
            headers={
                "Content-Security-Policy": "default-src 'none'; img-src 'self' data:; style-src 'none'; script-src 'none'; sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/workspace/file")
    async def api_workspace_file(root: str = Query(...), rel: str = Query(...)) -> dict[str, Any]:
        safe_root = _authorize_workspace_root(root)
        target = _safe_resolve_under(safe_root, rel)
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        size = target.stat().st_size
        kind, lang, mime = _classify_workspace_file(target)
        raw_url = f"/api/workspace/raw?root={quote(str(root), safe='')}&rel={quote(rel, safe='')}"

        if kind in ("image", "pdf"):
            if size > 25 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Media file exceeds 25 MB preview limit")
            text_content = ""
            editable = False
            if target.suffix.lower() == ".svg" and size <= 512 * 1024:
                text_content = target.read_text(encoding="utf-8", errors="replace")
                editable = True
            return {
                "rel": rel,
                "name": target.name,
                "size": size,
                "kind": kind,
                "lang": lang,
                "mime": mime,
                "raw_url": raw_url,
                "editable": editable,
                "content": text_content,
                "lines": text_content.count("\n") + 1 if text_content else 0,
            }

        if size > 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds 1 MB text preview limit")

        try:
            raw_bytes = target.read_bytes()
        except OSError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        # Detect binary blobs (null bytes in non-text files)
        if b"\x00" in raw_bytes[:4096]:
            return {
                "rel": rel,
                "name": target.name,
                "size": size,
                "kind": "binary",
                "lang": "binary",
                "mime": mime,
                "raw_url": raw_url,
                "editable": False,
                "content": "",
                "lines": 0,
            }

        content = raw_bytes.decode("utf-8", errors="replace")
        return {
            "rel": rel,
            "name": target.name,
            "size": size,
            "kind": kind,
            "lang": lang,
            "mime": mime,
            "raw_url": raw_url,
            "editable": True,
            "content": content,
            "lines": content.count("\n") + 1 if content else 0,
        }

    @app.post("/api/workspace/save_file")
    async def api_workspace_save_file(req: WorkspaceSaveFileRequest) -> dict[str, Any]:
        if workspace_state["permission_mode"] == "readonly":
            raise HTTPException(status_code=403, detail="Workspace is in read-only mode — saving files is blocked")
        safe_root = _authorize_workspace_root(req.root)
        target = _safe_resolve_under(safe_root, req.rel)
        if target.suffix.lower() in _EXECUTABLE_SCRIPT_EXTS and not req.confirm_executable:
            raise HTTPException(
                status_code=403,
                detail=f"Writing executable or script file ({target.suffix.lower()}) requires explicit confirmation",
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(req.content, encoding="utf-8")
        return {"saved": True, "rel": req.rel, "bytes": len(req.content.encode("utf-8"))}

    # ------------------------------------------------------------------
    # Distributed Inference & OpenAI-Compatible API
    # ------------------------------------------------------------------

    @app.post("/api/chat")
    async def api_chat(req: ChatRequest) -> StreamingResponse:
        sc = _require_swarm_client()
        msgs = [m.model_dump() for m in req.messages] if req.messages else None
        if req.system_prompt and req.system_prompt.strip():
            sys_msg = {"role": "system", "content": req.system_prompt.strip()}
            if msgs is None:
                msgs = [sys_msg, {"role": "user", "content": req.prompt or ""}]
            elif not msgs or msgs[0].get("role") != "system":
                msgs = [sys_msg, *msgs]

        async def _event_stream():
            try:
                async for ev in sc.generate_stream(
                    prompt=None if msgs is not None else req.prompt,
                    messages=msgs,
                    max_new_tokens=req.max_new_tokens,
                    require_tee=req.require_tee,
                    spot_check_rate=req.spot_check_rate,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    repetition_penalty=req.repetition_penalty,
                    tensor_dtype=req.tensor_dtype,
                    secret_sharing=req.secret_sharing,
                    secret_sharing_mode=req.secret_sharing_mode,
                    edge_layers=max(1, min(8, int(req.edge_layers))),
                    min_shares=max(2, int(req.min_shares)),
                    max_shares=req.max_shares if (req.max_shares is None or req.max_shares >= 2) else None,
                    strict_privacy=bool(req.strict_privacy),
                    relay_privacy=bool(req.relay_privacy),
                    speculative_steps=max(0, min(16, int(req.speculative_steps))),
                ):
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            except Exception as exc:
                yield f"data: {json.dumps({'event': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(_event_stream(), media_type="text/event-stream")

    @app.post("/v1/chat/completions")
    async def openai_chat_completions(req: OpenAIChatRequest) -> Any:
        sc = _require_swarm_client()
        msgs = [m.model_dump() for m in req.messages]
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())
        model_name = sc.edge_model.manifest.name

        if req.stream:
            async def _sse():
                async for ev in sc.generate_stream(
                    messages=msgs,
                    max_new_tokens=req.max_tokens,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    repetition_penalty=req.repetition_penalty,
                ):
                    if ev["event"] == "token" and ev.get("text"):
                        chunk = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_name,
                            "choices": [
                                {"index": 0, "delta": {"content": ev["text"]}, "finish_reason": None}
                            ],
                        }
                        yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
                    elif ev["event"] == "done":
                        end_chunk = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_name,
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        }
                        yield f"data: {json.dumps(end_chunk, ensure_ascii=False)}\n\n"
                        yield "data: [DONE]\n\n"

            return StreamingResponse(_sse(), media_type="text/event-stream")

        full_text = ""
        tokens_generated = 0
        async for ev in sc.generate_stream(
            messages=msgs,
            max_new_tokens=req.max_tokens,
            temperature=req.temperature,
            top_p=req.top_p,
            repetition_penalty=req.repetition_penalty,
        ):
            if ev["event"] == "done":
                full_text = ev["full_text"]
                tokens_generated = ev["tokens_generated"]

        return {
            "id": completion_id,
            "object": "chat.completion",
            "created": created,
            "model": model_name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": full_text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"completion_tokens": tokens_generated},
        }

    # ------------------------------------------------------------------
    # Seed Node Resource Limits, Stop/Resume & Model Cache Controls
    # ------------------------------------------------------------------

    @app.post("/api/seed/config")
    async def api_seed_config(req: SeedConfigRequest) -> dict[str, Any]:
        clean_url = _is_safe_http_url(req.url)
        if not clean_url:
            raise HTTPException(status_code=422, detail="Invalid seed URL")
        clean_url = clean_url.rstrip("/")
        known = await _get_known_seed_urls()
        if clean_url not in known:
            raise HTTPException(status_code=403, detail="Seed URL is not registered on the active tracker")
        params: dict[str, Any] = {}
        if req.power_limit_pct is not None:
            params["power_limit_pct"] = req.power_limit_pct
        client = _get_http()
        r = await client.post(
            f"{clean_url}/admin/config",
            params=params,
            headers=_seed_admin_headers(clean_url),
        )
        r.raise_for_status()
        return r.json()

    @app.get("/api/cache")
    async def api_cache_stats() -> dict[str, Any]:
        return get_cache_stats(cache_dir=cache_dir)

    @app.post("/api/cache/clear")
    async def api_cache_clear(req: CacheClearRequest | None = None) -> dict[str, Any]:
        target_model = req.model_name if req else None
        try:
            return clear_model_cache(cache_dir=cache_dir, model_name=target_model)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/node/stop")
    async def api_node_stop(req: NodeStopRequest) -> dict[str, Any]:
        stopped_urls: list[str] = []
        known = await _get_known_seed_urls()
        client = _get_http()
        for url in req.seed_urls or []:
            clean_url = _is_safe_http_url(url)
            if not clean_url:
                continue
            clean_url = clean_url.rstrip("/")
            if clean_url not in known:
                continue
            try:
                r = await client.post(
                    f"{clean_url}/admin/toggle_offline",
                    params={"offline": True},
                    headers=_seed_admin_headers(clean_url),
                )
                if r.status_code < 400:
                    stopped_urls.append(url)
            except Exception:
                pass

        deleted_weights = False
        freed_bytes = 0
        freed_human = "0 B"
        if req.delete_weights:
            res = clear_model_cache(cache_dir=cache_dir, model_name=req.model_name)
            deleted_weights = True
            freed_bytes = res["freed_bytes"]
            freed_human = res["freed_human"]
            cache = res["cache"]
        else:
            cache = get_cache_stats(cache_dir=cache_dir)

        return {
            "stopped": True,
            "stopped_urls": stopped_urls,
            "deleted_weights": deleted_weights,
            "freed_bytes": freed_bytes,
            "freed_human": freed_human,
            "cache": cache,
        }

    @app.post("/api/node/resume")
    async def api_node_resume(req: NodeResumeRequest) -> dict[str, Any]:
        resumed_urls: list[str] = []
        known = await _get_known_seed_urls()
        client = _get_http()
        for url in req.seed_urls or []:
            clean_url = _is_safe_http_url(url)
            if not clean_url:
                continue
            clean_url = clean_url.rstrip("/")
            if clean_url not in known:
                continue
            try:
                r = await client.post(
                    f"{clean_url}/admin/toggle_offline",
                    params={"offline": False},
                    headers=_seed_admin_headers(clean_url),
                )
                if r.status_code < 400:
                    resumed_urls.append(url)
            except Exception:
                pass
        return {"resumed": True, "resumed_urls": resumed_urls}

    return app


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="Run Strata Desktop UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--tracker", default="http://127.0.0.1:5000")
    parser.add_argument("--mode", choices=["real", "demo"], default="real")
    parser.add_argument("--hf-model", default=DEFAULT_HF_MODEL)
    parser.add_argument("--dtype", choices=["float16", "float32", "int8"], default="float16")
    parser.add_argument("--secret", default=None, help="Swarm secret (prefer STRATA_SWARM_SECRET env var)")
    args = parser.parse_args()

    api_tok = os.environ.get("STRATA_API_TOKEN") or secrets.token_urlsafe(32)
    secret_val = args.secret or os.environ.get("STRATA_SWARM_SECRET")
    uvicorn.run(
        create_ui_app(
            tracker_url=args.tracker,
            mode=args.mode,
            hf_model=args.hf_model,
            tensor_dtype=args.dtype,
            secret=secret_val,
            api_token=api_tok,
            strict_workspace_roots=True,
            enforce_localhost_host=(args.host in ("127.0.0.1", "localhost", "::1")),
        ),
        host=args.host,
        port=args.port,
        log_level="warning",
    )
