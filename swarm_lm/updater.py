"""GitHub Releases auto-updater for Strata Desktop with fail-closed SHA-256, Sigstore & Authenticode verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

import httpx

DEFAULT_GITHUB_REPO = os.environ.get("STRATA_UPDATE_REPO", "TechByte-300/Strata")
GITHUB_API_BASE = "https://api.github.com"
GITHUB_WEB_BASE = "https://github.com"
REKOR_API_BASE = "https://rekor.sigstore.dev"
GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
RELEASE_WORKFLOW_PATH = ".github/workflows/release.yml"

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_TAG_RE = re.compile(r"^v[0-9A-Za-z._-]+$")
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


async def _check_github_release_web_fallback(
    client: httpx.AsyncClient,
    clean_repo: str,
    current_version: str,
) -> dict[str, Any]:
    """Fallback release discovery via github.com redirects + expanded_assets (avoids 60/hr API rate limits)."""
    headers = {"User-Agent": f"Strata-Desktop/{current_version}"}
    latest_url = f"{GITHUB_WEB_BASE}/{clean_repo}/releases/latest"
    resp = await client.get(latest_url, headers=headers, follow_redirects=True)
    if resp.status_code == 404:
        return {
            "checked_at": time.time(),
            "current_version": current_version,
            "latest_version": current_version,
            "tag_name": f"v{current_version}",
            "update_available": False,
            "release_url": f"{GITHUB_WEB_BASE}/{clean_repo}/releases",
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
    final_path = urlparse(str(resp.url)).path
    m = re.search(r"/releases/tag/([^/?#]+)", final_path)
    if not m:
        raise ValueError(f"Could not determine latest release tag from {resp.url}")
    tag = unquote(m.group(1)).strip()
    latest_ver = tag.lstrip("vV") or current_version

    # Scrape asset download links from GitHub's expanded_assets HTML fragment
    assets_url = f"{GITHUB_WEB_BASE}/{clean_repo}/releases/expanded_assets/{tag}"
    a_resp = await client.get(assets_url, headers=headers, follow_redirects=True)
    assets: list[dict[str, Any]] = []
    if a_resp.status_code == 200:
        prefix = f"/{clean_repo}/releases/download/{tag}/"
        pat = re.compile(re.escape(prefix) + r"([^\s\"<>']+)")
        seen_names: set[str] = set()
        for raw_name in pat.findall(a_resp.text):
            fname = unquote(raw_name)
            if fname in seen_names:
                continue
            seen_names.add(fname)
            assets.append(
                {
                    "name": fname,
                    "size": 0,
                    "browser_download_url": f"{GITHUB_WEB_BASE}{prefix}{raw_name}",
                }
            )

    installer_asset, sums_asset, sigstore_asset = _select_release_assets(assets)
    available = is_newer_version(latest_ver, current_version)
    return {
        "checked_at": time.time(),
        "current_version": current_version,
        "latest_version": latest_ver,
        "tag_name": tag or f"v{latest_ver}",
        "update_available": available,
        "release_url": f"{GITHUB_WEB_BASE}/{clean_repo}/releases/tag/{tag}",
        "release_name": f"Strata {tag}",
        "release_notes": "",
        "published_at": None,
        "asset_name": str(installer_asset.get("name")) if installer_asset else None,
        "asset_size": int(installer_asset.get("size") or 0) if installer_asset else 0,
        "download_url": str(installer_asset.get("browser_download_url")) if installer_asset else None,
        "sha256_url": str(sums_asset.get("browser_download_url")) if sums_asset else None,
        "sigstore_url": str(sigstore_asset.get("browser_download_url")) if sigstore_asset else None,
        "error": None,
    }


async def check_github_release(
    current_version: str,
    repo: str = DEFAULT_GITHUB_REPO,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Query GitHub Releases latest endpoint and compare against `current_version`.

    Falls back to github.com/releases/latest + expanded_assets if api.github.com returns 403/429 rate-limit.
    """
    clean_repo = _validate_repo(repo)
    own_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
    url = f"{GITHUB_API_BASE}/repos/{clean_repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Strata-Desktop/{current_version}",
    }
    gh_token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if gh_token:
        headers["Authorization"] = f"Bearer {gh_token}"
    try:
        resp = await client.get(url, headers=headers)
        if resp.status_code in (403, 429):
            return await _check_github_release_web_fallback(client, clean_repo, current_version)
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


