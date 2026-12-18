# =============================================================================
# update.ps1 — SubFlow Parakeet (烤肉工作台) 一键安全更新脚本 (Windows)
# =============================================================================

[CmdletBinding()]
param(
    [ValidateSet("default", "cn")]
    [string]$Mirror = "default",
    [switch]$SkipPull
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ScriptDir = Split-Path $PSCommandPath -Parent
$ProjectRoot = Split-Path -Parent $ScriptDir
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " SubFlow Parakeet (烤肉工作台) — 一键安全更新" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

if ($Mirror -eq "cn") {
    $env:UV_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
    $env:HF_ENDPOINT = "https://hf-mirror.com"
}

if (-not $SkipPull -and (Test-Path (Join-Path $ProjectRoot ".git")) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host ">>> 1/4 拉取最新代码 (git pull --ff-only)..." -ForegroundColor Yellow
    Push-Location $ProjectRoot
    $Dirty = git status --porcelain --untracked-files=no
    if ($Dirty) {
        Write-Host "  [WARN] 检测到本地已跟踪文件存在未提交改动，已跳过 git pull（不覆盖你的修改）" -ForegroundColor Yellow
    } else {
        git pull --ff-only
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  [WARN] git pull 未完成，将继续同步本地依赖" -ForegroundColor Yellow
        }
    }
    Pop-Location
}

if (-not (Test-Path -LiteralPath $PythonExe)) {
    Write-Host "未检测到 .venv，请先运行 install.bat 或 scripts\setup.ps1 完成初始化。" -ForegroundColor Red
    exit 1
}

Write-Host ">>> 2/4 同步 Python 依赖与缺失模板配置..." -ForegroundColor Yellow
Push-Location $ProjectRoot
$SyncArgs = @("sync", "--inexact")
& $PythonExe -c "import PySide6" *> $null
if ($LASTEXITCODE -eq 0) { $SyncArgs += @("--extra", "desktop") }
& $PythonExe -c "import whisperx" *> $null
if ($LASTEXITCODE -eq 0) { $SyncArgs += @("--extra", "asr") }
& uv @SyncArgs
Pop-Location

& $PythonExe -c "from pathlib import Path; from subtitle_translation.gui import config_api; config_api.sync_missing_env_keys(Path(r'$ProjectRoot'))" *> $null

$LauncherBuilder = Join-Path $ScriptDir "build_desktop_launcher.ps1"
if (Test-Path -LiteralPath $LauncherBuilder) {
    $RootExe = Join-Path $ProjectRoot "SubFlowParakeet.exe"
    if (Test-Path -LiteralPath $RootExe) {
        Write-Host ">>> 3/4 重新编译原生启动器 SubFlowParakeet.exe..." -ForegroundColor Yellow
        & powershell -NoProfile -ExecutionPolicy Bypass -File $LauncherBuilder -OutputPath $RootExe
    } else {
        Write-Host ">>> 3/4 重新编译原生启动器 dist\SubFlowParakeet.exe..." -ForegroundColor Yellow
        & powershell -NoProfile -ExecutionPolicy Bypass -File $LauncherBuilder
    }
}

Write-Host ">>> 4/4 运行环境自检 (doctor)..." -ForegroundColor Yellow
& $PythonExe -m subtitle_translation --project-dir $ProjectRoot doctor
Write-Host "更新完成！" -ForegroundColor Green
