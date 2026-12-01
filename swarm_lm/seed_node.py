"""SwarmLM v1.0 Seed Node: end-to-end encrypted tensor forwarding, SSRF allowlist, replay protection, and Ed25519 heartbeats."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hmac
import ipaddress
import os
import time
from collections import OrderedDict
from urllib.parse import urlparse

import httpx
import struct
import torch
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect

from swarm_lm.asn_lookup import is_private_or_loopback_peer_url, is_virtual_local_test_url
from swarm_lm.crypto import (
    NodeKeyPair,
    SigningKeyPair,
    decrypt_tensor_for_hop,
    deserialize_tensor,
    encode_return_tensor_payload,
    encrypt_tensor_for_hop,
    pack_binary_tensor,
    peel_onion,
    serialize_tensor,
    unpack_binary_tensor,
    wrap_return_layer,
)
from swarm_lm.model_slice import HFLayerSlice, TinyLayerSlice
from swarm_lm.protocol import (
    ForwardResponse,
    HeartbeatRequest,
    LinearForwardRequest,
    LinearForwardResponse,
    OnionForwardRequest,
    RecommendSliceRequest,
    RecommendSliceResponse,
    SeedRegistration,
)
from swarm_lm.tracker import _hb_sign_payload, _reg_sign_payload

MAX_ENVELOPE_AGE_SEC = 120.0
MAX_REPLAY_CACHE = 4096
MAX_SEQ_LEN = 8192
MAX_START_POS = 32768


def _is_safe_peer_url_syntax(raw_url: str) -> str | None:
    url = str(raw_url or "").strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return None
    if not parsed.hostname or parsed.username or parsed.password:
        return None
    host = parsed.hostname.lower()
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            return None
    except ValueError:
        pass
    return url


class SeedBatchScheduler:
    """Coalesces concurrent /forward compute requests into micro-batches on a SeedNode."""

    def __init__(
        self,
        layer_slice: TinyLayerSlice | HFLayerSlice,
        *,
        max_batch_size: int = 8,
        batch_window_ms: float = 4.0,
    ) -> None:
        self.layer_slice = layer_slice
        self.max_batch_size = max(1, int(max_batch_size))
        self.batch_window_ms = max(0.0, float(batch_window_ms))
        self._pending: list[tuple[torch.Tensor, str, int, bool, int | None, int | None, asyncio.Future[torch.Tensor]]] = []
        self._flush_task: asyncio.Task[None] | None = None
        self.batches_executed: int = 0
        self.batched_requests: int = 0
        self.max_observed_batch: int = 0

    def stats(self) -> dict[str, object]:
        return {
            "enabled": self.max_batch_size > 1,
            "max_batch_size": self.max_batch_size,
            "batch_window_ms": self.batch_window_ms,
            "batches_executed": self.batches_executed,
            "batched_requests": self.batched_requests,
            "max_observed_batch": self.max_observed_batch,
        }

    async def submit(
        self,
        hidden: torch.Tensor,
        *,
        session_id: str,
        start_pos: int,
        is_prefill: bool,
        sub_layer_start: int | None = None,
        sub_layer_end: int | None = None,
    ) -> torch.Tensor:
        if self.max_batch_size <= 1 or self.batch_window_ms <= 0.0:
            self.batches_executed += 1
            self.batched_requests += 1
            self.max_observed_batch = max(self.max_observed_batch, 1)
            return self.layer_slice.forward(
                hidden,
                session_id=session_id,
                start_pos=start_pos,
                is_prefill=is_prefill,
                sub_layer_start=sub_layer_start,
                sub_layer_end=sub_layer_end,
            )

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[torch.Tensor] = loop.create_future()
        self._pending.append((hidden, session_id, start_pos, is_prefill, sub_layer_start, sub_layer_end, fut))

        if len(self._pending) >= self.max_batch_size:
            self._drain_now()
        elif self._flush_task is None or self._flush_task.done():
            self._flush_task = asyncio.create_task(self._delayed_flush())
        return await fut

    async def _delayed_flush(self) -> None:
        await asyncio.sleep(self.batch_window_ms / 1000.0)
        self._drain_now()

    def _drain_now(self) -> None:
        if not self._pending:
            return
        batch = self._pending[: self.max_batch_size]
        del self._pending[: self.max_batch_size]

        bsize = len(batch)
        self.batches_executed += 1
        self.batched_requests += bsize
        if bsize > self.max_observed_batch:
            self.max_observed_batch = bsize

        with torch.no_grad():
            for hidden, sid, start_pos, is_prefill, sub_lo, sub_hi, fut in batch:
                if fut.cancelled():
                    continue
                try:
                    out = self.layer_slice.forward(
                        hidden,
                        session_id=sid,
                        start_pos=start_pos,
                        is_prefill=is_prefill,
                        sub_layer_start=sub_lo,
                        sub_layer_end=sub_hi,
                    )
                    fut.set_result(out)
                except Exception as exc:
                    fut.set_exception(exc)

        if self._pending and (self._flush_task is None or self._flush_task.done()):
            self._flush_task = asyncio.create_task(self._delayed_flush())


class SeedRuntime:
    def __init__(
        self,
        node_id: str,
        url: str,
        tracker_url: str,
        layer_slice: TinyLayerSlice | HFLayerSlice,
        latency_ms: float = 15.0,
        tee_enabled: bool = False,
        malicious: bool = False,
        power_limit_pct: int = 10,
        vram_budget_mb: int = 2048,
        secret: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        admin_token: str | None = None,
        allow_chaos_admin: bool = False,
        allow_private_relay: bool = False,
        sign_keypair: SigningKeyPair | None = None,
        max_batch_size: int = 8,
        batch_window_ms: float = 4.0,
    ) -> None:
        self.node_id = node_id
        self.url = url.rstrip("/")
        self.tracker_url = tracker_url.rstrip("/")
        self.layer_slice = layer_slice
        self.latency_ms = latency_ms
        self.tee_enabled = tee_enabled
        self.malicious = malicious
        self.power_limit_pct = power_limit_pct
        self.vram_budget_mb = vram_budget_mb
        self.secret = secret
        self.admin_token = admin_token
        self.allow_chaos_admin = allow_chaos_admin
        self.allow_private_relay = bool(allow_private_relay)
        self.batch_scheduler = SeedBatchScheduler(
            layer_slice,
            max_batch_size=max_batch_size,
            batch_window_ms=batch_window_ms,
        )
        self.keypair = NodeKeyPair.generate()
        self.sign_keypair = sign_keypair or SigningKeyPair.generate()
        self.tokens_since_hb = 0
        self.total_tokens = 0
        self.offline = False
        self._external_client = http_client
        self._pool: httpx.AsyncClient | None = None
        # Replay protection cache: jti -> timestamp
        self._seen_jti: OrderedDict[str, float] = OrderedDict()
        # SSRF protection: known registered peer URLs fetched from our tracker
        self._known_peer_urls: set[str] = set()
        self._peers_refreshed_at: float = 0.0

    def _headers(self) -> dict[str, str]:
        return {"X-Swarm-Secret": self.secret} if self.secret else {}

    def _get_client(self) -> httpx.AsyncClient:
        if self._external_client is not None:
            return self._external_client
        if self._pool is None:
            self._pool = httpx.AsyncClient(
                timeout=20.0,
                limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
                headers=self._headers(),
                follow_redirects=False,
            )
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None

    def check_and_record_replay(self, jti: str | None, ts: float | None) -> None:
        now = time.time()
        if ts is not None and abs(now - float(ts)) > MAX_ENVELOPE_AGE_SEC:
            raise HTTPException(status_code=400, detail="Expired onion envelope")
        if jti:
            # Prune stale entries
            while self._seen_jti:
                oldest_k, oldest_ts = next(iter(self._seen_jti.items()))
                if (now - oldest_ts) > MAX_ENVELOPE_AGE_SEC or len(self._seen_jti) > MAX_REPLAY_CACHE:
                    self._seen_jti.pop(oldest_k, None)
                else:
                    break
            if jti in self._seen_jti:
                raise HTTPException(status_code=400, detail="Replayed onion envelope")
            self._seen_jti[jti] = now

    def _is_loopback_only_room(self) -> bool:
        """True only when this seed's tracker itself runs on loopback (`127.0.0.1` / `localhost` / `::1`)."""
        host = (urlparse(self.tracker_url).hostname or "").strip().lower()
        if host in ("localhost", "localhost.localdomain"):
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False

    async def authorize_next_url(self, next_url: str) -> str:
        """Prevent SSRF & X-Swarm-Secret exfiltration by allowing forwarding ONLY to tracker-registered peers,
        and refusing private/LAN/loopback addresses unless explicitly running in a local-only room."""
        clean = _is_safe_peer_url_syntax(next_url)
        if not clean:
            raise HTTPException(status_code=403, detail="Disallowed next hop URL")

        if not self.allow_private_relay:
            if is_virtual_local_test_url(self.tracker_url) and is_virtual_local_test_url(clean):
                pass
            elif self._is_loopback_only_room():
                # Loopback-only single-PC cluster may forward to loopback peers, NEVER to LAN (`192.168.x.x` / `10.x.x.x`)
                nhost = (urlparse(clean).hostname or "").strip().lower()
                is_loop = nhost in ("localhost", "localhost.localdomain")
                if not is_loop:
                    with contextlib.suppress(ValueError):
                        is_loop = ipaddress.ip_address(nhost).is_loopback
                if not is_loop and is_private_or_loopback_peer_url(clean, resolve_dns=True):
                    raise HTTPException(
                        status_code=403,
                        detail="Relay forwarding to private/local network addresses is forbidden",
                    )
            else:
                if is_private_or_loopback_peer_url(clean, resolve_dns=True):
                    raise HTTPException(
                        status_code=403,
                        detail="Relay forwarding to private/local network addresses is forbidden",
                    )

        now = time.time()
        if clean not in self._known_peer_urls or (now - self._peers_refreshed_at) > 15.0:
            try:
                client = self._get_client()
                r = await client.get(f"{self.tracker_url}/status", headers=self._headers(), timeout=4.0)
                if r.status_code == 200:
                    seeds = r.json().get("seeds") or []
                    self._known_peer_urls = {
                        str(s.get("url") or "").strip().rstrip("/")
                        for s in seeds
                        if not s.get("banned") and s.get("url")
                    }
                    self._peers_refreshed_at = now
            except Exception:
                pass

        if clean not in self._known_peer_urls:
            raise HTTPException(status_code=403, detail="Untrusted next hop URL (not registered on tracker)")
        return clean

    async def register_with_tracker(self) -> None:
        client = self._get_client()
        await client.post(
            f"{self.tracker_url}/manifests",
            json=self.layer_slice.manifest.model_dump(),
            headers=self._headers(),
        )
        now = time.time()
        reg = SeedRegistration(
            node_id=self.node_id,
            url=self.url,
            public_key_b64=self.keypair.public_key_b64,
            model_id=self.layer_slice.manifest.model_id,
            layer_start=self.layer_slice.layer_start,
            layer_end=self.layer_slice.layer_end,
            tee_enabled=self.tee_enabled,
            latency_ms=self.latency_ms,
            power_limit_pct=self.power_limit_pct,
            vram_budget_mb=self.vram_budget_mb,
            weight_quant=str(getattr(self.layer_slice, "weight_quant", "none") or "none"),
            sign_pub_b64=self.sign_keypair.public_key_b64,
            timestamp=now,
        )
        reg.signature_b64 = self.sign_keypair.sign_obj(_reg_sign_payload(reg))
        r = await client.post(
            f"{self.tracker_url}/register_seed",
            json=reg.model_dump(),
            headers=self._headers(),
        )
        r.raise_for_status()

    async def send_heartbeat(self) -> None:
        if self.offline:
            return
        delta = self.tokens_since_hb
        self.tokens_since_hb = 0
        client = self._get_client()
        try:
            now = time.time()
            hb = HeartbeatRequest(
                node_id=self.node_id,
                tokens_processed_delta=delta,
                latency_ms=self.latency_ms,
                power_limit_pct=self.power_limit_pct,
                timestamp=now,
            )
            hb.signature_b64 = self.sign_keypair.sign_obj(_hb_sign_payload(hb))
            await client.post(
                f"{self.tracker_url}/heartbeat",
                json=hb.model_dump(),
                headers=self._headers(),
            )
        except Exception:
            self.tokens_since_hb += delta


