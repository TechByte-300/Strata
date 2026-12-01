"""Splittable Transformer models (TinyDemoTransformer + lazy-safetensors HuggingFace CausalLM) with LRU/TTL KV-cache."""

from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import math
import os
import re
import shutil
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Generic, Protocol, TypeVar

import torch
import torch.nn as nn
import torch.nn.functional as F

from swarm_lm.manifest import build_manifest
from swarm_lm.protocol import LayerBlock, ModelManifest

T = TypeVar("T")


class SessionCacheManager(Generic[T]):
    """LRU + TTL manager for per-session KV-caches on seed nodes."""

    def __init__(self, max_sessions: int = 32, ttl_seconds: float = 300.0) -> None:
        self.max_sessions = max_sessions
        self.ttl_seconds = ttl_seconds
        self._store: OrderedDict[str, tuple[T, float]] = OrderedDict()

    def prune_expired(self, now: float | None = None) -> int:
        now = now if now is not None else time.time()
        expired = [
            sid for sid, (_val, ts) in self._store.items() if (now - ts) > self.ttl_seconds
        ]
        for sid in expired:
            del self._store[sid]
        return len(expired)

    def get(self, session_id: str, now: float | None = None) -> T | None:
        now = now if now is not None else time.time()
        self.prune_expired(now)
        item = self._store.get(session_id)
        if item is None:
            return None
        val, _ts = item
        self._store.move_to_end(session_id)
        self._store[session_id] = (val, now)
        return val

    def set(self, session_id: str, value: T, now: float | None = None) -> None:
        now = now if now is not None else time.time()
        self.prune_expired(now)
        self._store[session_id] = (value, now)
        self._store.move_to_end(session_id)
        while len(self._store) > self.max_sessions:
            self._store.popitem(last=False)

    def pop(self, session_id: str) -> None:
        self._store.pop(session_id, None)

    def __len__(self) -> int:
        return len(self._store)


class TinyCausalBlock(nn.Module):
    """Single causal Transformer block supporting incremental KV-cache."""

    def __init__(self, hidden_size: int = 128, num_heads: int = 4, ff_mult: int = 4) -> None:
        super().__init__()
        self.hidden_size = hidden_size
        self.num_heads = num_heads
        self.head_dim = hidden_size // num_heads

        self.ln1 = nn.LayerNorm(hidden_size)
        self.qkv = nn.Linear(hidden_size, 3 * hidden_size, bias=False)
        self.o_proj = nn.Linear(hidden_size, hidden_size, bias=False)

        self.ln2 = nn.LayerNorm(hidden_size)
        self.ff = nn.Sequential(
            nn.Linear(hidden_size, hidden_size * ff_mult),
            nn.GELU(),
            nn.Linear(hidden_size * ff_mult, hidden_size),
        )

    def forward(
        self,
        x: torch.Tensor,
        past_kv: tuple[torch.Tensor, torch.Tensor] | None = None,
    ) -> tuple[torch.Tensor, tuple[torch.Tensor, torch.Tensor]]:
        bsz, seq_len, dim = x.shape
        h = self.ln1(x)
        qkv = self.qkv(h)
        q, k, v = qkv.chunk(3, dim=-1)

        q = q.view(bsz, seq_len, self.num_heads, self.head_dim).transpose(1, 2)
        k = k.view(bsz, seq_len, self.num_heads, self.head_dim).transpose(1, 2)
        v = v.view(bsz, seq_len, self.num_heads, self.head_dim).transpose(1, 2)

        if past_kv is not None:
            pk, pv = past_kv
            k = torch.cat([pk, k], dim=2)
            v = torch.cat([pv, v], dim=2)

        new_kv = (k, v)
        total_len = k.size(2)

        scores = torch.matmul(q, k.transpose(-2, -1)) / math.sqrt(self.head_dim)
        if seq_len > 1:
            past_len = total_len - seq_len
            mask = torch.triu(
                torch.ones(seq_len, total_len, device=x.device, dtype=torch.bool),
                diagonal=past_len + 1,
            )
            scores = scores.masked_fill(mask.unsqueeze(0).unsqueeze(0), float("-inf"))

        attn = F.softmax(scores, dim=-1)
        out = torch.matmul(attn, v)
        out = out.transpose(1, 2).contiguous().view(bsz, seq_len, dim)
        x = x + self.o_proj(out)
        x = x + self.ff(self.ln2(x))
        return x, new_kv


class TinyDemoTransformer(nn.Module):
    """Deterministic 6-layer byte-level Transformer for instant local P2P testing."""

    def __init__(
        self,
        vocab_size: int = 256,
        hidden_size: int = 128,
        num_layers: int = 6,
        num_heads: int = 4,
        max_seq_len: int = 512,
        seed: int = 42,
    ) -> None:
        super().__init__()
        self.vocab_size = vocab_size
        self.hidden_size = hidden_size
        self.num_layers = num_layers
        self.max_seq_len = max_seq_len

        gen = torch.Generator().manual_seed(seed)
        self.embed_tokens = nn.Embedding(vocab_size, hidden_size)
        self.pos_embed = nn.Embedding(max_seq_len, hidden_size)
        self.layers = nn.ModuleList(
            [TinyCausalBlock(hidden_size, num_heads) for _ in range(num_layers)]
        )
        self.final_norm = nn.LayerNorm(hidden_size)
        self.lm_head = nn.Linear(hidden_size, vocab_size, bias=False)

        with torch.no_grad():
            for p in self.parameters():
                if p.dim() >= 2:
                    p.copy_(torch.randn(p.shape, generator=gen) * 0.02)
                else:
                    p.zero_()
            for m in self.modules():
                if isinstance(m, nn.LayerNorm):
                    m.weight.fill_(1.0)
                    m.bias.zero_()

        self.eval()

    def build_manifest(self) -> ModelManifest:
        edge_state = {
            **{f"embed.{k}": v for k, v in self.embed_tokens.state_dict().items()},
            **{f"pos.{k}": v for k, v in self.pos_embed.state_dict().items()},
            **{f"norm.{k}": v for k, v in self.final_norm.state_dict().items()},
            **{f"head.{k}": v for k, v in self.lm_head.state_dict().items()},
        }
        layer_states = [layer.state_dict() for layer in self.layers]
        return build_manifest(
            name="TinyDemo-6L-Byte",
            architecture="dense_transformer",
            hidden_size=self.hidden_size,
            vocab_size=self.vocab_size,
            edge_state=edge_state,
            layer_states=layer_states,
        )

    @torch.no_grad()
    def full_forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        seq_len = input_ids.size(1)
        pos = torch.arange(0, seq_len, device=input_ids.device).unsqueeze(0)
        x = self.embed_tokens(input_ids) + self.pos_embed(pos)
        for layer in self.layers:
            x, _ = layer(x, past_kv=None)
        return self.lm_head(self.final_norm(x))


class EdgeModelInterface(Protocol):
    manifest: ModelManifest
    tensor_dtype: str

    def encode(self, text: str) -> list[int]: ...
    def encode_messages(self, messages: list[dict[str, str]]) -> list[int]: ...
    def decode(self, token_ids: list[int]) -> str: ...
    def embed(self, token_ids: list[int], start_pos: int) -> torch.Tensor: ...
    def project_logits(self, hidden: torch.Tensor) -> torch.Tensor: ...


