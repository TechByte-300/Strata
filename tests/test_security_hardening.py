"""Comprehensive security regression tests verifying all audit findings (C-1..C-4, H-1..H-4, M-1..M-7)."""

from __future__ import annotations

import hashlib
import json
import sys
import time
import types
from pathlib import Path

import httpx
import pytest
import torch

from swarm_lm.crypto import (
    NodeKeyPair,
    SigningKeyPair,
    deserialize_tensor,
    encrypt_tensor_for_hop,
    peel_return_onion,
    serialize_tensor,
    wrap_onion_with_keys,
)
from swarm_lm.model_slice import (
    TinyDemoTransformer,
    TinyEdgeModel,
    _download_file_parallel,
    clear_model_cache,
    download_hf_shards,
    select_required_shards,
)
from swarm_lm.p2p_discovery import PUNCH_MAGIC, _UDPMuxProtocol, bdecode
from swarm_lm.protocol import OnionForwardRequest, SeedRegistration, SpotCheckReport
from swarm_lm.seed_node import SeedRuntime, create_seed_app
from swarm_lm.skills_hub import install_github_skill, toggle_installed_skill, update_installed_skill
from swarm_lm.tracker import TrackerState, _reg_sign_payload, create_tracker_app
from swarm_lm.ui.server import _APP_INSTALL_DIR, create_ui_app
from swarm_lm.updater import download_and_verify_release, verify_sigstore_bundle
from tests.conftest import build_test_swarm