def _convert_legacy_cosign_bundle(parsed_bundle: dict[str, Any], artifact_bytes: bytes) -> str:
    """Convert a legacy Cosign bundle ({base64Signature, cert, rekorBundle}) into a Sigstore v0.3 Bundle JSON.

    Fetches the Rekor Merkle inclusion proof from Rekor's public transparency log by `logIndex` so
    `sigstore-python` 4.x can perform full cryptographic verification against Sigstore's TUF trust root.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding

    cert_raw = parsed_bundle.get("cert")
    sig_b64 = parsed_bundle.get("base64Signature")
    rekor = parsed_bundle.get("rekorBundle")
    if not isinstance(cert_raw, str) or not isinstance(sig_b64, str) or not isinstance(rekor, dict):
        raise ValueError("Malformed legacy Cosign bundle")

    cert_pem = base64.b64decode(cert_raw)
    cert_obj = x509.load_pem_x509_certificate(cert_pem)
    cert_der_b64 = base64.b64encode(cert_obj.public_bytes(Encoding.DER)).decode("ascii")

    payload = rekor.get("Payload") or {}
    log_index = payload.get("logIndex")
    log_id_hex = str(payload.get("logID") or "").strip()
    body_b64 = str(payload.get("body") or "").strip()
    integrated_time = payload.get("integratedTime")
    if log_index is None or not log_id_hex or not body_b64:
        raise ValueError("Legacy Cosign bundle is missing Rekor payload fields")

    body_json = json.loads(base64.b64decode(body_b64).decode("utf-8"))
    kind = str(body_json.get("kind") or "hashedrekord")
    api_ver = str(body_json.get("apiVersion") or "0.0.1")

    # Fetch inclusionProof from Rekor public log for this exact logIndex
    r = httpx.get(
        f"{REKOR_API_BASE}/api/v1/log/entries",
        params={"logIndex": str(log_index)},
        headers={"Accept": "application/json", "User-Agent": "Strata-Desktop-Updater/1.0"},
        timeout=15.0,
    )
    r.raise_for_status()
    entries = r.json()
    if not isinstance(entries, dict) or not entries:
        raise ValueError(f"Rekor log entry not found for logIndex={log_index}")
    entry = next(iter(entries.values()))
    verif = entry.get("verification") or {}
    inc = verif.get("inclusionProof")
    if not isinstance(inc, dict):
        raise ValueError(f"Rekor log entry {log_index} missing inclusionProof")

    hashes_b64 = [base64.b64encode(bytes.fromhex(h)).decode("ascii") for h in (inc.get("hashes") or [])]
    root_hash_b64 = base64.b64encode(bytes.fromhex(str(inc["rootHash"]))).decode("ascii")
    tlog_entry: dict[str, Any] = {
        "logIndex": str(log_index),
        "logId": {"keyId": base64.b64encode(bytes.fromhex(log_id_hex)).decode("ascii")},
        "kindVersion": {"kind": kind, "version": api_ver},
        "integratedTime": str(integrated_time),
        "inclusionProof": {
            "logIndex": str(inc["logIndex"]),
            "rootHash": root_hash_b64,
            "treeSize": str(inc["treeSize"]),
            "hashes": hashes_b64,
            "checkpoint": {"envelope": str(inc["checkpoint"])},
        },
        "canonicalizedBody": body_b64,
    }
    if rekor.get("SignedEntryTimestamp"):
        tlog_entry["inclusionPromise"] = {"signedEntryTimestamp": rekor["SignedEntryTimestamp"]}

    art_digest_b64 = base64.b64encode(hashlib.sha256(artifact_bytes).digest()).decode("ascii")
    v03_bundle = {
        "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
        "verificationMaterial": {
            "certificate": {"rawBytes": cert_der_b64},
            "tlogEntries": [tlog_entry],
        },
        "messageSignature": {
            "messageDigest": {"algorithm": "SHA2_256", "digest": art_digest_b64},
            "signature": sig_b64,
        },
    }
    return json.dumps(v03_bundle)


def verify_sigstore_bundle(
    artifact_path: str | Path,
    bundle_json: str,
    repo: str = DEFAULT_GITHUB_REPO,
    tag_name: str | None = None,
) -> dict[str, Any]:
    """Verify a Sigstore bundle (.sigstore.json) pinned to the repo's GitHub Actions release workflow.

    Supports both standard Sigstore bundles (--new-bundle-format) and legacy Cosign bundles.
    Uses `sigstore` (sigstore-python) when installed, falling back to `cosign verify-blob` CLI.
    Fails closed if the bundle is invalid, untrusted, or neither verifier is available.
    """
    clean_repo = _validate_repo(repo)
    path = Path(artifact_path).resolve()
    if not path.is_file():
        raise ValueError(f"Artifact not found for Sigstore verification: {path}")

    # Validate JSON structure upfront
    try:
        parsed_bundle = json.loads(bundle_json)
        if not isinstance(parsed_bundle, dict):
            raise ValueError("Sigstore bundle must be a JSON object")
    except Exception as exc:
        raise ValueError(f"Invalid Sigstore bundle JSON: {exc}") from exc

    clean_tag = str(tag_name or "").strip()
    if not clean_tag:
        m = re.search(r"-(\d+\.\d+\.\d+[0-9A-Za-z._-]*)\.exe$", path.name, re.IGNORECASE)
        if m:
            clean_tag = f"v{m.group(1)}"
    if clean_tag and not _TAG_RE.match(clean_tag):
        raise ValueError(f"Invalid release tag for Sigstore identity pinning: {clean_tag!r}")

    expected_identity = (
        f"https://github.com/{clean_repo}/{RELEASE_WORKFLOW_PATH}@refs/tags/{clean_tag}"
        if clean_tag
        else None
    )
    identity_regex = (
        f"^https://github\\.com/{re.escape(clean_repo)}/{re.escape(RELEASE_WORKFLOW_PATH)}@refs/tags/{re.escape(clean_tag)}$"
        if clean_tag
        else f"^https://github\\.com/{re.escape(clean_repo)}/{re.escape(RELEASE_WORKFLOW_PATH)}@refs/tags/v[0-9A-Za-z._-]+$"
    )

    # 1. Preferred: sigstore-python library (works on sigstore 3.x and 4.x)
    try:
        from sigstore.models import Bundle  # type: ignore[import-not-found]
        from sigstore.verify import Verifier  # type: ignore[import-not-found]
        from sigstore.verify.policy import Identity  # type: ignore[import-not-found]

        if not expected_identity:
            raise ValueError("Release tag is required for exact Sigstore identity verification")
        artifact_bytes = path.read_bytes()
        raw_bundle = bundle_json
        if "mediaType" not in parsed_bundle and "rekorBundle" in parsed_bundle:
            raw_bundle = _convert_legacy_cosign_bundle(parsed_bundle, artifact_bytes)
        bundle = Bundle.from_json(raw_bundle)
        verifier = Verifier.production()
        pol = Identity(identity=expected_identity, issuer=GITHUB_OIDC_ISSUER)
        verifier.verify_artifact(input_=artifact_bytes, bundle=bundle, policy=pol)
        return {
            "verified": True,
            "backend": "sigstore-python",
            "identity": expected_identity,
            "issuer": GITHUB_OIDC_ISSUER,
        }
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError(f"Sigstore signature verification failed: {exc}") from exc

    # 2. Fallback: cosign verify-blob CLI
    cosign_bin = shutil.which("cosign")
    if cosign_bin:
        tmp_bundle = path.with_suffix(path.suffix + ".sigstore.tmp.json")
        try:
            tmp_bundle.write_text(bundle_json, encoding="utf-8")
            res = subprocess.run(
                [
                    cosign_bin,
                    "verify-blob",
                    "--bundle",
                    str(tmp_bundle),
                    "--certificate-oidc-issuer",
                    GITHUB_OIDC_ISSUER,
                    "--certificate-identity-regexp",
                    identity_regex,
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=30.0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                check=False,
            )
            if res.returncode != 0:
                err_msg = (res.stderr or res.stdout or "unknown error").strip()[:300]
                raise ValueError(f"Sigstore verification via cosign failed: {err_msg}")
            return {
                "verified": True,
                "backend": "cosign",
                "identity": expected_identity or identity_regex,
                "issuer": GITHUB_OIDC_ISSUER,
            }
        finally:
            tmp_bundle.unlink(missing_ok=True)

    # 3. Fail closed when neither verifier is installed
    raise ValueError(
        "Sigstore verification unavailable: install the 'sigstore' Python package or 'cosign' CLI"
    )


async def download_and_verify_release(
    download_url: str,
    asset_name: str,
    sha256_url: str | None = None,
    sigstore_url: str | None = None,
    repo: str = DEFAULT_GITHUB_REPO,
    tag_name: str | None = None,
    dest_dir: str | Path | None = None,
    http_client: httpx.AsyncClient | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
    require_sha256: bool = True,
    require_sigstore: bool = True,
    require_authenticode: bool = False,
    sigstore_verifier: Callable[[Path, str, str, str | None], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Download release installer and enforce fail-closed SHA-256 and Sigstore verification before saving."""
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

    if require_sigstore and not sigstore_url:
        raise ValueError("Missing Sigstore bundle (.sigstore.json) URL — refusing to install unsigned binary")
    clean_sigstore_url = (
        _validate_release_url(sigstore_url, enforce_github_host=enforce_gh_host) if sigstore_url else None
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

        bundle_text: str | None = None
        if clean_sigstore_url:
            if progress_cb:
                progress_cb(8, f"Fetching Sigstore bundle for {safe_name}...")
            b_resp = await client.get(clean_sigstore_url, headers=headers)
            if b_resp.status_code != 200:
                raise ValueError(f"Failed to download Sigstore bundle (HTTP {b_resp.status_code})")
            bundle_text = b_resp.text
            if not bundle_text or not bundle_text.strip():
                raise ValueError("Downloaded Sigstore bundle is empty")

        if require_sigstore and not bundle_text:
            raise ValueError(f"Missing Sigstore bundle for {safe_name}")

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
                        pct = min(90, 10 + int((total_written / total_size) * 80))
                        progress_cb(pct, f"Downloading {safe_name}... ({pct}%)")

        actual_sha = hasher.hexdigest().lower()
        if expected_sha and not hmac.compare_digest(actual_sha, expected_sha):
            tmp_target.unlink(missing_ok=True)
            raise ValueError(
                f"SHA-256 mismatch for {safe_name}: expected {expected_sha[:12]}..., got {actual_sha[:12]}..."
            )

        sigstore_res: dict[str, Any] | None = None
        if require_sigstore or bundle_text:
            if progress_cb:
                progress_cb(94, f"Verifying Sigstore provenance for {safe_name}...")
            verifier_fn = sigstore_verifier or verify_sigstore_bundle
            sigstore_res = verifier_fn(tmp_target, bundle_text or "", repo, tag_name)
            if not isinstance(sigstore_res, dict) or not sigstore_res.get("verified"):
                tmp_target.unlink(missing_ok=True)
                raise ValueError("Sigstore bundle verification failed")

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
            "sigstore_verified": bool(sigstore_res and sigstore_res.get("verified")),
            "sigstore": sigstore_res,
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