class TinyEdgeModel:
    """Client-local edge layers (tokenization + embeddings + lm_head)."""

    def __init__(self, device: str = "cpu", seed: int = 42, tensor_dtype: str = "float32") -> None:
        self.device = device
        self.tensor_dtype = tensor_dtype
        base = TinyDemoTransformer(seed=seed).to(device)
        self.manifest = base.build_manifest()
        self.embed_tokens = base.embed_tokens
        self.pos_embed = base.pos_embed
        self.final_norm = base.final_norm
        self.lm_head = base.lm_head
        self.max_seq_len = base.max_seq_len

    def encode(self, text: str) -> list[int]:
        raw = text.encode("utf-8")
        return list(raw) if raw else [32]

    def encode_messages(self, messages: list[dict[str, str]]) -> list[int]:
        joined = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
        return self.encode(joined)

    def decode(self, token_ids: list[int]) -> str:
        valid = bytes([t % 256 for t in token_ids])
        return valid.decode("utf-8", errors="replace")

    @torch.no_grad()
    def embed(self, token_ids: list[int], start_pos: int) -> torch.Tensor:
        ids = torch.tensor([token_ids], dtype=torch.long, device=self.device)
        positions = torch.arange(start_pos, start_pos + len(token_ids), device=self.device) % self.max_seq_len
        return self.embed_tokens(ids) + self.pos_embed(positions.unsqueeze(0))

    @torch.no_grad()
    def project_logits(self, hidden: torch.Tensor) -> torch.Tensor:
        return self.lm_head(self.final_norm(hidden.to(self.device, dtype=torch.float32)))


class TinyLayerSlice:
    """Seed-local subset of TinyDemoTransformer layers [start, end) with LRU/TTL KV-cache."""

    def __init__(
        self,
        layer_start: int,
        layer_end: int,
        device: str = "cpu",
        seed: int = 42,
        max_sessions: int = 32,
        ttl_seconds: float = 300.0,
    ) -> None:
        self.device = device
        self.param_dtype = torch.float32
        self.layer_start = layer_start
        self.layer_end = layer_end
        base = TinyDemoTransformer(seed=seed).to(device)
        self.manifest = base.build_manifest()
        self.layers = nn.ModuleList(list(base.layers)[layer_start:layer_end]).to(device)
        self.layers.eval()
        self._kv_cache: SessionCacheManager[list[tuple[torch.Tensor, torch.Tensor] | None]] = (
            SessionCacheManager(max_sessions=max_sessions, ttl_seconds=ttl_seconds)
        )
        self._ring_weight_cache: dict[tuple[int, str], Any] = {}

    def clear_session(self, session_id: str) -> None:
        self._kv_cache.pop(session_id)

    def get_layer_meta(self) -> dict[str, Any]:
        """Return lightweight public layer metadata (norm weights & attention head dims) for client-side Secret Sharing."""
        layers_meta: list[dict[str, Any]] = []
        for idx, blk in enumerate(self.layers):
            layers_meta.append(
                {
                    "global_idx": self.layer_start + idx,
                    "num_heads": int(blk.num_heads),
                    "head_dim": int(blk.head_dim),
                    "ln1_weight": blk.ln1.weight.detach().cpu().float().tolist(),
                    "ln1_bias": blk.ln1.bias.detach().cpu().float().tolist(),
                    "ln1_eps": float(blk.ln1.eps),
                    "ln2_weight": blk.ln2.weight.detach().cpu().float().tolist(),
                    "ln2_bias": blk.ln2.bias.detach().cpu().float().tolist(),
                    "ln2_eps": float(blk.ln2.eps),
                }
            )
        return {
            "arch_type": "tiny",
            "layer_start": self.layer_start,
            "layer_end": self.layer_end,
            "hidden_size": int(self.manifest.hidden_size),
            "fused_projections": True,
            "layers": layers_meta,
        }

    @torch.no_grad()
    def forward_linear(
        self,
        layer_idx: int,
        proj: str,
        hidden: torch.Tensor,
        *,
        include_bias: bool = True,
    ) -> torch.Tensor:
        """Execute a single linear projection on a secret share.

        When `hidden.dtype == torch.int64`, performs exact wrapping modular arithmetic in Z_{2^64}
        using pre-cached device weights (cuBLAS GPU or BLAS CPU, zero per-token weight conversion).
        """
        local_idx = layer_idx - self.layer_start
        if local_idx < 0 or local_idx >= len(self.layers):
            raise ValueError(f"layer_idx {layer_idx} out of range [{self.layer_start}, {self.layer_end})")
        if hidden.ndim != 3 or hidden.size(1) <= 0 or hidden.size(1) > 8192:
            raise ValueError("Activation tensor dimensions exceed allowed bounds")
        blk = self.layers[local_idx]
        mod_map = {
            "qkv": blk.qkv,
            "o_proj": blk.o_proj,
            "ff_up": blk.ff[0],
            "ff_down": blk.ff[2],
        }
        mod = mod_map.get(proj)
        if mod is None:
            raise ValueError(f"Unknown TinyCausalBlock projection: {proj!r}")
        if hidden.dtype == torch.int64:
            from swarm_lm.secret_sharing import prepare_ring_weight, ring_linear_forward

            cache_key = (local_idx, proj)
            cached = self._ring_weight_cache.get(cache_key)
            if cached is None:
                cached = prepare_ring_weight(mod.weight, mod.bias, device=self.device)
                self._ring_weight_cache[cache_key] = cached
            return ring_linear_forward(hidden, cached, include_bias=include_bias)
        x = hidden.to(device=self.device, dtype=torch.float32)
        bias = mod.bias.float() if (include_bias and mod.bias is not None) else None
        return F.linear(x, mod.weight.float(), bias)

    @torch.no_grad()
    def forward(
        self,
        hidden: torch.Tensor,
        session_id: str,
        start_pos: int,
        is_prefill: bool = False,
        sub_layer_start: int | None = None,
        sub_layer_end: int | None = None,
    ) -> torch.Tensor:
        if hidden.ndim != 3 or hidden.size(1) <= 0 or hidden.size(1) > 8192 or start_pos < 0 or start_pos > 32768:
            raise ValueError("Activation tensor dimensions or start_pos exceed allowed bounds")
        lo = 0 if sub_layer_start is None else max(0, int(sub_layer_start) - self.layer_start)
        hi = len(self.layers) if sub_layer_end is None else min(len(self.layers), int(sub_layer_end) - self.layer_start)
        if lo >= hi:
            return hidden.to(device=self.device, dtype=self.param_dtype)
        x = hidden.to(device=self.device, dtype=self.param_dtype)
        past_list = None if is_prefill else self._kv_cache.get(session_id)
        if past_list is None or len(past_list) != len(self.layers):
            past_list = [None] * len(self.layers)
        elif start_pos >= 0:
            # Support speculative-decoding KV rollback when rejected draft tail is overwritten at start_pos
            trimmed: list[tuple[torch.Tensor, torch.Tensor] | None] = []
            for pkv in past_list:
                if pkv is not None and pkv[0].size(2) > start_pos:
                    trimmed.append((pkv[0][:, :, :start_pos, :], pkv[1][:, :, :start_pos, :]))
                else:
                    trimmed.append(pkv)
            past_list = trimmed

        new_list: list[tuple[torch.Tensor, torch.Tensor] | None] = list(past_list)
        for idx in range(lo, hi):
            x, new_kv = self.layers[idx](x, past_kv=past_list[idx])
            new_list[idx] = new_kv

        self._kv_cache.set(session_id, new_list)
        return x


