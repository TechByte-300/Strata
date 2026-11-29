# Security Policy

## Supported Versions

Security updates are provided for the latest release on `main`:

| Version | Supported |
| ------- | --------- |
| `1.0.x` (latest) | Yes |
| `< 1.0.14` | No |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Instead, report them privately using **GitHub Private Vulnerability Reporting**:

1. Open the repository's **Security** tab on GitHub (`https://github.com/TechByte-300/Strata/security/advisories`).
2. Click **Report a vulnerability**.
3. Provide a clear description, affected file(s) or version, reproduction steps or proof-of-concept, and any suggested mitigation.

We aim to acknowledge reports within 48 hours and coordinate a fix and disclosure timeline with you.

## Security Architecture & Scope

Strata enforces defense-in-depth across its local desktop runtime and P2P network:

- **Auto-Updater Integrity**: Releases are signed in GitHub Actions with keyless Sigstore/Cosign bundles (`.exe.sigstore.json`) and SHA-256 manifests (`SHA256SUMS.txt`). The updater fails closed if either the SHA-256 digest or the Sigstore provenance bundle pinned to `https://github.com/TechByte-300/Strata/.github/workflows/release.yml@refs/tags/v*` (`https://token.actions.githubusercontent.com`) is missing or invalid.
- **Local UI & Workspace Isolation**: The local API binds to `127.0.0.1`, enforces `Host`/`Origin` validation, authenticates requests via a per-session token passed to the desktop window in the URL fragment (not embedded in `GET /` HTML), defaults workspaces to `readonly`, blocks Strata's install directory and sensitive OS/profile paths, and requires explicit user confirmation before writing executable or script extensions.
- **Model Weights**: Only `.safetensors` shards are loaded (legacy pickle checkpoints are rejected), with SHA-256 verification and strict path validation.
- **P2P Inference**: Intermediate activation tensors are end-to-end encrypted per hop (X25519 + ChaCha20-Poly1305) with reverse-onion encryption and replay protection.

## Verifying Official Releases Manually

Every GitHub Release includes `SHA256SUMS.txt` and `StrataSetup-<version>.exe.sigstore.json`. You can verify an installer locally with `cosign`:

```bash
cosign verify-blob \
  --bundle StrataSetup-<version>.exe.sigstore.json \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity-regexp "^https://github\.com/TechByte-300/Strata/\.github/workflows/release\.yml@refs/tags/v" \
  StrataSetup-<version>.exe
```
