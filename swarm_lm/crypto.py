"""Layered onion routing encryption (X25519 + HKDF-SHA256 + AES-256-GCM), Ed25519 node signing, and bounded tensor serialization."""

from __future__ import annotations

import base64
import json
import os
import struct
import time
from dataclasses import dataclass
from typing import Any

import numpy as np
import torch
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAX_TENSOR_DIMS = 4
MAX_TENSOR_ELEMENTS = 16_777_216  # 16M elements (~32 MB FP16 / 64 MB FP32)
MAX_TENSOR_B64_CHARS = 96 * 1024 * 1024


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


@dataclass
class SigningKeyPair:
    """Ed25519 identity keypair used to authenticate tracker registrations, heartbeats, and spot checks."""

    private_key: Ed25519PrivateKey
    public_key: Ed25519PublicKey

    @classmethod
    def generate(cls) -> SigningKeyPair:
        priv = Ed25519PrivateKey.generate()
        return cls(private_key=priv, public_key=priv.public_key())

    @classmethod
    def load_or_create(cls, key_path: str | os.PathLike[str]) -> SigningKeyPair:
        """Load a persistent Ed25519 identity keypair from disk or generate and save a new one."""
        from pathlib import Path

        path = Path(key_path)
        if path.exists():
            try:
                raw = path.read_bytes()
                if len(raw) == 32:
                    priv = Ed25519PrivateKey.from_private_bytes(raw)
                    return cls(private_key=priv, public_key=priv.public_key())
            except Exception:
                pass

        kp = cls.generate()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            raw_priv = kp.private_key.private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption(),
            )
            path.write_bytes(raw_priv)
            if os.name != "nt":
                os.chmod(path, 0o600)
        except Exception:
            pass
        return kp

    @property
    def public_key_b64(self) -> str:
        raw = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.b64encode(raw).decode("ascii")

    def sign_obj(self, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        sig = self.private_key.sign(canonical)
        return base64.b64encode(sig).decode("ascii")


def verify_obj_signature(public_key_b64: str, payload: dict[str, Any], signature_b64: str) -> bool:
    """Verify an Ed25519 signature over a canonical JSON payload."""
    try:
        pub_raw = base64.b64decode(public_key_b64, validate=True)
        sig_raw = base64.b64decode(signature_b64, validate=True)
        pub = Ed25519PublicKey.from_public_bytes(pub_raw)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        pub.verify(sig_raw, canonical)
        return True
    except Exception:
        return False


def _derive_aes_key(shared_secret: bytes, eph_pub_bytes: bytes, recipient_pub_bytes: bytes) -> bytes:
    """Derive AES-256 key via HKDF-SHA256 salted with ephemeral pubkey and domain-bound to both keys."""
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=eph_pub_bytes,
        info=b"swarmlm-onion-v2:" + recipient_pub_bytes,
    ).derive(shared_secret)


def _encrypt_layer(recipient_pub_b64: str, plaintext_obj: dict[str, Any]) -> str:
    pub_bytes = base64.b64decode(recipient_pub_b64, validate=True)
    recipient_pub = X25519PublicKey.from_public_bytes(pub_bytes)

    eph_priv = X25519PrivateKey.generate()
    eph_pub_bytes = eph_priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    shared = eph_priv.exchange(recipient_pub)
    aes_key = _derive_aes_key(shared, eph_pub_bytes, pub_bytes)

    nonce = os.urandom(12)
    aad = eph_pub_bytes + pub_bytes
    plaintext = json.dumps(plaintext_obj, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext, aad)

    envelope = {
        "v": 2,
        "epk": base64.b64encode(eph_pub_bytes).decode("ascii"),
        "n": base64.b64encode(nonce).decode("ascii"),
        "ct": base64.b64encode(ciphertext).decode("ascii"),
    }
    return base64.b64encode(json.dumps(envelope, separators=(",", ":")).encode("utf-8")).decode("ascii")


