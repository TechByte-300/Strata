"""Tests for single-process InProcessCluster and SingleInstanceGuard restart prompt."""

import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from run_swarm import InProcessCluster, _compute_slices
from swarm_lm.single_instance import SingleInstanceGuard


def test_production_real_mode_defaults_to_one_honest_local_node(tmp_path: Path):
    cluster = InProcessCluster(mode="real", db_path=tmp_path / "t.db")
    assert cluster.num_seeds == 1
    assert cluster.include_backup is False
    slices = _compute_slices(28, cluster.num_seeds, 0.0, include_backup=cluster.include_backup)
    assert len(slices) == 1
    assert slices[0][2] == 0 and slices[0][3] == 28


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


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PE Task Manager branding test")
def test_strata_brand_tool_brands_native_python_executable(tmp_path: Path):
    csc = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    if not csc.exists():
        pytest.skip("Windows .NET csc.exe not available")

    repo_root = Path(__file__).resolve().parent.parent
    brand_cs = repo_root / "installer" / "StrataBrandTool.cs"
    icon_ico = repo_root / "swarm_lm" / "ui" / "static" / "strata-icon.ico"
    assert brand_cs.exists()

    base_home = Path(sys.base_prefix)
    base_pythonw = base_home / "pythonw.exe"
    if not base_pythonw.exists():
        pytest.skip("Base pythonw.exe not found")

    # Stage a standalone copy of native pythonw.exe + its runtime DLLs in tmp_path
    strata_exe = tmp_path / "Strata.exe"
    shutil.copy2(base_pythonw, strata_exe)
    for dll_name in (
        "python3.dll",
        "python311.dll",
        "python312.dll",
        "python313.dll",
        "python314.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
    ):
        src_dll = base_home / dll_name
        if src_dll.exists():
            shutil.copy2(src_dll, tmp_path / dll_name)

    brand_exe = tmp_path / "StrataBrandTool.exe"
    csc_cmd = [
        str(csc),
        "/nologo",
        "/platform:x64",
        "/target:exe",
        "/optimize+",
        f"/out:{brand_exe}",
    ]
    if icon_ico.exists():
        csc_cmd.append(f"/win32icon:{icon_ico}")
    csc_cmd.append(str(brand_cs))
    res_compile = subprocess.run(csc_cmd, capture_output=True, text=True, check=False)
    assert res_compile.returncode == 0, res_compile.stdout + res_compile.stderr

    res_brand = subprocess.run([str(brand_exe), str(strata_exe)], capture_output=True, text=True, check=False)
    assert res_brand.returncode == 0, res_brand.stdout + res_brand.stderr

    # Verify Windows FileVersionInfo (what Task Manager reads as process name!)
    ps_info = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            f"$v=(Get-Item '{strata_exe}').VersionInfo; Write-Output ($v.FileDescription + '|' + $v.ProductName)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert ps_info.stdout.strip() == "Strata|Strata"

    # Verify the branded native Strata.exe still executes Python cleanly with ZERO .NET CLR loaded
    out_file = tmp_path / "check.json"
    probe_py = tmp_path / "probe.py"
    probe_py.write_text(
        "import ctypes, json, sys\n"
        "k32 = ctypes.windll.kernel32\n"
        "clr_loaded = bool(k32.GetModuleHandleW('clr.dll') or k32.GetModuleHandleW('mscoree.dll'))\n"
        f"open(r'{out_file}', 'w', encoding='utf-8').write(json.dumps({{'exe': sys.executable, 'clr': clr_loaded}}))\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONHOME"] = str(base_home)
    res_run = subprocess.run([str(strata_exe), str(probe_py)], env=env, capture_output=True, text=True, check=False)
    assert res_run.returncode == 0, f"Strata.exe failed with exit {res_run.returncode}"
    payload = json.loads(out_file.read_text(encoding="utf-8"))
    assert payload["exe"].lower().endswith("strata.exe")
    assert payload["clr"] is False
