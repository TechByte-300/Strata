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
    [string]$Mode = "real",
    [switch]$CreateDesktopShortcut = $true,
    [switch]$SkipLaunch
)

$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "=== Strata Desktop Installer ===" -ForegroundColor Cyan
Write-Host "Target directory: $InstallDir"

if (-not (Test-Path $InstallDir)) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}

# Copy clean source files (skip .venv, .hf_cache, caches, DBs)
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

# Set up isolated Python environment
Push-Location $InstallDir
try {
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd) {
        Write-Host "[1/3] Installing dependencies with uv..." -ForegroundColor Gray
        & uv sync --no-dev
    } else {
        Write-Host "[1/3] Installing dependencies with python venv + pip..." -ForegroundColor Gray
        $pyCmd = Get-Command python -ErrorAction Stop
        if (-not (Test-Path ".venv\Scripts\python.exe")) {
            & $pyCmd.Source -m venv .venv
        }
        & ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
        & ".\.venv\Scripts\python.exe" -m pip install -e .
    }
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

# Start Menu shortcut
$startMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$startShortcut = $wsh.CreateShortcut((Join-Path $startMenuDir "Strata.lnk"))
$startShortcut.TargetPath = "wscript.exe"
$startShortcut.Arguments = "`"$launcherVbs`""
$startShortcut.WorkingDirectory = $InstallDir
$startShortcut.Description = "Strata — Distributed P2P AI Desktop"
$startShortcut.Save()

# Desktop shortcut
if ($CreateDesktopShortcut) {
    $desktopPath = [Environment]::GetFolderPath("Desktop")
    $deskShortcut = $wsh.CreateShortcut((Join-Path $desktopPath "Strata.lnk"))
    $deskShortcut.TargetPath = "wscript.exe"
    $deskShortcut.Arguments = "`"$launcherVbs`""
    $deskShortcut.WorkingDirectory = $InstallDir
    $deskShortcut.Description = "Strata — Distributed P2P AI Desktop"
    $deskShortcut.Save()
}

Write-Host "[3/3] Strata installed successfully!" -ForegroundColor Green
Write-Host "Start Menu shortcut created: Strata"

if (-not $SkipLaunch) {
    Write-Host "Launching Strata Desktop..." -ForegroundColor Cyan
    Start-Process "wscript.exe" -ArgumentList "`"$launcherVbs`""
}
