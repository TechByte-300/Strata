"""Real-time hardware detection (GPU/VRAM, CPU, RAM) and persistent resource allocation limits for Strata."""

from __future__ import annotations

import ctypes
import json
import os
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

import torch

_RESOURCES_FILE = Path.home() / ".strata" / "resources.json"
_LAST_CPU_TIMES: tuple[int, int, int] | None = None
_GPU_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_STATIC_GPU_REGISTRY_CACHE: list[dict[str, Any]] | None = None


def _bytes_to_gb(num_bytes: int | float) -> float:
    return round(max(0.0, float(num_bytes)) / (1024.0**3), 2)


def _mb_to_gb(num_mb: int | float) -> float:
    return round(max(0.0, float(num_mb)) / 1024.0, 2)


# ------------------------------------------------------------------
# CPU detection & live utilization (zero external dependencies)
# ------------------------------------------------------------------


def _get_cpu_brand_name() -> str:
    if os.name == "nt":
        try:
            import winreg  # type: ignore[import-not-found]

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if name and str(name).strip():
                    return " ".join(str(name).strip().split())
        except Exception:
            pass
    else:
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            try:
                for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.lower().startswith("model name"):
                        parts = line.split(":", 1)
                        if len(parts) == 2 and parts[1].strip():
                            return " ".join(parts[1].strip().split())
            except Exception:
                pass
    proc = platform.processor() or platform.machine() or "CPU"
    return proc.strip()


def _win_get_system_times() -> tuple[int, int, int] | None:
    if os.name != "nt":
        return None
    try:
        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        ok = ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle),
            ctypes.byref(kernel),
            ctypes.byref(user),
        )
        if not ok:
            return None

        def _ft_int(ft: FILETIME) -> int:
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

        return _ft_int(idle), _ft_int(kernel), _ft_int(user)
    except Exception:
        return None


def _get_cpu_usage_pct() -> float:
    global _LAST_CPU_TIMES
    if os.name == "nt":
        cur = _win_get_system_times()
        if cur is None:
            return 0.0
        prev = _LAST_CPU_TIMES
        if prev is None:
            _LAST_CPU_TIMES = cur
            time.sleep(0.05)
            cur2 = _win_get_system_times()
            if cur2 is None:
                return 0.0
            prev = cur
            cur = cur2
        _LAST_CPU_TIMES = cur
        d_idle = cur[0] - prev[0]
        d_kernel = cur[1] - prev[1]
        d_user = cur[2] - prev[2]
        total = d_kernel + d_user
        if total <= 0:
            return 0.0
        busy = max(0, total - d_idle)
        return round(min(100.0, max(0.0, (busy / total) * 100.0)), 1)

    try:
        load1 = os.getloadavg()[0]
        cores = max(1, os.cpu_count() or 1)
        return round(min(100.0, max(0.0, (load1 / cores) * 100.0)), 1)
    except Exception:
        return 0.0


def detect_cpu() -> dict[str, Any]:
    logical = max(1, os.cpu_count() or 1)
    return {
        "name": _get_cpu_brand_name(),
        "logical_cores": logical,
        "torch_threads": int(torch.get_num_threads()),
        "usage_pct": _get_cpu_usage_pct(),
        "arch": platform.machine() or "x86_64",
    }


# ------------------------------------------------------------------
# RAM detection & process RSS (zero external dependencies)
# ------------------------------------------------------------------


def _get_process_rss_bytes() -> int:
    if os.name == "nt":
        try:
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_uint32),
                    ("PageFaultCount", ctypes.c_uint32),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(pmc)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            psapi = ctypes.windll.psapi
            psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
            psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            hproc = k32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(hproc, ctypes.byref(pmc), pmc.cb):
                return int(pmc.WorkingSetSize)
        except Exception:
            return 0
    else:
        status = Path("/proc/self/status")
        if status.exists():
            try:
                for line in status.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("VmRSS:"):
                        kb = int(line.split()[1])
                        return kb * 1024
            except Exception:
                pass
    return 0


