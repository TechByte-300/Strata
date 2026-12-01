"""Native desktop window launcher for SwarmLM (pywebview WebView2 with Edge/Chrome app-mode fallback)."""

from __future__ import annotations

import ctypes
import inspect
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

_APP_ICON_ICO = Path(__file__).parent / "ui" / "static" / "strata-icon.ico"
_APP_ICON_PNG = Path(__file__).parent / "ui" / "static" / "strata-icon.png"


def _set_windows_app_id(app_id: str = "Strata.Desktop") -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def _apply_windows_window_icon(title: str, icon_path: Path) -> None:
    if sys.platform != "win32" or not icon_path.exists():
        return
    try:
        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        SM_CXICON = 11
        SM_CYICON = 12
        SM_CXSMICON = 49
        SM_CYSMICON = 50

        hwnd = 0
        for _ in range(25):
            hwnd = user32.FindWindowW(None, title)
            if hwnd:
                break
            time.sleep(0.1)
        if not hwnd:
            return

        # Query exact DPI-aware taskbar (big) and titlebar (small) icon dimensions
        # so Windows picks the native frame from the multi-size .ico without blurry scaling.
        dpi = 96
        try:
            get_dpi = getattr(user32, "GetDpiForWindow", None)
            if get_dpi:
                d = int(get_dpi(hwnd))
                if d >= 96:
                    dpi = d
        except Exception:
            pass

        def _metric(idx: int, fallback: int) -> int:
            try:
                fn = getattr(user32, "GetSystemMetricsForDpi", None)
                if fn:
                    v = int(fn(idx, dpi))
                    if v > 0:
                        return v
            except Exception:
                pass
            try:
                v = int(user32.GetSystemMetrics(idx))
                if v > 0:
                    return v
            except Exception:
                pass
            return fallback

        sm_w = _metric(SM_CXSMICON, 16)
        sm_h = _metric(SM_CYSMICON, 16)
        big_w = _metric(SM_CXICON, 32)
        big_h = _metric(SM_CYICON, 32)

        hicon_small = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, sm_w, sm_h, LR_LOADFROMFILE)
        hicon_big = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, big_w, big_h, LR_LOADFROMFILE)
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_small)
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_big)
    except Exception:
        pass


def _wait_for_server(url: str, timeout_sec: float = 30.0) -> bool:
    probe_url = url.split("#", 1)[0]
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(probe_url, timeout=1.5):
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
    """Open Strata in a true native desktop application window (pywebview / WebView2).

    Prefers `pywebview` (native Windows WebView2 window with dark background, own taskbar
    icon, and zero browser chrome). Falls back to Edge/Chrome standalone `--app=` window
    only if pywebview is unavailable.
    """
    safe_url = url.split("#", 1)[0]
    ready = _wait_for_server(url, timeout_sec=30.0)
    if not ready:
        print(f"[Desktop] Local UI server did not respond in time at {safe_url}")

    _set_windows_app_id("Strata.Desktop")

    try:
        import webview  # type: ignore[import-not-found]

        window = webview.create_window(
            title,
            url,
            width=width,
            height=height,
            min_size=(960, 640),
            background_color="#191817",
        )

        def _on_shown() -> None:
            _apply_windows_window_icon(title, _APP_ICON_ICO)

        if hasattr(window, "events") and hasattr(window.events, "shown"):
            window.events.shown += _on_shown

        start_kwargs: dict[str, object] = {}
        if sys.platform == "win32":
            start_kwargs["gui"] = "edgechromium"
        icon_file = _APP_ICON_ICO if sys.platform == "win32" else _APP_ICON_PNG
        if icon_file.exists():
            try:
                if "icon" in inspect.signature(webview.start).parameters:
                    start_kwargs["icon"] = str(icon_file)
            except Exception:
                pass

        try:
            webview.start(**start_kwargs)
        except Exception:
            start_kwargs.pop("gui", None)
            webview.start(**start_kwargs)
        return None
    except Exception as exc:
        print(f"[Desktop] pywebview unavailable ({exc}), falling back to app-mode window...")

    browser_bin = _find_chromium_app_binary()
    if not browser_bin:
        print(f"[Desktop] Neither pywebview nor Edge/Chrome found. Open manually: {safe_url}")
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
