<p align="center">
  <img src="assets/banner.svg" alt="Strata — Peer-to-peer LLM inference across home PCs" width="100%" />
</p>

<p align="center">
  <a href="#models">Models</a> · <a href="#quick-start">Install</a> · <a href="#hardware">Hardware</a> · <a href="#tools">Tools</a> · <a href="#help">Help</a> · <a href="#support">Support</a>
</p>

<p align="center">
  <a href="https://github.com/TechByte-300/Strata/releases/latest"><img alt="Download the latest Strata release" src="https://img.shields.io/github/v/release/TechByte-300/Strata?label=download&amp;color=00a98f" /></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-91b51c" /></a>
</p>

<p align="center">
  <strong>English</strong> · <a href="docs/i18n/zh-CN.md">简体中文</a> · <a href="docs/i18n/ja.md">日本語</a> · <a href="docs/i18n/de.md">Deutsch</a> · <a href="docs/i18n/fr.md">Français</a> · <a href="docs/i18n/es.md">Español</a> · <a href="docs/i18n/pt-BR.md">Português</a> · <a href="docs/i18n/pl.md">Polski</a> · <a href="docs/i18n/ru.md">Русский</a>
</p>

# Strata

**Decentralized P2P distributed LLM inference for home PCs — BitTorrent-style layer sharding, local-edge privacy, onion routing, and zero-server discovery.**

Strata pools spare RAM/VRAM across everyday computers to run open-weight language models without central corporate inference servers or subscriptions. Every participant keeps tokenization, `embed_tokens`, and `lm_head` strictly on their own device while intermediate transformer layers are computed across peers.

---

## Key Features

- **Lazy `safetensors` Layer Slicing:** Each seed node reads only its assigned layer range from disk (`meta`-device skeleton + `safe_open`), using a fraction of the full model's RAM/VRAM.
- **Full-Model Information-Theoretic Privacy ($\mathbb{Z}_{2^{64}}$ Secret Sharing + Blind Onion Relays):** Prompts, embeddings, non-linearities, KV-cache, and `lm_head` stay on the client, while every linear layer (entry, middle, and exit) is split into $k \in [2..N]$ uniform 64-bit shares across independent providers/ASNs via blind Guard Relays that hide the client's IP.
- **INT8 Tensor Core Ring Math & Lossless Speculative Decoding:** Seed GPUs evaluate 64-bit shares **bit-exactly** (`torch.equal`) using 3-byte balanced `int8` weights on **NVIDIA INT8 Tensor Cores (`torch._int_mm` $\to$ `int32`)** (with full-speed `FP32` fallback for non-CUDA GPUs), paired with fused `QKV`/`MLP` projections, persistent binary AEAD WebSockets (`/ws/linear`), and client-local lossless Speculative Decoding.
- **Fault-Tolerant KV-Cache & Hot-Swap:** LRU + TTL `SessionCacheManager` on seeds plus automatic mid-generation failover to backup seeds with prefix prefill if a peer drops out.
- **Anti-Farming Economy & Spot-Check Anti-Cheat:** Non-transferable, uptime-multiplied (`1.0x`–`2.0x`), scarce-layer-boosted, capped & decaying compute credits persisted in SQLite. Blind probabilistic Spot-Checks detect and ban malicious seeds via cosine similarity.
- **Zero-Server P2P Discovery (Google STUN + Mainline DHT):** Pure-Python `asyncio` UDP client implementing RFC 5389 STUN (`stun.l.google.com:19302`), BEP-05 BitTorrent Mainline DHT (`get_peers` / `announce_peer`), and UDP Hole Punching for serverless private rooms (`strata://dht/<room>#<secret>`).
- **Desktop Client + OpenAI-Compatible API:** Clean multi-network tabbed desktop UI (`--desktop`), project & chat management, local skills, plugin catalog, and a local `/v1/chat/completions` endpoint (streaming + non-streaming).

---

## Architecture Overview

