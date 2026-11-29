"""One-command launcher for a local SwarmLM v1.0 cluster (auto-detects layers for any HF model)."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path


def _compute_slices(num_layers: int, num_seeds: int, base_latency: float) -> list[tuple[str, int, str, bool, float]]:
    """Split [0..num_layers) evenly across num_seeds + 1 backup seed covering the middle segment."""
    slices: list[tuple[str, int, str, bool, float]] = []
    base = num_layers // num_seeds
    rem = num_layers % num_seeds
    cur = 0
    mid_range = ""

    for i in range(num_seeds):
        span = base + (1 if i < rem else 0)
        nxt = cur + span
        rng = f"{cur}:{nxt}"
        slices.append((f"seed-{i + 1}", 5001 + i, rng, True, base_latency))
        if i == num_seeds // 2:
            mid_range = rng
        cur = nxt

    slices.append((f"seed-{num_seeds + 1}-backup", 5001 + num_seeds, mid_range, True, base_latency + 10.0))
    return slices


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch local SwarmLM v1.0 P2P cluster")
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
        help="Open native desktop application window (WebView2 / standalone app window)",
    )
    args = parser.parse_args()

    # When launched via pythonw.exe (silent desktop shortcut), stdout/stderr are None and
    # child uvicorn processes would crash on sys.stderr.isatty(). Redirect to strata.log
    # and always spawn child services with python.exe + CREATE_NO_WINDOW.
    log_path = Path(__file__).resolve().parent / "strata.log"
    log_file = open(log_path, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file  # type: ignore[assignment]
    if sys.stderr is None:
        sys.stderr = log_file  # type: ignore[assignment]

    worker_python = sys.executable
    if os.name == "nt" and worker_python.lower().endswith("pythonw.exe"):
        candidate = Path(worker_python).with_name("python.exe")
        if candidate.exists():
            worker_python = str(candidate)

    popen_kwargs: dict[str, object] = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    if args.desktop:
        popen_kwargs["stdout"] = log_file
        popen_kwargs["stderr"] = log_file

    hf_cache_dir = Path(__file__).resolve().parent / ".hf_cache"
    hf_cache_dir.mkdir(parents=True, exist_ok=True)
    child_env = os.environ.copy()
    child_env["HF_HOME"] = str(hf_cache_dir)
    os.environ["HF_HOME"] = str(hf_cache_dir)

    if args.mode == "real":
        print(f"[Strata] Читаю конфиг модели {args.hf_model} (без скачивания всех весов) ...")
        from huggingface_hub import hf_hub_download
        from transformers import AutoConfig

        cfg_path = hf_hub_download(repo_id=args.hf_model, filename="config.json")
        cfg = AutoConfig.from_pretrained(Path(cfg_path).parent)
        num_layers = int(cfg.num_hidden_layers)
        print(f"[Strata] Модель готова: {num_layers} слоёв, точечная многопоточная загрузка шардов активна.")
    else:
        num_layers = 6

    slices = _compute_slices(num_layers, max(1, args.num_seeds), args.latency_ms)
    tracker_url = f"http://127.0.0.1:5000"
    db_path = str(Path(__file__).resolve().parent / args.db)

    procs: list[subprocess.Popen[bytes]] = []
    try:
        tracker_cmd = [
            worker_python,
            "-m",
            "swarm_lm.tracker",
            "--host",
            args.host,
            "--port",
            "5000",
            "--db",
            db_path,
        ]
        if args.secret:
            tracker_cmd += ["--secret", args.secret]
        print(f"[Strata] Starting Tracker on http://{args.host}:5000 (DB: {args.db}) ...")
        procs.append(subprocess.Popen(tracker_cmd, env=child_env, **popen_kwargs))  # type: ignore[arg-type]
        time.sleep(1.5)

        for node_id, port, layers, tee, lat in slices:
            cmd = [
                worker_python,
                "-m",
                "swarm_lm.seed_node",
                "--node-id",
                node_id,
                "--host",
                args.host,
                "--advertise-url",
                f"http://127.0.0.1:{port}",
                "--port",
                str(port),
                "--tracker",
                tracker_url,
                "--layers",
                layers,
                "--mode",
                args.mode,
                "--hf-model",
                args.hf_model,
                "--latency-ms",
                str(lat),
            ]
            if tee:
                cmd.append("--tee")
            if args.secret:
                cmd += ["--secret", args.secret]
            print(f"[Strata] Starting {node_id} (layers {layers}) on port {port} ...")
            procs.append(subprocess.Popen(cmd, env=child_env, **popen_kwargs))  # type: ignore[arg-type]

        time.sleep(2.5 if args.mode == "demo" else 4.0)
        ui_cmd = [
            worker_python,
            "-m",
            "swarm_lm.ui.server",
            "--host",
            args.host,
            "--port",
            str(args.ui_port),
            "--tracker",
            tracker_url,
            "--mode",
            args.mode,
            "--hf-model",
            args.hf_model,
            "--dtype",
            args.dtype,
        ]
        if args.secret:
            ui_cmd += ["--secret", args.secret]
        print(f"[Strata] Starting All-in-One UI on http://{args.host}:{args.ui_port} ...")
        procs.append(subprocess.Popen(ui_cmd, env=child_env, **popen_kwargs))  # type: ignore[arg-type]

        ui_url = f"http://127.0.0.1:{args.ui_port}"
        if args.desktop:
            from swarm_lm.desktop import launch_desktop_window

            print(f"\n>>> Launching Strata Desktop ({ui_url}) ...")
            t0 = time.time()
            app_proc = launch_desktop_window(ui_url, title="Strata")
            if app_proc is not None:
                procs.append(app_proc)
                app_proc.wait()
                # If Edge/Chrome handed off to an existing browser process and exited
                # immediately (<3s), keep the local backend alive so the window works!
                if (time.time() - t0) < 3.0:
                    while True:
                        time.sleep(1.0)
            return

        print(f"\n>>> SwarmLM v1.0 готов! Открой: {ui_url} (или запусти с --desktop для окна приложения)\n")
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n[SwarmLM] Останавливаю все узлы...")
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=3)
            except Exception:
                p.kill()


if __name__ == "__main__":
    main()
