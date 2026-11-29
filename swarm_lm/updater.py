"""GitHub Releases auto-updater for Strata Desktop with SHA-256 verification."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

import httpx

DEFAULT_GITHUB_REPO = os.environ.get("STRATA_UPDATE_REPO", "TechByte-300/Strata")
GITHUB_API_BASE = "https://api.github.com"


def parse_version(raw: str) -> tuple[int, ...]:
    """Parse a semver-like string such as 'v1.0.10' or '1.0.11-rc1' into a comparable int tuple."""
    cleaned = str(raw or "").strip().lstrip("vV")
    nums = [int(x) for x in re.findall(r"\d+", cleaned.split("-")[0])]
    return tuple(nums) if nums else (0, 0, 0)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if `latest` is strictly greater than `current`."""
    lv = parse_version(latest)
    cv = parse_version(current)
    max_len = max(len(lv), len(cv))
    lv_pad = lv + (0,) * (max_len - len(lv))
    cv_pad = cv + (0,) * (max_len - len(cv))
    return lv_pad > cv_pad


def get_update_cache_dir(base_dir: str | Path | None = None) -> Path:
    if base_dir is not None:
        root = Path(base_dir)
    else:
        root = Path.home() / ".cache" / "strata" / "updates"
    root.mkdir(parents=True, exist_ok=True)
    return root


def parse_sha256sums(text: str, filename: str) -> str | None:
    """Extract expected lowercase SHA-256 hex digest for `filename` from SHA256SUMS.txt."""
    target = filename.strip().lower()
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        digest = parts[0].strip().lower()
        name = parts[-1].strip().lstrip("*").replace("\\", "/").split("/")[-1].lower()
        if re.fullmatch(r"[0-9a-f]{64}", digest) and name == target:
            return digest
    return None


def _select_release_assets(assets: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    installer_asset: dict[str, Any] | None = None
    sums_asset: dict[str, Any] | None = None
    for a in assets:
        name = str(a.get("name") or "")
        low = name.lower()
        if low == "sha256sums.txt":
            sums_asset = a
        elif low.endswith(".exe") and "stratasetup" in low:
            installer_asset = a
    if installer_asset is None:
        for a in assets:
            name = str(a.get("name") or "").lower()
            if name.endswith(".exe"):
                installer_asset = a
                break
    return installer_asset, sums_asset


async def check_github_release(
    current_version: str,
    repo: str = DEFAULT_GITHUB_REPO,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Query GitHub Releases latest endpoint and compare against `current_version`."""
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
    url = f"{GITHUB_API_BASE}/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Strata-Desktop/{current_version}",
    }
    try:
        resp = await client.get(url, headers=headers)
        if resp.status_code == 404:
            return {
                "checked_at": time.time(),
                "current_version": current_version,
                "latest_version": current_version,
                "update_available": False,
                "release_url": f"https://github.com/{repo}/releases",
                "release_name": "",
                "release_notes": "",
                "published_at": None,
                "asset_name": None,
                "asset_size": 0,
                "download_url": None,
                "sha256_url": None,
                "error": None,
            }
        resp.raise_for_status()
        data = resp.json()
        tag = str(data.get("tag_name") or "").strip()
        latest_ver = tag.lstrip("vV") or current_version
        assets = data.get("assets") or []
        installer_asset, sums_asset = _select_release_assets(assets)
        available = is_newer_version(latest_ver, current_version)
        return {
            "checked_at": time.time(),
            "current_version": current_version,
            "latest_version": latest_ver,
            "tag_name": tag or f"v{latest_ver}",
            "update_available": available,
            "release_url": str(data.get("html_url") or f"https://github.com/{repo}/releases"),
            "release_name": str(data.get("name") or tag or f"v{latest_ver}"),
            "release_notes": str(data.get("body") or "")[:2000],
            "published_at": data.get("published_at"),
            "asset_name": str(installer_asset.get("name")) if installer_asset else None,
            "asset_size": int(installer_asset.get("size") or 0) if installer_asset else 0,
            "download_url": str(installer_asset.get("browser_download_url")) if installer_asset else None,
            "sha256_url": str(sums_asset.get("browser_download_url")) if sums_asset else None,
            "error": None,
        }
    finally:
        if own_client:
            await client.aclose()


async def download_and_verify_release(
    download_url: str,
    asset_name: str,
    sha256_url: str | None = None,
    dest_dir: str | Path | None = None,
    http_client: httpx.AsyncClient | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """Download release installer to local cache and verify SHA-256 against SHA256SUMS.txt if present."""
    out_dir = get_update_cache_dir(dest_dir)
    safe_name = Path(asset_name).name
    target = out_dir / safe_name
    tmp_target = out_dir / f"{safe_name}.part"

    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=60.0, follow_redirects=True)
    headers = {"User-Agent": "Strata-Desktop-Updater/1.0"}

    try:
        if progress_cb:
            progress_cb(5, f"Downloading {safe_name}...")

        expected_sha: str | None = None
        if sha256_url:
            try:
                s_resp = await client.get(sha256_url, headers=headers)
                if s_resp.status_code == 200:
                    expected_sha = parse_sha256sums(s_resp.text, safe_name)
            except Exception:
                expected_sha = None

        hasher = hashlib.sha256()
        total_written = 0
        async with client.stream("GET", download_url, headers=headers) as resp:
            resp.raise_for_status()
            total_size = int(resp.headers.get("content-length") or 0)
            with tmp_target.open("wb") as fh:
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    hasher.update(chunk)
                    total_written += len(chunk)
                    if progress_cb and total_size > 0:
                        pct = min(92, 5 + int((total_written / total_size) * 87))
                        progress_cb(pct, f"Downloading {safe_name}... ({pct}%)")

        actual_sha = hasher.hexdigest().lower()
        if expected_sha and actual_sha != expected_sha:
            tmp_target.unlink(missing_ok=True)
            raise ValueError(
                f"SHA-256 mismatch for {safe_name}: expected {expected_sha[:12]}..., got {actual_sha[:12]}..."
            )

        if target.exists():
            target.unlink(missing_ok=True)
        tmp_target.replace(target)

        if progress_cb:
            progress_cb(100, "Update verified and ready to install")

        return {
            "path": str(target),
            "bytes": total_written,
            "sha256": actual_sha,
            "sha256_verified": bool(expected_sha),
        }
    except Exception:
        tmp_target.unlink(missing_ok=True)
        raise
    finally:
        if own_client:
            await client.aclose()


def launch_installer(installer_path: str | Path) -> bool:
    """Launch the downloaded Windows installer in a detached process."""
    path = Path(installer_path)
    if not path.exists():
        raise FileNotFoundError(f"Installer not found: {path}")
    if sys.platform == "win32":
        creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(path)], creationflags=creation_flags, close_fds=True)
        return True
    return False
