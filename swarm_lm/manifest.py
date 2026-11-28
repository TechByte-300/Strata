"""Generation and SHA-256 verification of .aimodel manifests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import torch

from swarm_lm.protocol import LayerBlock, ModelManifest


def hash_state_dict(state_dict: dict[str, torch.Tensor]) -> tuple[str, int]:
    """Compute a deterministic SHA-256 digest and byte size of a module state_dict."""
    h = hashlib.sha256()
    total_bytes = 0
    for key in sorted(state_dict.keys()):
        tensor = state_dict[key].detach().cpu().contiguous()
        raw = tensor.numpy().tobytes()
        h.update(key.encode("utf-8"))
        h.update(raw)
        total_bytes += len(raw)
    return h.hexdigest(), total_bytes


def build_manifest(
    name: str,
    architecture: str,
    hidden_size: int,
    vocab_size: int,
    edge_state: dict[str, torch.Tensor],
    layer_states: list[dict[str, torch.Tensor]],
) -> ModelManifest:
    edge_sha, _ = hash_state_dict(edge_state)
    blocks: list[LayerBlock] = []
    root_hasher = hashlib.sha256()
    root_hasher.update(name.encode("utf-8"))
    root_hasher.update(edge_sha.encode("utf-8"))

    for idx, st in enumerate(layer_states):
        sha, sz = hash_state_dict(st)
        blocks.append(LayerBlock(index=idx, sha256=sha, size_bytes=sz))
        root_hasher.update(sha.encode("utf-8"))

    model_id = f"aimodel:{root_hasher.hexdigest()[:16]}"
    return ModelManifest(
        model_id=model_id,
        name=name,
        architecture=architecture,
        num_layers=len(layer_states),
        hidden_size=hidden_size,
        vocab_size=vocab_size,
        edge_sha256=edge_sha,
        blocks=blocks,
    )


def verify_layer_block(state_dict: dict[str, torch.Tensor], expected_sha256: str) -> bool:
    actual_sha, _ = hash_state_dict(state_dict)
    return actual_sha == expected_sha256


def save_manifest(manifest: ModelManifest, path: str | Path) -> None:
    Path(path).write_text(manifest.model_dump_json(indent=2), encoding="utf-8")


def load_manifest(path: str | Path) -> ModelManifest:
    return ModelManifest.model_validate_json(Path(path).read_text(encoding="utf-8"))
