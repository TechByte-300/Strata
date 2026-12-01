"""N-Party Modular Additive Secret Sharing over Z_{2^64} (Information-Theoretic Privacy) for Distributed LLM Linear Layers.

Given a secret activation tensor `x` and `k >= 2` independent non-colluding seed nodes holding
the same linear weight matrix `W` (with identical `weight_quant` and distinct `/24` subnets):
  1. Encode `x` into fixed-point integers in Z_{2^64}: x_hat = round(x * 2^16) mod 2^64.
  2. Choose `k` randomly in `[min_shares, min(max_shares, diverse_peers)]` (using OS CSPRNG).
  3. Sample `k - 1` UNIFORMLY random 64-bit integers R_1, ..., R_{k-1} ~ Uniform(Z_{2^64}) via os.urandom.
  4. Set R_k = (x_hat - sum(R_1 .. R_{k-1})) mod 2^64, and shuffle share assignment across peers.
     Any strict subset of < k shares is identically Uniform(Z_{2^64}) -> strictly 0 bits of leakage (Shannon secrecy).
  5. Each peer computes Y_i = (R_i @ W_hat^T + b_hat) mod 2^64 in exact int64 arithmetic (zero FP16 rounding loss).
  6. Client sums Y_hat = sum(Y_1 .. Y_k) mod 2^64 and decodes Y = Y_hat / 2^32.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
import ipaddress
import os
import secrets
from typing import Callable, Sequence, TypeVar
from urllib.parse import urlparse

import numpy as np
import torch

from swarm_lm.asn_lookup import derive_verified_operator_from_url

T = TypeVar("T")

RING_SCALE_BITS = 16
RING_SCALE = float(1 << RING_SCALE_BITS)          # 2^16 = 65536
RING_OUT_SCALE_BITS = 2 * RING_SCALE_BITS         # 32
RING_OUT_SCALE = float(1 << RING_OUT_SCALE_BITS)  # 2^32

# Store matrices up to 64M elements directly as float64 on CPU (zero conversion overhead per call;
# HFLayerSlice bounds total cached bytes via an explicit LRU budget in VRAM/RAM).
_DIRECT_F64_MAX_ELEMS = 64 * 1024 * 1024
# Max fixed-point magnitude representable in 3 balanced signed int8 limbs: 127*(2^16 + 2^8 + 1) = 8,355,711 (~|W| <= 127.5)
_INT8_3LIMB_MAX_ABS = 127 * 65536 + 127 * 256 + 127
_BYTE_WRAP_MASKS = (
    0xFFFFFFFFFFFFFFFF,
    0x00FFFFFFFFFFFFFF,
    0x0000FFFFFFFFFFFF,
    0x000000FFFFFFFFFF,
    0x00000000FFFFFFFF,
    0x0000000000FFFFFF,
    0x000000000000FFFF,
    0x00000000000000FF,
)


@dataclass
class CachedRingWeight:
    """Pre-encoded fixed-point linear weight & bias cached on target device (GPU or CPU).

    Hardware-adaptive exact Z_{2^64} backends (all 100% bit-for-bit identical modulo 2^64):
      1. `int8` (default on all GPUs — NVIDIA GeForce/RTX, AMD ROCm/DirectML, MPS):
         - Stores `W` in 3 balanced signed `int8` bytes (`3 bytes/weight` in VRAM — 2.67x smaller than FP64!).
         - Executes via **NVIDIA INT8 Tensor Cores (`torch._int_mm` -> exact `int32`)** at full 300-660 TOPS on
           GeForce/RTX cards (completely bypassing GeForce 1/64 FP64 throttling!), with automatic fallback to
           **full-speed `FP32` chunked GEMM** (`K_chunk=512`, `allow_tf32=False`, exact in 24-bit mantissa) for
           AMD Radeon / DirectML / older GPUs.
      2. `fp64` (default on CPU where AVX2/AVX-512 DGEMM runs unthrottled in 4 rows):
         - 16-bit limb decomposition over IEEE-754 `float64` (53-bit exact mantissa).
    """

    device: torch.device
    in_features: int
    out_features: int
    backend: str  # "int8" | "fp64" | "fp64_multilimb"
    w_t_i8_packed: torch.Tensor | None = None   # (K, 3 * N) int8
    w_int_mm_col: torch.Tensor | None = None    # (K_pad8, N3_pad8) column-major int8 for cuBLASLt _int_mm
    k_pad8: int = 0
    n3_pad8: int = 0
    w_t_f64: torch.Tensor | None = None
    w_t_i32: torch.Tensor | None = None
    w_t_limbs_f64: tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor] | None = None
    bias_i64: torch.Tensor | None = None

    @property
    def single_limb_ok(self) -> bool:
        return self.backend in ("int8", "fp64")


def _decompose_int64_to_8_signed_bytes(x2d: torch.Tensor) -> torch.Tensor:
    """Decompose arbitrary 2D `int64` tensor `(M, K)` into `(8 * M, K)` balanced signed `int8` limbs in `[-128, 127]`
    such that `x2d == sum_{a=0..7} s_a * 2^{8a} (mod 2^64)`."""
    z = x2d
    limbs: list[torch.Tensor] = []
    for _ in range(8):
        sa = ((z + 128) & 0xFF) - 128
        limbs.append(sa.to(torch.int8))
        z = ((z - sa) >> 8) & 0x00FFFFFFFFFFFFFF
    return torch.cat(limbs, dim=0).contiguous()


def prepare_ring_weight(
    weight: torch.Tensor,
    bias: torch.Tensor | None = None,
    *,
    device: str | torch.device | None = None,
    scale_bits: int = RING_SCALE_BITS,
    backend: str = "auto",
) -> CachedRingWeight:
    """Encode `weight` (out_features, in_features) and optional `bias` once on `device`.

    `backend`:
      - `"auto"` (default): selects `"int8"` on any GPU (`cuda`, `privateuseone`/DirectML, `mps`) to bypass
        GeForce FP64 throttling and cut VRAM by 2.67x, and `"fp64"` on CPU (unthrottled AVX BLAS).
      - `"int8"`: forces 8x3 balanced signed `int8` limb engine (`torch._int_mm` on CUDA + exact `FP32` fallback).
      - `"fp64"`: forces 16-bit limb `float64` engine.
    """
    target_dev = torch.device(device) if device is not None else weight.device
    scale = float(1 << scale_bits)
    out_scale = float(1 << (2 * scale_bits))

    with torch.no_grad():
        # Round in float64 on CPU/CUDA safely (supports DirectML/MPS devices that lack float64 by staging rounding on CPU)
        try:
            w_f64 = weight.detach().to(device=target_dev, dtype=torch.float64)
        except Exception:
            w_f64 = weight.detach().to(device="cpu", dtype=torch.float64)
        w_i64 = torch.round(w_f64 * scale).to(torch.int64)
        out_features, in_features = w_i64.shape
        w_t_i64 = w_i64.T.contiguous()  # (in_features, out_features)

        max_abs = int(w_t_i64.abs().max().item()) if w_t_i64.numel() > 0 else 0
        bias_i64: torch.Tensor | None = None
        if bias is not None:
            try:
                b_f64 = bias.detach().to(device=target_dev, dtype=torch.float64)
            except Exception:
                b_f64 = bias.detach().to(device="cpu", dtype=torch.float64)
            bias_i64 = torch.round(b_f64 * out_scale).to(device=target_dev, dtype=torch.int64).contiguous()

        chosen = backend.lower().strip()
        if chosen == "auto":
            chosen = "int8" if target_dev.type != "cpu" else "fp64"

        if chosen == "int8" and max_abs <= _INT8_3LIMB_MAX_ABS and in_features <= 131_071:
            wz = w_t_i64.to(device=target_dev)
            v_limbs: list[torch.Tensor] = []
            for idx in range(3):
                vb = (((wz + 128) & 0xFF) - 128) if idx < 2 else wz
                v_limbs.append(vb.to(torch.int8))
                wz = (wz - vb) >> 8
            w_i8_packed = torch.cat(v_limbs, dim=1).contiguous()  # (K, 3 * N), only 3 bytes/weight!

            k_pad8 = ((in_features + 7) // 8) * 8
            n3 = 3 * out_features
            n3_pad8 = max(16, ((n3 + 7) // 8) * 8)
            w_col: torch.Tensor | None = None
            if target_dev.type == "cuda" and hasattr(torch, "_int_mm"):
                # cuBLASLt `_int_mm(A, B)` expects B `(K_pad8, N3_pad8)` with column-major stride `(1, K_pad8)`
                b_t = torch.zeros((n3_pad8, k_pad8), dtype=torch.int8, device=target_dev)
                b_t[:n3, :in_features] = w_i8_packed.T
                w_col = b_t.t()

            return CachedRingWeight(
                device=target_dev,
                in_features=in_features,
                out_features=out_features,
                backend="int8",
                w_t_i8_packed=w_i8_packed,
                w_int_mm_col=w_col,
                k_pad8=k_pad8,
                n3_pad8=n3_pad8,
                bias_i64=bias_i64,
            )

        # FP64 single-limb or 4x4 multi-limb path
        prod_bound = int(in_features) * 65535 * max(1, max_abs)
        fits_i32 = max_abs < (1 << 31)
        single_ok = prod_bound <= (1 << 52)
        w_t_dev = w_t_i64.to(device=target_dev)

        if single_ok:
            if w_t_dev.numel() <= _DIRECT_F64_MAX_ELEMS or not fits_i32:
                return CachedRingWeight(
                    device=target_dev,
                    in_features=in_features,
                    out_features=out_features,
                    backend="fp64",
                    w_t_f64=w_t_dev.to(torch.float64).contiguous(),
                    bias_i64=bias_i64,
                )
            return CachedRingWeight(
                device=target_dev,
                in_features=in_features,
                out_features=out_features,
                backend="fp64",
                w_t_i32=w_t_dev.to(torch.int32).contiguous(),
                bias_i64=bias_i64,
            )

        mask = 0xFFFF
        v0 = (w_t_dev & mask).to(torch.float64).contiguous()
        v1 = ((w_t_dev >> 16) & mask).to(torch.float64).contiguous()
        v2 = ((w_t_dev >> 32) & mask).to(torch.float64).contiguous()
        v3 = ((w_t_dev >> 48) & mask).to(torch.float64).contiguous()
        return CachedRingWeight(
            device=target_dev,
            in_features=in_features,
            out_features=out_features,
            backend="fp64_multilimb",
            w_t_limbs_f64=(v0, v1, v2, v3),
            bias_i64=bias_i64,
        )


def ring_linear_forward(
    x_i64: torch.Tensor,
    cached: CachedRingWeight,
    *,
    include_bias: bool = True,
) -> torch.Tensor:
    """Compute exact wrapping `(x_i64 @ W_i64^T + b_i64) mod 2^64` via INT8 Tensor Cores, exact FP32, or BLAS."""
    orig_shape = x_i64.shape[:-1]
    k_dim = x_i64.shape[-1]
    if k_dim != cached.in_features:
        raise ValueError(f"Ring linear dim mismatch: got {k_dim}, expected {cached.in_features}")

    m_rows = x_i64.numel() // k_dim
    x2d = x_i64.detach().to(device=cached.device, dtype=torch.int64).reshape(m_rows, k_dim)
    n_out = cached.out_features

    if cached.backend == "int8":
        assert cached.w_t_i8_packed is not None
        s_cat = _decompose_int64_to_8_signed_bytes(x2d)  # (8 * M, K) int8
        m8 = 8 * m_rows
        n3 = 3 * n_out
        acc_i32: torch.Tensor | None = None

        # 1. Primary GPU fast path: NVIDIA INT8 Tensor Cores (`torch._int_mm` -> exact int32 at 300-660 TOPS!)
        if cached.w_int_mm_col is not None and x2d.is_cuda:
            try:
                m_pad = max(32, ((m8 + 7) // 8) * 8)
                if m_pad == m8 and cached.k_pad8 == k_dim:
                    s_pad = s_cat
                else:
                    s_pad = torch.zeros((m_pad, cached.k_pad8), dtype=torch.int8, device=cached.device)
                    s_pad[:m8, :k_dim] = s_cat
                acc_i32 = torch._int_mm(s_pad, cached.w_int_mm_col)[:m8, :n3]
            except Exception:
                # Disable `_int_mm` for this weight if GPU architecture lacks INT8 Tensor Cores (e.g. Pascal/ROCm)
                cached.w_int_mm_col = None

        # 2. Universal GPU/CPU exact FP32 fallback (`K_chunk=512`, max sum 2^23 < 2^24 exact IEEE-754 FP32 mantissa!)
        if acc_i32 is None:
            w_i8 = cached.w_t_i8_packed
            acc_i32 = torch.zeros((m8, n3), dtype=torch.int32, device=cached.device)
            prev_tf32 = torch.backends.cuda.matmul.allow_tf32 if x2d.is_cuda else False
            if x2d.is_cuda and prev_tf32:
                torch.backends.cuda.matmul.allow_tf32 = False
            try:
                for k0 in range(0, k_dim, 512):
                    k1 = min(k_dim, k0 + 512)
                    prod_f32 = torch.matmul(
                        s_cat[:, k0:k1].to(torch.float32),
                        w_i8[k0:k1, :].to(torch.float32),
                    )
                    acc_i32.add_(prod_f32.to(torch.int32))
            finally:
                if x2d.is_cuda and prev_tf32:
                    torch.backends.cuda.matmul.allow_tf32 = True

        s_chunks = acc_i32.to(torch.int64).chunk(8, dim=0)
        out = torch.zeros((m_rows, n_out), dtype=torch.int64, device=cached.device)
        for a in range(8):
            pa = s_chunks[a]
            for b in range(3):
                sh = a + b
                if sh < 8:
                    term = pa[:, b * n_out : (b + 1) * n_out]
                    if sh == 0:
                        out = out + term
                    else:
                        out = out + ((term & _BYTE_WRAP_MASKS[sh]) << (8 * sh))
        if include_bias and cached.bias_i64 is not None:
            out = out + cached.bias_i64
        return out.reshape(*orig_shape, n_out)

    mask16 = 0xFFFF
    u0 = (x2d & mask16).to(torch.float64)
    u1 = ((x2d >> 16) & mask16).to(torch.float64)
    u2 = ((x2d >> 32) & mask16).to(torch.float64)
    u3 = ((x2d >> 48) & mask16).to(torch.float64)

    if cached.backend == "fp64":
        w_mat = cached.w_t_f64 if cached.w_t_f64 is not None else cached.w_t_i32.to(torch.float64)  # type: ignore[union-attr]
        stacked_u = torch.cat([u0, u1, u2, u3], dim=0)
        prod = torch.matmul(stacked_u, w_mat)
        p0, p1, p2, p3 = prod.to(torch.int64).chunk(4, dim=0)
    else:
        assert cached.w_t_limbs_f64 is not None
        v0, v1, v2, v3 = cached.w_t_limbs_f64
        p0 = torch.matmul(u0, v0).to(torch.int64)
        p1 = (torch.matmul(u0, v1) + torch.matmul(u1, v0)).to(torch.int64)
        p2 = (torch.matmul(u0, v2) + torch.matmul(u1, v1) + torch.matmul(u2, v0)).to(torch.int64)
        p3 = (
            torch.matmul(u0, v3)
            + torch.matmul(u1, v2)
            + torch.matmul(u2, v1)
            + torch.matmul(u3, v0)
        ).to(torch.int64)

    out = (
        p0
        + ((p1 & 0xFFFFFFFFFFFF) << 16)
        + ((p2 & 0xFFFFFFFF) << 32)
        + ((p3 & 0xFFFF) << 48)
    )
    if include_bias and cached.bias_i64 is not None:
        out = out + cached.bias_i64
    return out.reshape(*orig_shape, n_out)


def pad_seq_for_privacy(tensor: torch.Tensor, bucket_multiple: int = 16) -> tuple[torch.Tensor, int]:
    """Pad `tensor` (B, S, D) along S to a fixed bucket multiple so peers cannot infer exact prompt/draft length."""
    orig_len = int(tensor.shape[1])
    mult = max(1, int(bucket_multiple))
    if mult <= 1 or orig_len <= 1:
        return tensor, orig_len
    rem = orig_len % mult
    if rem == 0:
        return tensor, orig_len
    pad_rows = mult - rem
    bsz, _, dim = tensor.shape
    noise = torch.randn((bsz, pad_rows, dim), dtype=tensor.dtype, device=tensor.device) * 0.02
    return torch.cat([tensor, noise], dim=1), orig_len


def encode_fixed_point(tensor: torch.Tensor, scale_bits: int = RING_SCALE_BITS) -> torch.Tensor:
    """Encode a floating-point tensor into signed int64 fixed-point in Z_{2^64}."""
    scale = float(1 << scale_bits)
    return torch.round(tensor.detach().to(device="cpu", dtype=torch.float64) * scale).to(torch.int64)


def decode_fixed_point(ring_tensor: torch.Tensor, scale_bits: int = RING_OUT_SCALE_BITS) -> torch.Tensor:
    """Decode a signed int64 ring tensor from Z_{2^64} back to float32."""
    scale = float(1 << scale_bits)
    return (ring_tensor.detach().to(device="cpu", dtype=torch.int64).to(torch.float64) / scale).to(torch.float32)


def group_peers_by_quant(
    peers: Sequence[T],
    *,
    quant_getter: Callable[[T], str] = lambda p: str(getattr(p, "weight_quant", "none") or "none").lower(),
) -> list[T]:
    """Return the largest peer subgroup with identical `weight_quant` (preferring 'none'/full precision).

    Mixing different weight formats (e.g. NF4 + FP16) in additive secret sharing causes the random
    mask R to multiply (W_nf4 - W_fp16), corrupting the reconstructed output.
    """
    if not peers:
        return []
    groups: dict[str, list[T]] = {}
    for p in peers:
        q = quant_getter(p)
        groups.setdefault(q, []).append(p)
    # Prefer the group with most distinct /24 subnets, breaking ties toward unquantized ('none')
    best_q = max(
        groups.keys(),
        key=lambda q: (
            len({subnet_key(str(getattr(p, "url", ""))) for p in groups[q]}),
            len(groups[q]),
            1 if q == "none" else 0,
        ),
    )
    return groups[best_q]


def subnet_key(url: str) -> str:
    """Derive an anti-Sybil subnet bucket for a peer URL.

    - Public IPv4 addresses are grouped by `/24` prefix (e.g. `203.0.113.0/24`) so a Sybil farm
      running multiple nodes on the same server or home ISP subnet cannot receive multiple shares.
    - Public IPv6 addresses are grouped by `/48` prefix.
    - Loopback (`127.0.0.1`, `::1`, `localhost`) and `.local` test hosts keep `host:port` so
      local multi-seed clusters and unit tests remain distinct.
    - Public domain names are grouped by lowercased registrable hostname.
    """
    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").strip().lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host:
        return f"unknown:{url}"
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return f"local:{host}:{port}"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback:
            return f"loopback:{host}:{port}"
        if ip.version == 4:
            net = ipaddress.ip_network(f"{ip}/24", strict=False)
            return f"v4:{net.network_address}/24"
        net6 = ipaddress.ip_network(f"{ip}/48", strict=False)
        return f"v6:{net6.network_address}/48"
    except ValueError:
        return f"host:{host}"


def select_diverse_peers(
    peers: Sequence[T],
    count: int,
    *,
    url_getter: Callable[[T], str] = lambda p: str(getattr(p, "url", "")),
    asn_getter: Callable[[T], str] = lambda p: str(getattr(p, "asn", "") or "").strip().upper(),
    strict_subnet_diversity: bool = True,
) -> list[T]:
    """Select up to `count` distinct peers from distinct `/24` subnets AND distinct ASNs using OS CSPRNG.

    Anti-Sybil defense:
      - Picks at most ONE peer per public `/24` IPv4 (or `/48` IPv6) subnet.
      - When peers advertise/carry ASN or provider tags (`asn`), also picks at most ONE peer per ASN
        so a VPS farm spanning multiple `/24` blocks of the same hosting provider cannot get >=2 shares.
      - When `strict_subnet_diversity=True`, returns fewer than `count` peers if fewer independent
        buckets exist.
    """
    n = max(0, int(count))
    if n == 0 or not peers:
        return []

    # Group peers by subnet bucket and shuffle both buckets and within each bucket
    buckets: dict[str, list[T]] = {}
    for p in peers:
        key = subnet_key(url_getter(p))
        buckets.setdefault(key, []).append(p)

    bucket_keys = list(buckets.keys())
    for i in range(len(bucket_keys) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        bucket_keys[i], bucket_keys[j] = bucket_keys[j], bucket_keys[i]

    chosen: list[T] = []
    leftovers: list[T] = []
    seen_asns: set[str] = set()
    seen_operators: set[str] = set()
    for bk in bucket_keys:
        group = list(buckets[bk])
        for i in range(len(group) - 1, 0, -1):
            j = secrets.randbelow(i + 1)
            group[i], group[j] = group[j], group[i]
        picked_idx: int | None = None
        for idx, cand in enumerate(group):
            op_key = derive_verified_operator_from_url(url_getter(cand))
            asn = asn_getter(cand)
            if op_key and op_key in seen_operators:
                continue
            if asn and asn in seen_asns:
                continue
            picked_idx = idx
            if op_key:
                seen_operators.add(op_key)
            if asn:
                seen_asns.add(asn)
            break
        if picked_idx is not None:
            chosen.append(group[picked_idx])
            for idx, item in enumerate(group):
                if idx != picked_idx:
                    leftovers.append(item)
        else:
            leftovers.extend(group)
        if len(chosen) >= n:
            return chosen[:n]

    if not strict_subnet_diversity and len(chosen) < n and leftovers:
        for i in range(len(leftovers) - 1, 0, -1):
            j = secrets.randbelow(i + 1)
            leftovers[i], leftovers[j] = leftovers[j], leftovers[i]
        chosen.extend(leftovers[: n - len(chosen)])

    return chosen[:n]


def choose_random_share_count(
    available_peers: int,
    *,
    min_shares: int = 2,
    max_shares: int | None = None,
) -> int:
    """Pick a cryptographically random share count k in [min_shares, upper].

    Returns 1 if fewer than `min_shares` peers are available (caller falls back to standard forward).
    When `max_shares` is None, allows splitting across up to ALL available peers.
    """
    avail = max(0, int(available_peers))
    lo = max(2, int(min_shares))
    if avail < lo:
        return 1
    hi = avail if (max_shares is None or int(max_shares) <= 0) else min(avail, max(lo, int(max_shares)))
    if hi <= lo:
        return lo
    return lo + secrets.randbelow(hi - lo + 1)


def select_random_peers(peers: Sequence[T], count: int) -> list[T]:
    """Select `count` distinct peers using Fisher-Yates shuffle driven by OS CSPRNG (`secrets`)."""
    pool = list(peers)
    n = min(len(pool), max(0, int(count)))
    for i in range(n):
        j = i + secrets.randbelow(len(pool) - i)
        pool[i], pool[j] = pool[j], pool[i]
    return pool[:n]


def split_secret_shares_ring(
    tensor: torch.Tensor,
    num_shares: int,
    *,
    scale_bits: int = RING_SCALE_BITS,
) -> list[torch.Tensor]:
    """Split `tensor` into `num_shares >= 2` uniformly random additive shares in Z_{2^64} (int64).

    Uses OS CSPRNG (`os.urandom`) to sample `k - 1` shares uniformly over all 2^64 ring elements.
    Any strict subset of `< k` shares is statistically identical to Uniform(Z_{2^64}) — strictly
    0 bits of mutual information with `tensor` (information-theoretic Shannon secrecy).
    """
    k = int(num_shares)
    if k < 2:
        raise ValueError(f"Secret sharing requires at least 2 shares, got {k}")

    x_hat = encode_fixed_point(tensor, scale_bits=scale_bits)
    num_bytes = x_hat.numel() * 8

    shares: list[torch.Tensor] = []
    acc = torch.zeros_like(x_hat, dtype=torch.int64)
    for _ in range(k - 1):
        raw = os.urandom(num_bytes)
        r = torch.from_numpy(np.frombuffer(raw, dtype="<i8").copy()).reshape(x_hat.shape)
        shares.append(r)
        acc = acc + r  # Two's-complement wrapping addition mod 2^64

    last_share = x_hat - acc  # Wrapping subtraction mod 2^64
    shares.append(last_share)

    # Randomly permute share order so no peer knows whether it holds the remainder share
    for i in range(k - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        shares[i], shares[j] = shares[j], shares[i]

    return shares


def reconstruct_shares_ring(
    shares: Sequence[torch.Tensor],
    *,
    scale_bits: int = RING_OUT_SCALE_BITS,
) -> torch.Tensor:
    """Reconstruct exact linear output by summing int64 ring shares mod 2^64 and decoding to float32."""
    if not shares:
        raise ValueError("Cannot reconstruct from empty share list")
    acc = shares[0].detach().to(device="cpu", dtype=torch.int64).clone()
    for s in shares[1:]:
        acc = acc + s.detach().to(device="cpu", dtype=torch.int64)
    return decode_fixed_point(acc, scale_bits=scale_bits)


# Backwards-compatible aliases
split_secret_shares = split_secret_shares_ring
reconstruct_shares = reconstruct_shares_ring
