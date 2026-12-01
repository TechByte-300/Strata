# Changelog

All notable changes to **Strata** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.1.5] - 2026-12-01

### Performance & GPU Acceleration
- **INT8 Tensor Core $\mathbb{Z}_{2^{64}}$ Ring Engine (`torch._int_mm` $\to$ Exact `int32`)** (`swarm_lm/secret_sharing.py`, `swarm_lm/model_slice.py`):
  - Replaced `float64` GPU ring arithmetic (throttled to 1/64 speed on consumer GeForce GPUs) with an **8×3 balanced signed `int8` limb engine**: stores encoded weights in **3 bytes/weight** (`2.67×` less VRAM & memory bandwidth than `float64`) and executes via **NVIDIA INT8 Tensor Cores (`torch._int_mm` $\to$ `int32`)** at full GeForce Tensor Core throughput while maintaining **100% bit-for-bit equality** (`torch.equal`) modulo $2^{64}$.
  - Includes an automatic **full-speed `FP32` chunked fallback** (`K_chunk=512`, `allow_tf32=False`, exact in IEEE-754 24-bit mantissa) for non-CUDA GPUs and offloads `forward_linear` via `asyncio.to_thread` so heavy compute never stalls seed heartbeats.
- **AMD Radeon GPU Detection & Roadmap (`ROCm` / `DirectML`)** (`swarm_lm/hardware.py`, `README.md`):
  - Added live AMD ROCm (`torch.version.hip`), `rocm-smi`, and `torch-directml` detection in `detect_gpus()` and `get_hardware_snapshot()`, plus a 3-phase AMD Radeon acceleration roadmap (`ROCm/HIP`, Windows `DirectML`, and `Vulkan/GGUF`).

### Security & Hardened Defaults
- **Server- & Client-Verified IP-to-ASN Anti-Sybil (`swarm_lm/asn_lookup.py`, `swarm_lm/tracker.py`, `swarm_lm/secret_sharing.py`)**:
  - Closed self-reported `reg.asn` spoofing: tracker ignores peer-supplied `asn` strings and derives operator identity strictly from peer IP/domain; clients independently enforce diversity across an embedded cloud/VPS CIDR table (Hetzner, OVH, DigitalOcean, AWS, GCP, Azure, Vultr, Linode, Contabo, Oracle, Scaleway, Selectel) and `/16` BGP allocation blocks.
- **Private / LAN Relay SSRF Protection (`swarm_lm/seed_node.py`, `swarm_lm/asn_lookup.py`, `swarm_lm/client.py`)**:
  - `authorize_next_url()` resolves DNS and blocks relay forwarding into RFC1918 (`192.168.x.x`, `10.x.x.x`, `172.16.x.x`), loopback (`127.x.x.x`, `localhost`), CGNAT (`100.64.x.x`), and link-local (`169.254.x.x`) addresses (`HTTP 403`) unless the room is explicitly local-only.
- **Stronger Privacy Defaults & Explicit UI Controls (`swarm_lm/client.py`, `swarm_lm/ui/server.py`, `swarm_lm/ui/static/index.html`, `swarm_lm/ui/static/app.js`)**:
  - Switched default Secret Sharing mode from `edge` to **`full` (`Full (All 2..N)`)**, enabled **`relay_privacy=True`** by default (`Max shares = 4`), fixed the Russian `Только TEE` checkbox label and DHT online seed counter, exposed `Relay IP` and fail-closed `Strict` checkboxes in Chat Parameters, and added an explicit `⚠ 1-peer fallback` warning badge whenever `< 2` independent peers are available.

## [1.1.4] - 2026-12-01

### UI Polish
- **Button Glow Removal & Centered Button Text** (`swarm_lm/ui/static/style.css`):
  - Removed accent glow `box-shadow` from primary buttons (`.btn.primary`), send button (`.send-icon-btn`), filter pills, and modal tabs for a cleaner flat tactile look.
  - Centered button labels vertically and horizontally (`inline-flex`, `align-items: center`, `justify-content: center`, `text-align: center`, `line-height: 1.2`) across `.btn`, `.filter-pill`, `.suggestion-btn`, and `.modal-tab`.