```mermaid
flowchart LR
    Client["Client (Local Edge: embed_tokens + lm_head)"]
    Discovery["Tracker / Mainline DHT + Google STUN"]
    S1["Seed 1 (Layers 0..N/3)"]
    S2["Seed 2 (Layers N/3..2N/3)"]
    S3["Seed 3 (Layers 2N/3..N)"]
    SB["Backup Seed (Hot-Swap)"]

    Client -. "1. Route / Peer Discovery" .-> Discovery
    Client == "2. Onion-Encrypted INT8 Tensors" ==> S1
    S1 ==> S2
    S2 ==> S3
    S3 ==> Client
    S2 -. "Failover + KV Prefill" .-> SB
```

---

## Quick Start

### Requirements
- Python `3.12` or `3.13` (`uv` or `pip`)
- Windows / Linux / macOS

### 1. Install dependencies
```powershell
uv sync
# or with pip:
python -m venv .venv
.\.venv\Scripts\pip install -e .
```

### 2. Launch a local cluster + Desktop window
```powershell
# Fast synthetic demo mode (no model download required)
.\.venv\Scripts\python.exe run_swarm.py --mode demo --desktop

# Real HuggingFace model (auto-detects layers, lazy safetensors, INT8)
.\.venv\Scripts\python.exe run_swarm.py --mode real --hf-model HuggingFaceTB/SmolLM2-135M-Instruct --dtype int8 --desktop

# Or Qwen2.5-0.5B-Instruct
.\.venv\Scripts\python.exe run_swarm.py --mode real --hf-model Qwen/Qwen2.5-0.5B-Instruct --dtype int8 --desktop
```

### 3. Windows Desktop Installer & Verification

You can install Strata into `%LOCALAPPDATA%\Strata` with Start Menu & Desktop shortcuts in one command:
```powershell
powershell -ExecutionPolicy Bypass -File .\installer\install_strata.ps1
```

To compile a standalone `StrataSetup-0.1.0.exe` + `SHA256SUMS.txt` (requires Inno Setup 6):
```powershell
.\installer\build_installer.ps1
# With Sigstore keyless signing (Fulcio + Rekor):
.\installer\build_installer.ps1 -Sigstore
```

Every GitHub Release built via [`.github/workflows/release.yml`](.github/workflows/release.yml) runs the full test suite, signs the installer and `SHA256SUMS.txt` with **Sigstore (Cosign keyless OIDC)**, and publishes a **GitHub Build Provenance Attestation**. Verify any release locally with:
```powershell
cosign verify-blob StrataSetup-0.1.0.exe `
  --bundle StrataSetup-0.1.0.exe.sigstore.json `
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" `
  --certificate-identity-regexp "^https://github\.com/.*/\.github/workflows/release\.yml@refs/tags/v"