def peel_onion(private_key: X25519PrivateKey, envelope_b64: str) -> dict[str, Any]:
    """Decrypt a single hop layer using the node's private key (authenticates epk + recipient pubkey via AAD)."""
    envelope = json.loads(base64.b64decode(envelope_b64).decode("utf-8"))
    eph_pub_bytes = base64.b64decode(envelope["epk"], validate=True)
    eph_pub = X25519PublicKey.from_public_bytes(eph_pub_bytes)
    nonce = base64.b64decode(envelope["n"], validate=True)
    ciphertext = base64.b64decode(envelope["ct"], validate=True)

    recipient_pub_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    shared = private_key.exchange(eph_pub)
    aes_key = _derive_aes_key(shared, eph_pub_bytes, recipient_pub_bytes)
    aad = eph_pub_bytes + recipient_pub_bytes
    plaintext = AESGCM(aes_key).decrypt(nonce, ciphertext, aad)
    return json.loads(plaintext.decode("utf-8"))


def wrap_onion(hops: list[tuple[str, str]], final_meta: dict[str, Any] | None = None) -> str:
    """Wrap routing instructions in layered onion encryption."""
    envelope, _ret_keys = wrap_onion_with_keys(hops, final_meta=final_meta)
    return envelope


def wrap_onion_with_keys(
    hops: list[tuple[str, str]],
    final_meta: dict[str, Any] | None = None,
    hop_session_ids: list[str] | None = None,
) -> tuple[str, list[bytes]]:
    """Wrap routing instructions + per-hop return encryption keys & isolated session aliases.

    Returns (outer_envelope_b64, return_keys_in_hop_order).
    Each hop receives:
      - next_url / next_pub / next_envelope (for forward encrypted tensor handoff)
      - ret_key (32-byte AES-256-GCM key to wrap the return tensor back to the client)
      - hop_sid (optional per-hop opaque session alias to prevent cross-hop correlation)
      - ts / jti (anti-replay timestamp and unique token ID)
    """
    if not hops:
        raise ValueError("hops must not be empty")
    if hop_session_ids is not None and len(hop_session_ids) != len(hops):
        raise ValueError("hop_session_ids length must match hops length")

    return_keys = [os.urandom(32) for _ in hops]
    now = time.time()

    inner_envelope: str | None = None
    next_url: str | None = None
    next_pub: str | None = None

    for idx in range(len(hops) - 1, -1, -1):
        url, pub_b64 = hops[idx]
        layer_payload: dict[str, Any] = {
            "next_url": next_url,
            "next_pub": next_pub,
            "next_envelope": inner_envelope,
            "ret_key": base64.b64encode(return_keys[idx]).decode("ascii"),
            "ts": now,
            "jti": os.urandom(12).hex(),
        }
        if hop_session_ids is not None:
            layer_payload["hop_sid"] = hop_session_ids[idx]
        if idx == len(hops) - 1 and final_meta:
            layer_payload["meta"] = final_meta

        inner_envelope = _encrypt_layer(pub_b64, layer_payload)
        next_url = url
        next_pub = pub_b64

    assert inner_envelope is not None
    return inner_envelope, return_keys


def encrypt_tensor_for_hop(
    recipient_pub_b64: str,
    tensor_b64: str,
    shape: list[int],
    dtype: str,
) -> str:
    """Encrypt serialized activation tensor end-to-end for a specific hop's X25519 public key."""
    return _encrypt_layer(
        recipient_pub_b64,
        {"b64": tensor_b64, "shape": shape, "dtype": dtype},
    )


def decrypt_tensor_for_hop(private_key: X25519PrivateKey, encrypted_tensor_b64: str) -> tuple[str, list[int], str]:
    """Decrypt an activation tensor encrypted for this hop's X25519 key."""
    obj = peel_onion(private_key, encrypted_tensor_b64)
    return str(obj["b64"]), list(obj["shape"]), str(obj["dtype"])


