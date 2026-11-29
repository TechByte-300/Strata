<#
.SYNOPSIS
    Builds standalone Windows GUI installer dist\StrataSetup-<version>.exe using built-in Windows .NET csc.exe.
    Zero external installer toolchains required. Supports optional Sigstore Cosign keyless signing.
#>

param(
    [string]$Version = "1.0.13",
    [switch]$Sigstore
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$distDir = Join-Path $root "dist"
New-Item -ItemType Directory -Path $distDir -Force | Out-Null

$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw "Windows .NET C# compiler not found at $csc"
}

$stageDir = Join-Path $distDir "_payload_stage"
if (Test-Path $stageDir) { Remove-Item -Path $stageDir -Recurse -Force }
New-Item -ItemType Directory -Path $stageDir -Force | Out-Null

Write-Host "[1/4] Staging clean Strata files..." -ForegroundColor Cyan
Copy-Item (Join-Path $root "pyproject.toml") $stageDir
Copy-Item (Join-Path $root "run_swarm.py") $stageDir
Copy-Item (Join-Path $root "LICENSE") $stageDir
Copy-Item (Join-Path $root "EULA.txt") $stageDir
Copy-Item (Join-Path $root "README.md") $stageDir

$dstPkg = Join-Path $stageDir "swarm_lm"
Copy-Item (Join-Path $root "swarm_lm") $dstPkg -Recurse -Force
Get-ChildItem -Path $dstPkg -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

$dstInst = Join-Path $stageDir "installer"
New-Item -ItemType Directory -Path $dstInst -Force | Out-Null
Copy-Item (Join-Path $PSScriptRoot "install_strata.ps1") $dstInst
Copy-Item (Join-Path $PSScriptRoot "StrataBrandTool.cs") $dstInst

$payloadZip = Join-Path $distDir "strata_payload.zip"
if (Test-Path $payloadZip) { Remove-Item $payloadZip -Force }

Write-Host "[2/4] Compressing embedded payload..." -ForegroundColor Cyan
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($stageDir, $payloadZip, [System.IO.Compression.CompressionLevel]::Optimal, $false)

$exePath = Join-Path $distDir "StrataSetup-$Version.exe"
$csPath = Join-Path $PSScriptRoot "StrataInstaller.cs"
$iconPath = Join-Path $root "swarm_lm\ui\static\strata-icon.ico"
$logoPngPath = Join-Path $root "swarm_lm\ui\static\strata-icon.png"
$eulaPath = Join-Path $root "EULA.txt"
$manifestPath = Join-Path $PSScriptRoot "StrataInstaller.manifest"

Write-Host "[3/4] Compiling native GUI installer $exePath ..." -ForegroundColor Cyan
$cscArgs = @(
    "/nologo",
    "/target:winexe",
    "/optimize+",
    "/out:$exePath",
    "/resource:$payloadZip,strata_payload.zip",
    "/r:System.Windows.Forms.dll",
    "/r:System.Drawing.dll",
    "/r:System.IO.Compression.dll",
    "/r:System.IO.Compression.FileSystem.dll"
)
if (Test-Path $logoPngPath) {
    $cscArgs += "/resource:$logoPngPath,strata-icon.png"
}
if (Test-Path $eulaPath) {
    $cscArgs += "/resource:$eulaPath,EULA.txt"
}
if (Test-Path $iconPath) {
    $cscArgs += "/win32icon:$iconPath"
}
if (Test-Path $manifestPath) {
    $cscArgs += "/win32manifest:$manifestPath"
}
$cscArgs += $csPath
& $csc @cscArgs

if ($LASTEXITCODE -ne 0) {
    throw "csc.exe compilation failed with exit code $LASTEXITCODE"
}

Remove-Item -Path $stageDir -Recurse -Force
Remove-Item -Path $payloadZip -Force

Write-Host "[4/4] Generating SHA256SUMS.txt..." -ForegroundColor Cyan
$hash = (Get-FileHash -Path $exePath -Algorithm SHA256).Hash.ToLowerInvariant()
$sumsPath = Join-Path $distDir "SHA256SUMS.txt"
"$hash  StrataSetup-$Version.exe" | Set-Content -Path $sumsPath -Encoding ASCII

if ($Sigstore) {
    $cosign = Get-Command cosign -ErrorAction SilentlyContinue
    if (-not $cosign) {
        throw "cosign not found in PATH. Install via: winget install sigstore.cosign"
    }
    Write-Host "[Sigstore] Signing $exePath and SHA256SUMS.txt with Cosign..." -ForegroundColor Cyan
    & $cosign.Source sign-blob --yes --bundle "$exePath.sigstore.json" $exePath
    & $cosign.Source sign-blob --yes --bundle "$sumsPath.sigstore.json" $sumsPath
}

$sizeKb = [Math]::Round((Get-Item $exePath).Length / 1KB, 1)
Write-Host "SUCCESS: $exePath ($sizeKb KB)" -ForegroundColor Green
Write-Host "SHA-256: $hash" -ForegroundColor Gray