```

### 4. OpenAI-Compatible API
Point any OpenAI SDK, Cursor, or script to:
```
http://127.0.0.1:8080/v1/chat/completions
```

---

## Models

Start with [SmolLM2-135M-Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct) or [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct). The [launch examples](#quick-start) use INT8 weights. Demo mode simulates a cluster without downloading a model.

## Hardware

Each peer needs enough RAM or VRAM for its assigned layers and runtime buffers. Memory use also depends on context length and precision. NVIDIA GPUs with INT8 Tensor Cores can accelerate supported operations. See the [roadmap](#roadmap) for planned AMD backends.

## Tools

- **Desktop** — launch with `--desktop` to manage chats, projects and network connections.
- **Local API** — point your OpenAI-compatible client at `http://127.0.0.1:8080/v1` for chat completions.
- **Diagnostics** — [run the test suite](#running-tests) to check a local installation.

## Help

If startup fails, check your Python version with `uv run python --version` and try demo mode first. If the demo works but a model fails, check the model ID, available memory and network access.

For bugs, [open an issue](https://github.com/TechByte-300/Strata/issues/new) with your OS, Python version, launch command and a redacted error message. Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## Support

Star the repository, [test a release](https://github.com/TechByte-300/Strata/releases/latest) or [contribute a fix](https://github.com/TechByte-300/Strata/pulls). Translation improvements are welcome in [docs/i18n](docs/i18n).

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Covers:
- Onion encryption isolation & INT8 quantization accuracy
- Autoregressive equivalence between full and layer-sliced models with KV-cache
- Mid-generation hot-swap failover recovery
- Quota uptime multiplier, cap, decay, SQLite persistence & Spot-Check bans
- RFC 5389 STUN, BEP-05 Mainline DHT announce/discovery, and UDP hole punching
- Multi-server UI, waiting lobby, skills, and `/v1/chat/completions`

---

## Security Model

- **No executable weights:** Strictly `safetensors` / safe tensor formats (`trust_remote_code=False`, no `pickle` execution).
- **Content-addressed manifests (`.aimodel`):** SHA-256 verification per layer block, plus Sigstore/Cosign keyless OIDC release verification.
- **Zero-Leakage Full Secret Sharing (Default):** All linear projections default to $k$-party modular additive secret sharing over $\mathbb{Z}_{2^{64}}$ (`Full` mode) with **bit-for-bit Share Spot-Checks**, **server- & client-verified IP-to-ASN operator diversity** (immune to self-reported ASN spoofing), **blind Onion Guard Relays** (with private/LAN SSRF blocking), sequence-length bucket padding, and optional fail-closed `Strict` mode.

---

## Roadmap

### Completed
- [x] Lazy `safetensors` slicing, optional NF4/INT8 weight quantization, LRU/TTL KV-cache & micro-batching
- [x] End-to-end X25519 + AES-256-GCM onion routing, hot-swap failover, SQLite quota ledger & Ed25519 Spot-Check anti-cheat
- [x] Zero-server discovery via Google STUN (RFC 5389) + BitTorrent Mainline DHT (BEP-05) + UDP hole punching & encrypted relay fallback
- [x] Full-model $\mathbb{Z}_{2^{64}}$ Secret Sharing on **INT8 Tensor Cores (`torch._int_mm`)**, fused QKV/MLP, binary `/ws/linear` WebSockets, lossless local Speculative Decoding, verified ASN anti-Sybil & blind Guard Relays
- [x] Desktop Studio (`--desktop`), multi-network tabs, projects, skills hub, Sigstore auto-updater & OpenAI `/v1/chat/completions` API

### Next — AMD Radeon GPU Support ("Red Team" Compute Initiative)
- [ ] **Phase 1 — Native AMD ROCm / HIP Acceleration (Linux & Windows HIP SDK):** Full seed & edge inference on **AMD Radeon RX 7000 / RX 9000 (RDNA 3 / RDNA 4)** and Instinct GPUs, using WMMA / Matrix Cores and the built-in exact `INT8 -> FP32` chunked ring engine (hardware telemetry for `ROCm` / `rocm-smi` is already wired in `swarm_lm/hardware.py`).
- [ ] **Phase 2 — Windows Plug-and-Play via DirectML (`torch-directml`):** Zero-setup Windows GPU execution for **Radeon RX 6000 / 7000 / 9000** discrete cards and **Ryzen AI / Radeon 780M / 890M** APUs with automatic unified-memory (UMA) shard sizing.
- [ ] **Phase 3 — Vulkan & `llama.cpp` (GGUF) Cross-Vendor Backend:** Vendor-neutral Vulkan compute shaders supporting older **Radeon RX 500 / Vega / RX 5000**, Intel Arc, and integrated GPUs inside a standalone native Rust + Tauri client.

### Next — P2P Network & Cryptography
- [ ] Server-to-server 3-party MPC (Beaver triples / RSS) for non-linear layers between low-latency seed peers
- [ ] Direct QUIC / Iroh binary tensor transport across NAT
- [ ] BitTorrent-style P2P `.safetensors` shard swarming between peers without HuggingFace WebSeed

---

## License

[MIT](LICENSE)
