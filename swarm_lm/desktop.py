"""Native desktop window launcher for SwarmLM (pywebview WebView2 with Edge/Chrome app-mode fallback)."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path


def _wait_for_server(url: str, timeout_sec: float = 15.0) -> bool:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5):
                return True
        except Exception:
            time.sleep(0.25)
    return False


def _find_chromium_app_binary() -> str | None:
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("chromium"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for cand in candidates:
        if cand and Path(cand).exists():
            return str(cand)
    return None


def launch_desktop_window(
    url: str,
    title: str = "Strata",
    width: int = 1280,
    height: int = 820,
) -> subprocess.Popen[bytes] | None:
    """Open SwarmLM in a standalone native desktop window (no browser address bar or tabs).

    Prefers `pywebview` (native Windows Edge WebView2) when installed; falls back to
    Edge/Chrome standalone `--app=` window mode so it works out of the box on Windows.
    Returns a Popen handle when launched as an external app-mode process, or None after
    blocking inside `webview.start()`.
    """
    _wait_for_server(url, timeout_sec=15.0)

    try:
        import webview  # type: ignore[import-not-found]

        webview.create_window(title, url, width=width, height=height, min_size=(960, 640))
        webview.start()
        return None
    except ImportError:
        pass

    browser_bin = _find_chromium_app_binary()
    if not browser_bin:
        print(f"[Desktop] Не найден pywebview или Edge/Chrome. Откройте вручную: {url}")
        return None

    profile_dir = Path.home() / ".strata_desktop_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        browser_bin,
        f"--app={url}",
        f"--window-size={width},{height}",
        f"--user-data-dir={profile_dir}",
        "--new-window",
    ]
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
