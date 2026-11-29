"""Tests for single-process InProcessCluster and SingleInstanceGuard restart prompt."""

import json
import os
import urllib.request
from pathlib import Path

from run_swarm import InProcessCluster
from swarm_lm.single_instance import SingleInstanceGuard


def test_in_process_cluster_runs_and_stops_cleanly(tmp_path: Path):
    cluster = InProcessCluster(
        host="127.0.0.1",
        tracker_port=15500,
        ui_port=18580,
        mode="demo",
        num_seeds=3,
        latency_ms=0.0,
        db_path=tmp_path / "tracker.db",
    )
    cluster.start(timeout_sec=15.0)
    try:
        with urllib.request.urlopen(f"{cluster.ui_url}/api/status", timeout=3.0) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
        assert data["online"] is True
        assert len(data["seeds"]) == 4  # 3 primary + 1 backup, all in-process!
        assert len(data["models"]) == 1
        assert data["models"][0]["status"] == "ready"
    finally:
        cluster.stop()


def test_single_instance_guard_prompt_cancel_and_restart(tmp_path: Path, monkeypatch):
    mutex = f"Local\\StrataTestMutex_{os.getpid()}_{id(tmp_path)}"
    g1 = SingleInstanceGuard(app_dir=tmp_path, ui_port=19991, mutex_name=mutex)
    assert g1.acquire(prompt_fn=lambda: False) is True
    assert (tmp_path / "strata.pid").exists()

    # Simulate a second launch while first is running: user clicks "No" (cancel)
    prompted = []
    g2 = SingleInstanceGuard(app_dir=tmp_path, ui_port=19991, mutex_name=mutex)
    res_cancel = g2.acquire(prompt_fn=lambda: (prompted.append("asked") or False))
    assert prompted == ["asked"]
    assert res_cancel is False

    # Simulate a second launch where user clicks "Yes" (close existing and reopen)
    terminated_calls = []

    def fake_terminate(pid_file, exclude_pid=None, ports_to_wait=()):
        terminated_calls.append(pid_file)
        g1.release()
        return [99999]

    monkeypatch.setattr("swarm_lm.single_instance.terminate_existing_strata", fake_terminate)
    g3 = SingleInstanceGuard(app_dir=tmp_path, ui_port=19991, mutex_name=mutex)
    res_restart = g3.acquire(prompt_fn=lambda: True)
    assert res_restart is True
    assert len(terminated_calls) == 1

    g3.release()
    assert not (tmp_path / "strata.pid").exists()
