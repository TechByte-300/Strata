<#
.SYNOPSIS
    Strata — Transparent Open-Source Windows Installer
.DESCRIPTION
    Installs Strata into %LOCALAPPDATA%\Strata, creates an isolated Python 3.12 venv,
    provisions a single-process native Strata.exe host (zero child python.exe processes),
    generates Start Menu & Desktop shortcuts, and launches Strata Desktop.
#>

param(
    [string]$InstallDir = "$env:LOCALAPPDATA\Strata",
    [string]$SourceDir = (Split-Path -Parent $PSScriptRoot),
    [ValidateSet("real", "demo")]
    [string]$Mode = "real",
    [switch]$NoDesktopShortcut,
    [switch]$SkipLaunch
)

$ErrorActionPreference = "Stop"

if ($InstallDir -match '["&|;%`\r\n]' -or $InstallDir.StartsWith('\\')) {
    throw "Invalid InstallDir path (contains disallowed shell characters or UNC prefix): $InstallDir"
}

Write-Host ""
Write-Host "=== Strata Desktop Installer ===" -ForegroundColor Cyan
Write-Host "Target directory: $InstallDir"

# Stop any previously running Strata / stale swarm_lm processes before upgrading
try {
    $stale = Get-CimInstance Win32_Process | Where-Object {
        ($_.Name -eq "Strata.exe") -or
        (($_.Name -like "python*") -and ($_.CommandLine -match "run_swarm\.py|swarm_lm\."))
    }
    if ($stale) {
        Write-Host "[0/3] Stopping running Strata instance before upgrade..." -ForegroundColor Gray
        foreach ($p in $stale) {
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Milliseconds 600
    }
} catch {}

if (-not (Test-Path $InstallDir)) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}

