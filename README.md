<p align="center">
  <img src="assets/banner.svg" alt="Strata — Peer-to-peer LLM inference across home PCs" width="100%" />
</p>

# Strata

**Decentralized P2P distributed LLM inference for home PCs — BitTorrent-style layer sharding, local-edge privacy, onion routing, and zero-server discovery.**

Strata pools spare RAM/VRAM across everyday computers to run open-weight language models without central corporate inference servers or subscriptions. Every participant keeps tokenization, `embed_tokens`, and `lm_head` strictly on their own device while intermediate transformer layers are computed across peers.

---

## Key Features

- **Lazy `safetensors` Layer Slicing:** Each seed node reads only its assigned layer range from disk (`meta`-device skeleton + `safe_open`), using a fraction of the full model's RAM/VRAM.
- **Privacy by Default (Split-Inference + Onion Routing):** Prompts and generated text never leave the client. Intermediate activations are onion-wrapped so each intermediate peer only knows its immediate predecessor and successor.
- **INT8 Activation Compression & Persistent Connection Pool:** Per-tensor symmetric INT8 quantization cuts inter-node activation bandwidth in half relative to FP16 (`cosine_similarity > 0.998`), switchable between `INT8`, `FP16`, and `FP32`.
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
- Python `3.12+` (`uv` or `pip`)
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
- **Content-addressed manifests (`.aimodel`):** SHA-256 verification per layer block.
- **Privacy:** Prompts are tokenized and decoded locally; intermediate hops only observe encrypted tensors.

---

## Roadmap

- [x] Lazy `safetensors` slicing, LRU/TTL KV-cache, INT8 activation compression
- [x] Onion routing, hot-swap failover, SQLite quota ledger & Spot-Check anti-cheat
- [x] Desktop UI (`--desktop`), multi-network Chrome tabs, projects, skills, OpenAI API
- [x] Zero-server discovery via Google STUN (RFC 5389) + BitTorrent Mainline DHT (BEP-05) + UDP Hole Punching
- [ ] Direct QUIC / Iroh tensor transport across NAT (replacing HTTP between remote seeds)
- [ ] P2P layer weight distribution between peers without HuggingFace WebSeed
- [ ] Native Rust + `llama.cpp` (GGUF) + Tauri standalone installer

---

## License

[MIT](LICENSE)