## [1.1.3] - 2026-12-01

### UI & Desktop Polish
- **Soft Warm Graphite UI Redesign** (`swarm_lm/ui/static/style.css`, `swarm_lm/ui/static/workflow.js`, `swarm_lm/desktop.py`):
  - Replaced harsh near-black surfaces and opaque wireframe borders with lifted warm graphite tones (`#191817` / `#1d1c1a` / `#22201e`), translucent hairline dividers, and a calmer muted clay accent (`#d46b4e`).
  - Redesigned top network tabs into clean pill tabs, softened sidebar containers, cards, modals, chat bubbles, floating composer, and workflow graph nodes with larger organic border radii and smooth transitions.
- **Crisp Pixel-Aligned Taskbar & App Icon** (`swarm_lm/ui/static/strata-icon.ico`, `strata-icon.png`, `strata-icon.svg`, `swarm_lm/desktop.py`):
  - Regenerated multi-resolution Windows `.ico` containing all native DPI sizes (`16, 20, 24, 32, 40, 48, 64, 96, 128` as uncompressed 32-bit BGRA DIB + `256` PNG) with pixel-grid stem snapping for small taskbar sizes.
  - Updated `_apply_windows_window_icon()` to query exact DPI-aware system icon metrics (`GetDpiForWindow` / `GetSystemMetricsForDpi`) so Windows renders the native icon frame without blurry downscaling.

## [1.1.2] - 2026-12-01

### Performance & GPU Acceleration
- **GPU-Native $\mathbb{Z}_{2^{64}}$ Ring Matrix Multiplication & VRAM Weight Caching** (`swarm_lm/secret_sharing.py`, `swarm_lm/model_slice.py`, `swarm_lm/seed_node.py`):
  - Eliminated the per-token GPU $\to$ CPU weight copy and float-to-`int64` reconversion bottleneck in `forward_linear()`: encoded ring weights (`CachedRingWeight`) are now prepared once and cached directly in GPU VRAM / system RAM with an explicit LRU memory budget.
  - Replaced unaccelerated CPU `int64` `matmul` with **16-bit limb decomposition over IEEE-754 `float64` batched GEMM** (`ring_linear_forward()`, executed via cuBLAS on CUDA GPUs and AVX2/AVX-512 BLAS on CPUs), preserving **100% bit-for-bit equality** (`torch.equal`) modulo $2^{64}$ for deterministic Share Spot-Checks while accelerating linear share evaluation by **~6.6× on CPU** and **100×+ on GPU**.
- **Fused Linear Projections & Persistent Binary AEAD WebSocket (`/ws/linear`)** (`swarm_lm/model_slice.py`, `swarm_lm/crypto.py`, `swarm_lm/seed_node.py`, `swarm_lm/client.py`):
  - Added fused `qkv_fused` (`[q_proj, k_proj, v_proj]`) and `gate_up_fused` (`[gate_proj, up_proj]`) projections for HuggingFace CausalLM slices, cutting per-layer Secret Sharing network scatter-gather rounds from 6 down to 4.
  - Added persistent binary WebSocket transport `/ws/linear` (`pack_binary_tensor` / `unpack_binary_tensor` + `AES-256-GCM` monotonic-nonce framing) eliminating JSON and Base64 serialization overhead per share, with transparent HTTP fallback.
- **Lossless Local Speculative Decoding (`speculative_steps` & Local Drafters)** (`swarm_lm/model_slice.py`, `swarm_lm/client.py`, `swarm_lm/ui/server.py`, `swarm_lm/ui/static/app.js`):
  - Added `PromptLookupDrafter` (0 MB zero-weight suffix N-gram drafter, auto-enabled in UI `Full (All 2..N)` mode) and `LocalCausalDraftModel` (100% offline client-side draft LM wrapper).
  - Verifies `[next_tok, *draft_tokens]` in a single batched Full Secret Sharing swarm pass via lossless speculative verification (Leviathan et al.) with automatic KV-cache rollback (`crop` / slice), yielding **100% identical target-model outputs** in a fraction of the network round-trips.

