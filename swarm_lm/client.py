"""SwarmLM v1.0 Client Orchestrator: end-to-end onion-encrypted tensors, isolated per-hop sessions, Ed25519 spot-checks, and hot-swap."""

from __future__ import annotations

import asyncio
import math
import random
import secrets
import time
from typing import Any, AsyncIterator

import httpx
import torch
import torch.nn.functional as F

from swarm_lm.crypto import (
    SigningKeyPair,
    deserialize_tensor,
    encrypt_tensor_for_hop,
    peel_return_onion,
    serialize_tensor,
    wrap_onion_with_keys,
)
from swarm_lm.model_slice import EdgeModelInterface
from swarm_lm.protocol import (
    ChainRequest,
    ChainResponse,
    ForwardResponse,
    HopInfo,
    LinearForwardRequest,
    LinearForwardResponse,
    OnionForwardRequest,
    SegmentPlan,
    SpotCheckReport,
)
from swarm_lm.secret_sharing import (
    choose_random_share_count,
    group_peers_by_quant,
    reconstruct_shares_ring,
    select_diverse_peers,
    select_random_peers,
    split_secret_shares_ring,
)
from swarm_lm.tracker import _spot_sign_payload


def sample_next_token(
    logits: torch.Tensor,
    seen_tokens: list[int],
    temperature: float = 0.7,
    top_p: float = 0.9,
    repetition_penalty: float = 1.15,
) -> int:
    """Apply repetition penalty, temperature, and nucleus (top_p) sampling."""
    scores = logits.float().clone()

    if repetition_penalty > 1.0 and seen_tokens:
        unique_ids = set(seen_tokens[-64:])
        for tid in unique_ids:
            if 0 <= tid < scores.numel():
                if scores[tid] < 0:
                    scores[tid] *= repetition_penalty
                else:
                    scores[tid] /= repetition_penalty

    if temperature <= 0.0:
        return int(torch.argmax(scores).item())

    scores = scores / temperature
    probs = F.softmax(scores, dim=-1)

    if 0.0 < top_p < 1.0:
        sorted_probs, sorted_indices = torch.sort(probs, descending=True)
        cumulative = torch.cumsum(sorted_probs, dim=-1)
        remove_mask = cumulative > top_p
        # Keep at least the top token
        remove_mask[1:] = remove_mask[:-1].clone()
        remove_mask[0] = False
        sorted_probs[remove_mask] = 0.0
        total = sorted_probs.sum()
        if total > 0:
            sorted_probs /= total
            choice = int(torch.multinomial(sorted_probs, num_samples=1).item())
            return int(sorted_indices[choice].item())

    return int(torch.multinomial(probs, num_samples=1).item())