def wrap_return_layer(ret_key: bytes, payload_bytes: bytes) -> str:
    """Wrap return activation bytes in one AES-256-GCM onion layer (hiding outputs from upstream hops)."""
    nonce = os.urandom(12)
    ct = AESGCM(ret_key).encrypt(nonce, payload_bytes, b"swarmlm-ret-v2")
    return base64.b64encode(nonce + ct).decode("ascii")


def unwrap_return_layer(ret_key: bytes, wrapped_b64: str) -> bytes:
    """Peel one return AES-256-GCM layer."""
    raw = base64.b64decode(wrapped_b64, validate=True)
    if len(raw) < 12 + 16:
        raise ValueError("Truncated return onion layer")
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(ret_key).decrypt(nonce, ct, b"swarmlm-ret-v2")


def encode_return_tensor_payload(tensor_b64: str, shape: list[int], dtype: str) -> bytes:
    return json.dumps({"b64": tensor_b64, "shape": shape, "dtype": dtype}, separators=(",", ":")).encode("utf-8")


def peel_return_onion(return_keys: list[bytes], wrapped_b64: str) -> tuple[str, list[int], str]:
    """Peel all hop return layers (outermost hop 0 -> innermost final hop) and return (b64, shape, dtype)."""
    cur_b64 = wrapped_b64
    raw_bytes = b""
    for idx, key in enumerate(return_keys):
        raw_bytes = unwrap_return_layer(key, cur_b64)
        if idx < len(return_keys) - 1:
            cur_b64 = raw_bytes.decode("ascii")
    obj = json.loads(raw_bytes.decode("utf-8"))
    return str(obj["b64"]), list(obj["shape"]), str(obj["dtype"])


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

    if dtype == "int64":
        arr = tensor.detach().to(device="cpu", dtype=torch.int64).contiguous().numpy().astype("<i8", copy=False)
        return base64.b64encode(arr.tobytes()).decode("ascii"), shape, "int64"

    if dtype not in _FLOAT_DTYPE_MAP:
        raise ValueError(f"Unsupported tensor dtype: {dtype}")
    torch_dtype, np_dtype = _FLOAT_DTYPE_MAP[dtype]
    arr = tensor.detach().to(device="cpu", dtype=torch_dtype).contiguous().numpy().astype(np_dtype)
    return base64.b64encode(arr.tobytes()).decode("ascii"), shape, dtype


def _validate_tensor_shape(shape: list[int], max_elements: int = MAX_TENSOR_ELEMENTS) -> int:
    if not isinstance(shape, list) or not (1 <= len(shape) <= MAX_TENSOR_DIMS):
        raise ValueError(f"Invalid tensor rank: {len(shape) if isinstance(shape, list) else 'non-list'}")
    total = 1
    for dim in shape:
        if not isinstance(dim, int) or isinstance(dim, bool) or dim <= 0:
            raise ValueError(f"Invalid tensor dimension: {dim}")
        total *= dim
        if total > max_elements:
            raise ValueError(f"Tensor exceeds maximum allowed elements ({max_elements})")
    return total