### Security & Anti-Collusion
- **Client-Side CSPRNG Route & Share Selection (`GET /peers`)** (`swarm_lm/tracker.py`, `swarm_lm/client.py`):
  - Tracker now exposes the active peer catalog via `GET /peers`; `SwarmClient` plans layer chains and selects secret-share peers locally using OS CSPRNG so a compromised tracker cannot force colluding subsets.
- **ASN / Hosting-Provider Anti-Sybil Diversity** (`swarm_lm/protocol.py`, `swarm_lm/tracker.py`, `swarm_lm/secret_sharing.py`):
  - Added `asn` metadata propagation (`SeedRegistration`, `HopInfo`, `SeedRecord`) and upgraded `select_diverse_peers()` to enforce both distinct `/24` (`/48` IPv6) subnets **and** distinct ASNs, blocking multi-subnet cloud VPS farms from receiving $\ge 2$ shares.
- **Blind Onion Guard Relay (`relay_privacy`), Fail-Closed `strict_privacy` & Sequence Bucket Padding** (`swarm_lm/seed_node.py`, `swarm_lm/client.py`, `swarm_lm/secret_sharing.py`):
  - `/forward_linear` now supports multi-hop blind onion relaying so an independent Guard peer hides the client's IP address from compute peers without seeing the share tensor.
  - Added `strict_privacy=True` to block silent fallback to 1-peer plaintext when fewer than `min_shares` independent peers are available, and `pad_seq_for_privacy()` (`seq_pad_bucket=16`) to hide exact prompt and draft lengths.

## [1.1.1] - 2026-11-30

### Security & Accuracy
- **True Modular Additive Secret Sharing over $\mathbb{Z}_{2^{64}}$ (`int64` fixed-point)** (`swarm_lm/secret_sharing.py`, `swarm_lm/crypto.py`, `swarm_lm/model_slice.py`, `swarm_lm/seed_node.py`, `swarm_lm/client.py`):
  - Replaced floating-point Gaussian masking with exact uniform modular arithmetic in $\mathbb{Z}_{2^{64}}$ (`os.urandom` over all $2^{64}$ ring elements, scale $2^{16}$), giving strictly **0 bits of mutual information** for any strict subset of $< k$ shares (Shannon perfect secrecy under the non-colluding peers assumption).
  - Seed nodes execute `/forward_linear` shares in exact wrapping `int64` arithmetic instead of GPU `float16`, eliminating `FP16` rounding amplification and catastrophic cancellation.
  - Added `weight_quant` propagation (`SeedRegistration`, `HopInfo`) and `group_peers_by_quant()` so Secret Sharing never mixes incompatible weight formats (e.g. `NF4` + `FP16`) across shares of the same tensor.
  - Share Spot-Check on $\mathbb{Z}_{2^{64}}$ shares now verifies **bit-for-bit equality** (`torch.equal`), catching even a 1-bit sabotage deterministically.
- **Honest threat-model note**:
  - `Fast (Edge 2..N)` protects entry/exit boundary layers against direct embedding/logit inversion with low latency, while middle layers run on a single peer (not protected against middle-layer activation inversion).
  - `Full (All 2..N)` applies $\mathbb{Z}_{2^{64}}$ Secret Sharing to every layer (higher network latency).
  - Secret Sharing protects against any $< k$ peers; if all $k$ selected peers collude (e.g. an attacker renting servers across distinct `/24` subnets), they can reconstruct the input. For strictly confidential secrets, use local mode or a trusted private room.

## [1.1.0] - 2026-11-30

### Added
- **Fast Edge Secret Sharing (`edge` default / `full` / `off`)** (`swarm_lm/client.py`, `swarm_lm/model_slice.py`, `swarm_lm/seed_node.py`, `swarm_lm/ui/static/index.html`, `swarm_lm/ui/static/app.js`):
  - Protects entry and exit boundary layers (`[0..edge_layers)` and `[N-edge_layers..N)`) with N-party Additive Secret Sharing (`2..N` random shares + inline Share Spot-Check) while executing deep middle layers in a single fast encrypted `/forward` hop (`sub_layer_start`/`sub_layer_end`), delivering **~10× fewer network round-trips** over the internet with zero accuracy loss.
  - Full all-layer Secret Sharing remains selectable via `Full (All 2..N)` in Chat Parameters.
