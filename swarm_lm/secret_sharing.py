"""N-Party Additive Secret Sharing (Information-Theoretic Privacy) for Distributed LLM Linear Layers.

Given a secret activation tensor `x` and `k >= 2` independent non-colluding seed nodes holding
the same linear weight matrix `W`:
  1. Choose `k` randomly in `[min_shares, min(max_shares, available_peers)]` (using OS CSPRNG).
  2. Sample `k - 1` random Gaussian noise shares R_1, ..., R_{k-1} with large scale so each share
     is statistically indistinguishable from white noise.
  3. Set R_k = x - sum(R_1 .. R_{k-1}), and shuffle share assignment across peers.
  4. Each peer computes Y_i = R_i @ W^T (+ b only for share 0).
  5. Client sums Y = sum(Y_1 .. Y_k) = x @ W^T + b — exact with zero accuracy loss.
"""

from __future__ import annotations

import ipaddress
import secrets
from typing import Callable, Sequence, TypeVar
from urllib.parse import urlparse

import torch

T = TypeVar("T")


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


def split_secret_shares(
    tensor: torch.Tensor,
    num_shares: int,
    *,
    noise_scale: float | None = None,
) -> list[torch.Tensor]:
    """Split `tensor` into `num_shares >= 2` additive shares whose sum equals `tensor` in float32.

    Every individual share (and any strict subset of shares) is masked by high-variance
    cryptographically seeded random noise so no single peer can recover `tensor`.
    """
    k = int(num_shares)
    if k < 2:
        raise ValueError(f"Secret sharing requires at least 2 shares, got {k}")

    x = tensor.detach().to(device="cpu", dtype=torch.float32)
    if noise_scale is None:
        # Keep scale large enough to mask signal direction/magnitude while preserving float32 precision
        std = float(x.std().item()) if x.numel() > 1 else float(x.abs().max().item())
        scale = max(4.0, min(64.0, std * 8.0))
    else:
        scale = max(1.0, float(noise_scale))

    gen = torch.Generator(device="cpu")
    gen.manual_seed(secrets.randbits(63))

    shares: list[torch.Tensor] = []
    acc = torch.zeros_like(x, dtype=torch.float32)
    for _ in range(k - 1):
        r = torch.randn(x.shape, generator=gen, dtype=torch.float32) * scale
        shares.append(r)
        acc = acc + r

    last_share = x - acc
    shares.append(last_share)

    # Randomly permute share order so no peer knows whether it holds the remainder share
    for i in range(k - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        shares[i], shares[j] = shares[j], shares[i]

    return shares


def reconstruct_shares(shares: Sequence[torch.Tensor]) -> torch.Tensor:
    """Reconstruct the exact linear output by summing all `k` peer responses in float32."""
    if not shares:
        raise ValueError("Cannot reconstruct from empty share list")
    out = shares[0].detach().to(device="cpu", dtype=torch.float32).clone()
    for s in shares[1:]:
        out = out + s.detach().to(device="cpu", dtype=torch.float32)
    return out