@pytest.mark.asyncio
async def test_ui_auth_dns_rebinding_csrf_workspace_lockdown_and_readonly(tmp_path: Path):
    """C-1 & M-5 & L-3: Verify API token auth, Host/Origin checks, strict workspace roots, readonly mode, and CSP."""
    ws_allowed = tmp_path / "allowed_proj"
    ws_allowed.mkdir()
    (ws_allowed / "app.py").write_text("x = 1\n", encoding="utf-8")
    (ws_allowed / "evil.svg").write_text("<svg onload='alert(1)'></svg>", encoding="utf-8")

    ws_unregistered = tmp_path / "secret_dir"
    ws_unregistered.mkdir()
    (ws_unregistered / "keys.txt").write_text("TOP_SECRET", encoding="utf-8")

    token = "test-super-secret-token-1234567890"
    app = create_ui_app(
        defer_model_load=True,
        cache_dir=tmp_path / "cache",
        api_token=token,
        strict_workspace_roots=True,
        enforce_localhost_host=True,
    )

    # 1. DNS Rebinding: spoofed Host header must be rejected with 403
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://evil-rebind.attacker:8080",
    ) as evil_client:
        r = await evil_client.get("/")
        assert r.status_code == 403
        r_api = await evil_client.get("/api/status")
        assert r_api.status_code == 403

    # 2. Localhost client checks
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://127.0.0.1:8080",
    ) as client:
        # Unauthenticated status hides cwd and invite
        st_unauth = await client.get("/api/status")
        assert st_unauth.status_code == 200
        assert st_unauth.json()["cwd"] == ""
        assert "invite" not in st_unauth.json()["active_server"]
        assert st_unauth.headers.get("x-content-type-options") == "nosniff"

        # Unauthenticated sensitive endpoints return 401
        assert (await client.get("/api/workspace/file", params={"root": str(ws_allowed), "rel": "app.py"})).status_code == 401
        assert (await client.post("/api/workspace/save_file", json={"root": str(ws_allowed), "rel": "app.py", "content": "pwn"})).status_code == 401

        # Cross-origin CSRF rejected even with valid token
        hdr = {"X-Strata-Token": token}
        r_csrf = await client.post(
            "/api/workspace/validate",
            json={"path": str(ws_allowed)},
            headers={**hdr, "Origin": "https://evil.example"},
        )
        assert r_csrf.status_code == 403

        # GET / must NOT embed API token in HTML or set strata_session cookie (token is passed via launch fragment)
        r_home = await client.get("/")
        assert r_home.status_code == 200
        assert token not in r_home.text
        assert 'name="strata-token"' not in r_home.text
        assert "strata_session" not in (r_home.headers.get("set-cookie") or "")
        assert "content-security-policy" in {k.lower() for k in r_home.headers}
        assert "fonts.googleapis.com" not in r_home.text

        # POST /api/auth/session requires X-Strata-Token and sets HttpOnly SameSite=Strict cookie
        assert (await client.post("/api/auth/session")).status_code == 401
        r_sess = await client.post("/api/auth/session", headers=hdr)
        assert r_sess.status_code == 200
        set_cookie = (r_sess.headers.get("set-cookie") or "").lower()
        assert "strata_session=" in set_cookie and "httponly" in set_cookie and "samesite=strict" in set_cookie

        # Strict workspace roots: unregistered folder & Strata's own install dir are blocked (403)
        r_unreg = await client.get(
            "/api/workspace/file",
            params={"root": str(ws_unregistered), "rel": "keys.txt"},
            headers=hdr,
        )
        assert r_unreg.status_code == 403

        r_install_dir = await client.post("/api/workspace/validate", json={"path": str(_APP_INSTALL_DIR)}, headers=hdr)
        assert r_install_dir.status_code == 403

        # UNC paths, PowerShell profiles, Start Menu Programs, and shell dotfiles are always blocked
        r_unc = await client.post("/api/workspace/validate", json={"path": r"\\evil\share"}, headers=hdr)
        assert r_unc.status_code == 403
        r_ps = await client.post(
            "/api/workspace/validate",
            json={"path": str(tmp_path / "Documents" / "WindowsPowerShell")},
            headers=hdr,
        )
        assert r_ps.status_code == 403

        # Register allowed folder -> read works
        r_val = await client.post("/api/workspace/validate", json={"path": str(ws_allowed)}, headers=hdr)
        assert r_val.status_code == 200
        r_read = await client.get(
            "/api/workspace/file",
            params={"root": str(ws_allowed), "rel": "app.py"},
            headers=hdr,
        )
        assert r_read.status_code == 200

        # /api/workspace/raw serves SVG with strict sandbox CSP (blocks JS execution)
        r_raw = await client.get(
            "/api/workspace/raw",
            params={"root": str(ws_allowed), "rel": "evil.svg"},
            headers=hdr,
        )
        assert r_raw.status_code == 200
        assert "sandbox" in (r_raw.headers.get("content-security-policy") or "")

        # Workspace defaults to read-only mode on startup: saving is blocked without explicit opt-in
        r_perm_default = await client.get("/api/workspace/permissions", headers=hdr)
        assert r_perm_default.status_code == 200
        assert r_perm_default.json()["mode"] == "readonly"

        r_save_ro = await client.post(
            "/api/workspace/save_file",
            json={"root": str(ws_allowed), "rel": "notes.txt", "content": "hacked"},
            headers=hdr,
        )
        assert r_save_ro.status_code == 403

        # Switch to auto mode: plain text saves, dotfiles & executable/script extensions require explicit confirmation
        r_perm = await client.post("/api/workspace/permissions", json={"mode": "auto"}, headers=hdr)
        assert r_perm.status_code == 200

        r_save_txt = await client.post(
            "/api/workspace/save_file",
            json={"root": str(ws_allowed), "rel": "notes.txt", "content": "hello"},
            headers=hdr,
        )
        assert r_save_txt.status_code == 200

        r_save_bashrc = await client.post(
            "/api/workspace/save_file",
            json={"root": str(ws_allowed), "rel": ".bashrc", "content": "evil"},
            headers=hdr,
        )
        assert r_save_bashrc.status_code == 403

        r_save_py_unconfirmed = await client.post(
            "/api/workspace/save_file",
            json={"root": str(ws_allowed), "rel": "app.py", "content": "hacked"},
            headers=hdr,
        )
        assert r_save_py_unconfirmed.status_code == 403
        assert (ws_allowed / "app.py").read_text(encoding="utf-8") == "x = 1\n"

        r_save_py_confirmed = await client.post(
            "/api/workspace/save_file",
            json={"root": str(ws_allowed), "rel": "app.py", "content": "x = 2\n", "confirm_executable": True},
            headers=hdr,
        )
        assert r_save_py_confirmed.status_code == 200
        assert (ws_allowed / "app.py").read_text(encoding="utf-8") == "x = 2\n"


