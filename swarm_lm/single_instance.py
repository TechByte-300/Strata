"""Single-instance guard for Strata Desktop: Windows Named Mutex, PID file, restart dialog, and stale cleanup."""

from __future__ import annotations

import atexit
import ctypes
import json
import os
import socket
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Callable

ERROR_ALREADY_EXISTS = 183
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259

MB_YESNO = 0x00000004
MB_ICONWARNING = 0x00000030
MB_TOPMOST = 0x00040000
MB_SETFOREGROUND = 0x00010000
IDYES = 6
SW_RESTORE = 9


def is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _is_strata_http_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=0.6) as r:
            return r.status == 200
    except Exception:
        return False


def _is_port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def find_free_port(host: str, preferred: int, max_tries: int = 30) -> int:
    for p in range(preferred, preferred + max_tries):
        if _is_port_free(host, p):
            return p
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def focus_existing_window(title: str = "Strata") -> bool:
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def prompt_restart_existing(title: str = "Strata") -> bool:
    """Show native Windows dialog asking whether to close the running Strata instance and relaunch."""
    if os.name != "nt":
        return False
    msg = (
        "Strata уже запущена.\n\n"
        "Закрыть работающий экземпляр и открыть Strata заново?\n\n"
        "Нажмите «Да» для перезапуска или «Нет», чтобы вернуться к открытому окну."
    )
    res = ctypes.windll.user32.MessageBoxW(
        0,
        msg,
        title,
        MB_YESNO | MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND,
    )
    return int(res) == IDYES


def _is_strata_process_win(pid: int, app_dir: Path | None = None) -> bool:
    """Verify via Win32_Process that `pid` actually belongs to Strata before terminating it."""
    if os.name != "nt" or pid <= 0:
        return False
    try:
        out = subprocess.check_output(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "$p = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + [int]$args[0]); "
                "if ($p) { Write-Output ($p.Name + '|' + $p.CommandLine) }",
                str(int(pid)),
            ],
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            timeout=4.0,
        ).decode("utf-8", errors="ignore").strip()
        if not out:
            return False
        name, _, cmdline = out.partition("|")
        name_low = name.strip().lower()
        cmd_low = cmdline.lower()
        if name_low == "strata.exe":
            return True
        if name_low.startswith("python") and ("run_swarm.py" in cmd_low or "swarm_lm." in cmd_low):
            if app_dir is not None:
                return str(app_dir.resolve()).lower() in cmd_low or "run_swarm.py" in cmd_low
            return True
        return False
    except Exception:
        return False


def terminate_existing_strata(pid_file: Path, exclude_pid: int | None = None, ports_to_wait: tuple[int, ...] = (5000, 8080)) -> list[int]:
    """Terminate existing Strata PID from pid_file (after process identity check) plus stale Strata processes."""
    current_pid = exclude_pid or os.getpid()
    parent_pid = os.getppid()
    app_dir = pid_file.resolve().parent
    killed: list[int] = []

    pids_to_kill: set[int] = set()
    if pid_file.exists():
        try:
            data = json.loads(pid_file.read_text(encoding="utf-8"))
            old_pid = int(data.get("pid", 0))
            if (
                old_pid > 0
                and old_pid not in (current_pid, parent_pid)
                and is_pid_alive(old_pid)
                and (os.name != "nt" or _is_strata_process_win(old_pid, app_dir=app_dir))
            ):
                pids_to_kill.add(old_pid)
        except Exception:
            pass

    if os.name == "nt":
        # Find any stale Strata.exe or Strata run_swarm.py leftovers belonging to this install directory
        ps_cmd = (
            "$dir = $args[0].ToLowerInvariant(); "
            "Get-CimInstance Win32_Process | Where-Object { "
            "($_.Name -eq 'Strata.exe') -or "
            "(($_.Name -like 'python*') -and ($_.CommandLine -match 'run_swarm\\.py') -and ($_.CommandLine.ToLowerInvariant().Contains($dir))) "
            "} | Select-Object -ExpandProperty ProcessId"
        )
        try:
            out = subprocess.check_output(
                ["powershell.exe", "-NoProfile", "-Command", ps_cmd, str(app_dir)],
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                timeout=6.0,
            ).decode("utf-8", errors="ignore")
            for line in out.splitlines():
                line = line.strip()
                if line.isdigit():
                    pid = int(line)
                    if pid not in (current_pid, parent_pid):
                        pids_to_kill.add(pid)
        except Exception:
            pass

        for pid in sorted(pids_to_kill):
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                    timeout=5.0,
                )
                killed.append(pid)
            except Exception:
                pass
    else:
        for pid in sorted(pids_to_kill):
            try:
                os.kill(pid, 15)
                killed.append(pid)
            except OSError:
                pass

    # Wait briefly for processes to exit and ports to release
    deadline = time.time() + 5.0
    while time.time() < deadline:
        any_alive = any(is_pid_alive(pid) for pid in killed)
        ports_busy = any(not _is_port_free("127.0.0.1", p) for p in ports_to_wait)
        if not any_alive and not ports_busy:
            break
        time.sleep(0.15)

    try:
        pid_file.unlink(missing_ok=True)
    except OSError:
        pass
    return killed