# ---------------------------------------------------------------------------
# Strata Model Cache & Selective Shard Downloader (downloads ONLY needed shards!)
# ---------------------------------------------------------------------------

_OPTIONAL_TOKENIZER_FILES = (
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "vocab.json",
    "merges.txt",
    "tokenizer.model",
    "added_tokens.json",
    "generation_config.json",
)


def _format_bytes(num_bytes: int) -> str:
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TB"


def get_model_cache_dir(cache_dir: str | Path | None = None) -> Path:
    if cache_dir is not None:
        return Path(cache_dir).expanduser().resolve()
    env_dir = os.environ.get("STRATA_CACHE_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (Path.home() / ".cache" / "strata" / "models").resolve()


def _model_slug(model_name: str) -> str:
    raw = str(model_name or "").strip().replace("/", "--").replace("\\", "--")
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "-", raw)
    if not clean or clean in (".", "..") or ".." in clean:
        raise ValueError(f"Invalid model name for cache path: {model_name!r}")
    return clean


def _safe_shard_dest(local_dir: Path, filename: str) -> Path:
    """Validate that a safetensors shard filename cannot traverse outside `local_dir`."""
    fname = str(filename or "").strip()
    if not fname or fname.startswith(("/", "\\")) or ".." in Path(fname).parts:
        raise ValueError(f"Invalid shard filename (path traversal blocked): {filename!r}")
    if not fname.lower().endswith(".safetensors"):
        raise ValueError(f"Blocked non-safetensors weight file: {filename!r}")
    root = local_dir.resolve()
    dest = (root / fname).resolve()
    if root not in dest.parents:
        raise ValueError(f"Shard path escapes model cache directory: {filename!r}")
    return dest


def _extract_expected_sha256_from_headers(headers: Any) -> str | None:
    """Extract 64-hex SHA-256 digest from HuggingFace LFS X-Linked-Etag / ETag header if present."""
    for hname in ("x-linked-etag", "etag"):
        val = str(headers.get(hname) or "").strip().strip('"').strip("'").removeprefix("W/").strip('"')
        if re.fullmatch(r"[0-9a-fA-F]{64}", val):
            return val.lower()
    return None


def _extract_expected_sha256_from_response(resp: Any) -> str | None:
    """Extract authoritative 64-hex SHA-256 from an httpx Response (including redirect history).

    HuggingFace Hub redirects LFS/XetHub downloads (302 -> us.aws.cdn.hf.co / cas-bridge.xethub.hf.co).
    The initial 302 from huggingface.co carries `x-linked-etag` with the true file SHA-256, whereas
    the final XetHub CDN 200 response carries a 64-hex Xet Merkle hash in `etag` (NOT SHA-256).
    Therefore:
      1. Always prefer `x-linked-etag` across the redirect chain and final response.
      2. Only fall back to `etag` when there was NO redirect (direct origin/mock response).
    """
    history = list(getattr(resp, "history", None) or [])
    for hop in (*history, resp):
        hdrs = getattr(hop, "headers", None)
        if not hdrs:
            continue
        val = str(hdrs.get("x-linked-etag") or "").strip().strip('"').strip("'").removeprefix("W/").strip('"')
        if re.fullmatch(r"[0-9a-fA-F]{64}", val):
            return val.lower()
    if not history:
        return _extract_expected_sha256_from_headers(getattr(resp, "headers", {}))
    return None


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _record_verified_shard_hash(local_dir: Path, filename: str, sha256_hex: str) -> None:
    meta_file = local_dir / ".strata_sha256.json"
    data: dict[str, str] = {}
    if meta_file.exists():
        try:
            loaded = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = {str(k): str(v) for k, v in loaded.items()}
        except Exception:
            pass
    data[filename] = sha256_hex
    try:
        meta_file.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    except OSError:
        pass


def select_required_shards(weight_map: dict[str, str], needed_keys: list[str]) -> list[str]:
    """Return sorted unique safetensors shard filenames containing at least one tensor in needed_keys."""
    needed = set(needed_keys)
    out: set[str] = set()
    for tensor_name, shard in weight_map.items():
        if tensor_name in needed:
            s = str(shard or "").strip()
            if not s or s.startswith(("/", "\\")) or ".." in Path(s).parts or not s.lower().endswith(".safetensors"):
                raise ValueError(f"Invalid shard entry in weight_map: {shard!r}")
            out.add(s)
    return sorted(out)


def get_cache_stats(cache_dir: str | Path | None = None) -> dict[str, Any]:
    """Inspect downloaded model shards in Strata's local cache directory."""
    root = get_model_cache_dir(cache_dir)
    models: list[dict[str, Any]] = []
    total_bytes = 0

    if root.exists():
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            mbytes = 0
            file_count = 0
            shard_count = 0
            for f in entry.rglob("*"):
                if f.is_file():
                    file_count += 1
                    try:
                        mbytes += f.stat().st_size
                    except OSError:
                        pass
                    if f.suffix == ".safetensors":
                        shard_count += 1
            total_bytes += mbytes
            models.append(
                {
                    "name": entry.name.replace("--", "/"),
                    "slug": entry.name,
                    "path": str(entry),
                    "bytes": mbytes,
                    "human": _format_bytes(mbytes),
                    "shard_count": shard_count,
                    "file_count": file_count,
                }
            )

    return {
        "cache_dir": str(root),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "total_human": _format_bytes(total_bytes),
        "models": models,
    }


def clear_model_cache(
    cache_dir: str | Path | None = None,
    model_name: str | None = None,
) -> dict[str, Any]:
    """Delete downloaded weights from Strata's cache (all models or a single model)."""
    before = get_cache_stats(cache_dir)
    root = get_model_cache_dir(cache_dir)

    if root.exists():
        if model_name:
            slug = _model_slug(model_name)
            target = (root / slug).resolve()
            if root not in target.parents:
                raise ValueError(f"Refusing to delete path outside cache root: {model_name!r}")
            if target.exists() and target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
        else:
            for entry in list(root.iterdir()):
                if entry.is_dir():
                    shutil.rmtree(entry, ignore_errors=True)
                else:
                    try:
                        entry.unlink(missing_ok=True)
                    except OSError:
                        pass

    after = get_cache_stats(cache_dir)
    freed = max(0, before["total_bytes"] - after["total_bytes"])
    return {
        "cleared": True,
        "freed_bytes": freed,
        "freed_human": _format_bytes(freed),
        "cache": after,
    }


