"""SwarmLM v1.0 Seed Node: persistent HTTP pool, LRU/TTL KV-cache, onion routing, --layers auto, and optional secret."""

from __future__ import annotations

import asyncio
import contextlib
import time

import httpx
import torch
from fastapi import Depends, FastAPI, Header, HTTPException

from swarm_lm.crypto import NodeKeyPair, deserialize_tensor, peel_onion, serialize_tensor
from swarm_lm.model_slice import HFLayerSlice, TinyLayerSlice
from swarm_lm.protocol import (
    ForwardResponse,
    HeartbeatRequest,
    OnionForwardRequest,
    RecommendSliceRequest,
    RecommendSliceResponse,
    SeedRegistration,
)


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
        self.keypair = NodeKeyPair.generate()
        self.tokens_since_hb = 0
        self.total_tokens = 0
        self.offline = False
        self._external_client = http_client
        self._pool: httpx.AsyncClient | None = None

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
            )
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None

    async def register_with_tracker(self) -> None:
        client = self._get_client()
        await client.post(
            f"{self.tracker_url}/manifests",
            json=self.layer_slice.manifest.model_dump(),
            headers=self._headers(),
        )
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
        )
        await client.post(
            f"{self.tracker_url}/register_seed",
            json=reg.model_dump(),
            headers=self._headers(),
        )

    async def send_heartbeat(self) -> None:
        if self.offline:
            return
        delta = self.tokens_since_hb
        self.tokens_since_hb = 0
        client = self._get_client()
        try:
            hb = HeartbeatRequest(
                node_id=self.node_id,
                tokens_processed_delta=delta,
                latency_ms=self.latency_ms,
                power_limit_pct=self.power_limit_pct,
            )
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
        if runtime.secret and x_swarm_secret != runtime.secret:
            raise HTTPException(status_code=401, detail="Invalid or missing X-Swarm-Secret")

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
            "malicious": runtime.malicious,
            "total_tokens": runtime.total_tokens,
        }

    @app.delete("/session/{session_id}")
    async def clear_session(session_id: str) -> dict[str, str]:
        runtime.layer_slice.clear_session(session_id)
        return {"status": "cleared", "session_id": session_id}

    @app.post("/forward", response_model=ForwardResponse)
    async def forward(req: OnionForwardRequest) -> ForwardResponse:
        if runtime.offline:
            raise HTTPException(status_code=503, detail="Seed offline")

        t0 = time.perf_counter()
        try:
            hop_layer = peel_onion(runtime.keypair.private_key, req.onion_envelope)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid onion envelope: {exc}") from exc

        if runtime.latency_ms > 0:
            await asyncio.sleep(runtime.latency_ms / 1000.0)

        hidden = deserialize_tensor(
            req.tensor_b64,
            req.tensor_shape,
            dtype=req.tensor_dtype,
            device=runtime.layer_slice.device,
            target_dtype=runtime.layer_slice.param_dtype,
        )
        out = runtime.layer_slice.forward(
            hidden,
            session_id=req.session_id,
            start_pos=req.start_pos,
            is_prefill=req.is_prefill,
        )

        if runtime.malicious:
            out = out + torch.randn_like(out) * 5.0

        seq_len = int(hidden.shape[1])
        runtime.tokens_since_hb += seq_len
        runtime.total_tokens += seq_len

        out_b64, out_shape, out_dtype = serialize_tensor(out, dtype=req.tensor_dtype)
        next_url = hop_layer.get("next_url")
        next_envelope = hop_layer.get("next_envelope")

        if next_url and next_envelope:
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
                f"{next_url.rstrip('/')}/forward",
                json=next_req.model_dump(),
                headers=runtime._headers(),
            )
            resp.raise_for_status()
            downstream = ForwardResponse.model_validate(resp.json())

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return ForwardResponse(
                session_id=downstream.session_id,
                tensor_b64=downstream.tensor_b64,
                tensor_shape=downstream.tensor_shape,
                tensor_dtype=downstream.tensor_dtype,
                hops_executed=downstream.hops_executed + 1,
                elapsed_ms=round(elapsed_ms, 2),
            )

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return ForwardResponse(
            session_id=req.session_id,
            tensor_b64=out_b64,
            tensor_shape=out_shape,
            tensor_dtype=out_dtype,
            hops_executed=1,
            elapsed_ms=round(elapsed_ms, 2),
        )

    @app.post("/admin/toggle_offline")
    async def toggle_offline(offline: bool = True) -> dict[str, object]:
        runtime.offline = offline
        return {"node_id": runtime.node_id, "offline": runtime.offline}

    @app.post("/admin/toggle_malicious")
    async def toggle_malicious(malicious: bool = True) -> dict[str, object]:
        runtime.malicious = malicious
        return {"node_id": runtime.node_id, "malicious": runtime.malicious}

    @app.post("/admin/config")
    async def update_config(power_limit_pct: int | None = None, latency_ms: float | None = None) -> dict[str, object]:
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
    parser.add_argument("--node-id", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--advertise-url", default=None, help="Public/LAN URL advertised to tracker")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--tracker", default="http://127.0.0.1:5000")
    parser.add_argument("--layers", required=True, help="start:end (e.g. 0:10) or 'auto'")
    parser.add_argument("--slice-size", type=int, default=6, help="Layer count when --layers auto")
    parser.add_argument("--mode", choices=["demo", "real"], default="demo")
    parser.add_argument("--hf-model", default="HuggingFaceTB/SmolLM2-135M-Instruct")
    parser.add_argument("--latency-ms", type=float, default=15.0)
    parser.add_argument("--tee", action="store_true")
    parser.add_argument("--malicious", action="store_true")
    parser.add_argument("--power-limit", type=int, default=10)
    parser.add_argument("--secret", default=None)
    args = parser.parse_args()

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
            cfg = AutoConfig.from_pretrained(cfg_path.parent)
            model_id = _build_lightweight_hf_manifest(args.hf_model, cfg, cfg_path.parent).model_id
        layer_start, layer_end = _resolve_auto_layers(args.tracker, model_id, args.slice_size, args.secret)
    else:
        start_s, end_s = args.layers.split(":")
        layer_start, layer_end = int(start_s), int(end_s)

    if args.mode == "real":
        layer_slice = HFLayerSlice(args.hf_model, layer_start, layer_end, device=device)
    else:
        layer_slice = TinyLayerSlice(layer_start, layer_end, device="cpu")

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
        secret=args.secret,
    )
    uvicorn.run(create_seed_app(rt), host=args.host, port=args.port, log_level="warning")
