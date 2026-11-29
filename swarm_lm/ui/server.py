"""FastAPI server for the SwarmLM v1.0 All-in-One UI + Multi-Server Lobby + Skills + OpenAI API."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import torch
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from swarm_lm.client import SwarmClient
from swarm_lm.model_slice import (
    EdgeModelInterface,
    HFEdgeModel,
    TinyEdgeModel,
    clear_model_cache,
    get_cache_stats,
)
from swarm_lm.p2p_discovery import (
    DEFAULT_DHT_BOOTSTRAPS,
    DEFAULT_STUN_SERVERS,
    DHTDiscovery,
    discover_public_endpoint,
    generate_p2p_room_invite,
    room_infohash,
)
from swarm_lm.protocol import ChatMessage, LayerBlock, ModelManifest

STATIC_DIR = Path(__file__).parent / "static"


class ChatRequest(BaseModel):
    prompt: str | None = None
    messages: list[ChatMessage] | None = None
    system_prompt: str | None = None
    max_new_tokens: int = 64
    require_tee: bool = False
    spot_check_rate: float = 0.25
    temperature: float = 0.7
    top_p: float = 0.9
    repetition_penalty: float = 1.15
    tensor_dtype: str | None = None


class OpenAIChatRequest(BaseModel):
    model: str = "swarm-lm"
    messages: list[ChatMessage]
    max_tokens: int = 64
    temperature: float = 0.7
    top_p: float = 0.9
    repetition_penalty: float = 1.15
    stream: bool = False


class SeedActionRequest(BaseModel):
    url: str
    value: bool = True


class SeedConfigRequest(BaseModel):
    url: str
    power_limit_pct: int | None = None
    latency_ms: float | None = None


class ServerCreateRequest(BaseModel):
    name: str
    tracker_url: str
    secret: str | None = None
    server_type: str = "private"


class ServerSelectRequest(BaseModel):
    server_id: str


class LobbyAnnounceUIRequest(BaseModel):
    name: str
    architecture: str = "LlamaForCausalLM"
    num_layers: int = 32
    hidden_size: int = 2048
    vocab_size: int = 32000
    host_label: str = "@вы"


class LobbyRecommendUIRequest(BaseModel):
    model_id: str
    slice_size: int = 8


class P2PCreateRoomRequest(BaseModel):
    name: str
    secret: str | None = None


class P2PProbeRequest(BaseModel):
    room_secret: str | None = None
    announce_port: int = 5001
    timeout_sec: float = 2.0


class CacheClearRequest(BaseModel):
    model_name: str | None = None


class NodeStopRequest(BaseModel):
    delete_weights: bool = False
    model_name: str | None = None
    seed_urls: list[str] | None = None


def create_ui_app(
    tracker_url: str = "http://127.0.0.1:5000",
    mode: str = "demo",
    hf_model: str = "HuggingFaceTB/SmolLM2-135M-Instruct",
    tensor_dtype: str = "int8",
    secret: str | None = None,
    edge_model_override: EdgeModelInterface | None = None,
    http_client_override: httpx.AsyncClient | None = None,
    cache_dir: str | Path | None = None,
) -> FastAPI:
    app = FastAPI(title="Strata Desktop UI")
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    if edge_model_override is not None:
        edge_model = edge_model_override
    else:
        device = "cuda" if (mode == "real" and torch.cuda.is_available()) else "cpu"
        if mode == "real":
            edge_model = HFEdgeModel(hf_model, device=device, tensor_dtype=tensor_dtype)
        else:
            edge_model = TinyEdgeModel(device="cpu", tensor_dtype="float32")

    swarm_client = SwarmClient(
        client_id="local-user-client",
        tracker_url=tracker_url,
        edge_model=edge_model,
        secret=secret,
        http_client=http_client_override,
    )

    servers: list[dict[str, Any]] = [
        {
            "id": "default",
            "name": "Приватная сеть" if secret else "Основной рой",
            "tracker_url": tracker_url.rstrip("/"),
            "secret": secret,
            "server_type": "private" if secret else "public",
            "transport": "tracker",
            "invite": f"strata://{tracker_url.rstrip('/')}",
            "builtin": True,
        }
    ]
    active_server_state = {"id": "default"}
    p2p_state: dict[str, Any] = {
        "stun": None,
        "dht": None,
        "stun_servers": [f"{h}:{p}" for h, p in DEFAULT_STUN_SERVERS],
        "dht_bootstraps": [f"{h}:{p}" for h, p in DEFAULT_DHT_BOOTSTRAPS],
    }

    def _active_server() -> dict[str, Any]:
        for srv in servers:
            if srv["id"] == active_server_state["id"]:
                return srv
        return servers[0]

    def _active_headers() -> dict[str, str]:
        srv = _active_server()
        return {"X-Swarm-Secret": srv["secret"]} if srv.get("secret") else {}

    def _public_server_view(srv: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": srv["id"],
            "name": srv["name"],
            "tracker_url": srv["tracker_url"],
            "has_secret": bool(srv.get("secret")),
            "server_type": srv["server_type"],
            "transport": srv.get("transport", "tracker"),
            "invite": srv.get("invite") or f"strata://{srv['tracker_url']}",
            "builtin": bool(srv.get("builtin", False)),
            "active": srv["id"] == active_server_state["id"],
        }

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/servers")
    async def api_list_servers() -> dict[str, Any]:
        return {
            "active_server_id": active_server_state["id"],
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.post("/api/servers")
    async def api_add_server(req: ServerCreateRequest) -> dict[str, Any]:
        name = req.name.strip()
        url = req.tracker_url.strip().rstrip("/")
        if not name or not url:
            raise HTTPException(status_code=422, detail="name and tracker_url are required")
        is_dht = url.startswith("dht://") or url.startswith("strata://dht/")
        sec = req.secret.strip() if req.secret and req.secret.strip() else None
        srv_id = f"srv-{uuid.uuid4().hex[:8]}"
        if is_dht:
            info = generate_p2p_room_invite(name, secret=sec)
            srv = {
                "id": srv_id,
                "name": name,
                "tracker_url": f"dht://{info['infohash'][:16]}",
                "secret": info["secret"],
                "server_type": "private",
                "transport": "dht+stun",
                "invite": info["invite"],
                "builtin": False,
            }
        else:
            srv = {
                "id": srv_id,
                "name": name,
                "tracker_url": url,
                "secret": sec,
                "server_type": "private" if (sec or req.server_type == "private") else "public",
                "transport": "tracker",
                "invite": f"strata://{url}#{sec}" if sec else f"strata://{url}",
                "builtin": False,
            }
            swarm_client.tracker_url = srv["tracker_url"]
            swarm_client.secret = srv["secret"]
        servers.append(srv)
        active_server_state["id"] = srv_id
        return {
            "server": _public_server_view(srv),
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.get("/api/p2p/status")
    async def api_p2p_status() -> dict[str, Any]:
        srv = _active_server()
        room_sec = srv.get("secret") or "public-swarm"
        return {
            "room_infohash": room_infohash(room_sec).hex(),
            "stun": p2p_state["stun"],
            "dht": p2p_state["dht"],
            "stun_servers": p2p_state["stun_servers"],
            "dht_bootstraps": p2p_state["dht_bootstraps"],
        }

    @app.post("/api/p2p/create_room")
    async def api_p2p_create_room(req: P2PCreateRoomRequest) -> dict[str, Any]:
        info = generate_p2p_room_invite(req.name, secret=req.secret)
        srv_id = f"dht-{uuid.uuid4().hex[:8]}"
        srv = {
            "id": srv_id,
            "name": info["name"],
            "tracker_url": f"dht://{info['infohash'][:16]}",
            "secret": info["secret"],
            "server_type": "private",
            "transport": "dht+stun",
            "invite": info["invite"],
            "builtin": False,
        }
        servers.append(srv)
        active_server_state["id"] = srv_id
        return {
            "room": info,
            "server": _public_server_view(srv),
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.post("/api/p2p/probe")
    async def api_p2p_probe(req: P2PProbeRequest) -> dict[str, Any]:
        srv = _active_server()
        room_sec = req.room_secret or srv.get("secret") or "public-swarm"
        stun_res = await discover_public_endpoint(timeout_sec=min(req.timeout_sec, 3.0))
        announce_port = stun_res.public_port or req.announce_port
        dht = DHTDiscovery()
        dht_res = await dht.find_and_announce(
            room_secret=room_sec,
            announce_port=announce_port,
            timeout_sec=min(req.timeout_sec, 3.0),
        )
        p2p_state["stun"] = {
            "ok": stun_res.ok,
            "public_ip": stun_res.public_ip,
            "public_port": stun_res.public_port,
            "local_port": stun_res.local_port,
            "stun_server": stun_res.stun_server,
            "rtt_ms": stun_res.rtt_ms,
            "error": stun_res.error,
        }
        p2p_state["dht"] = {
            "infohash_hex": dht_res.infohash_hex,
            "peers": [f"{ip}:{pt}" for ip, pt in dht_res.peers],
            "contacted_nodes": dht_res.contacted_nodes,
            "announced": dht_res.announced,
            "error": dht_res.error,
        }
        return {"stun": p2p_state["stun"], "dht": p2p_state["dht"]}

    @app.post("/api/servers/select")
    async def api_select_server(req: ServerSelectRequest) -> dict[str, Any]:
        target = next((s for s in servers if s["id"] == req.server_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Server not found")
        active_server_state["id"] = target["id"]
        swarm_client.tracker_url = target["tracker_url"]
        swarm_client.secret = target["secret"]
        return {
            "active_server": _public_server_view(target),
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.delete("/api/servers/{server_id}")
    async def api_delete_server(server_id: str) -> dict[str, Any]:
        target = next((s for s in servers if s["id"] == server_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Server not found")
        if target.get("builtin"):
            raise HTTPException(status_code=400, detail="Cannot delete default server")
        servers.remove(target)
        if active_server_state["id"] == server_id:
            active_server_state["id"] = servers[0]["id"]
            swarm_client.tracker_url = servers[0]["tracker_url"]
            swarm_client.secret = servers[0]["secret"]
        return {
            "active_server_id": active_server_state["id"],
            "servers": [_public_server_view(s) for s in servers],
        }

    @app.get("/api/status")
    async def api_status() -> dict[str, Any]:
        srv = _active_server()
        if srv.get("transport") == "dht+stun":
            dht_info = p2p_state.get("dht") or {}
            data = {
                "online": True,
                "error": None,
                "models": [],
                "seeds": [],
                "audit_log": [],
                "p2p": {
                    "stun": p2p_state["stun"],
                    "dht": dht_info,
                    "room_infohash": room_infohash(srv.get("secret") or "public-swarm").hex(),
                },
                "server_info": {
                    "requires_secret": True,
                    "online_seeds": len(dht_info.get("peers", [])),
                    "total_seeds": len(dht_info.get("peers", [])),
                },
            }
        else:
            client = swarm_client._get_client()
            try:
                r = await client.get(f"{srv['tracker_url']}/status", headers=_active_headers())
                r.raise_for_status()
                data = r.json()
                data["online"] = True
                data["error"] = None
            except Exception as exc:
                data = {
                    "online": False,
                    "error": str(exc),
                    "models": [],
                    "seeds": [],
                    "audit_log": [],
                    "server_info": {
                        "requires_secret": bool(srv.get("secret")),
                        "online_seeds": 0,
                        "total_seeds": 0,
                    },
                }

        data["ui_mode"] = mode
        data["default_dtype"] = edge_model.tensor_dtype
        data["active_model"] = edge_model.manifest.model_dump()
        data["active_server"] = _public_server_view(srv)
        data["servers"] = [_public_server_view(s) for s in servers]
        return data

    @app.post("/api/lobby/announce")
    async def api_lobby_announce(req: LobbyAnnounceUIRequest) -> dict[str, Any]:
        srv = _active_server()
        client = swarm_client._get_client()
        digest = hashlib.sha256(f"{req.name}:{req.architecture}:{req.num_layers}".encode("utf-8")).hexdigest()
        manifest = ModelManifest(
            model_id=f"aimodel:{digest[:16]}",
            name=req.name.strip(),
            architecture=req.architecture.strip(),
            num_layers=max(1, req.num_layers),
            hidden_size=max(64, req.hidden_size),
            vocab_size=max(256, req.vocab_size),
            edge_sha256=digest,
            blocks=[
                LayerBlock(index=i, sha256=hashlib.sha256(f"{digest}:{i}".encode()).hexdigest(), size_bytes=0)
                for i in range(max(1, req.num_layers))
            ],
        )
        r = await client.post(
            f"{srv['tracker_url']}/lobby/announce",
            json={"manifest": manifest.model_dump(), "host_label": req.host_label},
            headers=_active_headers(),
        )
        r.raise_for_status()
        return r.json()

    @app.post("/api/lobby/recommend")
    async def api_lobby_recommend(req: LobbyRecommendUIRequest) -> dict[str, Any]:
        srv = _active_server()
        client = swarm_client._get_client()
        r = await client.post(
            f"{srv['tracker_url']}/recommend_slice",
            json={"model_id": req.model_id, "slice_size": req.slice_size},
            headers=_active_headers(),
        )
        r.raise_for_status()
        data = r.json()
        secret_flag = f" --secret {srv['secret']}" if srv.get("secret") else ""
        data["join_command"] = (
            f".\\.venv\\Scripts\\python.exe -m swarm_lm.seed_node "
            f"--tracker {srv['tracker_url']} --layers {data['layer_start']}:{data['layer_end']}{secret_flag}"
        )
        return data

    @app.post("/api/chat")
    async def api_chat(req: ChatRequest) -> StreamingResponse:
        msgs = [m.model_dump() for m in req.messages] if req.messages else None
        if req.system_prompt and req.system_prompt.strip():
            sys_msg = {"role": "system", "content": req.system_prompt.strip()}
            if msgs is None:
                msgs = [sys_msg, {"role": "user", "content": req.prompt or ""}]
            elif not msgs or msgs[0].get("role") != "system":
                msgs = [sys_msg, *msgs]

        async def _event_stream():
            try:
                async for ev in swarm_client.generate_stream(
                    prompt=None if msgs is not None else req.prompt,
                    messages=msgs,
                    max_new_tokens=req.max_new_tokens,
                    require_tee=req.require_tee,
                    spot_check_rate=req.spot_check_rate,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    repetition_penalty=req.repetition_penalty,
                    tensor_dtype=req.tensor_dtype,
                ):
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            except Exception as exc:
                yield f"data: {json.dumps({'event': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(_event_stream(), media_type="text/event-stream")

    @app.post("/v1/chat/completions")
    async def openai_chat_completions(req: OpenAIChatRequest) -> Any:
        msgs = [m.model_dump() for m in req.messages]
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())
        model_name = edge_model.manifest.name

        if req.stream:
            async def _sse():
                async for ev in swarm_client.generate_stream(
                    messages=msgs,
                    max_new_tokens=req.max_tokens,
                    temperature=req.temperature,
                    top_p=req.top_p,
                    repetition_penalty=req.repetition_penalty,
                ):
                    if ev["event"] == "token" and ev.get("text"):
                        chunk = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_name,
                            "choices": [
                                {"index": 0, "delta": {"content": ev["text"]}, "finish_reason": None}
                            ],
                        }
                        yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
                    elif ev["event"] == "done":
                        end_chunk = {
                            "id": completion_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_name,
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        }
                        yield f"data: {json.dumps(end_chunk, ensure_ascii=False)}\n\n"
                        yield "data: [DONE]\n\n"

            return StreamingResponse(_sse(), media_type="text/event-stream")

        full_text = ""
        tokens_generated = 0
        async for ev in swarm_client.generate_stream(
            messages=msgs,
            max_new_tokens=req.max_tokens,
            temperature=req.temperature,
            top_p=req.top_p,
            repetition_penalty=req.repetition_penalty,
        ):
            if ev["event"] == "done":
                full_text = ev["full_text"]
                tokens_generated = ev["tokens_generated"]

        return {
            "id": completion_id,
            "object": "chat.completion",
            "created": created,
            "model": model_name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": full_text},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"completion_tokens": tokens_generated},
        }

    @app.post("/api/seed/toggle_offline")
    async def api_toggle_offline(req: SeedActionRequest) -> dict[str, Any]:
        client = swarm_client._get_client()
        r = await client.post(
            f"{req.url.rstrip('/')}/admin/toggle_offline",
            params={"offline": req.value},
            headers=_active_headers(),
        )
        r.raise_for_status()
        return r.json()

    @app.post("/api/seed/toggle_malicious")
    async def api_toggle_malicious(req: SeedActionRequest) -> dict[str, Any]:
        client = swarm_client._get_client()
        r = await client.post(
            f"{req.url.rstrip('/')}/admin/toggle_malicious",
            params={"malicious": req.value},
            headers=_active_headers(),
        )
        r.raise_for_status()
        return r.json()

    @app.post("/api/seed/config")
    async def api_seed_config(req: SeedConfigRequest) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if req.power_limit_pct is not None:
            params["power_limit_pct"] = req.power_limit_pct
        if req.latency_ms is not None:
            params["latency_ms"] = req.latency_ms
        client = swarm_client._get_client()
        r = await client.post(
            f"{req.url.rstrip('/')}/admin/config",
            params=params,
            headers=_active_headers(),
        )
        r.raise_for_status()
        return r.json()

    @app.get("/api/cache")
    async def api_cache_stats() -> dict[str, Any]:
        return get_cache_stats(cache_dir=cache_dir)

    @app.post("/api/cache/clear")
    async def api_cache_clear(req: CacheClearRequest | None = None) -> dict[str, Any]:
        target_model = req.model_name if req else None
        return clear_model_cache(cache_dir=cache_dir, model_name=target_model)

    @app.post("/api/node/stop")
    async def api_node_stop(req: NodeStopRequest) -> dict[str, Any]:
        stopped_urls: list[str] = []
        client = swarm_client._get_client()
        for url in req.seed_urls or []:
            try:
                r = await client.post(
                    f"{url.rstrip('/')}/admin/toggle_offline",
                    params={"offline": True},
                    headers=_active_headers(),
                )
                if r.status_code < 400:
                    stopped_urls.append(url)
            except Exception:
                pass

        deleted_weights = False
        freed_bytes = 0
        freed_human = "0 B"
        if req.delete_weights:
            res = clear_model_cache(cache_dir=cache_dir, model_name=req.model_name)
            deleted_weights = True
            freed_bytes = res["freed_bytes"]
            freed_human = res["freed_human"]
            cache = res["cache"]
        else:
            cache = get_cache_stats(cache_dir=cache_dir)

        return {
            "stopped": True,
            "stopped_urls": stopped_urls,
            "deleted_weights": deleted_weights,
            "freed_bytes": freed_bytes,
            "freed_human": freed_human,
            "cache": cache,
        }

    return app


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser(description="Run SwarmLM v1.0 All-in-One UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--tracker", default="http://127.0.0.1:5000")
    parser.add_argument("--mode", choices=["demo", "real"], default="demo")
    parser.add_argument("--hf-model", default="HuggingFaceTB/SmolLM2-135M-Instruct")
    parser.add_argument("--dtype", choices=["int8", "float16", "float32"], default="int8")
    parser.add_argument("--secret", default=None)
    args = parser.parse_args()

    uvicorn.run(
        create_ui_app(
            tracker_url=args.tracker,
            mode=args.mode,
            hf_model=args.hf_model,
            tensor_dtype=args.dtype,
            secret=args.secret,
        ),
        host=args.host,
        port=args.port,
        log_level="warning",
    )
