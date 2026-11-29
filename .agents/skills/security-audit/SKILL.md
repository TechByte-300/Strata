---
name: security-audit
description: >-
  Comprehensive security audit skill for Strata (swarm-lm) and P2P distributed
  LLM inference projects. Use this skill when the user asks to audit, review, or
  check the repository, torrent/P2P network, crypto/onion routing, tracker, UI,
  auto-updater, skills hub, or installers for security vulnerabilities.
---

# Security Audit Skill (Strata / P2P Distributed Inference)

Perform a structured, evidence-based security audit across the entire codebase,
covering network boundaries, cryptography, P2P protocols, local APIs, frontend,
supply chain, and Windows installers.

## Audit Methodology

### 1. Attack Surface & Threat Model Mapping
Enumerate every entry point and trust boundary:
- **P2P & Discovery layer**: UDP sockets (STUN, BEP-05 Mainline DHT, hole punching), bencode parser, room secrets/infohashes.
- **Crypto & Onion Routing**: Key exchange (X25519), KDF (HKDF), AEAD (AES-GCM), replay protection, tensor encryption vs. routing-only encryption, deserialization bounds.
- **Tracker & Economy**: Authentication (`X-Swarm-Secret`), seed registration, heartbeats, credit minting, Spot-Check banning, manifest deletion/poisoning, SQLite concurrency/injection.
- **Seed Node & Client**: SSRF via `next_url` or seed URLs, memory/OOM DoS via untrusted `tensor_shape` or unbounded caches, KV-cache cross-session leakage, model loading (`safetensors`, `trust_remote_code`, path traversal).
- **Local UI Server & OpenAI API**: Bind address, CORS, DNS rebinding / CSRF, authentication, arbitrary file read/write, command injection, workflow/skill execution.
- **Frontend (`app.js`, `formatter.js`, `workflow.js`, `index.html`)**: DOM XSS (`innerHTML`, markdown rendering), untrusted model/skill/peer output injection, token/secret storage.
- **Skills Hub & Auto-Updater**: SSRF, path traversal (`skill_id`), GitHub API/download integrity, Authenticode/Sigstore/SHA-256 verification, command execution during update.
- **Installers & CI/CD**: PowerShell injection, DLL hijacking, unsafe temp paths, privilege escalation, GitHub Actions workflow permissions & action pinning.
- **Secrets & Dependencies**: Hardcoded keys/tokens, committed `.db`/cache artifacts, dependency pinning and known vulnerable patterns.

### 2. Code Inspection Rules
- Read every production source file in full — never extrapolate from filenames or READMEs.
- Verify every claimed security control in `README.md` against actual code (e.g., whether tensors are encrypted or sent in plaintext, whether SHA-256 manifests are verified, whether `trust_remote_code=False` is enforced everywhere).
- Check for subtle logic bugs: unauthenticated ban/griefing (`POST /spot_check`), self-reported credit farming (`tokens_processed_delta`), non-constant-time secret comparison, unbounded recursion in parsers (`bdecode`), integer/shape overflow in `np.frombuffer().reshape(shape)`.

### 3. Severity Classification
Classify each verified finding using practical exploitability + impact:
- **CRITICAL**: Remote Code Execution (RCE), full auth bypass, arbitrary file overwrite/read across trust boundaries, complete breakdown of core privacy/security guarantee, supply-chain compromise.
- **HIGH**: SSRF (especially seed-to-internal network), unauthenticated DoS/banning/griefing, stored/DOM XSS leading to local API takeover, path traversal, unverified binary update execution.
- **MEDIUM**: Weak randomness/hashing, timing side-channels, missing CSRF/DNS-rebinding protection on localhost APIs, memory exhaustion/unbounded queues, credit/economy manipulation.
- **LOW / INFO**: Hardening gaps, verbose error leakage, missing security headers, committed runtime state files, defense-in-depth improvements.

### 4. Reporting Standard
Produce a structured report containing:
1. **Executive Summary** with risk counts by severity and top immediate priorities.
2. **Verification Matrix** comparing documented security claims against actual implementation.
3. **Detailed Findings** grouped by severity, each with:
   - Exact file path and line numbers (`file://` clickable links)
   - Root cause and attack scenario / PoC
   - Concrete remediation (exact code-level fix)
4. **Prioritized Fix Roadmap** (Quick Wins -> Core Protocol Fixes -> Hardening).
