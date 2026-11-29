"""GitHub Releases auto-updater for Strata Desktop with fail-closed SHA-256 & Authenticode verification."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

DEFAULT_GITHUB_REPO = os.environ.get("STRATA_UPDATE_REPO", "TechByte-300/Strata")
GITHUB_API_BASE = "https://api.github.com"

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_ALLOWED_RELEASE_HOSTS = {
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
    "api.github.com",
}


def _validate_repo(repo: str) -> str:
    clean = str(repo or "").strip()
    if not _REPO_RE.match(clean):
        raise ValueError(f"Invalid GitHub update repository: {repo!r}")
    return clean


def _validate_release_url(url: str, *, enforce_github_host: bool = True) -> str:
    clean = str(url or "").strip()
    parsed = urlparse(clean)
    if parsed.scheme != "https":
        raise ValueError("Update URLs must use https://")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("Invalid update URL host")
    if enforce_github_host and host not in _ALLOWED_RELEASE_HOSTS:
        raise ValueError(f"Untrusted update download host: {host}")
    return clean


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
        root = Path(base_dir).expanduser().resolve()
    else:
        root = (Path.home() / ".cache" / "strata" / "updates").resolve()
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


def _select_release_assets(
    assets: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    installer_asset: dict[str, Any] | None = None
    sums_asset: dict[str, Any] | None = None
    sigstore_asset: dict[str, Any] | None = None
    for a in assets:
        name = str(a.get("name") or "")
        low = name.lower()
        if low == "sha256sums.txt":
            sums_asset = a
        elif low.endswith(".exe") and "stratasetup" in low:
            installer_asset = a
        elif low.endswith(".exe.sigstore.json") and "stratasetup" in low:
            sigstore_asset = a
    if installer_asset is None:
        for a in assets:
            name = str(a.get("name") or "").lower()
            if name.endswith(".exe"):
                installer_asset = a
                break
    return installer_asset, sums_asset, sigstore_asset


def verify_windows_authenticode(installer_path: str | Path) -> dict[str, Any]:
    """Inspect Windows Authenticode signature status via PowerShell Get-AuthenticodeSignature."""
    if sys.platform != "win32":
        return {"supported": False, "valid": False, "status": "non_windows"}
    path = Path(installer_path).resolve()
    try:
        res = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-Command",
                "$sig = Get-AuthenticodeSignature -FilePath $args[0]; "
                "Write-Output ($sig.Status.ToString() + '|' + ($sig.SignerCertificate.Subject))",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=10.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            check=False,
        )
        out = res.stdout.strip()
        status, _, subject = out.partition("|")
        return {
            "supported": True,
            "valid": status == "Valid",
            "status": status or "Unknown",
            "subject": subject.strip() or None,
        }
    except Exception as exc:
        return {"supported": True, "valid": False, "status": "Error", "error": str(exc)}


async def check_github_release(
    current_version: str,
    repo: str = DEFAULT_GITHUB_REPO,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Query GitHub Releases latest endpoint and compare against `current_version`."""
    clean_repo = _validate_repo(repo)
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
    url = f"{GITHUB_API_BASE}/repos/{clean_repo}/releases/latest"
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
                "release_url": f"https://github.com/{clean_repo}/releases",
                "release_name": "",
                "release_notes": "",
                "published_at": None,
                "asset_name": None,
                "asset_size": 0,
                "download_url": None,
                "sha256_url": None,
                "sigstore_url": None,
                "error": None,
            }
        resp.raise_for_status()
        data = resp.json()
        tag = str(data.get("tag_name") or "").strip()
        latest_ver = tag.lstrip("vV") or current_version
        assets = data.get("assets") or []
        installer_asset, sums_asset, sigstore_asset = _select_release_assets(assets)
        available = is_newer_version(latest_ver, current_version)
        raw_html_url = str(data.get("html_url") or "")
        safe_release_url = (
            raw_html_url
            if raw_html_url.startswith(f"https://github.com/{clean_repo}/")
            else f"https://github.com/{clean_repo}/releases"
        )
        return {
            "checked_at": time.time(),
            "current_version": current_version,
            "latest_version": latest_ver,
            "tag_name": tag or f"v{latest_ver}",
            "update_available": available,
            "release_url": safe_release_url,
            "release_name": str(data.get("name") or tag or f"v{latest_ver}"),
            "release_notes": str(data.get("body") or "")[:2000],
            "published_at": data.get("published_at"),
            "asset_name": str(installer_asset.get("name")) if installer_asset else None,
            "asset_size": int(installer_asset.get("size") or 0) if installer_asset else 0,
            "download_url": str(installer_asset.get("browser_download_url")) if installer_asset else None,
            "sha256_url": str(sums_asset.get("browser_download_url")) if sums_asset else None,
            "sigstore_url": str(sigstore_asset.get("browser_download_url")) if sigstore_asset else None,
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
    require_sha256: bool = True,
    require_authenticode: bool = False,
) -> dict[str, Any]:
    """Download release installer and enforce fail-closed SHA-256 verification before saving."""
    out_dir = get_update_cache_dir(dest_dir)
    safe_name = Path(asset_name).name
    if not safe_name or safe_name in (".", "..") or not safe_name.lower().endswith(".exe"):
        raise ValueError(f"Invalid installer asset filename: {asset_name!r}")

    own_client = http_client is None
    enforce_gh_host = own_client
    clean_dl_url = _validate_release_url(download_url, enforce_github_host=enforce_gh_host)

    if require_sha256 and not sha256_url:
        raise ValueError("Missing SHA256SUMS.txt URL — refusing to install unverified binary")
    clean_sha_url = (
        _validate_release_url(sha256_url, enforce_github_host=enforce_gh_host) if sha256_url else None
    )

    target = (out_dir / safe_name).resolve()
    if out_dir not in target.parents:
        raise ValueError("Installer path escapes update cache directory")
    tmp_target = out_dir / f"{safe_name}.part"

    client = http_client or httpx.AsyncClient(timeout=60.0, follow_redirects=True)
    headers = {"User-Agent": "Strata-Desktop-Updater/1.0"}

    try:
        if progress_cb:
            progress_cb(5, f"Fetching checksums for {safe_name}...")

        expected_sha: str | None = None
        if clean_sha_url:
            s_resp = await client.get(clean_sha_url, headers=headers)
            if s_resp.status_code != 200:
                raise ValueError(f"Failed to download SHA256SUMS.txt (HTTP {s_resp.status_code})")
            expected_sha = parse_sha256sums(s_resp.text, safe_name)

        if require_sha256 and not expected_sha:
            raise ValueError(f"No valid SHA-256 entry found for {safe_name} in SHA256SUMS.txt")

        if progress_cb:
            progress_cb(10, f"Downloading {safe_name}...")

        hasher = hashlib.sha256()
        total_written = 0
        async with client.stream("GET", clean_dl_url, headers=headers) as resp:
            resp.raise_for_status()
            if enforce_gh_host:
                final_host = (resp.url.host or "").lower()
                if final_host not in _ALLOWED_RELEASE_HOSTS:
                    raise ValueError(f"Redirected to untrusted host during download: {final_host}")
            total_size = int(resp.headers.get("content-length") or 0)
            with tmp_target.open("wb") as fh:
                async for chunk in resp.aiter_bytes(chunk_size=65536):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    hasher.update(chunk)
                    total_written += len(chunk)
                    if progress_cb and total_size > 0:
                        pct = min(92, 10 + int((total_written / total_size) * 82))
                        progress_cb(pct, f"Downloading {safe_name}... ({pct}%)")

        actual_sha = hasher.hexdigest().lower()
        if expected_sha and not hmac.compare_digest(actual_sha, expected_sha):
            tmp_target.unlink(missing_ok=True)
            raise ValueError(
                f"SHA-256 mismatch for {safe_name}: expected {expected_sha[:12]}..., got {actual_sha[:12]}..."
            )

        auth_sig: dict[str, Any] | None = None
        if require_authenticode and sys.platform == "win32":
            auth_sig = verify_windows_authenticode(tmp_target)
            if not auth_sig.get("valid"):
                tmp_target.unlink(missing_ok=True)
                raise ValueError(
                    f"Windows Authenticode signature verification failed: {auth_sig.get('status')}"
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
            "authenticode": auth_sig,
        }
    except Exception:
        tmp_target.unlink(missing_ok=True)
        raise
    finally:
        if own_client:
            await client.aclose()


def launch_installer(installer_path: str | Path) -> bool:
    """Launch the downloaded Windows installer in a detached process."""
    path = Path(installer_path).resolve()
    if not path.exists() or path.suffix.lower() != ".exe":
        raise FileNotFoundError(f"Installer not found or invalid type: {path}")
    if sys.platform == "win32":
        creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(path)], creationflags=creation_flags, close_fds=True)
        return True
    return False