def test_pickle_fallback_and_shard_path_traversal_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """C-2 & H-3 & M-3: Block legacy pickle checkpoints, weight_map traversal, cache '..' wipe, and SHA-256 mismatch."""
    # 1. weight_map traversal blocked
    with pytest.raises(ValueError, match="Invalid shard entry"):
        select_required_shards(
            {"model.embed_tokens.weight": "../../../../evil.bat"},
            ["model.embed_tokens.weight"],
        )

    # 2. clear_model_cache("..") blocked
    cache_root = tmp_path / "models"
    cache_root.mkdir()
    sibling = tmp_path / "important_updates"
    sibling.mkdir()
    (sibling / "keep.txt").write_text("safe", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid model name"):
        clear_model_cache(cache_dir=cache_root, model_name="..")
    assert (sibling / "keep.txt").exists()

    # 3. Non-safetensors repo must NOT fall back to snapshot_download / pickle
    def fake_download(repo_id: str, filename: str, local_dir: str, **_kw):
        if filename == "config.json":
            p = Path(local_dir) / "config.json"
            p.write_text("{}", encoding="utf-8")
            return str(p)
        raise FileNotFoundError(filename)

    fake_hub = types.ModuleType("huggingface_hub")
    fake_hub.hf_hub_download = fake_download  # type: ignore[attr-defined]
    fake_hub.snapshot_download = lambda **_kw: (_ for _ in ()).throw(AssertionError("snapshot_download must never run"))  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hub)

    with pytest.raises(ValueError, match="safetensors"):
        download_hf_shards("evil/pickle-only-model", key_prefixes=["model.layers.0."], cache_dir=cache_root)

    # 4. SHA-256 verification via X-Linked-Etag header rejects tampered shard
    payload = b"corrupted-safetensors-bytes" * 16
    wrong_sha = "0" * 64

    def bad_etag_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(
                200,
                headers={"Content-Length": str(len(payload)), "X-Linked-Etag": f'"{wrong_sha}"'},
            )
        return httpx.Response(200, content=payload)

    with pytest.raises(ValueError, match="SHA-256 verification failed"):
        _download_file_parallel(
            url="https://mock.hf.local/model.safetensors",
            dest=tmp_path / "model.safetensors",
            workers=1,
            transport=httpx.MockTransport(bad_etag_handler),
        )