class SwarmClient:
    def __init__(
        self,
        client_id: str,
        tracker_url: str,
        edge_model: EdgeModelInterface,
        secret: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.client_id = client_id
        self.tracker_url = tracker_url.rstrip("/")
        self.edge_model = edge_model
        self.secret = secret
        self.sign_keypair = SigningKeyPair.generate()
        self._external_client = http_client
        self._pool: httpx.AsyncClient | None = None

    def _headers(self) -> dict[str, str]:
        return {"X-Swarm-Secret": self.secret} if self.secret else {}

    def _get_client(self) -> httpx.AsyncClient:
        if self._external_client is not None:
            return self._external_client
        if self._pool is None:
            self._pool = httpx.AsyncClient(
                timeout=25.0,
                limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
                headers=self._headers(),
                follow_redirects=False,
            )
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None

    @staticmethod
    def _new_hop_sids(count: int) -> list[str]:
        return [f"h-{secrets.token_hex(16)}" for _ in range(count)]

    async def request_chain(
        self,
        require_tee: bool = False,
        exclude_nodes: list[str] | None = None,
    ) -> ChainResponse:
        client = self._get_client()
        req = ChainRequest(
            client_id=self.client_id,
            model_id=self.edge_model.manifest.model_id,
            require_tee=require_tee,
            exclude_nodes=exclude_nodes or [],
        )
        resp = await client.post(
            f"{self.tracker_url}/plan_chain",
            json=req.model_dump(),
            headers=self._headers(),
        )
        resp.raise_for_status()
        return ChainResponse.model_validate(resp.json())

    async def _forward_chain(
        self,
        hops: list[HopInfo],
        hidden: torch.Tensor,
        hop_sids: list[str],
        start_pos: int,
        is_prefill: bool,
        tensor_dtype: str,
        sub_layer_start: int | None = None,
        sub_layer_end: int | None = None,
    ) -> tuple[torch.Tensor, float]:
        envelope, return_keys = wrap_onion_with_keys(
            [(h.url, h.public_key_b64) for h in hops],
            hop_session_ids=hop_sids,
        )
        b64, shape, dtype = serialize_tensor(hidden, dtype=tensor_dtype)
        # Encrypt activation tensor end-to-end for hop 0 (no plaintext tensors on the wire)
        enc_tensor = encrypt_tensor_for_hop(hops[0].public_key_b64, b64, shape, dtype)
        payload = OnionForwardRequest(
            session_id="opaque",
            start_pos=start_pos,
            is_prefill=is_prefill,
            onion_envelope=envelope,
            encrypted_tensor=enc_tensor,
            tensor_b64="",
            tensor_shape=[],
            tensor_dtype=dtype,
            sub_layer_start=sub_layer_start,
            sub_layer_end=sub_layer_end,
        )
        client = self._get_client()
        resp = await client.post(
            f"{hops[0].url.rstrip('/')}/forward",
            json=payload.model_dump(),
            headers=self._headers(),
        )
        resp.raise_for_status()
        fw = ForwardResponse.model_validate(resp.json())
        if fw.encrypted_tensor:
            out_b64, out_shape, out_dtype = peel_return_onion(return_keys, fw.encrypted_tensor)
        else:
            out_b64, out_shape, out_dtype = fw.tensor_b64, fw.tensor_shape, fw.tensor_dtype
        out = deserialize_tensor(out_b64, out_shape, out_dtype, device="cpu")
        return out, fw.elapsed_ms

    async def _clear_remote_session(self, hops: list[HopInfo], hop_sids: list[str]) -> None:
        client = self._get_client()
        for hop, sid in zip(hops, hop_sids):
            try:
                await client.delete(
                    f"{hop.url.rstrip('/')}/session/{sid}",
                    headers=self._headers(),
                    timeout=2.0,
                )
            except Exception:
                pass

    @staticmethod
    def _rms_norm(x: torch.Tensor, weight: torch.Tensor | None, eps: float) -> torch.Tensor:
        xf = x.float()
        var = xf.pow(2).mean(dim=-1, keepdim=True)
        normed = xf * torch.rsqrt(var + eps)
        if weight is not None:
            normed = normed * weight.to(device=xf.device, dtype=torch.float32)
        return normed

    @staticmethod
    def _apply_rope(
        q: torch.Tensor,
        k: torch.Tensor,
        start_pos: int,
        rope_theta: float = 10000.0,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Apply standard NeoX-style Rotary Position Embeddings locally on the client."""
        seq_len = q.size(2)
        head_dim = q.size(3)
        half = head_dim // 2
        inv_freq = 1.0 / (rope_theta ** (torch.arange(0, head_dim, 2, dtype=torch.float32, device=q.device) / head_dim))
        positions = torch.arange(start_pos, start_pos + seq_len, dtype=torch.float32, device=q.device)
        freqs = torch.outer(positions, inv_freq)
        emb = torch.cat([freqs, freqs], dim=-1)
        cos = emb.cos().unsqueeze(0).unsqueeze(0)
        sin = emb.sin().unsqueeze(0).unsqueeze(0)

        def _rot(t: torch.Tensor) -> torch.Tensor:
            t1 = t[..., :half]
            t2 = t[..., half:]
            return torch.cat([-t2, t1], dim=-1)

        return (q * cos + _rot(q) * sin), (k * cos + _rot(k) * sin)

    async def _fetch_layer_meta(self, hop: HopInfo, meta_cache: dict[str, Any]) -> dict[str, Any]:
        key = f"{hop.layer_start}:{hop.layer_end}"
        if key in meta_cache:
            return meta_cache[key]
        client = self._get_client()
        resp = await client.get(
            f"{hop.url.rstrip('/')}/layer_meta",
            headers=self._headers(),
            timeout=10.0,
        )
        resp.raise_for_status()
        meta = resp.json()
        meta_cache[key] = meta
        return meta

    async def _forward_linear_single(
        self,
        hop: HopInfo,
        layer_idx: int,
        proj: str,
        share: torch.Tensor,
        include_bias: bool,
    ) -> torch.Tensor:
        envelope, return_keys = wrap_onion_with_keys([(hop.url, hop.public_key_b64)])
        wire_dtype = "int64" if share.dtype == torch.int64 else "float32"
        b64, shape, dtype = serialize_tensor(share, dtype=wire_dtype)
        enc_tensor = encrypt_tensor_for_hop(hop.public_key_b64, b64, shape, dtype)
        payload = LinearForwardRequest(
            layer_idx=layer_idx,
            proj=proj,
            include_bias=include_bias,
            onion_envelope=envelope,
            encrypted_tensor=enc_tensor,
            tensor_dtype=wire_dtype,
        )
        client = self._get_client()
        resp = await client.post(
            f"{hop.url.rstrip('/')}/forward_linear",
            json=payload.model_dump(),
            headers=self._headers(),
        )
        resp.raise_for_status()
        fw = LinearForwardResponse.model_validate(resp.json())
        out_b64, out_shape, out_dtype = peel_return_onion(return_keys, fw.encrypted_tensor)
        target_dt = torch.int64 if out_dtype == "int64" else torch.float32
        return deserialize_tensor(out_b64, out_shape, out_dtype, device="cpu", target_dtype=target_dt)

    async def _forward_linear_secret_shared(
        self,
        peers: list[HopInfo],
        layer_idx: int,
        proj: str,
        hidden: torch.Tensor,
        *,
        min_shares: int,
        max_shares: int | None,
        spot_check_rate: float,
        seg_layer_start: int,
        seg_layer_end: int,
        excluded_nodes: list[str],
    ) -> tuple[torch.Tensor, int, list[dict[str, Any]]]:
        """Split `hidden` into k uniformly random additive shares in Z_{2^64} (int64),
        run them in parallel on k distinct /24 peers with identical weight_quant,
        and optionally Spot-Check a random share bit-for-bit."""
        live_peers = [p for p in peers if p.node_id not in excluded_nodes]
        # Never mix different weight quantization formats (e.g. NF4 + FP16) on the same secret
        quant_matched = group_peers_by_quant(live_peers)
        # Anti-Sybil: enforce distinct /24 subnets so a single-IP/subnet farm never gets 2 shares
        diverse_pool = select_diverse_peers(quant_matched, len(quant_matched), strict_subnet_diversity=True)
        k = choose_random_share_count(len(diverse_pool), min_shares=min_shares, max_shares=max_shares)
        if k < 2:
            if not live_peers:
                raise RuntimeError(f"No live peers available for layer {layer_idx}")
            out = await self._forward_linear_single(live_peers[0], layer_idx, proj, hidden.float(), include_bias=True)
            return out, 1, []

        selected = select_random_peers(diverse_pool, k)
        shares = split_secret_shares_ring(hidden, k)
        results = list(
            await asyncio.gather(
                *[
                    self._forward_linear_single(
                        hop,
                        layer_idx,
                        proj,
                        shares[i],
                        include_bias=(i == 0),
                    )
                    for i, hop in enumerate(selected)
                ]
            )
        )

        spot_events: list[dict[str, Any]] = []
        if spot_check_rate > 0.0 and len(selected) >= 2 and random.random() < spot_check_rate:
            check_idx = secrets.randbelow(len(selected))
            target_hop = selected[check_idx]
            ref_candidates = [p for p in quant_matched if p.node_id != target_hop.node_id]
            if ref_candidates:
                ref_hop = ref_candidates[secrets.randbelow(len(ref_candidates))]
                try:
                    ref_out = await self._forward_linear_single(
                        ref_hop,
                        layer_idx,
                        proj,
                        shares[check_idx],
                        include_bias=(check_idx == 0),
                    )
                    if results[check_idx].dtype == torch.int64 and ref_out.dtype == torch.int64:
                        # Exact bit-for-bit equality in Z_{2^64} catches even a 1-bit sabotage
                        cos_sim = 1.0 if torch.equal(results[check_idx], ref_out) else 0.0
                    else:
                        v1 = results[check_idx].reshape(-1).float()
                        v2 = ref_out.reshape(-1).float()
                        cos_sim = float(F.cosine_similarity(v1.unsqueeze(0), v2.unsqueeze(0)).item())

                    now = time.time()
                    report = SpotCheckReport(
                        reporter_id=self.client_id,
                        target_node_id=target_hop.node_id,
                        reference_node_id=ref_hop.node_id,
                        layer_start=seg_layer_start,
                        layer_end=seg_layer_end,
                        cosine_similarity=cos_sim,
                        reporter_pub_b64=self.sign_keypair.public_key_b64,
                        timestamp=now,
                    )
                    report.signature_b64 = self.sign_keypair.sign_obj(_spot_sign_payload(report))
                    client = self._get_client()
                    resp = await client.post(
                        f"{self.tracker_url}/spot_check",
                        json=report.model_dump(),
                        headers=self._headers(),
                    )
                    res_body = resp.json() if resp.status_code == 200 else {"action": "recorded"}
                    action = res_body.get("action", "recorded")
                    spot_events.append(
                        {
                            "event": "spot_check",
                            "target": target_hop.node_id,
                            "reference": ref_hop.node_id,
                            "cosine_similarity": round(cos_sim, 5),
                            "action": action,
                            "secret_share": True,
                            "shares_used": k,
                            "layer_idx": layer_idx,
                            "proj": proj,
                        }
                    )
                    if cos_sim < 0.98:
                        # Replace corrupted share with honest reference output and exclude cheater
                        results[check_idx] = ref_out
                        if target_hop.node_id not in excluded_nodes:
                            excluded_nodes.append(target_hop.node_id)
                except Exception:
                    pass

        return reconstruct_shares_ring(results), k, spot_events

    async def _forward_segment_secret_shared(
        self,
        seg: SegmentPlan,
        hidden: torch.Tensor,
        *,
        start_pos: int,
        is_prefill: bool,
        local_kv: dict[int, tuple[torch.Tensor, torch.Tensor]],
        meta_cache: dict[str, Any],
        min_shares: int,
        max_shares: int | None,
        spot_check_rate: float,
        excluded_nodes: list[str],
        layer_indices: set[int] | None = None,
    ) -> tuple[torch.Tensor, list[int], list[dict[str, Any]]]:
        """Run selected layers in `seg` using N-party Secret Sharing on linear projections + local non-linearities & KV-cache."""
        peers = [p for p in [seg.primary, *seg.backups] if p.node_id not in excluded_nodes]
        meta = await self._fetch_layer_meta(peers[0], meta_cache)
        arch_type = meta.get("arch_type", "tiny")
        x = hidden.detach().to(device="cpu", dtype=torch.float32)
        shares_used_list: list[int] = []
        all_spot_events: list[dict[str, Any]] = []

        target_layers = [
            lm for lm in (meta.get("layers") or [])
            if layer_indices is None or int(lm["global_idx"]) in layer_indices
        ]
        # Distribute spot_check_rate across layers so we don't spam too many checks per token
        per_proj_rate = min(1.0, spot_check_rate / max(1, len(target_layers) * 2)) if spot_check_rate < 1.0 else 1.0

        for lmeta in target_layers:
            gidx = int(lmeta["global_idx"])
            bsz, seq_len, dim = x.shape

            if arch_type == "tiny":
                w1 = torch.tensor(lmeta["ln1_weight"], dtype=torch.float32)
                b1 = torch.tensor(lmeta["ln1_bias"], dtype=torch.float32)
                h = F.layer_norm(x, (dim,), weight=w1, bias=b1, eps=float(lmeta.get("ln1_eps", 1e-5)))

                qkv, k1, ev1 = await self._forward_linear_secret_shared(
                    peers, gidx, "qkv", h,
                    min_shares=min_shares, max_shares=max_shares,
                    spot_check_rate=per_proj_rate,
                    seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                    excluded_nodes=excluded_nodes,
                )
                shares_used_list.append(k1)
                all_spot_events.extend(ev1)

                num_heads = int(lmeta["num_heads"])
                head_dim = int(lmeta["head_dim"])
                q, k_t, v = qkv.chunk(3, dim=-1)
                q = q.view(bsz, seq_len, num_heads, head_dim).transpose(1, 2)
                k_t = k_t.view(bsz, seq_len, num_heads, head_dim).transpose(1, 2)
                v = v.view(bsz, seq_len, num_heads, head_dim).transpose(1, 2)

                if not is_prefill and gidx in local_kv:
                    pk, pv = local_kv[gidx]
                    k_t = torch.cat([pk, k_t], dim=2)
                    v = torch.cat([pv, v], dim=2)
                local_kv[gidx] = (k_t, v)

                total_len = k_t.size(2)
                scores = torch.matmul(q, k_t.transpose(-2, -1)) / math.sqrt(head_dim)
                if seq_len > 1:
                    past_len = total_len - seq_len
                    mask = torch.triu(torch.ones(seq_len, total_len, dtype=torch.bool), diagonal=past_len + 1)
                    scores = scores.masked_fill(mask.unsqueeze(0).unsqueeze(0), float("-inf"))
                attn = F.softmax(scores, dim=-1)
                out = torch.matmul(attn, v).transpose(1, 2).contiguous().view(bsz, seq_len, dim)

                o_out, k2, ev2 = await self._forward_linear_secret_shared(
                    peers, gidx, "o_proj", out,
                    min_shares=min_shares, max_shares=max_shares,
                    spot_check_rate=0.0,
                    seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                    excluded_nodes=excluded_nodes,
                )
                shares_used_list.append(k2)
                all_spot_events.extend(ev2)
                x = x + o_out

                w2 = torch.tensor(lmeta["ln2_weight"], dtype=torch.float32)
                b2 = torch.tensor(lmeta["ln2_bias"], dtype=torch.float32)
                h2 = F.layer_norm(x, (dim,), weight=w2, bias=b2, eps=float(lmeta.get("ln2_eps", 1e-5)))

                up, k3, ev3 = await self._forward_linear_secret_shared(
                    peers, gidx, "ff_up", h2,
                    min_shares=min_shares, max_shares=max_shares,
                    spot_check_rate=0.0,
                    seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                    excluded_nodes=excluded_nodes,
                )
                shares_used_list.append(k3)
                all_spot_events.extend(ev3)

                act = F.gelu(up)
                down, k4, ev4 = await self._forward_linear_secret_shared(
                    peers, gidx, "ff_down", act,
                    min_shares=min_shares, max_shares=max_shares,
                    spot_check_rate=per_proj_rate,
                    seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                    excluded_nodes=excluded_nodes,
                )
                shares_used_list.append(k4)
                all_spot_events.extend(ev4)
                x = x + down
            else:
                # HuggingFace CausalLM (Qwen2 / Llama / Mistral / DeepSeek)
                w1 = torch.tensor(lmeta["in_norm_weight"], dtype=torch.float32) if lmeta.get("in_norm_weight") is not None else None
                h = self._rms_norm(x, w1, float(lmeta.get("in_norm_eps", 1e-6)))

                (q, kq, evq), (k_t, kk, evk), (v, kv, evv) = await asyncio.gather(
                    self._forward_linear_secret_shared(
                        peers, gidx, "q_proj", h,
                        min_shares=min_shares, max_shares=max_shares,
                        spot_check_rate=per_proj_rate,
                        seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                        excluded_nodes=excluded_nodes,
                    ),
                    self._forward_linear_secret_shared(
                        peers, gidx, "k_proj", h,
                        min_shares=min_shares, max_shares=max_shares,
                        spot_check_rate=0.0,
                        seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                        excluded_nodes=excluded_nodes,
                    ),
                    self._forward_linear_secret_shared(
                        peers, gidx, "v_proj", h,
                        min_shares=min_shares, max_shares=max_shares,
                        spot_check_rate=0.0,
                        seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                        excluded_nodes=excluded_nodes,
                    ),
                )
                shares_used_list.extend([kq, kk, kv])
                all_spot_events.extend(evq + evk + evv)

                num_heads = int(lmeta["num_heads"])
                num_kv_heads = int(lmeta["num_kv_heads"])
                head_dim = int(lmeta["head_dim"])
                rope_theta = float(meta.get("rope_theta", 10000.0))

                q = q.view(bsz, seq_len, num_heads, head_dim).transpose(1, 2)
                k_t = k_t.view(bsz, seq_len, num_kv_heads, head_dim).transpose(1, 2)
                v = v.view(bsz, seq_len, num_kv_heads, head_dim).transpose(1, 2)
                q, k_t = self._apply_rope(q, k_t, start_pos=start_pos, rope_theta=rope_theta)

                if not is_prefill and gidx in local_kv:
                    pk, pv = local_kv[gidx]
                    k_t = torch.cat([pk, k_t], dim=2)
                    v = torch.cat([pv, v], dim=2)
                local_kv[gidx] = (k_t, v)

                if num_kv_heads != num_heads:
                    rep = num_heads // num_kv_heads
                    k_exp = k_t.repeat_interleave(rep, dim=1)
                    v_exp = v.repeat_interleave(rep, dim=1)
                else:
                    k_exp, v_exp = k_t, v

                total_len = k_exp.size(2)
                scores = torch.matmul(q, k_exp.transpose(-2, -1)) / math.sqrt(head_dim)
                if seq_len > 1:
                    past_len = total_len - seq_len
                    mask = torch.triu(torch.ones(seq_len, total_len, dtype=torch.bool), diagonal=past_len + 1)
                    scores = scores.masked_fill(mask.unsqueeze(0).unsqueeze(0), float("-inf"))
                attn = F.softmax(scores, dim=-1)
                out = torch.matmul(attn, v_exp).transpose(1, 2).contiguous().view(bsz, seq_len, num_heads * head_dim)

                o_out, ko, evo = await self._forward_linear_secret_shared(
                    peers, gidx, "o_proj", out,
                    min_shares=min_shares, max_shares=max_shares,
                    spot_check_rate=0.0,
                    seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                    excluded_nodes=excluded_nodes,
                )
                shares_used_list.append(ko)
                all_spot_events.extend(evo)
                x = x + o_out

                w2 = torch.tensor(lmeta["post_norm_weight"], dtype=torch.float32) if lmeta.get("post_norm_weight") is not None else None
                h2 = self._rms_norm(x, w2, float(lmeta.get("post_norm_eps", 1e-6)))

                (gate, kg, evg), (up, ku, evu) = await asyncio.gather(
                    self._forward_linear_secret_shared(
                        peers, gidx, "gate_proj", h2,
                        min_shares=min_shares, max_shares=max_shares,
                        spot_check_rate=0.0,
                        seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                        excluded_nodes=excluded_nodes,
                    ),
                    self._forward_linear_secret_shared(
                        peers, gidx, "up_proj", h2,
                        min_shares=min_shares, max_shares=max_shares,
                        spot_check_rate=0.0,
                        seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                        excluded_nodes=excluded_nodes,
                    ),
                )
                shares_used_list.extend([kg, ku])
                all_spot_events.extend(evg + evu)

                act = F.silu(gate) * up
                down, kd, evd = await self._forward_linear_secret_shared(
                    peers, gidx, "down_proj", act,
                    min_shares=min_shares, max_shares=max_shares,
                    spot_check_rate=per_proj_rate,
                    seg_layer_start=seg.layer_start, seg_layer_end=seg.layer_end,
                    excluded_nodes=excluded_nodes,
                )
                shares_used_list.append(kd)
                all_spot_events.extend(evd)
                x = x + down

        return x, shares_used_list, all_spot_events

    async def _run_spot_check(
        self,
        chain: ChainResponse,
        active_hops: list[HopInfo],
        all_tokens: list[int],
        seg_idx: int,
        primary_out: torch.Tensor,
        tensor_dtype: str,
    ) -> dict[str, Any] | None:
        seg = chain.segments[seg_idx]
        if not seg.backups:
            return None

        backup_hop = seg.backups[0]
        alt_hops = list(active_hops)
        alt_hops[seg_idx] = backup_hop

        check_sids = self._new_hop_sids(len(alt_hops))
        emb = self.edge_model.embed(all_tokens, start_pos=0)
        try:
            ref_out, _ = await self._forward_chain(
                alt_hops,
                emb,
                hop_sids=check_sids,
                start_pos=0,
                is_prefill=True,
                tensor_dtype=tensor_dtype,
            )
        except Exception:
            return None
        finally:
            await self._clear_remote_session(alt_hops, check_sids)

        v1 = primary_out[0, -1].float()
        v2 = ref_out[0, -1].float()
        cos_sim = float(F.cosine_similarity(v1.unsqueeze(0), v2.unsqueeze(0)).item())

        now = time.time()
        report = SpotCheckReport(
            reporter_id=self.client_id,
            target_node_id=active_hops[seg_idx].node_id,
            reference_node_id=backup_hop.node_id,
            layer_start=seg.layer_start,
            layer_end=seg.layer_end,
            cosine_similarity=cos_sim,
            reporter_pub_b64=self.sign_keypair.public_key_b64,
            timestamp=now,
        )
        report.signature_b64 = self.sign_keypair.sign_obj(_spot_sign_payload(report))
        client = self._get_client()
        resp = await client.post(
            f"{self.tracker_url}/spot_check",
            json=report.model_dump(),
            headers=self._headers(),
        )
        result = resp.json() if resp.status_code == 200 else {"action": "error"}

        return {
            "event": "spot_check",
            "target": report.target_node_id,
            "reference": report.reference_node_id,
            "cosine_similarity": round(cos_sim, 5),
            "action": result.get("action", "recorded"),
            "backup_hop": backup_hop,
            "seg_idx": seg_idx,
        }

    async def _find_failed_hop(self, hops: list[HopInfo]) -> str | None:
        client = self._get_client()
        for hop in hops:
            try:
                r = await client.get(
                    f"{hop.url.rstrip('/')}/health",
                    headers=self._headers(),
                    timeout=2.0,
                )
                if r.status_code != 200:
                    return hop.node_id
            except Exception:
                return hop.node_id
        return hops[0].node_id if hops else None

    async def generate_stream(
        self,
        prompt: str | None = None,
        messages: list[dict[str, str]] | None = None,
        max_new_tokens: int = 2048,
        require_tee: bool = False,
        spot_check_rate: float = 0.15,
        temperature: float = 0.0,
        top_p: float = 0.9,
        repetition_penalty: float = 1.0,
        tensor_dtype: str | None = None,
        secret_sharing: bool = False,
        secret_sharing_mode: str = "edge",
        edge_layers: int = 2,
        min_shares: int = 2,
        max_shares: int | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream generated tokens with onion-encrypted activations, optional N-party Secret Sharing (Fast Edge or Full, random k in [min_shares, max_shares], /24 anti-Sybil diversity), isolated hop sessions, hot-swap recovery, and Spot-Check."""
        dtype_to_use = tensor_dtype or self.edge_model.tensor_dtype
        ss_mode = str(secret_sharing_mode or "edge").strip().lower()
        if ss_mode not in ("edge", "full", "off"):
            ss_mode = "edge"
        ss_enabled = bool(secret_sharing) and ss_mode != "off"
        total_model_layers = int(self.edge_model.manifest.num_layers)
        n_edge = max(1, min(int(edge_layers), max(1, total_model_layers // 2)))
        ss_target_layers: set[int] = (
            set(range(total_model_layers))
            if ss_mode == "full"
            else (set(range(0, n_edge)) | set(range(max(0, total_model_layers - n_edge), total_model_layers)))
        )

        excluded: list[str] = []
        chain = await self.request_chain(require_tee=require_tee, exclude_nodes=excluded)
        active_hops = [seg.primary for seg in chain.segments]
        active_hop_sids = self._new_hop_sids(len(active_hops))
        client_session_id = f"sess-{secrets.token_hex(8)}"
        ss_local_kv: dict[int, tuple[torch.Tensor, torch.Tensor]] = {}
        ss_meta_cache: dict[str, Any] = {}
        ss_active_segments = sum(
            1
            for seg in chain.segments
            if len(select_diverse_peers([seg.primary, *seg.backups], 1 + len(seg.backups), strict_subnet_diversity=True))
            >= max(2, int(min_shares))
            and any(l in ss_target_layers for l in range(seg.layer_start, seg.layer_end))
        )

        yield {
            "event": "chain_ready",
            "session_id": client_session_id,
            "hops": [h.model_dump() for h in active_hops],
            "estimated_latency_ms": chain.estimated_latency_ms,
            "priority_tier": chain.priority_tier,
            "client_credits": chain.client_credits,
            "tensor_dtype": dtype_to_use,
            "secret_sharing": {
                "enabled": ss_enabled,
                "mode": ss_mode if ss_enabled else "off",
                "edge_layers": n_edge if (ss_enabled and ss_mode == "edge") else total_model_layers,
                "active_segments": ss_active_segments if ss_enabled else 0,
                "total_segments": len(chain.segments),
                "min_shares": max(2, int(min_shares)),
                "max_shares": max_shares,
            },
        }

        if messages:
            all_tokens = self.edge_model.encode_messages(messages)
        else:
            all_tokens = self.edge_model.encode(prompt or "")

        generated_tokens: list[int] = []
        t_start = time.perf_counter()

        async def _execute_with_recovery(
            tokens_to_send: list[int],
            start_pos: int,
            is_prefill: bool,
        ) -> tuple[torch.Tensor, float, list[dict[str, Any]]]:
            nonlocal chain, active_hops, active_hop_sids
            events: list[dict[str, Any]] = []
            for _attempt in range(3):
                emb = self.edge_model.embed(tokens_to_send, start_pos=start_pos)
                try:
                    if ss_enabled:
                        t_step = time.perf_counter()
                        cur = emb
                        if is_prefill:
                            ss_local_kv.clear()
                        all_ks: list[int] = []
                        fast_middle_hops = 0
                        for seg_idx, seg in enumerate(chain.segments):
                            seg_peers = [p for p in [seg.primary, *seg.backups] if p.node_id not in excluded]
                            quant_peers = group_peers_by_quant(seg_peers)
                            diverse_cnt = len(
                                select_diverse_peers(quant_peers, len(quant_peers), strict_subnet_diversity=True)
                            )
                            can_ss = diverse_cnt >= max(2, int(min_shares))
                            if not can_ss:
                                cur, _ = await self._forward_chain(
                                    [seg.primary],
                                    cur,
                                    hop_sids=[active_hop_sids[seg_idx]],
                                    start_pos=start_pos,
                                    is_prefill=is_prefill,
                                    tensor_dtype=dtype_to_use,
                                )
                                fast_middle_hops += 1
                                continue

                            # Partition segment layers into contiguous runs of (is_ss_layer, [lo..hi))
                            runs: list[tuple[bool, int, int]] = []
                            for li in range(seg.layer_start, seg.layer_end):
                                flag = li in ss_target_layers
                                if runs and runs[-1][0] == flag and runs[-1][2] == li:
                                    runs[-1] = (flag, runs[-1][1], li + 1)
                                else:
                                    runs.append((flag, li, li + 1))

                            for use_ss, r_lo, r_hi in runs:
                                if use_ss:
                                    cur, ks, sc_evs = await self._forward_segment_secret_shared(
                                        seg,
                                        cur,
                                        start_pos=start_pos,
                                        is_prefill=is_prefill,
                                        local_kv=ss_local_kv,
                                        meta_cache=ss_meta_cache,
                                        min_shares=min_shares,
                                        max_shares=max_shares,
                                        spot_check_rate=spot_check_rate,
                                        excluded_nodes=excluded,
                                        layer_indices=set(range(r_lo, r_hi)),
                                    )
                                    all_ks.extend(ks)
                                    events.extend(sc_evs)
                                else:
                                    # Fast single-hop encrypted forward for middle layers!
                                    cur, _ = await self._forward_chain(
                                        [seg.primary],
                                        cur,
                                        hop_sids=[active_hop_sids[seg_idx]],
                                        start_pos=start_pos,
                                        is_prefill=is_prefill,
                                        tensor_dtype=dtype_to_use,
                                        sub_layer_start=r_lo,
                                        sub_layer_end=r_hi,
                                    )
                                    fast_middle_hops += 1
                        elapsed = round((time.perf_counter() - t_step) * 1000.0, 2)
                        if all_ks:
                            events.append(
                                {
                                    "event": "secret_shares_step",
                                    "mode": ss_mode,
                                    "shares_min": min(all_ks),
                                    "shares_max": max(all_ks),
                                    "shares_last": all_ks[-1],
                                    "fast_middle_hops": fast_middle_hops,
                                }
                            )
                        return cur, elapsed, events

                    out, elapsed = await self._forward_chain(
                        active_hops,
                        emb,
                        hop_sids=active_hop_sids,
                        start_pos=start_pos,
                        is_prefill=is_prefill,
                        tensor_dtype=dtype_to_use,
                    )
                    return out, elapsed, events
                except Exception:
                    failed_id = await self._find_failed_hop(active_hops)
                    if failed_id and failed_id not in excluded:
                        excluded.append(failed_id)

                    chain = await self.request_chain(require_tee=require_tee, exclude_nodes=excluded)
                    active_hops = [seg.primary for seg in chain.segments]
                    active_hop_sids = self._new_hop_sids(len(active_hops))
                    ss_local_kv.clear()
                    events.append(
                        {
                            "event": "hot_swap",
                            "failed_node": failed_id,
                            "new_hops": [h.model_dump() for h in active_hops],
                        }
                    )
                    tokens_to_send = list(all_tokens)
                    start_pos = 0
                    is_prefill = True

            raise RuntimeError("Failed to recover chain after 3 attempts")

        try:
            # 1. Prefill prompt/messages
            hidden, elapsed_ms, recovery_events = await _execute_with_recovery(
                all_tokens, start_pos=0, is_prefill=True
            )
            for ev in recovery_events:
                yield ev

            # Optional Spot-Check on prefill (for non-secret-sharing path; secret sharing checks individual shares inline)
            if not ss_enabled:
                for seg_idx, seg in enumerate(chain.segments):
                    if seg.backups and random.random() < spot_check_rate:
                        sc = await self._run_spot_check(
                            chain, active_hops, all_tokens, seg_idx, hidden, dtype_to_use
                        )
                        if sc:
                            yield {k: v for k, v in sc.items() if k not in ("backup_hop", "seg_idx")}
                            if sc["action"] in ("banned", "strike_warning"):
                                excluded.append(sc["target"])
                                chain = await self.request_chain(require_tee=require_tee, exclude_nodes=excluded)
                                active_hops = [s.primary for s in chain.segments]
                                active_hop_sids = self._new_hop_sids(len(active_hops))
                                hidden, elapsed_ms, _ = await _execute_with_recovery(
                                    all_tokens, start_pos=0, is_prefill=True
                                )
                                yield {
                                    "event": "hot_swap",
                                    "failed_node": sc["target"],
                                    "reason": "spot_check_failed",
                                    "new_hops": [h.model_dump() for h in active_hops],
                                }
                                break

            # 2. Autoregressive token loop
            eos_ids: set[int] = set()
            raw_eos_ids = getattr(self.edge_model, "eos_token_ids", None)
            if isinstance(raw_eos_ids, (set, list, tuple)):
                eos_ids.update(int(x) for x in raw_eos_ids if isinstance(x, int))
            eos_id = getattr(self.edge_model, "eos_token_id", None)
            if isinstance(eos_id, int):
                eos_ids.add(eos_id)
            elif isinstance(eos_id, (list, tuple, set)):
                eos_ids.update(int(x) for x in eos_id if isinstance(x, int))

            prev_clean_text = ""
            for step in range(max_new_tokens):
                logits = self.edge_model.project_logits(hidden[:, -1:, :])[0, 0]
                next_tok = sample_next_token(
                    logits,
                    seen_tokens=generated_tokens,
                    temperature=temperature,
                    top_p=top_p,
                    repetition_penalty=repetition_penalty,
                )

                if next_tok in eos_ids:
                    break

                generated_tokens.append(next_tok)
                all_tokens.append(next_tok)

                full_decoded = self.edge_model.decode(generated_tokens)
                clean_decoded = full_decoded.rstrip("\ufffd")
                text_piece = clean_decoded[len(prev_clean_text) :]
                prev_clean_text = clean_decoded

                total_elapsed = max(0.001, time.perf_counter() - t_start)
                yield {
                    "event": "token",
                    "token_id": next_tok,
                    "text": text_piece,
                    "full_text": clean_decoded,
                    "step": step + 1,
                    "hop_elapsed_ms": elapsed_ms,
                    "tok_per_sec": round(len(generated_tokens) / total_elapsed, 2),
                    "hops": [h.node_id for h in active_hops],
                }

                if step + 1 >= max_new_tokens:
                    break

                hidden, elapsed_ms, recovery_events = await _execute_with_recovery(
                    [next_tok],
                    start_pos=len(all_tokens) - 1,
                    is_prefill=False,
                )
                for ev in recovery_events:
                    yield ev

            yield {
                "event": "done",
                "full_text": self.edge_model.decode(generated_tokens),
                "tokens_generated": len(generated_tokens),
            }
        finally:
            await self._clear_remote_session(active_hops, active_hop_sids)