- **Anti-Sybil Farm Protection (`/24` Subnet Diversity & Tracker Cap)** (`swarm_lm/secret_sharing.py`, `swarm_lm/tracker.py`):
  - `select_diverse_peers()` enforces at most one share per public IPv4 `/24` (or IPv6 `/48`) subnet so a single-server/single-IP Sybil farm can never receive two shares of the same secret.
  - `TrackerState(max_seeds_per_subnet=8)` caps concurrent active seed registrations per public subnet (`HTTP 429` on Sybil flood), while exempting loopback/local clusters.

## [1.0.16] - 2026-11-29

### Added
- **N-Party Additive Secret Sharing with Random $k$-Splitting (`2..N`) & Share Spot-Check** (`swarm_lm/secret_sharing.py`, `swarm_lm/client.py`, `swarm_lm/seed_node.py`, `swarm_lm/model_slice.py`):
  - Splits linear Transformer projections (`q_proj`, `k_proj`, `v_proj`, `o_proj`, `gate_proj`, `up_proj`, `down_proj` / `TinyCausalBlock`) into a cryptographically random number of additive noise shares $k \in [2..N]$ across independent peers.
  - Every individual peer receives statistically pure noise and cannot reconstruct prompts, activations, or responses even with full memory/VRAM access; client keeps KV-cache and lightweight non-linearities (`RMSNorm`, `RoPE`, `Softmax`, `SiLU`/`GELU`) locally and reconstructs exact outputs with zero accuracy loss.
  - Inline **Share Spot-Check** verifies random shares on a second reference peer, automatically bans cheaters via signed `SpotCheckReport`, and substitutes the honest share result.
  - Enabled by default in Studio & Chat parameters (`Secret Sharing (2..N)` + configurable `Max shares`).

### Fixed
- **HuggingFace XetHub model download SHA-256 verification** (`swarm_lm/model_slice.py`): fixed false SHA-256 mismatch on HuggingFace XetHub CDN redirects by reading authoritative `X-Linked-Etag` from the redirect history (`head.history`) instead of the Xet Merkle `ETag` on the final CDN hop; preserved real network error messages instead of masking them as blocked pickle repos.
- **GitHub Releases auto-updater** (`swarm_lm/updater.py`, `.github/workflows/release.yml`, `swarm_lm/ui/server.py`, `swarm_lm/ui/static/app.js`):
  - Fixed `sigstore 4.x` compatibility (`verifier.verify_artifact` now passes `bytes` instead of a file handle).
  - Added `--new-bundle-format` to `cosign sign-blob` in release workflow and added legacy Cosign bundle conversion (with Rekor `inclusionProof` lookup) so existing `v1.0.15` releases verify cryptographically too.
  - Added automatic `github.com/<repo>/releases/latest` + `expanded_assets` fallback when `api.github.com` returns `403`/`429` rate limits, plus optional `GITHUB_TOKEN`/`GH_TOKEN` support.
  - Exposed `sigstore_verified` in `/api/status` and made `#update-banner` display update errors with a Retry button instead of hiding silently.
- **UI security & UX audit fixes** (`swarm_lm/ui/static/app.js`, `swarm_lm/ui/static/index.html`, `swarm_lm/ui/static/workflow.js`):
  - Removed CSP-blocked inline `onerror` in `getModelLogoHtml` in favor of a delegated capture-phase error listener, escaped model repo URLs, and added `noreferrer` on external GitHub links.
  - Fixed `403` error when opening Studio Workspace Files without a bound folder (shows a friendly folder bind button and auto-revalidates saved paths across restarts); cleared open editor state when switching projects.
  - Fixed `temperature = 0` being reset to `0.7`, cleaned up empty assistant bubbles & history on chat send failure, prevented `#sel-chat-model` 2.5s DOM flicker, synced model catalog & HF search cards on load state transitions, and removed duplicate `#btn-retry-status` listener.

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
