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

import ipaddress
import os
import secrets
from typing import Callable, Sequence, TypeVar
from urllib.parse import urlparse

import numpy as np
import torch

T = TypeVar("T")

RING_SCALE_BITS = 16
RING_SCALE = float(1 << RING_SCALE_BITS)          # 2^16 = 65536
RING_OUT_SCALE_BITS = 2 * RING_SCALE_BITS         # 32
RING_OUT_SCALE = float(1 << RING_OUT_SCALE_BITS)  # 2^32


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
    strict_subnet_diversity: bool = True,
) -> list[T]:
    """Select up to `count` distinct peers from distinct `/24` subnets using OS CSPRNG.

    Anti-Sybil defense: picks at most ONE peer per public `/24` IPv4 (or `/48` IPv6) subnet so
    a farm hosted on a single IP/subnet can never hold two shares of the same secret.
    When `strict_subnet_diversity=True`, returns fewer than `count` peers if fewer distinct subnets exist.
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
    for bk in bucket_keys:
        group = buckets[bk]
        pick_idx = secrets.randbelow(len(group))
        chosen.append(group[pick_idx])
        for idx, item in enumerate(group):
            if idx != pick_idx:
                leftovers.append(item)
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