def _download_file_parallel(
    url: str,
    dest: Path,
    workers: int = 8,
    chunk_size: int = 8 * 1024 * 1024,
    headers: dict[str, str] | None = None,
    transport: Any | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """Download a file directly to disk using multi-threaded HTTP Range requests (minimal RAM)."""
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    req_headers = dict(headers or {})

    client_kwargs: dict[str, Any] = {"follow_redirects": True, "timeout": 60.0}
    if transport is not None:
        client_kwargs["transport"] = transport

    t0 = time.monotonic()
    with httpx.Client(**client_kwargs) as client:
        head = client.head(url, headers=req_headers)
        head.raise_for_status()
        total_size = int(head.headers.get("content-length") or 0)
        accepts_ranges = "bytes" in (head.headers.get("accept-ranges") or "").lower()
        expected_sha = _extract_expected_sha256_from_response(head)

        if dest.exists() and total_size > 0 and dest.stat().st_size == total_size:
            if expected_sha:
                actual_cached = _file_sha256(dest)
                if not hmac.compare_digest(actual_cached, expected_sha):
                    if log_cb:
                        log_cb(f"Cached shard {dest.name} failed SHA-256 verification; re-downloading...")
                else:
                    _record_verified_shard_hash(dest.parent, dest.name, actual_cached)
                    if log_cb:
                        log_cb(f"Cache hit (SHA-256 verified): {dest.name} ({_format_bytes(total_size)})")
                    if progress_cb:
                        progress_cb(total_size, total_size, dest.name)
                    return dest
            else:
                if log_cb:
                    log_cb(f"Cache hit: {dest.name} ({_format_bytes(total_size)})")
                if progress_cb:
                    progress_cb(total_size, total_size, dest.name)
                return dest

        if log_cb:
            size_lbl = _format_bytes(total_size) if total_size > 0 else "unknown size"
            mode_lbl = f"{min(workers, max(1, total_size // max(1, chunk_size)))} streams" if (accepts_ranges and total_size >= chunk_size * 2 and workers > 1) else "single stream"
            log_cb(f"Downloading {dest.name} ({size_lbl}, {mode_lbl})...")

        part = dest.with_suffix(dest.suffix + ".part")
        downloaded = 0
        last_report = 0.0
        state_lock = threading.Lock()

        def _report(delta: int) -> None:
            nonlocal downloaded, last_report
            with state_lock:
                downloaded += delta
                now = time.monotonic()
                if progress_cb and (now - last_report >= 0.35 or (total_size > 0 and downloaded >= total_size)):
                    last_report = now
                    progress_cb(downloaded, total_size, dest.name)

        if accepts_ranges and total_size >= chunk_size * 2 and workers > 1:
            with open(part, "wb") as f:
                f.truncate(total_size)

            ranges: list[tuple[int, int]] = []
            offset = 0
            while offset < total_size:
                end = min(offset + chunk_size - 1, total_size - 1)
                ranges.append((offset, end))
                offset = end + 1

            write_lock = threading.Lock()
            with open(part, "r+b") as shared_wf:
                def _fetch_range(byte_range: tuple[int, int]) -> None:
                    start, end = byte_range
                    hdrs = {**req_headers, "Range": f"bytes={start}-{end}"}
                    pos = start
                    with httpx.Client(**client_kwargs) as worker_client:
                        with worker_client.stream("GET", url, headers=hdrs) as resp:
                            resp.raise_for_status()
                            for data in resp.iter_bytes(chunk_size=1024 * 1024):
                                if data:
                                    with write_lock:
                                        shared_wf.seek(pos)
                                        shared_wf.write(data)
                                    pos += len(data)
                                    _report(len(data))

                with ThreadPoolExecutor(max_workers=min(workers, len(ranges))) as pool:
                    list(pool.map(_fetch_range, ranges))
        else:
            with client.stream("GET", url, headers=req_headers) as resp:
                resp.raise_for_status()
                if total_size <= 0:
                    total_size = int(resp.headers.get("content-length") or 0)
                with open(part, "wb") as wf:
                    for data in resp.iter_bytes(chunk_size=1024 * 1024):
                        if data:
                            wf.write(data)
                            _report(len(data))

    actual_sha = _file_sha256(part)
    if expected_sha and not hmac.compare_digest(actual_sha, expected_sha):
        part.unlink(missing_ok=True)
        raise ValueError(
            f"SHA-256 verification failed for {dest.name}: expected {expected_sha[:12]}..., got {actual_sha[:12]}..."
        )
    part.replace(dest)
    _record_verified_shard_hash(dest.parent, dest.name, actual_sha)
    elapsed = max(0.05, time.monotonic() - t0)
    final_sz = total_size or downloaded
    if progress_cb and final_sz > 0:
        progress_cb(final_sz, final_sz, dest.name)
    if log_cb:
        speed_mb = (final_sz / (1024 * 1024)) / elapsed if final_sz > 0 else 0.0
        log_cb(f"Downloaded {dest.name} ({_format_bytes(final_sz)} in {elapsed:.1f}s · {speed_mb:.1f} MB/s · SHA-256 {actual_sha[:10]})")
    return dest


def _download_hf_shard_fast(
    repo_id: str,
    filename: str,
    local_dir: Path,
    workers: int = 8,
    progress_cb: Callable[[int, int, str], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> Path:
    """Download a single HF safetensors shard with path-traversal protection and SHA-256 verification."""
    import huggingface_hub

    dest = _safe_shard_dest(local_dir, filename)
    hf_hub_url = getattr(huggingface_hub, "hf_hub_url", None)
    if hf_hub_url is not None and workers > 1:
        try:
            url = hf_hub_url(repo_id=repo_id, filename=filename)
            token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
            headers = {"Authorization": f"Bearer {token}"} if token else None
            return _download_file_parallel(
                url=url,
                dest=dest,
                workers=workers,
                headers=headers,
                progress_cb=progress_cb,
                log_cb=log_cb,
            )
        except ValueError:
            raise
        except Exception as exc:
            if log_cb:
                log_cb(f"Parallel stream fallback for {filename} ({exc}); switching to hf_hub_download...")

    path = Path(huggingface_hub.hf_hub_download(repo_id=repo_id, filename=filename, local_dir=str(local_dir)))
    if path.exists():
        _record_verified_shard_hash(local_dir, filename, _file_sha256(path))
    if log_cb:
        try:
            sz = path.stat().st_size
            log_cb(f"Fetched {filename} via hf_hub_download ({_format_bytes(sz)})")
        except OSError:
            log_cb(f"Fetched {filename} via hf_hub_download")
    return path


def download_hf_shards(
    model_name: str,
    key_prefixes: list[str],
    include_tokenizer: bool = False,
    cache_dir: str | Path | None = None,
    download_workers: int | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[Path, dict[str, Path] | None]:
    """Download ONLY config + required safetensors shards using multi-threaded HTTP Range downloads."""
    from huggingface_hub import hf_hub_download, snapshot_download

    workers = download_workers or int(os.environ.get("STRATA_DOWNLOAD_WORKERS", "8"))
    local_dir = get_model_cache_dir(cache_dir) / _model_slug(model_name)
    local_dir.mkdir(parents=True, exist_ok=True)

    # 1. Always download config.json
    if log_cb:
        log_cb(f"Fetching config.json for {model_name}...")
    try:
        hf_hub_download(repo_id=model_name, filename="config.json", local_dir=str(local_dir))
    except Exception as exc:
        msg = str(exc)
        if "404" in msg or "Entry Not Found" in msg or "config.json" in msg:
            raise ValueError(
                f"Repository '{model_name}' does not contain config.json (GGUF-only repos are not supported for safetensors P2P layer sharding — pick a safetensors repository)."
            ) from exc
        raise

    # 2. Download tokenizer files only for client edge model
    if include_tokenizer:
        if log_cb:
            log_cb("Fetching tokenizer files...")
        for fname in _OPTIONAL_TOKENIZER_FILES:
            try:
                hf_hub_download(repo_id=model_name, filename=fname, local_dir=str(local_dir))
            except Exception:
                pass

    # 3. Try sharded safetensors index first — fetch ONLY shards containing key_prefixes in parallel!
    try:
        idx_path = Path(
            hf_hub_download(
                repo_id=model_name,
                filename="model.safetensors.index.json",
                local_dir=str(local_dir),
            )
        )
        data = json.loads(idx_path.read_text(encoding="utf-8"))
        weight_map: dict[str, str] = data.get("weight_map", {})
        needed_keys = [k for k in weight_map if any(k.startswith(p) for p in key_prefixes)]
        required_shards = select_required_shards(weight_map, needed_keys)
        if log_cb:
            log_cb(f"Sharded safetensors index found: downloading {len(required_shards)} required shard(s)")
        for shard_name in required_shards:
            _download_hf_shard_fast(
                repo_id=model_name,
                filename=shard_name,
                local_dir=local_dir,
                workers=workers,
                progress_cb=progress_cb,
                log_cb=log_cb,
            )
        resolved = {k: _safe_shard_dest(local_dir, v) for k, v in weight_map.items() if v in required_shards}
        return local_dir, resolved
    except ValueError:
        raise
    except Exception:
        pass

    # 4. Fallback for single-file safetensors models (e.g. SmolLM2-135M)
    try:
        if log_cb:
            log_cb("No shard index — fetching single model.safetensors...")
        single_path = _download_hf_shard_fast(
            repo_id=model_name,
            filename="model.safetensors",
            local_dir=local_dir,
            workers=workers,
            progress_cb=progress_cb,
            log_cb=log_cb,
        )
        from safetensors import safe_open

        with safe_open(str(single_path), framework="pt", device="cpu") as f:
            return local_dir, {k: single_path for k in f.keys()}
    except ValueError:
        raise
    except Exception as exc:
        msg = str(exc)
        if isinstance(exc, FileNotFoundError) or "404" in msg or "Entry Not Found" in msg or "404 Client Error" in msg:
            raise ValueError(
                f"Repository '{model_name}' does not provide safetensors weights. "
                "Executable pickle checkpoints (.bin/.pt) are strictly blocked by Strata security policy."
            ) from exc
        raise RuntimeError(f"Failed to download model.safetensors for '{model_name}': {exc}") from exc


# ---------------------------------------------------------------------------
# Lazy Safetensors HuggingFace Loader (loads ONLY requested layers into RAM!)
# ---------------------------------------------------------------------------

def _resolve_safetensors_map(local_dir: Path) -> dict[str, Path] | None:
    """Return mapping of tensor_name -> safetensors file path, or None if not safetensors."""
    index_file = local_dir / "model.safetensors.index.json"
    if index_file.exists():
        data = json.loads(index_file.read_text(encoding="utf-8"))
        weight_map = data.get("weight_map", {})
        return {k: _safe_shard_dest(local_dir, v) for k, v in weight_map.items()}

    single_file = local_dir / "model.safetensors"
    if single_file.exists():
        from safetensors import safe_open

        with safe_open(str(single_file), framework="pt", device="cpu") as f:
            return {k: single_file for k in f.keys()}

    return None


def _build_lightweight_hf_manifest(model_name: str, config: Any, local_dir: Path) -> ModelManifest:
    """Build deterministic ModelManifest from HF config and verified local safetensors shard SHA-256 digests."""
    num_layers = int(config.num_hidden_layers)
    hidden_size = int(config.hidden_size)
    vocab_size = int(config.vocab_size)
    cfg_digest = hashlib.sha256(f"{model_name}:{config.to_json_string()}".encode("utf-8")).hexdigest()

    # Load verified local shard SHA-256 digests when present so manifest blocks bind to real weight hashes
    shard_hashes: dict[str, str] = {}
    hash_file = local_dir / ".strata_sha256.json"
    if hash_file.exists():
        try:
            loaded = json.loads(hash_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                shard_hashes = {str(k): str(v) for k, v in loaded.items()}
        except Exception:
            shard_hashes = {}
    shard_fingerprint = hashlib.sha256(
        json.dumps(shard_hashes, sort_keys=True).encode("utf-8")
    ).hexdigest() if shard_hashes else ""

    blocks = [
        LayerBlock(
            index=i,
            sha256=hashlib.sha256(f"{cfg_digest}:{shard_fingerprint}:layer:{i}".encode("utf-8")).hexdigest(),
            size_bytes=0,
        )
        for i in range(num_layers)
    ]
    return ModelManifest(
        model_id=f"aimodel:{cfg_digest[:16]}",
        name=model_name,
        architecture=getattr(config, "model_type", "hf_causal_lm"),
        num_layers=num_layers,
        hidden_size=hidden_size,
        vocab_size=vocab_size,
        edge_sha256=hashlib.sha256(f"{cfg_digest}:{shard_fingerprint}:edge".encode("utf-8")).hexdigest(),
        blocks=blocks,
    )


def _load_keys_from_safetensors(
    weight_map: dict[str, Path],
    needed_keys: list[str],
    device: str,
    dtype: torch.dtype,
) -> dict[str, torch.Tensor]:
    from safetensors import safe_open

    by_file: dict[Path, list[str]] = {}
    for k in needed_keys:
        if k in weight_map:
            by_file.setdefault(weight_map[k], []).append(k)

    loaded: dict[str, torch.Tensor] = {}
    for path, keys in by_file.items():
        with safe_open(str(path), framework="pt", device="cpu") as f:
            for k in keys:
                loaded[k] = f.get_tensor(k).to(device=device, dtype=dtype)
    return loaded


class HFEdgeModel:
    """Client-local edge layers for any HuggingFace CausalLM (lazy safetensors load)."""

    def __init__(
        self,
        model_name: str = "Qwen/Qwen2.5-0.5B-Instruct",
        device: str = "cpu",
        tensor_dtype: str = "float16",
        cache_dir: str | Path | None = None,
        progress_cb: Callable[[int, int, str], None] | None = None,
        log_cb: Callable[[str], None] | None = None,
    ) -> None:
        from transformers import AutoConfig, AutoModelForCausalLM, AutoTokenizer

        self.device = device
        self.param_dtype = torch.float16 if device != "cpu" else torch.float32
        self.tensor_dtype = tensor_dtype
        self.model_name = model_name

        edge_prefixes = ["model.embed_tokens.", "model.norm.", "lm_head."]
        local_dir, weight_map = download_hf_shards(
            model_name=model_name,
            key_prefixes=edge_prefixes,
            include_tokenizer=True,
            cache_dir=cache_dir,
            progress_cb=progress_cb,
            log_cb=log_cb,
        )
        config = AutoConfig.from_pretrained(local_dir, trust_remote_code=False)
        self.config = config
        self.tokenizer = AutoTokenizer.from_pretrained(local_dir, trust_remote_code=False)
        self.manifest = _build_lightweight_hf_manifest(model_name, config, local_dir)
        self._eos_token_ids = self._collect_eos_ids(config, self.tokenizer, local_dir)

        if weight_map is None:
            raise ValueError("Refusing to load non-safetensors checkpoint (pickle execution is blocked)")

        with torch.device("meta"):
            skeleton = AutoModelForCausalLM.from_config(config, trust_remote_code=False)

        self.embed_tokens = skeleton.model.embed_tokens
        self.norm = skeleton.model.norm
        self.lm_head = skeleton.lm_head

        edge_keys = [
            k
            for k in weight_map
            if k.startswith("model.embed_tokens.")
            or k.startswith("model.norm.")
            or k.startswith("lm_head.")
        ]
        tensors = _load_keys_from_safetensors(weight_map, edge_keys, device, self.param_dtype)

        embed_sd = {k.removeprefix("model.embed_tokens."): v for k, v in tensors.items() if k.startswith("model.embed_tokens.")}
        norm_sd = {k.removeprefix("model.norm."): v for k, v in tensors.items() if k.startswith("model.norm.")}
        head_sd = {k.removeprefix("lm_head."): v for k, v in tensors.items() if k.startswith("lm_head.")}

        self.embed_tokens.load_state_dict(embed_sd, assign=True)
        self.norm.load_state_dict(norm_sd, assign=True)
        if head_sd:
            self.lm_head.load_state_dict(head_sd, assign=True)
        elif "weight" in embed_sd:
            # Tied embeddings (SmolLM2, Qwen2.5, etc.)
            self.lm_head.load_state_dict({"weight": embed_sd["weight"]}, assign=True)
        del skeleton

        self.embed_tokens.eval()
        self.norm.eval()
        self.lm_head.eval()

    def _extract_ids(self, out: Any) -> list[int]:
        if hasattr(out, "input_ids"):
            out = out.input_ids
        elif isinstance(out, dict) and "input_ids" in out:
            out = out["input_ids"]
        if out and isinstance(out[0], list):
            out = out[0]
        return [int(x) for x in out]

    def encode(self, text: str) -> list[int]:
        return self.encode_messages([{"role": "user", "content": text}])

    def encode_messages(self, messages: list[dict[str, str]]) -> list[int]:
        if getattr(self.tokenizer, "chat_template", None):
            out = self.tokenizer.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
            )
            return self._extract_ids(out)
        joined = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
        return self.tokenizer.encode(joined, add_special_tokens=True)

    @staticmethod
    def _collect_eos_ids(config: Any, tokenizer: Any, local_dir: Path) -> set[int]:
        ids: set[int] = set()

        def _add(val: Any) -> None:
            if isinstance(val, int):
                ids.add(val)
            elif isinstance(val, (list, tuple, set)):
                for item in val:
                    if isinstance(item, int):
                        ids.add(item)

        _add(getattr(tokenizer, "eos_token_id", None))
        _add(getattr(config, "eos_token_id", None))
        gen_cfg = local_dir / "generation_config.json"
        if gen_cfg.exists():
            try:
                _add(json.loads(gen_cfg.read_text(encoding="utf-8")).get("eos_token_id"))
            except Exception:
                pass
        for tok_str in ("<|im_end|>", "<|eot_id|>", "<|endoftext|>", "</s>"):
            try:
                tid = tokenizer.convert_tokens_to_ids(tok_str)
                if isinstance(tid, int) and tid >= 0 and tid != getattr(tokenizer, "unk_token_id", -1):
                    ids.add(tid)
            except Exception:
                pass
        return ids

    @property
    def eos_token_id(self) -> int | None:
        return getattr(self.tokenizer, "eos_token_id", None)

    @property
    def eos_token_ids(self) -> set[int]:
        return set(self._eos_token_ids)

    def decode(self, token_ids: list[int]) -> str:
        return self.tokenizer.decode(token_ids, skip_special_tokens=True)

    @torch.no_grad()
    def embed(self, token_ids: list[int], start_pos: int) -> torch.Tensor:
        ids = torch.tensor([token_ids], dtype=torch.long, device=self.device)
        return self.embed_tokens(ids)

    @torch.no_grad()
    def project_logits(self, hidden: torch.Tensor) -> torch.Tensor:
        return self.lm_head(self.norm(hidden.to(device=self.device, dtype=self.param_dtype)))


class HFLayerSlice:
    """Seed-local subset of HuggingFace CausalLM decoder layers [start, end) with lazy safetensors load & LRU/TTL KV-cache."""

    def __init__(
        self,
        model_name: str,
        layer_start: int,
        layer_end: int,
        device: str = "cpu",
        max_sessions: int = 32,
        ttl_seconds: float = 300.0,
        cache_dir: str | Path | None = None,
        progress_cb: Callable[[int, int, str], None] | None = None,
        log_cb: Callable[[str], None] | None = None,
        weight_quant: str = "none",
    ) -> None:
        from transformers import AutoConfig, AutoModelForCausalLM

        from swarm_lm.quantization import quantize_module_weights

        self.device = device
        self.param_dtype = torch.float16 if device != "cpu" else torch.float32
        self.layer_start = layer_start
        self.layer_end = layer_end
        self.model_name = model_name
        self.weight_quant = str(weight_quant or "none").strip().lower()

        layer_prefixes = [f"model.layers.{i}." for i in range(layer_start, layer_end)]
        local_dir, weight_map = download_hf_shards(
            model_name=model_name,
            key_prefixes=layer_prefixes,
            include_tokenizer=False,
            cache_dir=cache_dir,
            progress_cb=progress_cb,
            log_cb=log_cb,
        )
        config = AutoConfig.from_pretrained(local_dir, trust_remote_code=False)
        self.manifest = _build_lightweight_hf_manifest(model_name, config, local_dir)

        if weight_map is None:
            raise ValueError("Refusing to load non-safetensors checkpoint (pickle execution is blocked)")

        with torch.device("meta"):
            skeleton = AutoModelForCausalLM.from_config(config, trust_remote_code=False)

        rotary_cls = type(skeleton.model.rotary_emb) if hasattr(skeleton.model, "rotary_emb") else None
        if rotary_cls is not None:
            try:
                self.rotary_emb = rotary_cls(config=config, device=device)
            except TypeError:
                self.rotary_emb = rotary_cls(config=config).to(device)
        else:
            self.rotary_emb = None

        selected = nn.ModuleList(list(skeleton.model.layers)[layer_start:layer_end])
        needed_keys: list[str] = []
        for global_idx in range(layer_start, layer_end):
            prefix = f"model.layers.{global_idx}."
            needed_keys.extend([k for k in weight_map if k.startswith(prefix)])

        tensors = _load_keys_from_safetensors(weight_map, needed_keys, device, self.param_dtype)
        for local_idx, global_idx in enumerate(range(layer_start, layer_end)):
            prefix = f"model.layers.{global_idx}."
            layer_sd = {k.removeprefix(prefix): v for k, v in tensors.items() if k.startswith(prefix)}
            selected[local_idx].load_state_dict(layer_sd, assign=True)
            if hasattr(selected[local_idx], "self_attn") and hasattr(selected[local_idx].self_attn, "layer_idx"):
                selected[local_idx].self_attn.layer_idx = local_idx

        self.layers = selected
        del skeleton

        self.quant_stats = quantize_module_weights(self.layers, weight_quant=self.weight_quant)
        self.layers.eval()
        self._caches: SessionCacheManager[Any] = SessionCacheManager(
            max_sessions=max_sessions, ttl_seconds=ttl_seconds
        )
        self._ring_weight_cache: OrderedDict[tuple[int, str], Any] = OrderedDict()
        self._ring_cache_bytes: int = 0
        self._max_ring_cache_bytes: int = (
            1536 * 1024 * 1024 if str(device).startswith("cuda") else 4096 * 1024 * 1024
        )

    def clear_session(self, session_id: str) -> None:
        self._caches.pop(session_id)

    @staticmethod
    def _extract_weight_and_bias(mod: Any) -> tuple[torch.Tensor, torch.Tensor | None]:
        if isinstance(mod, nn.Linear):
            return mod.weight, mod.bias
        if hasattr(mod, "dequantize_weight"):
            return mod.dequantize_weight(), getattr(mod, "bias", None)
        return mod.weight, getattr(mod, "bias", None)

    @staticmethod
    def _cached_ring_nbytes(cached: Any) -> int:
        total = 0
        for attr in ("w_t_i8_packed", "w_int_mm_col", "w_t_f64", "w_t_i32", "bias_i64"):
            t = getattr(cached, attr, None)
            if isinstance(t, torch.Tensor):
                total += t.numel() * t.element_size()
        limbs = getattr(cached, "w_t_limbs_f64", None)
        if limbs:
            for t in limbs:
                total += t.numel() * t.element_size()
        return total

    def _get_or_prepare_ring_weight(
        self,
        local_idx: int,
        proj: str,
        weight_fn: Callable[[], tuple[torch.Tensor, torch.Tensor | None]],
    ) -> Any:
        from swarm_lm.secret_sharing import prepare_ring_weight

        key = (local_idx, proj)
        existing = self._ring_weight_cache.get(key)
        if existing is not None:
            self._ring_weight_cache.move_to_end(key)
            return existing

        w_float, bias_t = weight_fn()
        cached = prepare_ring_weight(w_float, bias_t, device=self.device)
        nbytes = self._cached_ring_nbytes(cached)
        while self._ring_weight_cache and (self._ring_cache_bytes + nbytes) > self._max_ring_cache_bytes:
            _, evicted = self._ring_weight_cache.popitem(last=False)
            self._ring_cache_bytes = max(0, self._ring_cache_bytes - self._cached_ring_nbytes(evicted))
        self._ring_weight_cache[key] = cached
        self._ring_cache_bytes += nbytes
        return cached

    def get_layer_meta(self) -> dict[str, Any]:
        """Return lightweight public RMSNorm weights & attention config for client-side Secret Sharing."""
        layers_meta: list[dict[str, Any]] = []
        for idx, layer in enumerate(self.layers):
            in_norm = getattr(layer, "input_layernorm", None)
            post_norm = getattr(layer, "post_attention_layernorm", None)
            attn = getattr(layer, "self_attn", None)
            mlp = getattr(layer, "mlp", None)
            num_heads = int(getattr(attn, "num_heads", 0) or getattr(getattr(attn, "config", None), "num_attention_heads", 0) or 1)
            num_kv_heads = int(
                getattr(attn, "num_key_value_heads", 0)
                or getattr(getattr(attn, "config", None), "num_key_value_heads", 0)
                or num_heads
            )
            head_dim = int(getattr(attn, "head_dim", 0) or (self.manifest.hidden_size // max(1, num_heads)))
            gate_mod = getattr(mlp, "gate_proj", None) if mlp is not None else None
            inter_dim = int(getattr(gate_mod, "out_features", 0) or 0)
            layers_meta.append(
                {
                    "global_idx": self.layer_start + idx,
                    "num_heads": num_heads,
                    "num_kv_heads": num_kv_heads,
                    "head_dim": head_dim,
                    "q_dim": num_heads * head_dim,
                    "kv_dim": num_kv_heads * head_dim,
                    "intermediate_size": inter_dim,
                    "in_norm_weight": in_norm.weight.detach().cpu().float().tolist() if in_norm is not None else None,
                    "in_norm_eps": float(getattr(in_norm, "variance_epsilon", getattr(in_norm, "eps", 1e-6))) if in_norm is not None else 1e-6,
                    "post_norm_weight": post_norm.weight.detach().cpu().float().tolist() if post_norm is not None else None,
                    "post_norm_eps": float(getattr(post_norm, "variance_epsilon", getattr(post_norm, "eps", 1e-6))) if post_norm is not None else 1e-6,
                }
            )
        rope_theta = 10000.0
        if self.layers:
            cfg = getattr(getattr(self.layers[0], "self_attn", None), "config", None)
            if cfg is not None:
                rope_theta = float(getattr(cfg, "rope_theta", 10000.0) or 10000.0)
        return {
            "arch_type": "hf",
            "layer_start": self.layer_start,
            "layer_end": self.layer_end,
            "hidden_size": int(self.manifest.hidden_size),
            "rope_theta": rope_theta,
            "fused_projections": True,
            "layers": layers_meta,
        }

    @torch.no_grad()
    def forward_linear(
        self,
        layer_idx: int,
        proj: str,
        hidden: torch.Tensor,
        *,
        include_bias: bool = True,
    ) -> torch.Tensor:
        """Execute a single or fused linear projection on a secret share on GPU/CPU with cached ring weights."""
        local_idx = layer_idx - self.layer_start
        if local_idx < 0 or local_idx >= len(self.layers):
            raise ValueError(f"layer_idx {layer_idx} out of range [{self.layer_start}, {self.layer_end})")
        if hidden.ndim != 3 or hidden.size(1) <= 0 or hidden.size(1) > 8192:
            raise ValueError("Activation tensor dimensions exceed allowed bounds")
        layer = self.layers[local_idx]
        attn = getattr(layer, "self_attn", None)
        mlp = getattr(layer, "mlp", None)

        if proj == "qkv_fused":
            if attn is None or not all(hasattr(attn, n) for n in ("q_proj", "k_proj", "v_proj")):
                raise ValueError("Layer does not support qkv_fused")

            def _fuse_qkv() -> tuple[torch.Tensor, torch.Tensor | None]:
                wq, bq = self._extract_weight_and_bias(attn.q_proj)
                wk, bk = self._extract_weight_and_bias(attn.k_proj)
                wv, bv = self._extract_weight_and_bias(attn.v_proj)
                wf = torch.cat([wq.float(), wk.float(), wv.float()], dim=0)
                if bq is not None or bk is not None or bv is not None:
                    zq = bq.float() if bq is not None else torch.zeros(wq.size(0), device=wq.device, dtype=torch.float32)
                    zk = bk.float() if bk is not None else torch.zeros(wk.size(0), device=wk.device, dtype=torch.float32)
                    zv = bv.float() if bv is not None else torch.zeros(wv.size(0), device=wv.device, dtype=torch.float32)
                    return wf, torch.cat([zq, zk, zv], dim=0)
                return wf, None

            if hidden.dtype == torch.int64:
                from swarm_lm.secret_sharing import ring_linear_forward

                cached = self._get_or_prepare_ring_weight(local_idx, "qkv_fused", _fuse_qkv)
                return ring_linear_forward(hidden, cached, include_bias=include_bias)
            wf, bf = _fuse_qkv()
            x = hidden.to(device=self.device, dtype=torch.float32)
            return F.linear(x, wf.to(self.device), bf.to(self.device) if (include_bias and bf is not None) else None)

        if proj == "gate_up_fused":
            if mlp is None or not all(hasattr(mlp, n) for n in ("gate_proj", "up_proj")):
                raise ValueError("Layer does not support gate_up_fused")

            def _fuse_gate_up() -> tuple[torch.Tensor, torch.Tensor | None]:
                wg, bg = self._extract_weight_and_bias(mlp.gate_proj)
                wu, bu = self._extract_weight_and_bias(mlp.up_proj)
                wf = torch.cat([wg.float(), wu.float()], dim=0)
                if bg is not None or bu is not None:
                    zg = bg.float() if bg is not None else torch.zeros(wg.size(0), device=wg.device, dtype=torch.float32)
                    zu = bu.float() if bu is not None else torch.zeros(wu.size(0), device=wu.device, dtype=torch.float32)
                    return wf, torch.cat([zg, zu], dim=0)
                return wf, None

            if hidden.dtype == torch.int64:
                from swarm_lm.secret_sharing import ring_linear_forward

                cached = self._get_or_prepare_ring_weight(local_idx, "gate_up_fused", _fuse_gate_up)
                return ring_linear_forward(hidden, cached, include_bias=include_bias)
            wf, bf = _fuse_gate_up()
            x = hidden.to(device=self.device, dtype=torch.float32)
            return F.linear(x, wf.to(self.device), bf.to(self.device) if (include_bias and bf is not None) else None)

        mod_map: dict[str, Any] = {}
        if attn is not None:
            for name in ("q_proj", "k_proj", "v_proj", "o_proj"):
                if hasattr(attn, name):
                    mod_map[name] = getattr(attn, name)
        if mlp is not None:
            for name in ("gate_proj", "up_proj", "down_proj"):
                if hasattr(mlp, name):
                    mod_map[name] = getattr(mlp, name)
        mod = mod_map.get(proj)
        if mod is None:
            raise ValueError(f"Unknown HFLayerSlice projection: {proj!r}")
        if hidden.dtype == torch.int64:
            from swarm_lm.secret_sharing import ring_linear_forward

            cached = self._get_or_prepare_ring_weight(
                local_idx,
                proj,
                lambda: self._extract_weight_and_bias(mod),
            )
            return ring_linear_forward(hidden, cached, include_bias=include_bias)
        x = hidden.to(device=self.device, dtype=torch.float32)
        if isinstance(mod, nn.Linear):
            bias = mod.bias.float() if (include_bias and mod.bias is not None) else None
            return F.linear(x, mod.weight.float(), bias)
        # QuantizedLinear or custom linear module
        out = mod(x.to(dtype=self.param_dtype)).float()
        if not include_bias and getattr(mod, "bias", None) is not None:
            out = out - mod.bias.float()
        return out

    @torch.no_grad()
    def forward(
        self,
        hidden: torch.Tensor,
        session_id: str,
        start_pos: int,
        is_prefill: bool = False,
        sub_layer_start: int | None = None,
        sub_layer_end: int | None = None,
    ) -> torch.Tensor:
        from transformers.cache_utils import DynamicCache

        if hidden.ndim != 3 or hidden.size(1) <= 0 or hidden.size(1) > 8192 or start_pos < 0 or start_pos > 32768:
            raise ValueError("Activation tensor dimensions or start_pos exceed allowed bounds")
        lo = 0 if sub_layer_start is None else max(0, int(sub_layer_start) - self.layer_start)
        hi = len(self.layers) if sub_layer_end is None else min(len(self.layers), int(sub_layer_end) - self.layer_start)
        if lo >= hi:
            return hidden.to(device=self.device, dtype=self.param_dtype)
        x = hidden.to(device=self.device, dtype=self.param_dtype)
        seq_len = x.size(1)
        cache = None if is_prefill else self._caches.get(session_id)
        if cache is None:
            cache = DynamicCache()
            self._caches.set(session_id, cache)
        elif hasattr(cache, "get_seq_length"):
            cur_kv_len = int(cache.get_seq_length())
            if cur_kv_len > start_pos and hasattr(cache, "crop"):
                to_remove = cur_kv_len - start_pos
                try:
                    cache.crop(-to_remove)
                except (ValueError, TypeError):
                    cache.crop(start_pos)

        position_ids = torch.arange(start_pos, start_pos + seq_len, device=self.device).unsqueeze(0)
        position_embeddings = self.rotary_emb(x, position_ids) if self.rotary_emb is not None else None

        # Explicit 4D causal mask during multi-token prefill/speculative passes guarantees strict
        # autoregressive attention across all transformers versions and attention backends (eager / sdpa).
        causal_mask: torch.Tensor | None = None
        if seq_len > 1:
            past_kv_len = int(cache.get_seq_length()) if hasattr(cache, "get_seq_length") else start_pos
            total_kv_len = past_kv_len + seq_len
            neg_inf = torch.finfo(self.param_dtype).min
            mask = torch.full((seq_len, total_kv_len), neg_inf, device=self.device, dtype=self.param_dtype)
            mask = torch.triu(mask, diagonal=past_kv_len + 1)
            causal_mask = mask.unsqueeze(0).unsqueeze(0)

        for layer in self.layers[lo:hi]:
            params = inspect.signature(layer.forward).parameters
            kwargs: dict[str, object] = {
                "position_ids": position_ids,
                "use_cache": True,
            }
            if causal_mask is not None and "attention_mask" in params:
                kwargs["attention_mask"] = causal_mask
            if "cache" in params:
                kwargs["cache"] = cache
            elif "past_key_values" in params:
                kwargs["past_key_values"] = cache
            else:
                kwargs["past_key_value"] = cache

            if position_embeddings is not None and "position_embeddings" in params:
                kwargs["position_embeddings"] = position_embeddings
            out = layer(x, **kwargs)
            x = out[0] if isinstance(out, tuple) else out
        return x


class DraftModelInterface(Protocol):
    """Client-local 100% offline draft engine proposing candidate tokens for batched Secret Sharing verification."""

    def draft(self, token_ids: list[int], max_draft_tokens: int) -> list[int]: ...


class PromptLookupDrafter:
    """Zero-memory (0 MB) suffix N-gram prompt-lookup drafter running locally in microseconds."""

    def __init__(self, max_ngram: int = 4, min_ngram: int = 1) -> None:
        self.max_ngram = max(1, int(max_ngram))
        self.min_ngram = max(1, min(int(min_ngram), self.max_ngram))

    def draft(self, token_ids: list[int], max_draft_tokens: int) -> list[int]:
        k = max(0, int(max_draft_tokens))
        n_toks = len(token_ids)
        if k == 0 or n_toks < self.min_ngram + 1:
            return []
        for ng in range(min(self.max_ngram, n_toks - 1), self.min_ngram - 1, -1):
            suffix = token_ids[n_toks - ng :]
            # Search backwards for the most recent matching N-gram in context
            for pos in range(n_toks - ng - 1, -1, -1):
                if token_ids[pos : pos + ng] == suffix:
                    end = min(n_toks, pos + ng + k)
                    cand = list(token_ids[pos + ng : end])
                    # Extend repetitively if pattern reaches current end
                    while len(cand) < k and (pos + ng + len(cand)) >= n_toks:
                        idx = pos + ng + len(cand) - n_toks
                        if idx < len(cand):
                            cand.append(cand[idx])
                        else:
                            break
                    return cand[:k]
        return []


class LocalCausalDraftModel:
    """Wraps a small client-local PyTorch / HuggingFace causal LM (e.g. 0.5B draft or TinyDemoTransformer)
    for 100% private offline speculative token drafting."""

    def __init__(self, model: nn.Module, device: str | None = None) -> None:
        self.model = model
        self.device = device or str(next(model.parameters()).device)
        self.model.eval()

    @torch.no_grad()
    def draft(self, token_ids: list[int], max_draft_tokens: int) -> list[int]:
        k = max(0, int(max_draft_tokens))
        if k == 0 or not token_ids:
            return []
        cur = list(token_ids)
        proposed: list[int] = []
        max_ctx = int(getattr(self.model, "max_seq_len", 2048) or 2048)
        for _ in range(k):
            window = cur[-max_ctx:]
            inp = torch.tensor([window], dtype=torch.long, device=self.device)
            if hasattr(self.model, "full_forward"):
                logits = self.model.full_forward(inp)[0, -1]
            else:
                out = self.model(inp)
                logits = (out.logits if hasattr(out, "logits") else out[0])[0, -1]
            nxt = int(torch.argmax(logits).item())
            proposed.append(nxt)
            cur.append(nxt)
        return proposed
