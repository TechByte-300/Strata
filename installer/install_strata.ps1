<#
.SYNOPSIS
    Strata — Transparent Open-Source Windows Installer
.DESCRIPTION
    Installs Strata into %LOCALAPPDATA%\Strata, creates an isolated Python venv via uv/python,
    generates Start Menu & Desktop shortcuts, and launches Strata in native --desktop mode.
#>

param(
    [string]$InstallDir = "$env:LOCALAPPDATA\Strata",
    [string]$SourceDir = (Split-Path -Parent $PSScriptRoot),
    [string]$Mode = "demo",
    [switch]$NoDesktopShortcut,
    [switch]$SkipLaunch
)

$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "=== Strata Desktop Installer ===" -ForegroundColor Cyan
Write-Host "Target directory: $InstallDir"

if (-not (Test-Path $InstallDir)) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}

# Copy clean source files ONLY when SourceDir differs from InstallDir (avoids self-copy crash!)
$srcFull = [System.IO.Path]::GetFullPath($SourceDir).TrimEnd('\')
$dstFull = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
if ($srcFull.ToLowerInvariant() -ne $dstFull.ToLowerInvariant()) {
    $excludeDirs = @(".venv", ".hf_cache", ".pytest_cache", "__pycache__", ".git", "dist", "build")
    Get-ChildItem -Path $SourceDir -Force | Where-Object {
        $excludeDirs -notcontains $_.Name -and $_.Extension -ne ".db"
    } | ForEach-Object {
        $dest = Join-Path $InstallDir $_.Name
        if ($_.PSIsContainer) {
            Copy-Item -Path $_.FullName -Destination $dest -Recurse -Force
        } else {
            Copy-Item -Path $_.FullName -Destination $dest -Force
        }
    }
}

# Set up isolated Python environment (use Continue around native commands so stderr progress doesn't abort PS 5.1)
Push-Location $InstallDir
try {
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"

    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        Write-Host "[1/3] Setting up Python 3.12 environment with uv..." -ForegroundColor Gray
        if (-not (Test-Path ".venv\Scripts\python.exe")) {
            & $uvCmd.Source venv --python 3.12 .venv
            if ($LASTEXITCODE -ne 0) { throw "uv venv failed with exit code $LASTEXITCODE" }
        }
        & $uvCmd.Source pip install --python ".venv\Scripts\python.exe" -e .
        if ($LASTEXITCODE -ne 0) { throw "uv pip install failed with exit code $LASTEXITCODE" }
    } else {
        Write-Host "[1/3] Setting up Python venv + pip..." -ForegroundColor Gray
        $pyExe = $null
        $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
        if ($pyLauncher) {
            & $pyLauncher.Source -3.12 -c "import sys" 2>$null
            if ($LASTEXITCODE -eq 0) { $pyExe = @($pyLauncher.Source, "-3.12") }
        }
        if (-not $pyExe) {
            $pyCmd = Get-Command python -ErrorAction SilentlyContinue
            if (-not $pyCmd) {
                throw "Python 3.12+ not found. Install Python 3.12 from https://python.org or install uv."
            }
            $pyExe = @($pyCmd.Source)
        }
        if (-not (Test-Path ".venv\Scripts\python.exe")) {
            if ($pyExe.Count -eq 2) {
                & $pyExe[0] $pyExe[1] -m venv .venv
            } else {
                & $pyExe[0] -m venv .venv
            }
            if ($LASTEXITCODE -ne 0) { throw "python -m venv failed with exit code $LASTEXITCODE" }
        }
        & ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
        & ".\.venv\Scripts\python.exe" -m pip install -e .
        if ($LASTEXITCODE -ne 0) { throw "pip install -e . failed with exit code $LASTEXITCODE" }
    }

    $ErrorActionPreference = $prevPref
} finally {
    Pop-Location
}

# Create silent VBS launcher so Desktop window opens without a console flash
Write-Host "[2/3] Creating launcher & shortcuts..." -ForegroundColor Gray
$launcherCmd = Join-Path $InstallDir "launch_strata.cmd"
@"
@echo off
cd /d "%~dp0"
".venv\Scripts\pythonw.exe" run_swarm.py --mode $Mode --dtype int8 --desktop
"@ | Set-Content -Path $launcherCmd -Encoding ASCII

$launcherVbs = Join-Path $InstallDir "Strata.vbs"
@"
Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "$InstallDir"
WshShell.Run """$InstallDir\.venv\Scripts\pythonw.exe"" run_swarm.py --mode $Mode --dtype int8 --desktop", 0, False
"@ | Set-Content -Path $launcherVbs -Encoding ASCII

$wsh = New-Object -ComObject WScript.Shell
$iconPath = Join-Path $InstallDir "swarm_lm\ui\static\strata-icon.ico"

# Start Menu shortcut
$startMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$startShortcut = $wsh.CreateShortcut((Join-Path $startMenuDir "Strata.lnk"))
$startShortcut.TargetPath = "wscript.exe"
$startShortcut.Arguments = "`"$launcherVbs`""
$startShortcut.WorkingDirectory = $InstallDir
$startShortcut.Description = "Strata — Distributed P2P AI Desktop"
if (Test-Path $iconPath) { $startShortcut.IconLocation = "$iconPath,0" }
$startShortcut.Save()

# Desktop shortcut
if (-not $NoDesktopShortcut) {
    $desktopPath = [Environment]::GetFolderPath("Desktop")
    $deskShortcut = $wsh.CreateShortcut((Join-Path $desktopPath "Strata.lnk"))
    $deskShortcut.TargetPath = "wscript.exe"
    $deskShortcut.Arguments = "`"$launcherVbs`""
    $deskShortcut.WorkingDirectory = $InstallDir
    $deskShortcut.Description = "Strata — Distributed P2P AI Desktop"
    if (Test-Path $iconPath) { $deskShortcut.IconLocation = "$iconPath,0" }
    $deskShortcut.Save()
}

Write-Host "[3/3] Strata installed successfully!" -ForegroundColor Green
Write-Host "Start Menu shortcut created: Strata"

if (-not $SkipLaunch) {
    Write-Host "Launching Strata Desktop..." -ForegroundColor Cyan
    Start-Process "wscript.exe" -ArgumentList "`"$launcherVbs`""
}
