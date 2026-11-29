"""SwarmLM v1.0 Client Orchestrator: end-to-end onion-encrypted tensors, isolated per-hop sessions, Ed25519 spot-checks, and hot-swap."""

from __future__ import annotations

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
    OnionForwardRequest,
    SpotCheckReport,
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
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream generated tokens with onion-encrypted activations, isolated hop sessions, hot-swap recovery, and Spot-Check."""
        dtype_to_use = tensor_dtype or self.edge_model.tensor_dtype
        excluded: list[str] = []
        chain = await self.request_chain(require_tee=require_tee, exclude_nodes=excluded)
        active_hops = [seg.primary for seg in chain.segments]
        active_hop_sids = self._new_hop_sids(len(active_hops))
        client_session_id = f"sess-{secrets.token_hex(8)}"

        yield {
            "event": "chain_ready",
            "session_id": client_session_id,
            "hops": [h.model_dump() for h in active_hops],
            "estimated_latency_ms": chain.estimated_latency_ms,
            "priority_tier": chain.priority_tier,
            "client_credits": chain.client_credits,
            "tensor_dtype": dtype_to_use,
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

            # Optional Spot-Check on prefill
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