def deserialize_tensor(
    b64: str,
    shape: list[int],
    dtype: str = "float16",
    device: str = "cpu",
    target_dtype: torch.dtype | None = None,
    max_elements: int = MAX_TENSOR_ELEMENTS,
) -> torch.Tensor:
    """Deserialize activation tensor from base64 with strict shape, dtype, and buffer size validation."""
    if not isinstance(b64, str) or len(b64) > MAX_TENSOR_B64_CHARS:
        raise ValueError("Invalid or oversized base64 tensor payload")
    num_elems = _validate_tensor_shape(shape, max_elements=max_elements)
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 encoding in tensor payload") from exc

    if dtype == "int8":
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
        if len(raw) != 4 + num_elems:
            raise ValueError(f"INT8 buffer size mismatch: got {len(raw)} bytes for shape {shape}")
        (scale,) = struct.unpack("<f", raw[:4])
        q = np.frombuffer(raw[4:], dtype=np.int8).reshape(shape).copy()
        arr = q.astype(np.float32) * scale
        return torch.from_numpy(arr).to(device=device, dtype=out_dtype)

    if dtype == "int64":
        expected_bytes = num_elems * 8
        if len(raw) != expected_bytes:
            raise ValueError(f"INT64 buffer size mismatch: expected {expected_bytes} bytes, got {len(raw)}")
        arr = np.frombuffer(raw, dtype="<i8").reshape(shape).copy()
        out_dtype = target_dtype if target_dtype is not None else torch.int64
        return torch.from_numpy(arr).to(device=device, dtype=out_dtype)

    if dtype not in _FLOAT_DTYPE_MAP:
        raise ValueError(f"Unsupported tensor dtype: {dtype}")
    torch_dtype, np_dtype = _FLOAT_DTYPE_MAP[dtype]
    expected_bytes = num_elems * np.dtype(np_dtype).itemsize
    if len(raw) != expected_bytes:
        raise ValueError(f"Tensor buffer size mismatch: expected {expected_bytes} bytes, got {len(raw)}")
    arr = np.frombuffer(raw, dtype=np_dtype).reshape(shape).copy()
    out_dtype = target_dtype if target_dtype is not None else torch_dtype
    return torch.from_numpy(arr).to(device=device, dtype=out_dtype)


_BIN_DTYPE_TO_CODE = {"int64": 1, "float32": 2, "float16": 3}
_BIN_CODE_TO_DTYPE = {1: ("int64", "<i8", torch.int64), 2: ("float32", "<f4", torch.float32), 3: ("float16", "<f2", torch.float16)}


def pack_binary_tensor(tensor: torch.Tensor, dtype: str = "int64") -> bytes:
    """Pack a 3D tensor into raw little-endian binary bytes `[dtype_code, d0, d1, d2] + raw_buffer` (zero base64/JSON)."""
    if tensor.ndim != 3:
        raise ValueError(f"Binary tensor frame expects 3D tensor, got {tensor.ndim}D")
    code = _BIN_DTYPE_TO_CODE.get(dtype)
    if code is None:
        raise ValueError(f"Unsupported binary frame dtype: {dtype}")
    d0, d1, d2 = int(tensor.shape[0]), int(tensor.shape[1]), int(tensor.shape[2])
    _validate_tensor_shape([d0, d1, d2])
    if dtype == "int64":
        raw = tensor.detach().to(device="cpu", dtype=torch.int64).contiguous().numpy().astype("<i8", copy=False).tobytes()
    elif dtype == "float32":
        raw = tensor.detach().to(device="cpu", dtype=torch.float32).contiguous().numpy().astype("<f4", copy=False).tobytes()
    else:
        raw = tensor.detach().to(device="cpu", dtype=torch.float16).contiguous().numpy().astype("<f2", copy=False).tobytes()
    return struct.pack("<BIII", code, d0, d1, d2) + raw


def unpack_binary_tensor(buf: bytes, device: str | torch.device = "cpu") -> tuple[torch.Tensor, str]:
    """Unpack raw binary tensor frame produced by `pack_binary_tensor` directly onto `device`."""
    if len(buf) < 13:
        raise ValueError("Truncated binary tensor header")
    code, d0, d1, d2 = struct.unpack("<BIII", buf[:13])
    info = _BIN_CODE_TO_DTYPE.get(code)
    if info is None:
        raise ValueError(f"Unknown binary tensor dtype code: {code}")
    dtype_name, np_dt, torch_dt = info
    num_elems = _validate_tensor_shape([d0, d1, d2])
    expected = num_elems * np.dtype(np_dt).itemsize
    payload = buf[13:]
    if len(payload) != expected:
        raise ValueError(f"Binary tensor payload mismatch: expected {expected}, got {len(payload)}")
    arr = np.frombuffer(payload, dtype=np_dt).reshape((d0, d1, d2)).copy()
    return torch.from_numpy(arr).to(device=device, dtype=torch_dt), dtype_name
