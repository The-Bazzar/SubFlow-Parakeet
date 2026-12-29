<#
.SYNOPSIS
    Build and package the SubFlow Parakeet v4 Tauri 2 Windows executable and NSIS installer.
.PARAMETER SkipTests
    Skip frontend typecheck and Vitest unit tests before packaging.
.PARAMETER NoBundle
    Compile only the portable release .exe without building the NSIS installer.
.PARAMETER BundleRuntime
    Stage a self-contained Python/uv runtime payload alongside the built package.
#>
param(
    [switch]$SkipTests,
    [switch]$NoBundle,
    [switch]$BundleRuntime
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$AppDir = Join-Path $RepoRoot "apps\desktop-v4"
$DistDir = Join-Path $RepoRoot "dist"

$cargoBin = Join-Path $env:USERPROFILE ".cargo\bin"
if ((Test-Path $cargoBin) -and ($env:Path -notlike "*$cargoBin*")) {
    $env:Path = "$cargoBin;$env:Path"
}

# Inherit active Windows system proxy for Cargo/NSIS downloads if caller didn't set HTTP(S)_PROXY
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

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    throw "Rust / Cargo not found. Install Rustup (winget install Rustlang.Rustup) first."
}

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vcPath = if (Test-Path $vswhere) {
    & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
} else {
    $null
}
if (-not $vcPath) {
    throw "Visual Studio C++ Build Tools (VCTools) not found. Install Microsoft.VisualStudio.2022.BuildTools with VCTools workload."
}

Push-Location $AppDir
try {
    if (-not (Test-Path (Join-Path $AppDir "node_modules"))) {
        Write-Host ">>> Installing frontend dependencies with pnpm..." -ForegroundColor Cyan
        pnpm install --frozen-lockfile
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    if (-not $SkipTests) {
        Write-Host ">>> Running TypeScript typecheck & Vitest unit tests..." -ForegroundColor Cyan
        pnpm run typecheck
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        pnpm run test
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    if ($BundleRuntime) {
        Write-Host ">>> Staging self-contained Python/uv runtime into Tauri bundle resources..." -ForegroundColor Cyan
        $pyExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
        if (-not (Test-Path $pyExe)) { $pyExe = "python" }
        $resRoot = Join-Path $AppDir "src-tauri\resources"
        & $pyExe (Join-Path $RepoRoot "scripts\stage_bundled_runtime.py") --output-dir $resRoot
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    Write-Host ">>> Building Tauri 2 release binary & Windows bundle..." -ForegroundColor Cyan
    if ($NoBundle) {
        pnpm run build:renderer
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        pnpm exec tauri build --no-bundle
    } else {
        pnpm run tauri:build
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

    $releaseExe = Join-Path $AppDir "src-tauri\target\release\subflow-parakeet-desktop.exe"
    if (-not (Test-Path $releaseExe)) {
        throw "Expected Tauri release binary not found at $releaseExe"
    }

    $portableOut = Join-Path $DistDir "SubFlowParakeet-v6.exe"
    try {
        Copy-Item -Force $releaseExe $portableOut -ErrorAction Stop
        $exeInfo = Get-Item $portableOut
        $exeHash = (Get-FileHash $portableOut -Algorithm SHA256).Hash.ToLowerInvariant()
        Write-Host ("[OK] Portable EXE : {0} ({1:N2} MB) sha256={2}" -f $portableOut, ($exeInfo.Length / 1MB), $exeHash) -ForegroundColor Green
    } catch {
        $stagedOut = Join-Path $DistDir "SubFlowParakeet-v6-latest.exe"
        Copy-Item -Force $releaseExe $stagedOut
        $exeInfo = Get-Item $stagedOut
        $exeHash = (Get-FileHash $stagedOut -Algorithm SHA256).Hash.ToLowerInvariant()
        Write-Host ("[WARN] {0} is currently running; wrote updated binary to {1} ({2:N2} MB) sha256={3}" -f $portableOut, $stagedOut, ($exeInfo.Length / 1MB), $exeHash) -ForegroundColor Yellow
    }

    # Maintain legacy SubFlowParakeet-v4.exe compatibility copy for existing shortcuts & OSS ZIP tooling
    $compatOut = Join-Path $DistDir "SubFlowParakeet-v4.exe"
    try {
        Copy-Item -Force $releaseExe $compatOut -ErrorAction Stop
    } catch {
        Write-Host ("[WARN] Skipped updating running compatibility binary {0}" -f $compatOut) -ForegroundColor Yellow
    }

    $nsisDir = Join-Path $AppDir "src-tauri\target\release\bundle\nsis"
    if (Test-Path $nsisDir) {
        $setupExe = Get-ChildItem $nsisDir -Filter "*-setup.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($setupExe) {
            $setupOut = Join-Path $DistDir ($setupExe.Name -replace "[ _]", "-")
            Copy-Item -Force $setupExe.FullName $setupOut
            $setupInfo = Get-Item $setupOut
            $setupHash = (Get-FileHash $setupOut -Algorithm SHA256).Hash.ToLowerInvariant()
            Write-Host ("[OK] NSIS Setup   : {0} ({1:N2} MB) sha256={2}" -f $setupOut, ($setupInfo.Length / 1MB), $setupHash) -ForegroundColor Green
        }
    }
} finally {
    Pop-Location
}
