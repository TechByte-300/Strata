"""Single-process launcher for Strata Desktop & local P2P cluster (Tracker + Seeds + UI in ONE process)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import torch
import uvicorn

from swarm_lm.model_slice import HFLayerSlice, TinyLayerSlice
from swarm_lm.seed_node import SeedRuntime, create_seed_app
from swarm_lm.single_instance import SingleInstanceGuard, find_free_port
from swarm_lm.tracker import TrackerState, create_tracker_app
from swarm_lm.ui.server import create_ui_app


def _compute_slices(num_layers: int, num_seeds: int, base_latency: float) -> list[tuple[str, int, int, int, bool, float]]:
    """Split [0..num_layers) evenly across num_seeds + 1 backup seed covering the middle segment."""
    slices: list[tuple[str, int, int, int, bool, float]] = []
    base = num_layers // num_seeds
    rem = num_layers % num_seeds
    cur = 0
    mid_start, mid_end = 0, max(1, base)

    for i in range(num_seeds):
        span = base + (1 if i < rem else 0)
        nxt = cur + span
        slices.append((f"seed-{i + 1}", 5001 + i, cur, nxt, True, base_latency))
        if i == num_seeds // 2:
            mid_start, mid_end = cur, nxt
        cur = nxt

    slices.append((f"seed-{num_seeds + 1}-backup", 5001 + num_seeds, mid_start, mid_end, True, base_latency + 10.0))
    return slices


class InProcessCluster:
    """Runs Tracker, Seed nodes, and UI FastAPI servers in ONE background asyncio thread (zero child processes)."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        tracker_port: int = 5000,
        ui_port: int = 8080,
        mode: str = "demo",
        hf_model: str = "HuggingFaceTB/SmolLM2-135M-Instruct",
        num_seeds: int = 3,
        latency_ms: float = 20.0,
        dtype: str = "int8",
        db_path: Path | None = None,
        secret: str | None = None,
    ) -> None:
        self.host = host
        self.tracker_port = find_free_port(host, tracker_port)
        self.ui_port = find_free_port(host, ui_port)
        if self.ui_port == self.tracker_port:
            self.ui_port = find_free_port(host, self.ui_port + 1)

        self.mode = mode
        self.hf_model = hf_model
        self.num_seeds = max(1, num_seeds)
        self.latency_ms = latency_ms
        self.dtype = dtype
        self.db_path = db_path
        self.secret = secret

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._servers: list[uvicorn.Server] = []
        self._tracker_state: TrackerState | None = None
        self._error: BaseException | None = None
        self._ready_event = threading.Event()

    @property
    def tracker_url(self) -> str:
        return f"http://127.0.0.1:{self.tracker_port}"

    @property
    def ui_url(self) -> str:
        return f"http://127.0.0.1:{self.ui_port}"

    def _make_server(self, app: Any, port: int) -> uvicorn.Server:
        cfg = uvicorn.Config(
            app,
            host=self.host,
            port=port,
            log_level="error",
            log_config=None,
            access_log=False,
        )
        srv = uvicorn.Server(cfg)
        srv.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        return srv

    async def _run_all(self) -> None:
        if self.mode == "real":
            from huggingface_hub import hf_hub_download
            from transformers import AutoConfig

            cfg_path = hf_hub_download(repo_id=self.hf_model, filename="config.json")
            cfg = AutoConfig.from_pretrained(Path(cfg_path).parent)
            num_layers = int(cfg.num_hidden_layers)
        else:
            num_layers = 6

        self._tracker_state = TrackerState(db_path=self.db_path, secret=self.secret)
        tracker_app = create_tracker_app(self._tracker_state)
        tracker_srv = self._make_server(tracker_app, self.tracker_port)
        self._servers.append(tracker_srv)

        tasks: list[asyncio.Task[Any]] = [asyncio.create_task(tracker_srv.serve())]

        # Wait for tracker socket to start listening
        for _ in range(40):
            if tracker_srv.started:
                break
            await asyncio.sleep(0.05)

        device = "cuda" if (self.mode == "real" and torch.cuda.is_available()) else "cpu"
        slices = _compute_slices(num_layers, self.num_seeds, self.latency_ms)
        used_ports = {self.tracker_port, self.ui_port}

        for node_id, pref_port, start_l, end_l, tee, lat in slices:
            port = find_free_port(self.host, pref_port)
            while port in used_ports:
                port = find_free_port(self.host, port + 1)
            used_ports.add(port)

            if self.mode == "real":
                layer_slice: TinyLayerSlice | HFLayerSlice = HFLayerSlice(
                    self.hf_model, start_l, end_l, device=device
                )
            else:
                layer_slice = TinyLayerSlice(start_l, end_l, device="cpu")

            rt = SeedRuntime(
                node_id=node_id,
                url=f"http://127.0.0.1:{port}",
                tracker_url=self.tracker_url,
                layer_slice=layer_slice,
                latency_ms=lat,
                tee_enabled=tee,
                secret=self.secret,
            )
            seed_srv = self._make_server(create_seed_app(rt), port)
            self._servers.append(seed_srv)
            tasks.append(asyncio.create_task(seed_srv.serve()))

        ui_app = create_ui_app(
            tracker_url=self.tracker_url,
            mode=self.mode,
            hf_model=self.hf_model,
            tensor_dtype=self.dtype,
            secret=self.secret,
        )
        ui_srv = self._make_server(ui_app, self.ui_port)
        self._servers.append(ui_srv)
        tasks.append(asyncio.create_task(ui_srv.serve()))

        for _ in range(60):
            if ui_srv.started:
                break
            await asyncio.sleep(0.05)

        self._ready_event.set()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._run_all())
        except BaseException as exc:
            self._error = exc
            self._ready_event.set()
        finally:
            with contextlib.suppress(Exception):
                pending = asyncio.all_tasks(loop)
                for t in pending:
                    t.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()
            if self._tracker_state is not None and self._tracker_state.db is not None:
                with contextlib.suppress(Exception):
                    self._tracker_state.db.close()

    def start(self, timeout_sec: float = 25.0) -> None:
        self._thread = threading.Thread(target=self._thread_main, name="strata-cluster", daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=timeout_sec)
        if self._error is not None:
            raise RuntimeError(f"Failed to start Strata cluster: {self._error}") from self._error

        # Confirm UI endpoint is responding
        deadline = time.time() + min(10.0, timeout_sec)
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"{self.ui_url}/api/status", timeout=1.0) as r:
                    if r.status == 200:
                        return
            except Exception:
                time.sleep(0.1)

    def stop(self) -> None:
        for srv in self._servers:
            srv.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch Strata Desktop / single-process P2P cluster")
    parser.add_argument("--mode", choices=["demo", "real"], default="demo")
    parser.add_argument("--hf-model", default="HuggingFaceTB/SmolLM2-135M-Instruct")
    parser.add_argument("--num-seeds", type=int, default=3, help="Number of primary layer segments")
    parser.add_argument("--latency-ms", type=float, default=20.0)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--ui-port", type=int, default=8080)
    parser.add_argument("--dtype", choices=["int8", "float16", "float32"], default="int8")
    parser.add_argument("--db", default="tracker_state.db", help="SQLite DB for tracker quotas")
    parser.add_argument("--secret", default=None, help="Optional X-Swarm-Secret room key")
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Open native desktop application window (pywebview WebView2)",
    )
    args = parser.parse_args()

    app_dir = Path(__file__).resolve().parent
    log_path = app_dir / "strata.log"
    log_file = open(log_path, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = log_file  # type: ignore[assignment]

    # Single-instance guard: if Strata is already running, prompt user to close & restart or focus existing
    guard = SingleInstanceGuard(app_dir=app_dir, ui_port=args.ui_port)
    if args.desktop:
        if not guard.acquire(window_title="Strata"):
            log_file.close()
            return

    cluster = InProcessCluster(
        host=args.host,
        tracker_port=5000,
        ui_port=args.ui_port,
        mode=args.mode,
        hf_model=args.hf_model,
        num_seeds=args.num_seeds,
        latency_ms=args.latency_ms,
        dtype=args.dtype,
        db_path=app_dir / args.db,
        secret=args.secret,
    )

    try:
        print(f"[Strata] Starting in-process cluster (Tracker :{cluster.tracker_port}, UI :{cluster.ui_port}) ...")
        cluster.start(timeout_sec=30.0)
        print(f"[Strata] Ready at {cluster.ui_url} (PID={os.getpid()})")

        if args.desktop:
            from swarm_lm.desktop import launch_desktop_window

            app_proc = launch_desktop_window(cluster.ui_url, title="Strata")
            if app_proc is not None:
                app_proc.wait()
            return

        print(f"\n>>> Strata ready! Open: {cluster.ui_url} (or run with --desktop)\n")
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n[Strata] Shutting down...")
    finally:
        cluster.stop()
        guard.release()
        with contextlib.suppress(Exception):
            log_file.flush()
            log_file.close()
        if args.desktop:
            # Ensure zero lingering background/WebView2 threads keep a zombie process in Task Manager
            os._exit(0)


if __name__ == "__main__":
    main()
