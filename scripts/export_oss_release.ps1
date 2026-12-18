<#
.SYNOPSIS
    Audit and export a clean, zero-leak GitHub open-source repository & Release ZIP bundle.
.EXAMPLE
    .\scripts\export_oss_release.ps1 -InitGit
    .\scripts\export_oss_release.ps1 -OutputDir "D:\Releases\SubFlow-Parakeet" -InitGit
#>
[CmdletBinding()]
param(
    [string]$OutputDir = "",
    [switch]$InitGit,
    [switch]$SkipLauncherBuild
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ScriptDir = Split-Path -Parent $PSCommandPath
$ProjectRoot = (Resolve-Path (Split-Path -Parent $ScriptDir)).Path
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $PythonExe)) {
    $PythonExe = "python"
}
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $ProjectRoot "dist\oss-release"
}

if (-not $SkipLauncherBuild) {
    $Builder = Join-Path $ScriptDir "build_desktop_launcher.ps1"
    if (Test-Path -LiteralPath $Builder) {
        Write-Host ">>> 1/3 构建最新原生 Windows 启动器 dist\SubFlowParakeet.exe..." -ForegroundColor Yellow
        & powershell -NoProfile -ExecutionPolicy Bypass -File $Builder
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
}

Write-Host ">>> 2/3 运行代码健康门禁与文档路径巡检..." -ForegroundColor Yellow
& $PythonExe (Join-Path $ScriptDir "check_code_health.py")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $PythonExe (Join-Path $ScriptDir "check_agents_md.py")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host ">>> 3/3 执行零泄漏审计并导出干净开源发布包..." -ForegroundColor Yellow
$ArgsList = @((Join-Path $ScriptDir "export_oss_release.py"), "--output-dir", $OutputDir)
if ($InitGit) {
    $ArgsList += "--init-git"
}
& $PythonExe @ArgsList
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($InitGit) {
    Write-Host ""
    Write-Host "==========================================================" -ForegroundColor Green
    Write-Host " 干净开源仓库已就绪！推送到你的新 GitHub 仓库只需两步：" -ForegroundColor Green
    Write-Host "   cd `"$OutputDir\repo`"" -ForegroundColor White
    Write-Host "   git remote add origin https://github.com/<你的用户名>/SubFlow-Parakeet.git" -ForegroundColor White
    Write-Host "   git push -u origin main" -ForegroundColor White
    Write-Host "==========================================================" -ForegroundColor Green
}