def create_seed_app(runtime: SeedRuntime, enable_background_hb: bool = True) -> FastAPI:
    hb_task: asyncio.Task[None] | None = None

    async def verify_secret(x_swarm_secret: str | None = Header(default=None)) -> None:
        if runtime.secret:
            if not x_swarm_secret or not hmac.compare_digest(x_swarm_secret, runtime.secret):
                raise HTTPException(status_code=401, detail="Invalid or missing X-Swarm-Secret")

    def _require_seed_admin(x_seed_admin_token: str | None) -> None:
        if runtime.admin_token:
            if not x_seed_admin_token or not hmac.compare_digest(x_seed_admin_token, runtime.admin_token):
                raise HTTPException(status_code=403, detail="Invalid or missing X-Seed-Admin-Token")

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal hb_task
        if enable_background_hb:
            try:
                await runtime.register_with_tracker()
            except Exception:
                pass

            async def _hb_loop() -> None:
                while True:
                    await asyncio.sleep(2.0)
                    await runtime.send_heartbeat()

            hb_task = asyncio.create_task(_hb_loop())
        yield
        if hb_task is not None:
            hb_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await hb_task
        await runtime.close()

    app = FastAPI(
        title=f"SwarmLM Seed {runtime.node_id}",
        lifespan=lifespan,
        dependencies=[Depends(verify_secret)],
    )
    app.state.runtime = runtime

    @app.get("/health")
    async def health() -> dict[str, object]:
        if runtime.offline:
            raise HTTPException(status_code=503, detail="Seed offline")
        return {
            "node_id": runtime.node_id,
            "layers": [runtime.layer_slice.layer_start, runtime.layer_slice.layer_end],
            "tee": runtime.tee_enabled,
            "total_tokens": runtime.total_tokens,
            "weight_quant": getattr(runtime.layer_slice, "weight_quant", "none"),
            "batching": runtime.batch_scheduler.stats(),
        }

    @app.delete("/session/{session_id}")
    async def clear_session(session_id: str) -> dict[str, str]:
        runtime.layer_slice.clear_session(session_id)
        return {"status": "cleared", "session_id": session_id}

    @app.get("/layer_meta")
    async def layer_meta() -> dict[str, object]:
        if runtime.offline:
            raise HTTPException(status_code=503, detail="Seed offline")
        return runtime.layer_slice.get_layer_meta()

    @app.post("/forward_linear", response_model=LinearForwardResponse)
    async def forward_linear(req: LinearForwardRequest) -> LinearForwardResponse:
        if runtime.offline:
            raise HTTPException(status_code=503, detail="Seed offline")

        t0 = time.perf_counter()
        try:
            hop_layer = peel_onion(runtime.keypair.private_key, req.onion_envelope)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid onion envelope") from exc

        runtime.check_and_record_replay(hop_layer.get("jti"), hop_layer.get("ts"))

        ret_key_b64 = hop_layer.get("ret_key")
        if not isinstance(ret_key_b64, str):
            raise HTTPException(status_code=400, detail="Missing return encryption key")
        ret_key = base64.b64decode(ret_key_b64, validate=True)

        # Blind Guard / Onion Relay Hop: forward opaque encrypted share without seeing tensor or weights,
        # hiding the client's IP address from the downstream compute node.
        next_url = hop_layer.get("next_url")
        next_envelope = hop_layer.get("next_envelope")
        if next_url and next_envelope:
            safe_next = await runtime.authorize_next_url(str(next_url))
            relay_req = LinearForwardRequest(
                layer_idx=req.layer_idx,
                proj=req.proj,
                include_bias=req.include_bias,
                onion_envelope=str(next_envelope),
                encrypted_tensor=req.encrypted_tensor,
                tensor_dtype=req.tensor_dtype,
            )
            client = runtime._get_client()
            resp = await client.post(
                f"{safe_next}/forward_linear",
                json=relay_req.model_dump(),
                headers=runtime._headers(),
            )
            resp.raise_for_status()
            downstream = LinearForwardResponse.model_validate(resp.json())
            wrapped_ret = wrap_return_layer(ret_key, downstream.encrypted_tensor.encode("ascii"))
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return LinearForwardResponse(
                encrypted_tensor=wrapped_ret,
                tensor_dtype=downstream.tensor_dtype,
                elapsed_ms=round(elapsed_ms, 2),
            )

        try:
            t_b64, t_shape, t_dtype = decrypt_tensor_for_hop(runtime.keypair.private_key, req.encrypted_tensor)
            if len(t_shape) != 3 or t_shape[0] != 1 or not (1 <= t_shape[1] <= MAX_SEQ_LEN):
                raise ValueError("Invalid linear share tensor shape")
            is_ring = t_dtype == "int64"
            share_tensor = deserialize_tensor(
                t_b64,
                t_shape,
                dtype=t_dtype,
                device=runtime.layer_slice.device,
                target_dtype=torch.int64 if is_ring else torch.float32,
            )
            out = await asyncio.to_thread(
                runtime.layer_slice.forward_linear,
                layer_idx=req.layer_idx,
                proj=req.proj,
                hidden=share_tensor,
                include_bias=req.include_bias,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid linear share payload") from exc

        if runtime.latency_ms > 0:
            await asyncio.sleep(runtime.latency_ms / 1000.0)

        if runtime.malicious:
            if out.dtype == torch.int64:
                out = out + torch.randint(-1_000_000_000, 1_000_000_000, out.shape, dtype=torch.int64, device=out.device)
            else:
                out = out + torch.randn_like(out) * 5.0

        wire_out_dtype = "int64" if out.dtype == torch.int64 else "float32"
        out_b64, out_shape, out_dtype = serialize_tensor(out, dtype=wire_out_dtype)
        ret_plain = encode_return_tensor_payload(out_b64, out_shape, out_dtype)
        wrapped_ret = wrap_return_layer(ret_key, ret_plain)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return LinearForwardResponse(
            encrypted_tensor=wrapped_ret,
            tensor_dtype=out_dtype,
            elapsed_ms=round(elapsed_ms, 2),
        )

    @app.websocket("/ws/linear")
    async def ws_linear(websocket: WebSocket) -> None:
        """Persistent binary AEAD-encrypted WebSocket channel for zero-JSON/Base64 Secret Sharing."""
        if runtime.secret:
            hdr_sec = websocket.headers.get("x-swarm-secret") or ""
            if not hdr_sec or not hmac.compare_digest(hdr_sec, runtime.secret):
                await websocket.close(code=1008)
                return
        if runtime.offline:
            await websocket.close(code=1013)
            return

        await websocket.accept()
        try:
            # 1. Handshake: client sends an onion_envelope carrying a fresh 32-byte session key (`ret_key`)
            init_env = await websocket.receive_text()
            hop_layer = peel_onion(runtime.keypair.private_key, init_env)
            runtime.check_and_record_replay(hop_layer.get("jti"), hop_layer.get("ts"))
            ret_key_b64 = hop_layer.get("ret_key")
            if not isinstance(ret_key_b64, str):
                await websocket.close(code=1002)
                return
            sess_key = base64.b64decode(ret_key_b64, validate=True)
            if len(sess_key) != 32:
                await websocket.close(code=1002)
                return
            aead = AESGCM(sess_key)
            await websocket.send_bytes(b"OK")

            expected_seq = 0
            while True:
                if runtime.offline:
                    await websocket.close(code=1013)
                    return
                enc_frame = await websocket.receive_bytes()
                if len(enc_frame) < 8 + 16:
                    await websocket.close(code=1002)
                    return
                (seq_no,) = struct.unpack("<Q", enc_frame[:8])
                if seq_no != expected_seq:
                    await websocket.close(code=1002)
                    return
                expected_seq += 1

                req_nonce = struct.pack("<IQ", 1, seq_no)
                plain = aead.decrypt(req_nonce, enc_frame[8:], b"swarmlm-ws-v1")
                if len(plain) < 4:
                    await websocket.close(code=1002)
                    return
                layer_idx, inc_bias_u8, proj_len = struct.unpack("<HBB", plain[:4])
                if len(plain) < 4 + proj_len + 13:
                    await websocket.close(code=1002)
                    return
                proj = plain[4 : 4 + proj_len].decode("ascii")
                share_tensor, _dt = unpack_binary_tensor(
                    plain[4 + proj_len :],
                    device=runtime.layer_slice.device,
                )
                if share_tensor.shape[0] != 1 or not (1 <= share_tensor.shape[1] <= MAX_SEQ_LEN):
                    await websocket.close(code=1002)
                    return

                out = await asyncio.to_thread(
                    runtime.layer_slice.forward_linear,
                    layer_idx=int(layer_idx),
                    proj=proj,
                    hidden=share_tensor,
                    include_bias=bool(inc_bias_u8),
                )
                if runtime.latency_ms > 0:
                    await asyncio.sleep(runtime.latency_ms / 1000.0)
                if runtime.malicious:
                    if out.dtype == torch.int64:
                        out = out + torch.randint(
                            -1_000_000_000, 1_000_000_000, out.shape, dtype=torch.int64, device=out.device
                        )
                    else:
                        out = out + torch.randn_like(out) * 5.0

                wire_dt = "int64" if out.dtype == torch.int64 else "float32"
                out_raw = pack_binary_tensor(out, dtype=wire_dt)
                resp_nonce = struct.pack("<IQ", 2, seq_no)
                resp_ct = aead.encrypt(resp_nonce, out_raw, b"swarmlm-ws-v1")
                await websocket.send_bytes(struct.pack("<Q", seq_no) + resp_ct)
        except WebSocketDisconnect:
            return
        except Exception:
            with contextlib.suppress(Exception):
                await websocket.close(code=1011)

    @app.post("/forward", response_model=ForwardResponse)
    async def forward(req: OnionForwardRequest) -> ForwardResponse:
        if runtime.offline:
            raise HTTPException(status_code=503, detail="Seed offline")

        t0 = time.perf_counter()
        try:
            hop_layer = peel_onion(runtime.keypair.private_key, req.onion_envelope)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid onion envelope") from exc

        runtime.check_and_record_replay(hop_layer.get("jti"), hop_layer.get("ts"))

        if req.start_pos < 0 or req.start_pos > MAX_START_POS:
            raise HTTPException(status_code=400, detail="start_pos out of allowed bounds")

        # Decrypt activation tensor (preferred end-to-end encrypted path)
        try:
            if req.encrypted_tensor:
                t_b64, t_shape, t_dtype = decrypt_tensor_for_hop(runtime.keypair.private_key, req.encrypted_tensor)
            else:
                t_b64, t_shape, t_dtype = req.tensor_b64, req.tensor_shape, req.tensor_dtype

            expected_hidden = runtime.layer_slice.manifest.hidden_size
            if (
                len(t_shape) != 3
                or t_shape[0] != 1
                or not (1 <= t_shape[1] <= MAX_SEQ_LEN)
                or t_shape[2] != expected_hidden
            ):
                raise ValueError("Invalid activation tensor shape for this model")

            hidden = deserialize_tensor(
                t_b64,
                t_shape,
                dtype=t_dtype,
                device=runtime.layer_slice.device,
                target_dtype=runtime.layer_slice.param_dtype,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid tensor payload") from exc

        if runtime.latency_ms > 0:
            await asyncio.sleep(runtime.latency_ms / 1000.0)

        effective_sid = str(hop_layer.get("hop_sid") or req.session_id)
        out = await runtime.batch_scheduler.submit(
            hidden,
            session_id=effective_sid,
            start_pos=req.start_pos,
            is_prefill=req.is_prefill,
            sub_layer_start=req.sub_layer_start,
            sub_layer_end=req.sub_layer_end,
        )

        if runtime.malicious:
            out = out + torch.randn_like(out) * 5.0

        seq_len = int(hidden.shape[1])
        runtime.tokens_since_hb += seq_len
        runtime.total_tokens += seq_len

        out_b64, out_shape, out_dtype = serialize_tensor(out, dtype=t_dtype)
        next_url = hop_layer.get("next_url")
        next_pub = hop_layer.get("next_pub")
        next_envelope = hop_layer.get("next_envelope")
        ret_key_b64 = hop_layer.get("ret_key")
        ret_key = base64.b64decode(ret_key_b64, validate=True) if isinstance(ret_key_b64, str) else None

        if next_url and next_envelope:
            safe_next = await runtime.authorize_next_url(str(next_url))
            if next_pub:
                next_enc = encrypt_tensor_for_hop(str(next_pub), out_b64, out_shape, out_dtype)
                next_req = OnionForwardRequest(
                    session_id="opaque",
                    start_pos=req.start_pos,
                    is_prefill=req.is_prefill,
                    onion_envelope=next_envelope,
                    encrypted_tensor=next_enc,
                    tensor_b64="",
                    tensor_shape=[],
                    tensor_dtype=out_dtype,
                )
            else:
                next_req = OnionForwardRequest(
                    session_id=req.session_id,
                    start_pos=req.start_pos,
                    is_prefill=req.is_prefill,
                    onion_envelope=next_envelope,
                    tensor_b64=out_b64,
                    tensor_shape=out_shape,
                    tensor_dtype=out_dtype,
                )

            client = runtime._get_client()
            resp = await client.post(
                f"{safe_next}/forward",
                json=next_req.model_dump(),
                headers=runtime._headers(),
            )
            resp.raise_for_status()
            downstream = ForwardResponse.model_validate(resp.json())

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if ret_key is not None and downstream.encrypted_tensor:
                wrapped_ret = wrap_return_layer(ret_key, downstream.encrypted_tensor.encode("ascii"))
                return ForwardResponse(
                    session_id=downstream.session_id,
                    encrypted_tensor=wrapped_ret,
                    tensor_b64="",
                    tensor_shape=[],
                    tensor_dtype=downstream.tensor_dtype,
                    hops_executed=downstream.hops_executed + 1,
                    elapsed_ms=round(elapsed_ms, 2),
                )

            return ForwardResponse(
                session_id=downstream.session_id,
                tensor_b64=downstream.tensor_b64,
                tensor_shape=downstream.tensor_shape,
                tensor_dtype=downstream.tensor_dtype,
                hops_executed=downstream.hops_executed + 1,
                elapsed_ms=round(elapsed_ms, 2),
            )

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if ret_key is not None and req.encrypted_tensor:
            ret_plain = encode_return_tensor_payload(out_b64, out_shape, out_dtype)
            wrapped_ret = wrap_return_layer(ret_key, ret_plain)
            return ForwardResponse(
                session_id="opaque",
                encrypted_tensor=wrapped_ret,
                tensor_b64="",
                tensor_shape=[],
                tensor_dtype=out_dtype,
                hops_executed=1,
                elapsed_ms=round(elapsed_ms, 2),
            )

        return ForwardResponse(
            session_id=req.session_id,
            tensor_b64=out_b64,
            tensor_shape=out_shape,
            tensor_dtype=out_dtype,
            hops_executed=1,
            elapsed_ms=round(elapsed_ms, 2),
        )

    @app.post("/admin/toggle_offline")
    async def toggle_offline(
        offline: bool = True,
        x_seed_admin_token: str | None = Header(default=None),
    ) -> dict[str, object]:
        _require_seed_admin(x_seed_admin_token)
        runtime.offline = offline
        return {"node_id": runtime.node_id, "offline": runtime.offline}

    @app.post("/admin/toggle_malicious")
    async def toggle_malicious(
        malicious: bool = True,
        x_seed_admin_token: str | None = Header(default=None),
    ) -> dict[str, object]:
        _require_seed_admin(x_seed_admin_token)
        if not runtime.allow_chaos_admin:
            raise HTTPException(status_code=403, detail="Chaos admin toggle is disabled in production")
        runtime.malicious = malicious
        return {"node_id": runtime.node_id, "malicious": runtime.malicious}

    @app.post("/admin/config")
    async def update_config(
        power_limit_pct: int | None = None,
        latency_ms: float | None = None,
        x_seed_admin_token: str | None = Header(default=None),
    ) -> dict[str, object]:
        _require_seed_admin(x_seed_admin_token)
        if power_limit_pct is not None:
            runtime.power_limit_pct = max(5, min(100, power_limit_pct))
        if latency_ms is not None:
            runtime.latency_ms = max(0.0, latency_ms)
        await runtime.send_heartbeat()
        return {
            "node_id": runtime.node_id,
            "power_limit_pct": runtime.power_limit_pct,
            "latency_ms": runtime.latency_ms,
        }

    return app


def _resolve_auto_layers(
    tracker_url: str,
    model_id: str,
    slice_size: int,
    secret: str | None,
) -> tuple[int, int]:
    headers = {"X-Swarm-Secret": secret} if secret else {}
    req = RecommendSliceRequest(model_id=model_id, slice_size=slice_size)
    with httpx.Client(timeout=10.0) as client:
        r = client.post(
            f"{tracker_url.rstrip('/')}/recommend_slice",
            json=req.model_dump(),
            headers=headers,
        )
        r.raise_for_status()
        rec = RecommendSliceResponse.model_validate(r.json())
        return rec.layer_start, rec.layer_end


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="Run a SwarmLM v1.0 Seed Node")
    parser.add_argument("--node-id", default=None, help="Unique node ID (auto-generated if omitted)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--advertise-url", default=None, help="Public/LAN URL advertised to tracker")
    parser.add_argument("--port", type=int, default=0, help="Listen port (auto-selects free port if 0/omitted)")
    parser.add_argument("--tracker", default="http://127.0.0.1:5000")
    parser.add_argument("--layers", default="auto", help="start:end (e.g. 0:10) or 'auto'")
    parser.add_argument("--slice-size", type=int, default=6, help="Layer count when --layers auto")
    parser.add_argument("--mode", choices=["demo", "real"], default="demo")
    parser.add_argument("--hf-model", default="HuggingFaceTB/SmolLM2-135M-Instruct")
    parser.add_argument("--latency-ms", type=float, default=15.0)
    parser.add_argument("--tee", action="store_true")
    parser.add_argument("--malicious", action="store_true")
    parser.add_argument("--power-limit", type=int, default=10)
    parser.add_argument("--secret", default=None, help="Swarm secret (prefer STRATA_SWARM_SECRET env var)")
    args = parser.parse_args()

    if not args.node_id:
        import socket as _sock
        host_tag = (_sock.gethostname() or "seed").strip()[:16]
        args.node_id = f"{host_tag}-{os.urandom(3).hex()}"
    if not args.port or args.port <= 0:
        from swarm_lm.single_instance import find_free_port
        args.port = find_free_port(args.host, 5001)

    secret = args.secret or os.environ.get("STRATA_SWARM_SECRET")
    admin_token = os.environ.get("STRATA_SEED_ADMIN_TOKEN") or base64.urlsafe_b64encode(os.urandom(24)).decode("ascii")
    device = "cuda" if (args.mode == "real" and torch.cuda.is_available()) else "cpu"

    if args.layers == "auto":
        if args.mode == "demo":
            from swarm_lm.model_slice import TinyDemoTransformer

            model_id = TinyDemoTransformer(seed=42).build_manifest().model_id
        else:
            from pathlib import Path
            from huggingface_hub import hf_hub_download
            from transformers import AutoConfig
            from swarm_lm.model_slice import _build_lightweight_hf_manifest

            cfg_path = Path(hf_hub_download(repo_id=args.hf_model, filename="config.json"))
            cfg = AutoConfig.from_pretrained(cfg_path.parent, trust_remote_code=False)
            model_id = _build_lightweight_hf_manifest(args.hf_model, cfg, cfg_path.parent).model_id
        layer_start, layer_end = _resolve_auto_layers(args.tracker, model_id, args.slice_size, secret)
    else:
        start_s, end_s = args.layers.split(":")
        layer_start, layer_end = int(start_s), int(end_s)

    if args.mode == "real":
        layer_slice = HFLayerSlice(args.hf_model, layer_start, layer_end, device=device)
    else:
        layer_slice = TinyLayerSlice(layer_start, layer_end, device="cpu")

    from pathlib import Path as _KeyPath

    safe_nid = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in str(args.node_id))
    cli_sign_kp = SigningKeyPair.load_or_create(_KeyPath.home() / ".strata" / "node_keys" / f"{safe_nid}.ed25519")
    adv_url = args.advertise_url or f"http://{args.host}:{args.port}"
    rt = SeedRuntime(
        node_id=args.node_id,
        url=adv_url,
        tracker_url=args.tracker,
        layer_slice=layer_slice,
        latency_ms=args.latency_ms,
        tee_enabled=args.tee,
        malicious=args.malicious,
        power_limit_pct=args.power_limit,
        secret=secret,
        admin_token=admin_token,
        sign_keypair=cli_sign_kp,
    )
    uvicorn.run(create_seed_app(rt), host=args.host, port=args.port, log_level="warning")