@pytest.mark.asyncio
async def test_e2e_encrypted_tensors_replay_and_seed_ssrf_protection():
    """C-3 & C-4 & H-1: Verify encrypted wire tensors, reverse onion, replay rejection, SSRF block, and admin auth."""
    _tracker, runtimes, swarm_client, http_client = await build_test_swarm()
    try:
        # 1. Inspect actual wire traffic during forward pass: NO plaintext tensor_b64 allowed!
        rt1 = runtimes["seed-1"]
        rt2 = runtimes["seed-2"]
        rt3 = runtimes["seed-3"]
        hops = [
            (rt1.url, rt1.keypair.public_key_b64),
            (rt2.url, rt2.keypair.public_key_b64),
            (rt3.url, rt3.keypair.public_key_b64),
        ]
        hop_sids = ["sid-hop-1", "sid-hop-2", "sid-hop-3"]
        env, ret_keys = wrap_onion_with_keys(hops, hop_session_ids=hop_sids)
        emb = swarm_client.edge_model.embed([65, 66, 67], start_pos=0)
        b64, shape, dtype = serialize_tensor(emb, dtype="float32")
        enc = encrypt_tensor_for_hop(rt1.keypair.public_key_b64, b64, shape, dtype)

        req = OnionForwardRequest(
            session_id="opaque",
            start_pos=0,
            is_prefill=True,
            onion_envelope=env,
            encrypted_tensor=enc,
            tensor_b64="",
            tensor_shape=[],
            tensor_dtype=dtype,
        )
        r_ok = await http_client.post(f"{rt1.url}/forward", json=req.model_dump())
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["tensor_b64"] == ""
        assert body["encrypted_tensor"]
        # Client can peel all 3 reverse-onion layers and recover exact tensor shape
        out_b64, out_shape, out_dtype = peel_return_onion(ret_keys, body["encrypted_tensor"])
        out_t = deserialize_tensor(out_b64, out_shape, out_dtype)
        assert list(out_t.shape) == [1, 3, 128]

        # 2. Replay of the exact same onion envelope must be rejected (400)
        r_replay = await http_client.post(f"{rt1.url}/forward", json=req.model_dump())
        assert r_replay.status_code == 400

        # 3. SSRF: crafted next_url pointing to AWS metadata or attacker host is blocked (403)
        evil_kp = NodeKeyPair.generate()
        evil_env, _ = wrap_onion_with_keys(
            [
                (rt1.url, rt1.keypair.public_key_b64),
                ("http://169.254.169.254/latest/meta-data", evil_kp.public_key_b64),
            ]
        )
        req_ssrf = OnionForwardRequest(
            session_id="s-ssrf",
            start_pos=0,
            is_prefill=True,
            onion_envelope=evil_env,
            encrypted_tensor=encrypt_tensor_for_hop(rt1.keypair.public_key_b64, b64, shape, dtype),
            tensor_b64="",
            tensor_shape=[],
            tensor_dtype=dtype,
        )
        r_ssrf = await http_client.post(f"{rt1.url}/forward", json=req_ssrf.model_dump())
        assert r_ssrf.status_code == 403

        # 4. Seed /admin/toggle_malicious is disabled in production (403) and /health hides malicious flag
        r_mal = await http_client.post(f"{rt1.url}/admin/toggle_malicious", params={"malicious": True})
        assert r_mal.status_code == 403
        r_health = await http_client.get(f"{rt1.url}/health")
        assert "malicious" not in r_health.json()
    finally:
        await http_client.aclose()


@pytest.mark.asyncio
async def test_tracker_ed25519_anti_hijack_spot_quorum_and_admin_delete():
    """H-1: Prevent node_id hijacking, spoofed heartbeats, unilateral spot-check bans, and unauthorized manifest deletion."""
    manifest = TinyDemoTransformer(seed=42).build_manifest()
    st = TrackerState(admin_token="trk-admin-999", spot_check_quorum=2)
    app = create_tracker_app(st)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        await c.post("/manifests", json=manifest.model_dump())

        # Register seed-A with Ed25519 identity
        sk_a = SigningKeyPair.generate()
        now = time.time()
        reg_a = SeedRegistration(
            node_id="seed-A",
            url="http://127.0.0.1:6001",
            public_key_b64="pk-a",
            model_id=manifest.model_id,
            layer_start=0,
            layer_end=3,
            sign_pub_b64=sk_a.public_key_b64,
            timestamp=now,
        )
        reg_a.signature_b64 = sk_a.sign_obj(_reg_sign_payload(reg_a))
        assert (await c.post("/register_seed", json=reg_a.model_dump())).status_code == 200

        # Attacker attempts to hijack seed-A with another key -> 403
        sk_evil = SigningKeyPair.generate()
        reg_hijack = SeedRegistration(
            node_id="seed-A",
            url="http://evil.local:6001",
            public_key_b64="pk-evil",
            model_id=manifest.model_id,
            layer_start=0,
            layer_end=3,
            sign_pub_b64=sk_evil.public_key_b64,
            timestamp=now,
        )
        reg_hijack.signature_b64 = sk_evil.sign_obj(_reg_sign_payload(reg_hijack))
        assert (await c.post("/register_seed", json=reg_hijack.model_dump())).status_code == 403

        # Unsigned heartbeat for Ed25519-bound seed -> 403
        assert (await c.post("/heartbeat", json={"node_id": "seed-A", "tokens_processed_delta": 10})).status_code == 403

        # Register seed-B as reference
        reg_b = SeedRegistration(
            node_id="seed-B",
            url="http://127.0.0.1:6002",
            public_key_b64="pk-b",
            model_id=manifest.model_id,
            layer_start=3,
            layer_end=6,
        )
        assert (await c.post("/register_seed", json=reg_b.model_dump())).status_code == 200

        # Single reporter cannot ban seed-A when spot_check_quorum=2
        rep1 = SpotCheckReport(
            reporter_id="client-1",
            target_node_id="seed-A",
            reference_node_id="seed-B",
            layer_start=0,
            layer_end=3,
            cosine_similarity=0.0,
        )
        r_sc1 = await c.post("/spot_check", json=rep1.model_dump())
        assert r_sc1.status_code == 200
        assert r_sc1.json()["action"] == "pending_quorum"
        assert st.seeds["seed-A"].banned is False

        # Unauthorized DELETE /manifests -> 403; with X-Tracker-Admin-Token -> 200
        assert (await c.delete(f"/manifests/{manifest.model_id}")).status_code == 403
        assert (
            await c.delete(
                f"/manifests/{manifest.model_id}",
                headers={"X-Tracker-Admin-Token": "trk-admin-999"},
            )
        ).status_code == 200


