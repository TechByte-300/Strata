"""Single-process launcher for Strata Desktop & local P2P cluster (Tracker + Seeds + UI in ONE process)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import secrets
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import torch
import uvicorn

from swarm_lm.crypto import SigningKeyPair
from swarm_lm.model_slice import (
    HFEdgeModel,
    HFLayerSlice,
    TinyLayerSlice,
    _model_slug,
    get_model_cache_dir,
)
from swarm_lm.seed_node import SeedRuntime, create_seed_app
from swarm_lm.single_instance import SingleInstanceGuard, find_free_port
from swarm_lm.tracker import TrackerState, create_tracker_app
from swarm_lm.ui.server import create_ui_app


def _local_node_name() -> str:
    try:
        host = socket.gethostname().strip()
        if host:
            return host[:24]
    except Exception:
        pass
    return "local-node"


def _compute_slices(
    num_layers: int,
    num_seeds: int,
    base_latency: float,
    *,
    include_backup: bool = False,
) -> list[tuple[str, int, int, int, bool, float]]:
    """Split [0..num_layers) across local seed node(s).

    In production (`num_seeds=1`, `include_backup=False`), runs ONE honest local node
    representing this PC with zero duplicate memory usage.
    """
    if num_seeds <= 1 and not include_backup:
        return [(_local_node_name(), 5001, 0, num_layers, True, base_latency)]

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

    if include_backup:
        slices.append((f"seed-{num_seeds + 1}-backup", 5001 + num_seeds, mid_start, mid_end, True, base_latency))
    return slices


class InProcessCluster:
    """Runs Tracker, Seed nodes, and UI FastAPI servers in ONE background asyncio thread (zero child processes).

    In production (`mode="real"`), starts instantaneously with ZERO automatic model downloads.
    Models are downloaded/loaded strictly on demand when the user selects one in the UI (or passes `--hf-model`).
    """

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        tracker_port: int = 5000,
        ui_port: int = 8080,
        mode: str = "real",
        hf_model: str | None = None,
        num_seeds: int | None = None,
        include_backup: bool | None = None,
        latency_ms: float = 0.0,
        dtype: str = "float16",
        weight_quant: str = "none",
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
        default_seeds = 3 if mode == "demo" else 1
        self.num_seeds = max(1, num_seeds if num_seeds is not None else default_seeds)
        self.include_backup = (mode == "demo") if include_backup is None else bool(include_backup)
        self.latency_ms = max(0.0, latency_ms)
        self.dtype = dtype
        self.weight_quant = weight_quant
        self.db_path = db_path
        self.secret = secret or os.environ.get("STRATA_SWARM_SECRET")
        self.api_token = os.environ.get("STRATA_API_TOKEN") or secrets.token_urlsafe(32)
        self.seed_admin_token = secrets.token_urlsafe(32)
        self.tracker_admin_token = secrets.token_urlsafe(32)

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._servers: list[uvicorn.Server] = []
        self._seed_servers: list[uvicorn.Server] = []
        self._seed_tasks: list[asyncio.Task[Any]] = []
        self._load_task: asyncio.Task[Any] | None = None
        self._ui_app: Any = None
        self._used_ports: set[int] = {self.tracker_port, self.ui_port}
        self._tracker_state: TrackerState | None = None
        self._error: BaseException | None = None
        self._ready_event = threading.Event()
        self.loading_state: dict[str, Any] = {
            "status": "ready" if mode == "demo" else ("loading" if hf_model else "idle"),
            "model_name": "TinyDemo-6L-Byte" if mode == "demo" else hf_model,
            "message": "Ready" if mode == "demo" else "",
            "progress": 100 if mode == "demo" else 0,
            "error": None,
            "logs": [],
        }

    def _append_load_log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        logs = self.loading_state.setdefault("logs", [])
        logs.append(line)
        if len(logs) > 120:
            del logs[:-120]
        print(f"[Strata] {msg}")

    @property
    def tracker_url(self) -> str:
        return f"http://127.0.0.1:{self.tracker_port}"

    @property
    def ui_url(self) -> str:
        return f"http://127.0.0.1:{self.ui_port}"

    @property
    def desktop_url(self) -> str:
        return f"{self.ui_url}/#strata_token={self.api_token}"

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

    async def _stop_existing_seeds(self) -> None:
        for srv in self._seed_servers:
            srv.should_exit = True
        if self._seed_tasks:
            await asyncio.gather(*self._seed_tasks, return_exceptions=True)
        for srv in self._seed_servers:
            if srv in self._servers:
                self._servers.remove(srv)
        self._seed_servers.clear()
        self._seed_tasks.clear()
        self._used_ports = {self.tracker_port, self.ui_port}
        if self._tracker_state is not None:
            self._tracker_state.seeds.clear()

    async def request_load_model(self, model_name: str, dtype: str | None = None) -> dict[str, Any]:
        """Trigger on-demand downloading & loading of a HuggingFace model in the background."""
        clean_name = model_name.strip()
        if not clean_name:
            raise ValueError("model_name is required")
        if self._load_task is not None and not self._load_task.done():
            raise RuntimeError("A model is already loading")

        target_dtype = dtype or self.dtype
        self.hf_model = clean_name
        self.dtype = target_dtype
        self.loading_state.update(
            status="loading",
            model_name=clean_name,
            progress=5,
            message=f"Preparing {clean_name}...",
            error=None,
            logs=[],
        )
        self._append_load_log(f"Load requested: {clean_name} (dtype={target_dtype})")
        self._load_task = asyncio.create_task(self._boot_real_model_and_seeds(clean_name, target_dtype))
        return dict(self.loading_state)

    async def request_unload_model(
        self,
        model_id: str | None = None,
        model_name: str | None = None,
    ) -> dict[str, Any]:
        """Unload/remove a model from active work, stop its local seeds, and free RAM/VRAM."""
        target_id = (model_id or "").strip() or None
        target_name = (model_name or "").strip() or None

        cur_name = (self.loading_state.get("model_name") or self.hf_model or "").strip()
        is_active = (not target_id and not target_name) or (
            bool(target_name and cur_name and target_name.lower() == cur_name.lower())
        )

        # Resolve model_id -> model_name via tracker if needed
        if not is_active and target_id and self._tracker_state is not None:
            m = self._tracker_state.manifests.get(target_id)
            if m and cur_name and m.name.lower() == cur_name.lower():
                is_active = True

        if is_active:
            if self._load_task is not None and not self._load_task.done():
                self._load_task.cancel()
                with contextlib.suppress(BaseException):
                    await self._load_task
                self._load_task = None
            await self._stop_existing_seeds()
            self.hf_model = None
            if self._ui_app is not None and hasattr(self._ui_app.state, "clear_edge_model"):
                self._ui_app.state.clear_edge_model()
            self.loading_state.update(
                status="idle",
                model_name=None,
                progress=0,
                message="",
                error=None,
            )

        removed_ids: list[str] = []
        if self._tracker_state is not None:
            if target_id:
                if self._tracker_state.remove_manifest(target_id):
                    removed_ids.append(target_id)
            if target_name:
                matching = [
                    mid
                    for mid, mf in list(self._tracker_state.manifests.items())
                    if mf.name.lower() == target_name.lower()
                ]
                for mid in matching:
                    if self._tracker_state.remove_manifest(mid):
                        removed_ids.append(mid)
            if not target_id and not target_name:
                for mid in list(self._tracker_state.manifests.keys()):
                    if self._tracker_state.remove_manifest(mid):
                        removed_ids.append(mid)

        return {
            "status": "unloaded",
            "unloaded_active": is_active,
            "removed_model_ids": removed_ids,
            "loading": dict(self.loading_state),
        }

    async def _boot_real_model_and_seeds(self, model_name: str, dtype: str) -> None:
        """Download (if not cached) and load HuggingFace edge + layer slices on demand."""
        try:
            self._append_load_log("Stopping previous local seed nodes (if any)...")
            await self._stop_existing_seeds()
            self.loading_state.update(
                status="loading",
                model_name=model_name,
                progress=10,
                message=f"Fetching config for {model_name}...",
                error=None,
            )

            def _fetch_num_layers() -> int:
                from huggingface_hub import hf_hub_download
                from transformers import AutoConfig

                local_dir = get_model_cache_dir() / _model_slug(model_name)
                local_dir.mkdir(parents=True, exist_ok=True)
                self._append_load_log(f"Cache dir: {local_dir}")
                try:
                    cfg_path = hf_hub_download(
                        repo_id=model_name,
                        filename="config.json",
                        local_dir=str(local_dir),
                    )
                except Exception as exc:
                    msg = str(exc)
                    if "404" in msg or "Entry Not Found" in msg or "config.json" in msg:
                        raise ValueError(
                            f"Repository '{model_name}' has no config.json (GGUF-only repo). "
                            "Strata P2P layer sharding requires a safetensors HuggingFace repo."
                        ) from exc
                    raise
                cfg = AutoConfig.from_pretrained(Path(cfg_path).parent, trust_remote_code=False)
                layers = int(getattr(cfg, "num_hidden_layers", 0) or getattr(getattr(cfg, "text_config", None), "num_hidden_layers", 0) or 0)
                if layers <= 0:
                    raise ValueError(f"Could not determine num_hidden_layers in config.json for {model_name}")
                arch = getattr(cfg, "model_type", "unknown")
                self._append_load_log(f"Config loaded: arch={arch}, layers={layers}")
                return layers

            num_layers = await asyncio.to_thread(_fetch_num_layers)
            device = "cuda" if torch.cuda.is_available() else "cpu"
            self._append_load_log(f"Compute device: {device}")

            dl_start = time.monotonic()

            def _make_progress_cb(base_pct: int, span_pct: int, phase: str):
                def _cb(done_bytes: int, total_bytes: int, fname: str) -> None:
                    frac = (done_bytes / total_bytes) if total_bytes > 0 else 0.0
                    pct = min(base_pct + span_pct, base_pct + int(frac * span_pct))
                    mb_done = done_bytes / (1024 * 1024)
                    if total_bytes > 0:
                        mb_tot = total_bytes / (1024 * 1024)
                        elapsed = max(0.2, time.monotonic() - dl_start)
                        spd = mb_done / elapsed
                        msg = f"{phase}: {fname} ({mb_done:.0f} / {mb_tot:.0f} MB · {spd:.1f} MB/s)"
                    else:
                        msg = f"{phase}: {fname} ({mb_done:.0f} MB)"
                    self.loading_state.update(progress=pct, message=msg)

                return _cb

            self.loading_state.update(
                progress=18,
                message=f"Loading tokenizer & edge layers ({model_name})...",
            )
            self._append_load_log(f"Loading edge model (embed_tokens + lm_head) for {model_name}...")
            edge_model = await asyncio.to_thread(
                HFEdgeModel,
                model_name,
                device=device,
                tensor_dtype=dtype,
                progress_cb=_make_progress_cb(18, 30, "Edge"),
                log_cb=self._append_load_log,
            )
            if self._ui_app is not None:
                self._ui_app.state.set_edge_model(edge_model)
            self._append_load_log("Edge model ready.")

            slices = _compute_slices(
                num_layers,
                self.num_seeds,
                self.latency_ms,
                include_backup=self.include_backup,
            )
            total_slices = len(slices)

            for idx, (node_id, pref_port, start_l, end_l, tee, lat) in enumerate(slices, start=1):
                base_p = 50 + int(((idx - 1) / max(1, total_slices)) * 45)
                span_p = max(5, int(45 / max(1, total_slices)))
                self.loading_state.update(
                    progress=base_p,
                    message=f"Loading shard {idx}/{total_slices}: layers [{start_l}..{end_l})...",
                )
                self._append_load_log(f"Loading seed shard {idx}/{total_slices}: {node_id} layers [{start_l}..{end_l})...")
                port = find_free_port(self.host, pref_port)
                while port in self._used_ports:
                    port = find_free_port(self.host, port + 1)
                self._used_ports.add(port)

                layer_slice = await asyncio.to_thread(
                    HFLayerSlice,
                    model_name,
                    start_l,
                    end_l,
                    device=device,
                    progress_cb=_make_progress_cb(base_p, span_p, f"Shard {idx}/{total_slices}"),
                    log_cb=self._append_load_log,
                    weight_quant=self.weight_quant,
                )
                safe_nid = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in node_id)
                key_path = Path.home() / ".strata" / "node_keys" / f"{safe_nid}.ed25519"
                node_sign_kp = SigningKeyPair.load_or_create(key_path)
                if self._tracker_state is not None and self._tracker_state.db is not None:
                    # Migrate legacy ephemeral key in local tracker DB so restarts never hit 403
                    self._tracker_state.db.rebind_local_key(node_id, node_sign_kp.public_key_b64)
                rt = SeedRuntime(
                    node_id=node_id,
                    url=f"http://127.0.0.1:{port}",
                    tracker_url=self.tracker_url,
                    layer_slice=layer_slice,
                    latency_ms=lat,
                    tee_enabled=tee,
                    secret=self.secret,
                    admin_token=self.seed_admin_token,
                    sign_keypair=node_sign_kp,
                )
                seed_srv = self._make_server(create_seed_app(rt), port)
                self._servers.append(seed_srv)
                self._seed_servers.append(seed_srv)
                self._seed_tasks.append(asyncio.create_task(seed_srv.serve()))
                self._append_load_log(f"Seed {node_id} serving on 127.0.0.1:{port}")

            self.loading_state.update(
                status="ready",
                model_name=model_name,
                progress=100,
                message="Ready",
                error=None,
            )
            self._append_load_log(f"Model ready: {model_name} ({num_layers} layers, dtype={dtype}, device={device})")
        except asyncio.CancelledError:
            self._append_load_log(f"Loading cancelled by user for {model_name}.")
            self.loading_state.update(status="idle", model_name=None, progress=0, message="", error=None)
            raise
        except BaseException as exc:
            self._append_load_log(f"ERROR: {exc}")
            self.loading_state.update(
                status="error",
                model_name=model_name,
                progress=0,
                message=f"Failed to load {model_name}: {exc}",
                error=str(exc),
            )

    async def _run_all(self) -> None:
        self._tracker_state = TrackerState(
            db_path=self.db_path,
            secret=self.secret,
            admin_token=self.tracker_admin_token,
        )
        tracker_app = create_tracker_app(self._tracker_state)
        tracker_srv = self._make_server(tracker_app, self.tracker_port)
        self._servers.append(tracker_srv)

        tasks: list[asyncio.Task[Any]] = [asyncio.create_task(tracker_srv.serve())]

        for _ in range(40):
            if tracker_srv.started:
                break
            await asyncio.sleep(0.05)

        if self.mode == "real":
            # Start UI IMMEDIATELY with ZERO automatic downloads!
            ui_app = create_ui_app(
                tracker_url=self.tracker_url,
                mode="real",
                hf_model=self.hf_model or "",
                tensor_dtype=self.dtype,
                secret=self.secret,
                defer_model_load=True,
                loading_state=self.loading_state,
                on_load_model=self.request_load_model,
                on_unload_model=self.request_unload_model,
                api_token=self.api_token,
                local_seed_admin_token=self.seed_admin_token,
                tracker_admin_token=self.tracker_admin_token,
                strict_workspace_roots=True,
                enforce_localhost_host=(self.host in ("127.0.0.1", "localhost", "::1")),
            )
            self._ui_app = ui_app
            ui_srv = self._make_server(ui_app, self.ui_port)
            self._servers.append(ui_srv)
            tasks.append(asyncio.create_task(ui_srv.serve()))

            for _ in range(60):
                if ui_srv.started:
                    break
                await asyncio.sleep(0.05)

            self._ready_event.set()
            if self.hf_model:
                # Only load on startup if user explicitly passed --hf-model via CLI
                self._load_task = asyncio.create_task(self._boot_real_model_and_seeds(self.hf_model, self.dtype))
            await asyncio.gather(*tasks, return_exceptions=True)
            return

        # Test/synthetic demo mode (synchronous startup for unit tests)
        num_layers = 6
        slices = _compute_slices(
            num_layers,
            self.num_seeds,
            self.latency_ms,
            include_backup=self.include_backup,
        )

        for node_id, pref_port, start_l, end_l, tee, lat in slices:
            port = find_free_port(self.host, pref_port)
            while port in self._used_ports:
                port = find_free_port(self.host, port + 1)
            self._used_ports.add(port)

            layer_slice = TinyLayerSlice(start_l, end_l, device="cpu")
            safe_nid = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in node_id)
            key_path = Path.home() / ".strata" / "node_keys" / f"{safe_nid}.ed25519"
            node_sign_kp = SigningKeyPair.load_or_create(key_path)
            if self._tracker_state is not None and self._tracker_state.db is not None:
                self._tracker_state.db.rebind_local_key(node_id, node_sign_kp.public_key_b64)
            rt = SeedRuntime(
                node_id=node_id,
                url=f"http://127.0.0.1:{port}",
                tracker_url=self.tracker_url,
                layer_slice=layer_slice,
                latency_ms=lat,
                tee_enabled=tee,
                secret=self.secret,
                admin_token=self.seed_admin_token,
                sign_keypair=node_sign_kp,
            )
            seed_srv = self._make_server(create_seed_app(rt), port)
            self._servers.append(seed_srv)
            self._seed_servers.append(seed_srv)
            t_seed = asyncio.create_task(seed_srv.serve())
            self._seed_tasks.append(t_seed)
            tasks.append(t_seed)

        ui_app = create_ui_app(
            tracker_url=self.tracker_url,
            mode="demo",
            hf_model=self.hf_model or "",
            tensor_dtype=self.dtype,
            secret=self.secret,
            loading_state=self.loading_state,
            on_unload_model=self.request_unload_model,
            api_token=self.api_token,
            local_seed_admin_token=self.seed_admin_token,
            tracker_admin_token=self.tracker_admin_token,
            strict_workspace_roots=True,
            enforce_localhost_host=(self.host in ("127.0.0.1", "localhost", "::1")),
        )
        self._ui_app = ui_app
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
    parser.add_argument("--mode", choices=["real", "demo"], default="real")
    parser.add_argument(
        "--hf-model",
        default=None,
        help="Optional HuggingFace repo to preload on startup (default: none — models load on demand)",
    )
    parser.add_argument(
        "--num-seeds",
        type=int,
        default=None,
        help="Number of local layer segments (default: 1 honest local node in real mode, 3 in demo tests)",
    )
    parser.add_argument("--latency-ms", type=float, default=0.0)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--ui-port", type=int, default=8080)
    parser.add_argument("--dtype", choices=["float16", "float32", "int8"], default="float16")
    parser.add_argument(
        "--weight-quant",
        choices=["none", "int8", "nf4"],
        default="none",
        help="Optional seed weight quantization (default: none — full FP16/FP32)",
    )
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
        weight_quant=args.weight_quant,
        db_path=app_dir / args.db,
        secret=args.secret,
    )

    try:
        print(f"[Strata] Starting in-process cluster (Tracker :{cluster.tracker_port}, UI :{cluster.ui_port}) ...")
        cluster.start(timeout_sec=30.0)
        print(f"[Strata] Ready at {cluster.ui_url} (PID={os.getpid()})")

        if args.desktop:
            from swarm_lm.desktop import launch_desktop_window

            app_proc = launch_desktop_window(cluster.desktop_url, title="Strata")
            if app_proc is not None:
                app_proc.wait()
            return

        print(f"\n>>> Strata ready! Open: {cluster.desktop_url} (or run with --desktop)\n")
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
            os._exit(0)


if __name__ == "__main__":
    main()
