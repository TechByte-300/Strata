<#
.SYNOPSIS
    Builds StrataSetup-.exe (via Inno Setup), optionally signs it with Authenticode / Azure Trusted Signing,
    and generates SHA256SUMS.txt for GitHub Releases verification.
#>

param(
    [string]$Version = "1.0.16",
    [string]$CertThumbprint = $env:STRATA_CERT_THUMBPRINT,
    [string]$TimestampUrl = "https://timestamp.digicert.com",
    [switch]$Sigstore
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$distDir = Join-Path $root "dist"
New-Item -ItemType Directory -Path $distDir -Force | Out-Null

$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $iscc) {
    $defaultIscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if (Test-Path $defaultIscc) { $iscc = Get-Item $defaultIscc }
}

if (-not $iscc) {
    Write-Warning "Inno Setup 6 (ISCC.exe) not found. Install via: winget install JRSoftware.InnoSetup"
    Write-Host "You can still run the transparent PowerShell installer directly:"
    Write-Host "  powershell -ExecutionPolicy Bypass -File .\installer\install_strata.ps1"
    exit 1
}

Write-Host "[1/3] Compiling Inno Setup installer..." -ForegroundColor Cyan
& $iscc.FullName (Join-Path $PSScriptRoot "strata.iss")

$exePath = Join-Path $distDir "StrataSetup-$Version.exe"
if (-not (Test-Path $exePath)) {
    throw "Expected installer not found at $exePath"
}

# Optional Authenticode Code Signing (Trusted CA / Azure Trusted Signing / SignPath)
if ($CertThumbprint) {
    $signtool = Get-Command signtool -ErrorAction SilentlyContinue
    if (-not $signtool) {
        throw "signtool.exe not found in PATH (install Windows SDK)."
    }
    Write-Host "[2/3] Signing $exePath with certificate $CertThumbprint..." -ForegroundColor Cyan
    & $signtool.Source sign /sha1 $CertThumbprint /fd SHA256 /tr $TimestampUrl /td SHA256 $exePath
    & $signtool.Source verify /pa $exePath
} else {
    Write-Host "[2/3] Skipping Authenticode signing (STRATA_CERT_THUMBPRINT not set)." -ForegroundColor Yellow
}

# Generate SHA256SUMS.txt for public transparency
Write-Host "[3/3] Generating SHA256SUMS.txt..." -ForegroundColor Cyan
$hash = (Get-FileHash -Path $exePath -Algorithm SHA256).Hash.ToLowerInvariant()
$sumsPath = Join-Path $distDir "SHA256SUMS.txt"
"$hash  StrataSetup-$Version.exe" | Set-Content -Path $sumsPath -Encoding ASCII

# Optional Sigstore keyless signing via Cosign (Fulcio + Rekor transparency log)
if ($Sigstore) {
    $cosign = Get-Command cosign -ErrorAction SilentlyContinue
    if (-not $cosign) {
        throw "cosign not found in PATH. Install via: winget install sigstore.cosign"
    }
    Write-Host "[Sigstore] Signing installer & SHA256SUMS.txt with Cosign (OIDC)..." -ForegroundColor Cyan
    & $cosign.Source sign-blob --yes --bundle "$exePath.sigstore.json" $exePath
    & $cosign.Source sign-blob --yes --bundle "$sumsPath.sigstore.json" $sumsPath
}

Write-Host "Done! Output:" -ForegroundColor Green
Write-Host "  $exePath"
Write-Host "  $sumsPath"