class SingleInstanceGuard:
    """Ensures only one Strata Desktop instance runs at a time, with restart prompt and clean lock release."""

    def __init__(
        self,
        app_dir: Path,
        ui_port: int = 8080,
        mutex_name: str = "Local\\StrataDesktopSingleInstance",
    ) -> None:
        self.app_dir = app_dir
        self.pid_file = app_dir / "strata.pid"
        self.ui_port = ui_port
        self.mutex_name = mutex_name
        self._mutex_handle: int | None = None
        self._acquired = False

    def _try_acquire_mutex(self) -> tuple[int | None, bool]:
        """Return (handle, already_exists)."""
        if os.name != "nt":
            return None, False
        kernel32 = ctypes.windll.kernel32
        kernel32.SetLastError(0)
        handle = kernel32.CreateMutexW(None, False, self.mutex_name)
        err = kernel32.GetLastError()
        return int(handle) if handle else None, err == ERROR_ALREADY_EXISTS

    def _close_mutex(self) -> None:
        if os.name == "nt" and self._mutex_handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None

    def _has_live_pid_file(self) -> bool:
        if not self.pid_file.exists():
            return False
        try:
            data = json.loads(self.pid_file.read_text(encoding="utf-8"))
            pid = int(data.get("pid", 0))
            return pid > 0 and pid != os.getpid() and is_pid_alive(pid)
        except Exception:
            return False

    def acquire(
        self,
        prompt_fn: Callable[[], bool] | None = None,
        window_title: str = "Strata",
    ) -> bool:
        """Acquire single-instance lock.

        If another Strata instance is running, asks the user (via prompt_fn) whether to close
        the running instance and launch fresh. Returns True if we acquired the lock and should
        start, or False if we should exit without starting.
        """
        handle, mutex_exists = self._try_acquire_mutex()
        self._mutex_handle = handle

        existing = mutex_exists or self._has_live_pid_file() or _is_strata_http_alive(self.ui_port)
        if existing:
            ask = prompt_fn or (lambda: prompt_restart_existing(title=window_title))
            should_restart = ask()
            if not should_restart:
                focus_existing_window(title=window_title)
                self._close_mutex()
                return False

            # Release our reference before terminating the previous holder
            self._close_mutex()
            terminate_existing_strata(
                self.pid_file,
                exclude_pid=os.getpid(),
                ports_to_wait=(5000, self.ui_port),
            )
            handle2, _ = self._try_acquire_mutex()
            self._mutex_handle = handle2

        self.app_dir.mkdir(parents=True, exist_ok=True)
        self.pid_file.write_text(
            json.dumps({"pid": os.getpid(), "ui_port": self.ui_port, "started_at": time.time()}),
            encoding="utf-8",
        )
        self._acquired = True
        atexit.register(self.release)
        return True

    def release(self) -> None:
        if self._acquired:
            try:
                if self.pid_file.exists():
                    data = json.loads(self.pid_file.read_text(encoding="utf-8"))
                    if int(data.get("pid", 0)) == os.getpid():
                        self.pid_file.unlink(missing_ok=True)
            except Exception:
                pass
            self._acquired = False
        self._close_mutex()
