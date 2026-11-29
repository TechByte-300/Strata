"""Layered onion routing encryption (X25519 + HKDF-SHA256 + AES-256-GCM) and tensor serialization (FP32/FP16/INT8)."""

from __future__ import annotations

import base64
import json
import os
import struct
from dataclasses import dataclass
from typing import Any

import numpy as np
import torch
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


@dataclass
class NodeKeyPair:
    private_key: X25519PrivateKey
    public_key: X25519PublicKey

    @classmethod
    def generate(cls) -> NodeKeyPair:
        priv = X25519PrivateKey.generate()
        return cls(private_key=priv, public_key=priv.public_key())

    @property
    def public_key_b64(self) -> str:
        raw = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.b64encode(raw).decode("ascii")


def _derive_aes_key(shared_secret: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"swarmlm-onion-v1",
    ).derive(shared_secret)


def _encrypt_layer(recipient_pub_b64: str, plaintext_obj: dict[str, Any]) -> str:
    pub_bytes = base64.b64decode(recipient_pub_b64)
    recipient_pub = X25519PublicKey.from_public_bytes(pub_bytes)

    eph_priv = X25519PrivateKey.generate()
    eph_pub_bytes = eph_priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    shared = eph_priv.exchange(recipient_pub)
    aes_key = _derive_aes_key(shared)

    nonce = os.urandom(12)
    plaintext = json.dumps(plaintext_obj, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext, None)

    envelope = {
        "epk": base64.b64encode(eph_pub_bytes).decode("ascii"),
        "n": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ciphertext).decode("ascii"),
    }
    return base64.b64encode(json.dumps(envelope, separators=(",", ":")).encode("utf-8")).decode("ascii")


def peel_onion(private_key: X25519PrivateKey, envelope_b64: str) -> dict[str, Any]:
    """Decrypt a single hop layer using the node's private key."""
    envelope = json.loads(base64.b64decode(envelope_b64).decode("utf-8"))
    eph_pub = X25519PublicKey.from_public_bytes(base64.b64decode(envelope["epk"]))
    nonce = base64.b64decode(envelope["n"])
    ciphertext = base64.b64decode(envelope["ct"])

    shared = private_key.exchange(eph_pub)
    aes_key = _derive_aes_key(shared)
    plaintext = AESGCM(aes_key).decrypt(nonce, ciphertext, None)
    return json.loads(plaintext.decode("utf-8"))


def wrap_onion(hops: list[tuple[str, str]], final_meta: dict[str, Any] | None = None) -> str:
    """Wrap routing instructions in layered onion encryption."""
    if not hops:
        raise ValueError("hops must not be empty")

    inner_envelope: str | None = None
    next_url: str | None = None

    for idx in range(len(hops) - 1, -1, -1):
        url, pub_b64 = hops[idx]
        layer_payload: dict[str, Any] = {
            "next_url": next_url,
            "next_envelope": inner_envelope,
        }
        if idx == len(hops) - 1 and final_meta:
            layer_payload["meta"] = final_meta

        inner_envelope = _encrypt_layer(pub_b64, layer_payload)
        next_url = url

    assert inner_envelope is not None
    return inner_envelope


_FLOAT_DTYPE_MAP = {
    "float16": (torch.float16, np.float16),
    "float32": (torch.float32, np.float32),
}


def serialize_tensor(tensor: torch.Tensor, dtype: str = "float16") -> tuple[str, list[int], str]:
    """Serialize activation tensor to base64 with FP32, FP16, or per-token symmetric INT8 quantization."""
    shape = list(tensor.shape)
    if dtype == "int8":
        arr = tensor.detach().to(device="cpu", dtype=torch.float32).contiguous().numpy()
        if arr.ndim >= 2 and arr.shape[-1] > 0:
            # Per-token (row-wise along last axis) symmetric INT8 prevents outlier tokens from
            # crushing other tokens' activations to zero.
            rows = arr.reshape(-1, arr.shape[-1])
            max_abs = np.max(np.abs(rows), axis=-1, keepdims=True)
            scales = np.where(max_abs > 0.0, max_abs / 127.0, 1.0).astype(np.float32)
            q = np.clip(np.round(rows / scales), -127, 127).astype(np.int8)
            payload = scales.reshape(-1).tobytes() + q.tobytes()
            return base64.b64encode(payload).decode("ascii"), shape, "int8"

        max_abs = float(np.max(np.abs(arr))) if arr.size > 0 else 0.0
        scale = max_abs / 127.0 if max_abs > 0.0 else 1.0
        q = np.clip(np.round(arr / scale), -127, 127).astype(np.int8)
        payload = struct.pack("<f", scale) + q.tobytes()
        return base64.b64encode(payload).decode("ascii"), shape, "int8"

    torch_dtype, np_dtype = _FLOAT_DTYPE_MAP[dtype]
    arr = tensor.detach().to(device="cpu", dtype=torch_dtype).contiguous().numpy().astype(np_dtype)
    return base64.b64encode(arr.tobytes()).decode("ascii"), shape, dtype


def deserialize_tensor(
    b64: str,
    shape: list[int],
    dtype: str = "float16",
    device: str = "cpu",
    target_dtype: torch.dtype | None = None,
) -> torch.Tensor:
    """Deserialize activation tensor from base64 (supports FP32, FP16, and per-token INT8)."""
    raw = base64.b64decode(b64)
    if dtype == "int8":
        num_elems = int(np.prod(shape)) if shape else 0
        out_dtype = target_dtype if target_dtype is not None else torch.float32
        if len(shape) >= 2 and shape[-1] > 0:
            num_rows = num_elems // shape[-1]
            scale_bytes = num_rows * 4
            if len(raw) == scale_bytes + num_elems:
                scales = np.frombuffer(raw[:scale_bytes], dtype=np.float32).reshape(num_rows, 1).copy()
                q = np.frombuffer(raw[scale_bytes:], dtype=np.int8).reshape(num_rows, shape[-1]).copy()
                arr = (q.astype(np.float32) * scales).reshape(shape)
                return torch.from_numpy(arr).to(device=device, dtype=out_dtype)

        # Fallback for legacy single-scale payloads or 1D tensors
        (scale,) = struct.unpack("<f", raw[:4])
        q = np.frombuffer(raw[4:], dtype=np.int8).reshape(shape).copy()
        arr = q.astype(np.float32) * scale
        return torch.from_numpy(arr).to(device=device, dtype=out_dtype)

    torch_dtype, np_dtype = _FLOAT_DTYPE_MAP[dtype]
    arr = np.frombuffer(raw, dtype=np_dtype).reshape(shape).copy()
    out_dtype = target_dtype if target_dtype is not None else torch_dtype
    return torch.from_numpy(arr).to(device=device, dtype=out_dtype)