# Copy clean source files ONLY when SourceDir differs from InstallDir (avoids self-copy crash!)
$srcFull = [System.IO.Path]::GetFullPath($SourceDir).TrimEnd('\')
$dstFull = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
if ($srcFull.ToLowerInvariant() -ne $dstFull.ToLowerInvariant()) {
    $excludeDirs = @(".venv", ".hf_cache", ".pytest_cache", "__pycache__", ".git", "dist", "build")
    Get-ChildItem -Path $SourceDir -Force | Where-Object {
        $excludeDirs -notcontains $_.Name -and $_.Extension -ne ".db" -and $_.Name -ne "strata.pid"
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
        & $uvCmd.Source pip install --python ".venv\Scripts\python.exe" --reinstall-package strata -e .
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
        & ".\.venv\Scripts\python.exe" -m pip install --force-reinstall --no-deps -e .
        & ".\.venv\Scripts\python.exe" -m pip install -e .
        if ($LASTEXITCODE -ne 0) { throw "pip install -e . failed with exit code $LASTEXITCODE" }
    }

    $ErrorActionPreference = $prevPref
} finally {
    Pop-Location
}

# Provision single-process native Strata.exe directly inside .venv\Scripts (eliminates uv trampoline & python.exe in Task Manager!)
Write-Host "[2/3] Creating native Strata.exe launcher & shortcuts..." -ForegroundColor Gray
$venvScripts = Join-Path $InstallDir ".venv\Scripts"
$pyvenvCfg = Join-Path $InstallDir ".venv\pyvenv.cfg"
$strataExe = Join-Path $venvScripts "Strata.exe"
$iconPath = Join-Path $InstallDir "swarm_lm\ui\static\strata-icon.ico"

$baseHome = $null
if (Test-Path $pyvenvCfg) {
    $homeLine = Get-Content $pyvenvCfg | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1
    if ($homeLine) {
        $baseHome = ($homeLine -replace '^\s*home\s*=\s*', '').Trim()
    }
}

if ($baseHome -and (Test-Path (Join-Path $baseHome "pythonw.exe"))) {
    Copy-Item (Join-Path $baseHome "pythonw.exe") $strataExe -Force
    foreach ($dll in @("python3.dll", "python311.dll", "python312.dll", "python313.dll", "python314.dll", "vcruntime140.dll", "vcruntime140_1.dll")) {
        $srcDll = Join-Path $baseHome $dll
        if (Test-Path $srcDll) {
            Copy-Item $srcDll (Join-Path $venvScripts $dll) -Force
        }
    }
    # Brand Strata.exe Win32 Version Info (FileDescription="Strata") & icon so Windows Task Manager shows "Strata" instead of "Python"
    $csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    $brandCs = Join-Path $InstallDir "installer\StrataBrandTool.cs"
    if ((Test-Path $csc) -and (Test-Path $brandCs)) {
        # Build inside private install dir rather than shared %TEMP% to prevent TOCTOU/hijacking
        $brandExe = Join-Path $venvScripts ("_strata_brand_" + [Guid]::NewGuid().ToString("N") + ".exe")
        try {
            $cscArgs = @("/nologo", "/platform:x64", "/target:exe", "/optimize+", "/out:$brandExe")
            if (Test-Path $iconPath) {
                $cscArgs += "/win32icon:$iconPath"
            }
            $cscArgs += $brandCs
            & $csc @cscArgs
            if (($LASTEXITCODE -eq 0) -and (Test-Path $brandExe)) {
                & $brandExe $strataExe
                if ($LASTEXITCODE -ne 0) {
                    Write-Host "[Warn] Strata.exe PE branding exited with code $LASTEXITCODE; continuing." -ForegroundColor Yellow
                }
            }
        } catch {
            Write-Host "[Warn] Strata.exe PE branding skipped: $_" -ForegroundColor Yellow
        } finally {
            if (Test-Path $brandExe) { Remove-Item $brandExe -Force -ErrorAction SilentlyContinue }
        }
    }
} else {
    $strataExe = Join-Path $venvScripts "pythonw.exe"
}

# Clean up legacy VBS launcher if present
$oldVbs = Join-Path $InstallDir "Strata.vbs"
if (Test-Path $oldVbs) { Remove-Item $oldVbs -Force -ErrorAction SilentlyContinue }

$launchArgs = "run_swarm.py --mode $Mode --dtype float16 --desktop"
$launcherCmd = Join-Path $InstallDir "launch_strata.cmd"
@"
@echo off
cd /d "%~dp0"
start "" "$strataExe" $launchArgs
"@ | Set-Content -Path $launcherCmd -Encoding ASCII
$wsh = New-Object -ComObject WScript.Shell

# Start Menu shortcut (launches Strata.exe directly — no wscript, no console flash)
$startMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$startShortcut = $wsh.CreateShortcut((Join-Path $startMenuDir "Strata.lnk"))
$startShortcut.TargetPath = $strataExe
$startShortcut.Arguments = $launchArgs
$startShortcut.WorkingDirectory = $InstallDir
$startShortcut.Description = "Strata — Distributed P2P AI Desktop"
if (Test-Path $iconPath) { $startShortcut.IconLocation = $iconPath }
$startShortcut.Save()

# Desktop shortcut
if (-not $NoDesktopShortcut) {
    $desktopPath = [Environment]::GetFolderPath("Desktop")
    $deskShortcut = $wsh.CreateShortcut((Join-Path $desktopPath "Strata.lnk"))
    $deskShortcut.TargetPath = $strataExe
    $deskShortcut.Arguments = $launchArgs
    $deskShortcut.WorkingDirectory = $InstallDir
    $deskShortcut.Description = "Strata — Distributed P2P AI Desktop"
    if (Test-Path $iconPath) { $deskShortcut.IconLocation = $iconPath }
    $deskShortcut.Save()
}

Write-Host "[3/3] Strata installed successfully!" -ForegroundColor Green
Write-Host "Launcher: $strataExe"

if (-not $SkipLaunch) {
    Write-Host "Launching Strata Desktop..." -ForegroundColor Cyan
    Start-Process -FilePath $strataExe -ArgumentList $launchArgs -WorkingDirectory $InstallDir
}
