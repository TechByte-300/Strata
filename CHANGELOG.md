# Changelog

All notable changes to **Strata** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.15] - 2026-11-29

### Added
- **Optional 4-bit NF4 & 8-bit weight quantization** (`swarm_lm/quantization.py`, `--weight-quant {none,int8,nf4}`): pure-PyTorch blockwise NF4 (~3.5× smaller than FP16) and row-wise INT8 (~2× smaller than FP16) quantization for `HFLayerSlice`. Strictly opt-in (`none` by default).
- **Server-side micro-batching on Seed Nodes** (`SeedBatchScheduler` in `swarm_lm/seed_node.py`): coalesces concurrent `/forward` requests within a configurable window (`max_batch_size=8`, `batch_window_ms=4.0`) and exposes live batching telemetry in `GET /health`.
- **NAT-resilient encrypted P2P relay fallback** (`swarm_lm/p2p_discovery.py`): multi-STUN `detect_nat_type()` (Cone vs Symmetric NAT / CGNAT) and room-scoped opaque UDP circuit relay (`UDPRelayServer`, `UDPRelayClient`, `connect_peer_with_relay_fallback()`) that forwards end-to-end encrypted packets when direct UDP hole punching is blocked.
- **Automated release changelogs**: `CHANGELOG.md` + GitHub Actions release workflow now extract or auto-generate structured release notes (with SHA-256 and `cosign verify-blob` verification instructions) for every tagged release.

### Security
- **Fail-closed Sigstore verification in auto-updater** (`swarm_lm/updater.py`): downloads and verifies `.exe.sigstore.json` bundles pinned to `https://github.com/TechByte-300/Strata/.github/workflows/release.yml@refs/tags/<tag>` (`https://token.actions.githubusercontent.com`) via `sigstore-python` or `cosign verify-blob` before launching any installer.
- **Hardened local workspace defaults** (`swarm_lm/ui/server.py`, `swarm_lm/workflow_engine.py`, `swarm_lm/ui/static/app.js`): workspaces start in `readonly` mode, Strata's install directory is always blocked (no `cwd` pre-registration), PowerShell/shell profiles and Start Menu Programs are blocked, and writing executable/script extensions requires explicit UI confirmation.
- **Removed API token from `GET /` HTML** (`swarm_lm/ui/server.py`, `run_swarm.py`, `swarm_lm/desktop.py`, `swarm_lm/ui/static/app.js`): desktop window receives the session token via URL fragment (`#strata_token=...`), immediately strips it from `window.location.hash`, and binds an `HttpOnly; SameSite=Strict` cookie via authenticated `POST /api/auth/session`.
- Added `SECURITY.md` with private vulnerability reporting instructions and manual Cosign verification guide.

## [1.0.14] - 2026-11-29

### Security
- Closed 21 security audit findings across P2P onion routing, tracker, model loader, UI server, skills hub, auto-updater, and Windows installers:
  - End-to-end encrypted activation tensors (`X25519 + ChaCha20-Poly1305`) + reverse-onion encryption + replay protection + SSRF next-hop allowlist.
  - Ed25519 identity binding for seed registrations and heartbeats, spot-check quorum anti-griefing, and admin token protection.
  - Strict `.safetensors`-only model loading (pickle fallback removed) with SHA-256 verification and shard path validation.
  - Local UI API token authentication, DNS rebinding protection, CSRF Origin validation, CSP headers, and SVG sandbox preview.
  - Keyless Sigstore/Cosign signing and GitHub Build Provenance attestation in `.github/workflows/release.yml`.
