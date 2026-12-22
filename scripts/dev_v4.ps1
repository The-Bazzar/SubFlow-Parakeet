<#
.SYNOPSIS
    Launch the SubFlow Parakeet v4 Desktop Workbench (Tauri 2 default, optional Electron fallback).
.PARAMETER Shell
    Desktop shell to launch: 'tauri' (default, WebView2 ~12 MB native binary) or 'electron'.
.PARAMETER Prod
    Build production bundles and launch without the Vite HMR dev server.
#>
param(
    [ValidateSet("tauri", "electron")]
    [string]$Shell = "tauri",
    [switch]$Prod
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$AppDir = Join-Path $RepoRoot "apps\desktop-v4"
$viteProc = $null

# Ensure Cargo / Rustup user bin is visible in the current session
$cargoBin = Join-Path $env:USERPROFILE ".cargo\bin"
if ((Test-Path $cargoBin) -and ($env:Path -notlike "*$cargoBin*")) {
    $env:Path = "$cargoBin;$env:Path"
}

# Inherit active Windows system proxy for Cargo if caller didn't set HTTP(S)_PROXY
if (-not $env:HTTPS_PROXY -and -not $env:HTTP_PROXY) {
    try {
        $inet = Get-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings" -ErrorAction SilentlyContinue
        if ($inet -and $inet.ProxyEnable -eq 1 -and -not [string]::IsNullOrWhiteSpace($inet.ProxyServer)) {
            $rawProxy = [string]$inet.ProxyServer
            if ($rawProxy -match "https=([^;]+)") { $rawProxy = $Matches[1] }
            elseif ($rawProxy -match "http=([^;]+)") { $rawProxy = $Matches[1] }
            elseif ($rawProxy -notlike "*=*") { $rawProxy = $rawProxy.Trim() }
            else { $rawProxy = "" }
            if ($rawProxy) {
                $proxyUrl = if ($rawProxy -match "^[a-zA-Z]+://") { $rawProxy } else { "http://$rawProxy" }
                $env:HTTP_PROXY = $proxyUrl
                $env:HTTPS_PROXY = $proxyUrl
                $env:CARGO_HTTP_PROXY = $proxyUrl
            }
        }
    } catch {}
}

Push-Location $AppDir
try {
    if (-not (Test-Path (Join-Path $AppDir "node_modules"))) {
        Write-Host ">>> Installing frontend dependencies with pnpm..." -ForegroundColor Cyan
        pnpm install
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    if ($Shell -eq "tauri") {
        if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
            throw "Rust / Cargo not found in PATH. Install Rustup (https://rustup.rs) or run with '-Shell electron'."
        }
        $env:SUBFLOW_PROJECT_DIR = $RepoRoot

        if ($Prod) {
            Write-Host ">>> Building Tauri 2 production bundle..." -ForegroundColor Cyan
            pnpm run tauri:build
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            $exe = Join-Path $AppDir "src-tauri\target\release\subflow-parakeet-desktop.exe"
            if (-not (Test-Path $exe)) {
                throw "Built Tauri executable not found at $exe"
            }
            Write-Host ">>> Launching SubFlow Parakeet v4 (Tauri 2 Release)..." -ForegroundColor Green
            & $exe --project-dir $RepoRoot
            exit $LASTEXITCODE
        }

        $nodeExe = (Get-Command node -ErrorAction Stop).Source
        $viteCli = Join-Path $AppDir "node_modules\vite\bin\vite.js"
        if (-not (Test-Path $viteCli)) {
            throw "Vite CLI not found at $viteCli. Run 'pnpm install' in apps\desktop-v4 first."
        }

        Write-Host ">>> Starting Vite HMR server on http://127.0.0.1:5174 ..." -ForegroundColor Cyan
        $viteProc = Start-Process -FilePath $nodeExe `
            -ArgumentList @($viteCli, "--host", "127.0.0.1", "--port", "5174", "--strictPort") `
            -WorkingDirectory $AppDir `
            -PassThru `
            -NoNewWindow

        $ready = $false
        for ($i = 0; $i -lt 40; $i++) {
            if ($viteProc.HasExited) {
                throw "Vite dev server exited unexpectedly with code $($viteProc.ExitCode)."
            }
            try {
                $resp = Invoke-WebRequest -Uri "http://127.0.0.1:5174" -TimeoutSec 1 -UseBasicParsing
                if ($resp.StatusCode -eq 200) { $ready = $true; break }
            } catch {
                Start-Sleep -Milliseconds 250
            }
        }
        if (-not $ready) {
            throw "Vite dev server did not start within 10 seconds."
        }

        Write-Host ">>> Launching Tauri 2 v4 workbench (WebView2 + Vite HMR)..." -ForegroundColor Green
        pnpm run tauri:dev
        exit $LASTEXITCODE
    }

    # Optional Electron shell fallback
    if ($Prod) {
        Write-Host ">>> Building Electron shell + React 19 production bundle..." -ForegroundColor Cyan
        pnpm run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Write-Host ">>> Launching SubFlow Parakeet v4 (Electron)..." -ForegroundColor Green
        Remove-Item Env:VITE_DEV_SERVER_URL -ErrorAction SilentlyContinue
        $env:SUBFLOW_PROJECT_DIR = $RepoRoot
        pnpm exec electron .
        exit $LASTEXITCODE
    }

    Write-Host ">>> Building Electron main & preload bundles..." -ForegroundColor Cyan
    pnpm run build:electron
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    $nodeExe = (Get-Command node -ErrorAction Stop).Source
    $viteCli = Join-Path $AppDir "node_modules\vite\bin\vite.js"
    Write-Host ">>> Starting Vite HMR server on http://127.0.0.1:5174 ..." -ForegroundColor Cyan
    $viteProc = Start-Process -FilePath $nodeExe `
        -ArgumentList @($viteCli, "--host", "127.0.0.1", "--port", "5174", "--strictPort") `
        -WorkingDirectory $AppDir `
        -PassThru `
        -NoNewWindow

    $ready = $false
    for ($i = 0; $i -lt 40; $i++) {
        if ($viteProc.HasExited) {
            throw "Vite dev server exited unexpectedly with code $($viteProc.ExitCode)."
        }
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:5174" -TimeoutSec 1 -UseBasicParsing
            if ($resp.StatusCode -eq 200) { $ready = $true; break }
        } catch {
            Start-Sleep -Milliseconds 250
        }
    }
    if (-not $ready) {
        throw "Vite dev server did not start within 10 seconds."
    }

    Write-Host ">>> Launching Electron v4 window (hot reload enabled)..." -ForegroundColor Green
    $env:VITE_DEV_SERVER_URL = "http://127.0.0.1:5174"
    $env:SUBFLOW_PROJECT_DIR = $RepoRoot
    pnpm exec electron .
} finally {
    if ($viteProc -and -not $viteProc.HasExited) {
        Stop-Process -Id $viteProc.Id -Force -ErrorAction SilentlyContinue
    }
    Pop-Location
}