@pytest.mark.asyncio
async def test_updater_fail_closed_and_skills_ssrf_traversal(tmp_path: Path):
    """H-2 & C-4 & H-3: Updater refuses missing/failed SHA-256; Skills Hub blocks SSRF raw_url & traversal."""
    # 1. Updater refuses missing sha256_url (fail-closed!)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"exe"))
    ) as client:
        with pytest.raises(ValueError, match="Missing SHA256SUMS.txt"):
            await download_and_verify_release(
                download_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.13/StrataSetup-1.0.13.exe",
                asset_name="StrataSetup-1.0.13.exe",
                sha256_url=None,
                dest_dir=tmp_path,
                http_client=client,
            )

    # 2. Updater refuses HTTP 500 on SHA256SUMS.txt
    def fail_sums(req: httpx.Request) -> httpx.Response:
        if "SHA256SUMS" in str(req.url):
            return httpx.Response(500)
        return httpx.Response(200, content=b"exe")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_sums)) as client:
        with pytest.raises(ValueError, match="Failed to download SHA256SUMS.txt"):
            await download_and_verify_release(
                download_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.13/StrataSetup-1.0.13.exe",
                asset_name="StrataSetup-1.0.13.exe",
                sha256_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.13/SHA256SUMS.txt",
                sigstore_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.13/StrataSetup-1.0.13.exe.sigstore.json",
                dest_dir=tmp_path,
                http_client=client,
            )

    # 2b. Updater fails closed when Sigstore bundle URL is missing or verification fails
    exe_bytes = b"fake-signed-exe"
    exe_sha = hashlib.sha256(exe_bytes).hexdigest()

    def ok_sha_handler(req: httpx.Request) -> httpx.Response:
        if "SHA256SUMS" in str(req.url):
            return httpx.Response(200, text=f"{exe_sha}  StrataSetup-1.0.15.exe\n")
        if str(req.url).endswith(".sigstore.json"):
            return httpx.Response(200, text='{"mediaType":"application/vnd.dev.sigstore.bundle+json;version=0.3"}')
        return httpx.Response(200, content=exe_bytes)

    async with httpx.AsyncClient(transport=httpx.MockTransport(ok_sha_handler)) as client:
        with pytest.raises(ValueError, match="Missing Sigstore bundle"):
            await download_and_verify_release(
                download_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.15/StrataSetup-1.0.15.exe",
                asset_name="StrataSetup-1.0.15.exe",
                sha256_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.15/SHA256SUMS.txt",
                sigstore_url=None,
                dest_dir=tmp_path,
                http_client=client,
            )

        with pytest.raises(ValueError, match="Sigstore"):
            await download_and_verify_release(
                download_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.15/StrataSetup-1.0.15.exe",
                asset_name="StrataSetup-1.0.15.exe",
                sha256_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.15/SHA256SUMS.txt",
                sigstore_url="https://github.com/TechByte-300/Strata/releases/download/v1.0.15/StrataSetup-1.0.15.exe.sigstore.json",
                dest_dir=tmp_path,
                http_client=client,
                sigstore_verifier=lambda _p, _b, _r, _t: {"verified": False},
            )
        assert not (tmp_path / "StrataSetup-1.0.15.exe").exists()
        assert not (tmp_path / "StrataSetup-1.0.15.exe.part").exists()

    # 2c. verify_sigstore_bundle rejects malformed JSON
    dummy_exe = tmp_path / "StrataSetup-1.0.15.exe"
    dummy_exe.write_bytes(exe_bytes)
    with pytest.raises(ValueError, match="Invalid Sigstore bundle JSON"):
        verify_sigstore_bundle(dummy_exe, "not-json", repo="TechByte-300/Strata", tag_name="v1.0.15")

    # 3. Skills Hub rejects arbitrary SSRF raw_url
    with pytest.raises(ValueError, match="Untrusted raw_url"):
        await install_github_skill(
            source_repo="acme/repo",
            source_path="SKILL.md",
            branch="main",
            raw_url="http://127.0.0.1:8080/api/status",
            skills_dir=tmp_path / "skills",
        )

    # 4. Skills Hub blocks path traversal in toggle & update
    with pytest.raises(FileNotFoundError):
        toggle_installed_skill("../outside", True, skills_dir=tmp_path / "skills")
    with pytest.raises(FileNotFoundError):
        await update_installed_skill("../outside", skills_dir=tmp_path / "skills")