def detect_ram() -> dict[str, Any]:
    total_b = 0
    avail_b = 0

    if os.name == "nt":
        try:
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_uint32),
                    ("dwMemoryLoad", ctypes.c_uint32),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            ms = MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(ms)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                total_b = int(ms.ullTotalPhys)
                avail_b = int(ms.ullAvailPhys)
        except Exception:
            pass
    else:
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            try:
                vals: dict[str, int] = {}
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    parts = line.split(":")
                    if len(parts) == 2:
                        num = parts[1].strip().split()[0]
                        if num.isdigit():
                            vals[parts[0].strip()] = int(num) * 1024
                total_b = vals.get("MemTotal", 0)
                avail_b = vals.get("MemAvailable", vals.get("MemFree", 0))
            except Exception:
                pass

    used_b = max(0, total_b - avail_b)
    used_pct = round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
    proc_b = _get_process_rss_bytes()

    return {
        "total_gb": _bytes_to_gb(total_b),
        "used_gb": _bytes_to_gb(used_b),
        "free_gb": _bytes_to_gb(avail_b),
        "used_pct": used_pct,
        "process_gb": _bytes_to_gb(proc_b),
    }


# ------------------------------------------------------------------
# GPU / VRAM detection (CUDA -> nvidia-smi -> Windows Display Registry)
# ------------------------------------------------------------------


def _detect_gpus_nvidia_smi() -> list[dict[str, Any]]:
    creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,memory.total,memory.used,memory.free,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=1.8,
            creationflags=creationflags,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        gpus: list[dict[str, Any]] = []
        for line in res.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 5:
                continue
            try:
                idx = int(parts[0])
                name = parts[1]
                total_mb = float(parts[2])
                used_mb = float(parts[3])
                free_mb = float(parts[4])
                util_pct = float(parts[5]) if len(parts) >= 6 and parts[5].replace(".", "", 1).isdigit() else None
            except ValueError:
                continue
            used_pct = round((used_mb / total_mb) * 100.0, 1) if total_mb > 0 else 0.0
            gpus.append(
                {
                    "index": idx,
                    "name": name,
                    "vendor": "NVIDIA",
                    "total_vram_gb": _mb_to_gb(total_mb),
                    "used_vram_gb": _mb_to_gb(used_mb),
                    "free_vram_gb": _mb_to_gb(free_mb),
                    "used_pct": used_pct,
                    "utilization_pct": util_pct,
                    "source": "nvidia-smi",
                }
            )
        return gpus
    except Exception:
        return []


def _detect_gpus_windows_registry() -> list[dict[str, Any]]:
    """Instant (<2ms) 64-bit VRAM & GPU model detection from Windows Display class registry."""
    global _STATIC_GPU_REGISTRY_CACHE
    if _STATIC_GPU_REGISTRY_CACHE is not None:
        return [dict(g) for g in _STATIC_GPU_REGISTRY_CACHE]
    if os.name != "nt":
        return []
    gpus: list[dict[str, Any]] = []
    try:
        import winreg  # type: ignore[import-not-found]

        base = r"SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
            idx = 0
            for i in range(16):
                sub = f"{i:04d}"
                try:
                    with winreg.OpenKey(root, sub) as k:
                        try:
                            desc, _ = winreg.QueryValueEx(k, "DriverDesc")
                        except OSError:
                            continue
                        name = str(desc).strip()
                        if not name or "microsoft basic" in name.lower() or "indirect display" in name.lower():
                            continue
                        vram_bytes = 0
                        for val_name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw_val, _ = winreg.QueryValueEx(k, val_name)
                                if isinstance(raw_val, int):
                                    vram_bytes = raw_val
                                elif isinstance(raw_val, (bytes, bytearray)) and len(raw_val) >= 4:
                                    vram_bytes = int.from_bytes(raw_val[:8], "little", signed=False)
                                if vram_bytes > 0:
                                    break
                            except OSError:
                                continue

                        low = name.lower()
                        vendor = (
                            "NVIDIA"
                            if "nvidia" in low or "geforce" in low or "rtx" in low or "gtx" in low
                            else "AMD"
                            if "amd" in low or "radeon" in low
                            else "Intel"
                            if "intel" in low
                            else "GPU"
                        )
                        gpus.append(
                            {
                                "index": idx,
                                "name": name,
                                "vendor": vendor,
                                "total_vram_gb": _bytes_to_gb(vram_bytes),
                                "used_vram_gb": None,
                                "free_vram_gb": None,
                                "used_pct": None,
                                "utilization_pct": None,
                                "source": "winreg",
                            }
                        )
                        idx += 1
                except OSError:
                    continue
    except Exception:
        pass

    # Prefer discrete / larger VRAM GPUs first
    gpus.sort(key=lambda g: (g.get("vendor") in ("NVIDIA", "AMD"), g.get("total_vram_gb") or 0.0), reverse=True)
    _STATIC_GPU_REGISTRY_CACHE = [dict(g) for g in gpus]
    return gpus


