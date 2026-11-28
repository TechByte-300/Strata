"""Shared in-process multi-host ASGI transport for fast, deterministic P2P integration tests."""

from __future__ import annotations

import httpx
from fastapi import FastAPI

from swarm_lm.client import SwarmClient
from swarm_lm.model_slice import TinyEdgeModel, TinyLayerSlice
from swarm_lm.seed_node import SeedRuntime, create_seed_app
from swarm_lm.tracker import TrackerState, create_tracker_app


class MultiAppASGITransport(httpx.AsyncBaseTransport):
    """Routes httpx requests to multiple FastAPI apps keyed by base URL."""

    def __init__(self, apps: dict[str, FastAPI]) -> None:
        self._transports = {
            url.rstrip("/"): httpx.ASGITransport(app=app) for url, app in apps.items()
        }

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        base = f"{request.url.scheme}://{request.url.host}"
        if request.url.port:
            base += f":{request.url.port}"
        transport = self._transports.get(base)
        if transport is None:
            raise httpx.ConnectError(f"No app registered for {base}")
        return await transport.handle_async_request(request)


async def build_test_swarm(malicious_seed2: bool = False):
    """Spin up Tracker + 4 Seeds (3 primary + 1 backup) + Client in-process."""
    tracker_url = "http://tracker.local:5000"
    tracker_state = TrackerState()
    tracker_app = create_tracker_app(tracker_state)

    apps: dict[str, FastAPI] = {tracker_url: tracker_app}
    shared_client_holder: dict[str, httpx.AsyncClient] = {}

    # We create SeedRuntimes first, attach apps, then bind shared_client
    configs = [
        ("seed-1", "http://seed1.local:5001", 0, 2, 5.0, True, False),
        ("seed-2", "http://seed2.local:5002", 2, 4, 5.0, True, malicious_seed2),
        ("seed-3", "http://seed3.local:5003", 4, 6, 5.0, True, False),
        ("seed-4-backup", "http://seed4.local:5004", 2, 4, 15.0, True, False),
    ]
    runtimes: dict[str, SeedRuntime] = {}
    for node_id, url, start, end, lat, tee, mal in configs:
        rt = SeedRuntime(
            node_id=node_id,
            url=url,
            tracker_url=tracker_url,
            layer_slice=TinyLayerSlice(start, end, device="cpu", seed=42),
            latency_ms=0.0,  # fast tests; tracker still sees declared latency_ms
            tee_enabled=tee,
            malicious=mal,
        )
        rt.latency_ms = 0.0
        runtimes[node_id] = rt
        apps[url] = create_seed_app(rt, enable_background_hb=False)

    transport = MultiAppASGITransport(apps)
    http_client = httpx.AsyncClient(transport=transport, timeout=15.0)

    # Inject shared http_client and register all seeds with distinct declared latencies
    for node_id, _url, _s, _e, declared_lat, _tee, _mal in configs:
        rt = runtimes[node_id]
        rt._external_client = http_client
        rt.latency_ms = declared_lat
        await rt.register_with_tracker()
        rt.latency_ms = 0.0  # avoid sleep during unit test forward pass

    edge_model = TinyEdgeModel(device="cpu", seed=42)
    swarm_client = SwarmClient(
        client_id="test-client",
        tracker_url=tracker_url,
        edge_model=edge_model,
        http_client=http_client,
    )
    return tracker_state, runtimes, swarm_client, http_client