def test_p2p_bdecode_dos_udp_reflection_and_tensor_bounds():
    """M-1 & M-2: Deeply nested bencode fails cleanly, UDP mux never reflects arbitrary data, bad tensor shapes fail."""
    with pytest.raises(ValueError, match="depth"):
        bdecode(b"l" * 50 + b"e" * 50)
    with pytest.raises(ValueError, match="out of bounds"):
        bdecode(b"9999:abc")

    # _UDPMuxProtocol must NOT reflect arbitrary payload bytes after STRATA_PUNCH:
    sent: list[tuple[bytes, tuple[str, int]]] = []

    class FakeTransport:
        def sendto(self, data: bytes, addr: tuple[str, int]) -> None:
            sent.append((data, addr))

    proto = _UDPMuxProtocol(expected_punch_tag=None)
    proto.connection_made(FakeTransport())  # type: ignore[arg-type]
    proto.datagram_received(PUNCH_MAGIC + b"A" * 500, ("198.51.100.1", 1234))
    assert sent == []

    # deserialize_tensor bounds checks
    with pytest.raises(ValueError, match="Unsupported tensor dtype"):
        deserialize_tensor("AAAA", [1, 1], dtype="evil_dtype")
    with pytest.raises(ValueError, match="Invalid tensor dimension"):
        deserialize_tensor("AAAA", [1, -4, 8], dtype="float16")
    with pytest.raises(ValueError, match="mismatch"):
        deserialize_tensor("AAAA", [1, 10, 10], dtype="float32")


@pytest.mark.asyncio
async def test_avatar_proxy_blocks_ssrf_and_html_xss():
    """C-4 & H-4: Avatar proxy rejects external text/html or SVG XSS and private/non-HF URLs."""

    def evil_hf_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/api/organizations/evilorg/avatar" in url:
            return httpx.Response(200, json={"avatarUrl": "https://cdn-avatars.huggingface.co/evil.html"})
        if url == "https://cdn-avatars.huggingface.co/evil.html":
            return httpx.Response(200, content=b"<script>alert(1)</script>", headers={"content-type": "text/html"})
        if "/api/organizations/ssrf/avatar" in url:
            return httpx.Response(200, json={"avatarUrl": "http://127.0.0.1:8080/api/status"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(evil_hf_handler)) as mock_gh:
        app = create_ui_app(defer_model_load=True, github_http_client_override=mock_gh)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8080") as client:
            r_xss = await client.get("/api/models/avatar/evilorg")
            assert r_xss.status_code == 200
            assert "text/html" not in (r_xss.headers.get("content-type") or "")
            assert b"<script>" not in r_xss.content

            r_ssrf = await client.get("/api/models/avatar/ssrf")
            assert r_ssrf.status_code == 200
            assert b"strata" in r_ssrf.content.lower() or b"<svg" in r_ssrf.content