def _is_rocm_runtime() -> bool:
    return bool(getattr(getattr(torch, "version", None), "hip", None))


def _is_directml_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("torch_directml") is not None
    except Exception:
        return False


def _detect_gpus_rocm_smi() -> list[dict[str, Any]]:
    """Detect AMD Radeon / Instinct GPUs via `rocm-smi` when ROCm CLI tools are installed."""
    creationflags = 0x08000000 if os.name == "nt" else 0
    try:
        res = subprocess.run(
            ["rocm-smi", "--showproductname", "--showmeminfo", "vram", "--showuse", "--json"],
            capture_output=True,
            text=True,
            timeout=1.8,
            creationflags=creationflags,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        raw = json.loads(res.stdout)
        if not isinstance(raw, dict):
            return []
        gpus: list[dict[str, Any]] = []
        idx = 0
        for key, info in raw.items():
            if not str(key).lower().startswith("card") or not isinstance(info, dict):
                continue
            name = str(
                info.get("Card series")
                or info.get("Card model")
                or info.get("Card SKU")
                or "AMD Radeon GPU"
            ).strip()
            total_b = int(info.get("VRAM Total Memory (B)") or 0)
            used_b = int(info.get("VRAM Total Used Memory (B)") or 0)
            free_b = max(0, total_b - used_b)
            util_raw = str(info.get("GPU use (%)") or "").strip().rstrip("%")
            util_pct = float(util_raw) if util_raw.replace(".", "", 1).isdigit() else None
            used_pct = round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
            gpus.append(
                {
                    "index": idx,
                    "name": name,
                    "vendor": "AMD",
                    "total_vram_gb": _bytes_to_gb(total_b),
                    "used_vram_gb": _bytes_to_gb(used_b),
                    "free_vram_gb": _bytes_to_gb(free_b),
                    "used_pct": used_pct,
                    "utilization_pct": util_pct,
                    "cuda": False,
                    "rocm": _is_rocm_runtime(),
                    "backend": "rocm" if _is_rocm_runtime() else "rocm-smi",
                    "source": "rocm-smi",
                }
            )
            idx += 1
        return gpus
    except Exception:
        return []


def detect_gpus(force_refresh: bool = False) -> list[dict[str, Any]]:
    now = time.time()
    if not force_refresh and _GPU_CACHE["data"] is not None and (now - _GPU_CACHE["ts"]) < 2.0:
        return [dict(g) for g in _GPU_CACHE["data"]]

    gpus: list[dict[str, Any]] = []
    is_rocm = _is_rocm_runtime()
    dml_ok = _is_directml_available()

    # 1. PyTorch CUDA / AMD ROCm (HIP) live query
    if torch.cuda.is_available():
        try:
            count = torch.cuda.device_count()
            for i in range(count):
                props = torch.cuda.get_device_properties(i)
                dev_name = str(props.name)
                low_name = dev_name.lower()
                vendor = "AMD" if (is_rocm or "amd" in low_name or "radeon" in low_name or "instinct" in low_name) else "NVIDIA"
                total_b = int(props.total_memory)
                try:
                    free_b, total_info_b = torch.cuda.mem_get_info(i)
                    if total_info_b > 0:
                        total_b = int(total_info_b)
                    used_b = max(0, total_b - int(free_b))
                except Exception:
                    used_b = int(torch.cuda.memory_allocated(i))
                    free_b = max(0, total_b - used_b)
                proc_b = int(torch.cuda.memory_allocated(i))
                used_pct = round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
                gpus.append(
                    {
                        "index": i,
                        "name": dev_name,
                        "vendor": vendor,
                        "total_vram_gb": _bytes_to_gb(total_b),
                        "used_vram_gb": _bytes_to_gb(used_b),
                        "free_vram_gb": _bytes_to_gb(free_b),
                        "process_vram_gb": _bytes_to_gb(proc_b),
                        "used_pct": used_pct,
                        "utilization_pct": None,
                        "cuda": not is_rocm,
                        "rocm": is_rocm,
                        "backend": "rocm" if is_rocm else "cuda",
                        "source": "rocm" if is_rocm else "cuda",
                    }
                )
        except Exception:
            pass

    # 2. Enrich or detect via nvidia-smi / rocm-smi (works even when CPU-only PyTorch is installed)
    smi_gpus = _detect_gpus_nvidia_smi()
    if not gpus and smi_gpus:
        for sg in smi_gpus:
            sg["cuda"] = False
            sg["rocm"] = False
            sg["backend"] = "nvidia-smi"
            gpus.append(sg)
    elif gpus and smi_gpus and not is_rocm:
        for g in gpus:
            match = next((s for s in smi_gpus if s["index"] == g["index"]), None)
            if match and match.get("utilization_pct") is not None:
                g["utilization_pct"] = match["utilization_pct"]

    if not gpus:
        rocm_gpus = _detect_gpus_rocm_smi()
        if rocm_gpus:
            gpus.extend(rocm_gpus)

    # 3. Windows Registry fallback (AMD Radeon / Intel Arc / non-NVIDIA adapters)
    if not gpus:
        reg_gpus = _detect_gpus_windows_registry()
        for rg in reg_gpus:
            rg["cuda"] = False
            rg["rocm"] = False
            rg["directml"] = dml_ok and rg.get("vendor") in ("AMD", "Intel", "NVIDIA")
            rg["backend"] = "directml" if rg["directml"] else "cpu_fallback"
            gpus.append(rg)

    _GPU_CACHE["ts"] = now
    _GPU_CACHE["data"] = [dict(g) for g in gpus]
    return gpus


# ------------------------------------------------------------------
# Persistent Resource Limits (VRAM / RAM / CPU threads)
# ------------------------------------------------------------------


def default_resource_limits(hw: dict[str, Any] | None = None) -> dict[str, Any]:
    cpu = (hw or {}).get("cpu") or detect_cpu()
    ram = (hw or {}).get("ram") or detect_ram()
    primary_gpu = (hw or {}).get("primary_gpu")
    if hw is None:
        gpus = detect_gpus()
        primary_gpu = gpus[0] if gpus else None

    logical = max(1, int(cpu.get("logical_cores") or 1))
    ram_total = float(ram.get("total_gb") or 8.0)
    vram_total = float((primary_gpu or {}).get("total_vram_gb") or 0.0)

    def_cpu = max(1, min(logical, round(logical * 0.75)))
    def_ram = round(max(1.0, min(ram_total, round(ram_total * 0.5 * 2) / 2)), 1)
    def_vram = round(max(0.0, min(vram_total, round(vram_total * 0.75 * 2) / 2)), 1) if vram_total > 0 else 0.0

    return {
        "device": "auto",
        "vram_limit_gb": def_vram,
        "ram_limit_gb": def_ram,
        "cpu_threads": def_cpu,
        "power_limit_pct": 50,
    }


def _clamp_limits(raw: dict[str, Any], hw: dict[str, Any]) -> dict[str, Any]:
    defaults = default_resource_limits(hw)
    logical = max(1, int(hw["cpu"]["logical_cores"]))
    ram_total = max(1.0, float(hw["ram"]["total_gb"] or 8.0))
    vram_total = float((hw.get("primary_gpu") or {}).get("total_vram_gb") or 0.0)

    device = str(raw.get("device") or defaults["device"]).lower()
    if device not in ("auto", "cuda", "rocm", "dml", "cpu"):
        device = "auto"

    try:
        cpu_threads = int(raw.get("cpu_threads", defaults["cpu_threads"]))
    except (TypeError, ValueError):
        cpu_threads = defaults["cpu_threads"]
    cpu_threads = max(1, min(logical, cpu_threads))

    try:
        ram_limit = float(raw.get("ram_limit_gb", defaults["ram_limit_gb"]))
    except (TypeError, ValueError):
        ram_limit = defaults["ram_limit_gb"]
    ram_limit = round(max(0.5, min(ram_total, ram_limit)), 1)

    try:
        vram_limit = float(raw.get("vram_limit_gb", defaults["vram_limit_gb"]))
    except (TypeError, ValueError):
        vram_limit = defaults["vram_limit_gb"]
    vram_limit = round(max(0.0, min(vram_total, vram_limit)), 1) if vram_total > 0 else 0.0

    try:
        power_pct = int(raw.get("power_limit_pct", defaults["power_limit_pct"]))
    except (TypeError, ValueError):
        power_pct = defaults["power_limit_pct"]
    power_pct = max(5, min(100, power_pct))

    return {
        "device": device,
        "vram_limit_gb": vram_limit,
        "ram_limit_gb": ram_limit,
        "cpu_threads": cpu_threads,
        "power_limit_pct": power_pct,
    }


def load_resource_limits(
    *,
    config_path: Path | None = None,
    hw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    path = config_path or _RESOURCES_FILE
    snapshot = hw or get_hardware_snapshot(include_limits=False)
    try:
        if path.exists():
            stored = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(stored, dict):
                return _clamp_limits(stored, snapshot)
    except Exception:
        pass
    return default_resource_limits(snapshot)


def apply_resource_limits(limits: dict[str, Any], hw: dict[str, Any] | None = None) -> dict[str, Any]:
    """Apply CPU thread count and CUDA VRAM fraction immediately to the live PyTorch runtime."""
    applied: dict[str, Any] = {"cpu_threads": None, "cuda_fraction": None}
    threads = max(1, int(limits.get("cpu_threads") or 1))
    try:
        torch.set_num_threads(threads)
        applied["cpu_threads"] = int(torch.get_num_threads())
    except Exception:
        pass

    if torch.cuda.is_available():
        try:
            props = torch.cuda.get_device_properties(0)
            total_gb = _bytes_to_gb(props.total_memory)
            vram_lim = float(limits.get("vram_limit_gb") or 0.0)
            if total_gb > 0 and vram_lim > 0:
                frac = max(0.05, min(0.98, vram_lim / total_gb))
                torch.cuda.set_per_process_memory_fraction(frac, 0)
                applied["cuda_fraction"] = round(frac, 3)
        except Exception:
            pass

    return applied


def save_resource_limits(
    updates: dict[str, Any],
    *,
    config_path: Path | None = None,
) -> dict[str, Any]:
    path = config_path or _RESOURCES_FILE
    hw = get_hardware_snapshot(include_limits=False)
    current = load_resource_limits(config_path=path, hw=hw)
    merged = {**current, **{k: v for k, v in updates.items() if v is not None}}
    clamped = _clamp_limits(merged, hw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clamped, indent=2), encoding="utf-8")
    applied = apply_resource_limits(clamped, hw=hw)
    hw["cpu"]["torch_threads"] = int(torch.get_num_threads())
    return {"limits": clamped, "applied": applied, "hardware": hw}


def get_hardware_snapshot(
    *,
    include_limits: bool = True,
    force_refresh: bool = False,
    config_path: Path | None = None,
) -> dict[str, Any]:
    cpu = detect_cpu()
    ram = detect_ram()
    gpus = detect_gpus(force_refresh=force_refresh)
    primary_gpu = gpus[0] if gpus else None
    cuda_ok = bool(torch.cuda.is_available())
    rocm_ok = cuda_ok and _is_rocm_runtime()
    dml_ok = _is_directml_available()
    gpu_backend = "rocm" if rocm_ok else ("cuda" if cuda_ok else ("directml" if dml_ok else "cpu"))
    snap: dict[str, Any] = {
        "cpu": cpu,
        "ram": ram,
        "gpus": gpus,
        "primary_gpu": primary_gpu,
        "cuda_available": cuda_ok and not rocm_ok,
        "rocm_available": rocm_ok,
        "directml_available": dml_ok,
        "gpu_backend": gpu_backend,
        "torch_version": torch.__version__,
        "torch_device": "cuda" if cuda_ok else ("dml" if dml_ok else "cpu"),
        "os": f"{platform.system()} {platform.release()}",
    }
    if include_limits:
        snap["limits"] = load_resource_limits(config_path=config_path, hw=snap)
    return snap
