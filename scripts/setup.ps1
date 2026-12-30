# =============================================================================
# setup.ps1 — SubFlow Parakeet (烤肉工作台) 全设备自适应一键安装脚本 (Windows)
# =============================================================================

[CmdletBinding()]
param(
    [ValidateSet("", "recommended", "lite", "full", "headless")]
    [string]$Profile = "",
    [ValidateSet("", "default", "cn")]
    [string]$Mirror = "",
    [switch]$InstallMfa,
    [switch]$InstallMpv,
    [string]$MfaDistribution = "",
    [switch]$NoShortcut,
    [switch]$SkipLauncherBuild,
    [switch]$NonInteractive
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ScriptDir = Split-Path $PSCommandPath -Parent
$ProjectRoot = Split-Path -Parent $ScriptDir
$ExamplesDir = Join-Path $ProjectRoot "core\subtitle_translation\examples"

function Copy-ConfigIfMissing {
    param(
        [string]$ExampleName,
        [string]$TargetName
    )
    $ExamplePath = Join-Path $ExamplesDir $ExampleName
    $TargetPath = Join-Path $ProjectRoot $TargetName
    if ((Test-Path $ExamplePath) -and -not (Test-Path $TargetPath)) {
        Copy-Item -LiteralPath $ExamplePath -Destination $TargetPath
        Write-Host "  created $TargetName from $ExampleName" -ForegroundColor Gray
    }
}

function Update-EnvFromExample {
    $ExamplePath = Join-Path $ExamplesDir ".env.example"
    $EnvPath = Join-Path $ProjectRoot ".env"
    if (-not (Test-Path $ExamplePath)) {
        return $false
    }
    if (-not (Test-Path $EnvPath)) {
        Copy-Item -LiteralPath $ExamplePath -Destination $EnvPath
        Write-Host "  created .env from .env.example" -ForegroundColor Gray
        return $true
    }

    $ExistingKeys = @{}
    foreach ($Line in Get-Content -LiteralPath $EnvPath -Encoding UTF8) {
        if ($Line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=') {
            $ExistingKeys[$Matches[1]] = $true
        }
    }

    $MissingLines = New-Object System.Collections.Generic.List[string]
    $PendingComments = New-Object System.Collections.Generic.List[string]
    foreach ($Line in Get-Content -LiteralPath $ExamplePath -Encoding UTF8) {
        if ($Line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=') {
            $Key = $Matches[1]
            if (-not $ExistingKeys.ContainsKey($Key)) {
                foreach ($Comment in $PendingComments) {
                    $MissingLines.Add($Comment)
                }
                $PendingComments.Clear()
                $MissingLines.Add($Line)
                $ExistingKeys[$Key] = $true
            } else {
                $PendingComments.Clear()
            }
        } elseif ($Line.Trim() -eq "" -or $Line.TrimStart().StartsWith("#")) {
            $PendingComments.Add($Line)
        } else {
            $PendingComments.Clear()
        }
    }

    if ($MissingLines.Count -gt 0) {
        Add-Content -LiteralPath $EnvPath -Value ""
        Add-Content -LiteralPath $EnvPath -Value "# Added by setup from .env.example"
        Add-Content -LiteralPath $EnvPath -Value $MissingLines
        Write-Host "  updated .env with $($MissingLines.Count) missing template line(s)" -ForegroundColor Gray
    } else {
        Write-Host "  .env: up to date" -ForegroundColor Gray
    }
    return $false
}

function Set-EnvKeyInFile {
    param(
        [string]$EnvPath,
        [string]$Key,
        [string]$Value
    )
    if (-not (Test-Path -LiteralPath $EnvPath)) { return }
    $Lines = [System.Collections.Generic.List[string]]::new()
    $Found = $false
    foreach ($Line in Get-Content -LiteralPath $EnvPath -Encoding UTF8) {
        if ($Line -match "^\s*$([regex]::Escape($Key))\s*=") {
            $Lines.Add("$Key=$Value")
            $Found = $true
        } else {
            $Lines.Add($Line)
        }
    }
    if (-not $Found) {
        $Lines.Add("$Key=$Value")
    }
    [System.IO.File]::WriteAllLines($EnvPath, $Lines, [System.Text.UTF8Encoding]::new($false))
}

function Install-CliShim {
    param(
        [string]$PythonPath,
        [string]$ProjectPath
    )

    $ShimDir = Join-Path $env:LOCALAPPDATA "SubtitleTranslation\bin"
    $ShimPath = Join-Path $ShimDir "subtitle-translation.cmd"
    New-Item -ItemType Directory -Path $ShimDir -Force | Out-Null

    $ShimContent = @"
@echo off
setlocal
set "_st_cp="
for /f "tokens=2 delims=:." %%a in ('chcp') do set "_st_cp=%%a"
chcp 65001 >nul
"$PythonPath" -m subtitle_translation --project-dir "$ProjectPath" %*
set "_st_rc=%ERRORLEVEL%"
if defined _st_cp chcp %_st_cp% >nul & exit /b %_st_rc%
exit /b %_st_rc%
"@
    $ShimContent = ($ShimContent -replace "`r?`n", "`r`n") + "`r`n"
    [System.IO.File]::WriteAllText($ShimPath, $ShimContent, [System.Text.UTF8Encoding]::new($false))

    $PathComparison = [StringComparer]::OrdinalIgnoreCase
    $ProcessSegments = @($env:Path -split ';' | Where-Object { $_ })
    if (-not ($ProcessSegments | Where-Object { $PathComparison.Equals($_.TrimEnd('\'), $ShimDir.TrimEnd('\')) })) {
        $env:Path = "$ShimDir;$env:Path"
    }

    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $UserSegments = @($UserPath -split ';' | Where-Object { $_ })
    if (-not ($UserSegments | Where-Object { $PathComparison.Equals($_.TrimEnd('\'), $ShimDir.TrimEnd('\')) })) {
        $NewUserPath = if ($UserPath) { "$ShimDir;$UserPath" } else { $ShimDir }
        [Environment]::SetEnvironmentVariable("Path", $NewUserPath, "User")
    }

    return $ShimPath
}

function Refresh-ProcessPath {
    $MachinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$MachinePath;$UserPath"
}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " SubFlow Parakeet (烤肉工作台) — 全设备自适应安装向导" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# Warn if unpacked in a transient location (Desktop / Downloads / Temp) since the desktop app depends on this .venv
$NormalizedProjectRoot = $ProjectRoot.ToLowerInvariant()
$RiskyRoots = @(
    [Environment]::GetFolderPath("Desktop"),
    (Join-Path $env:USERPROFILE "Downloads"),
    $env:TEMP
) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | ForEach-Object { $_.TrimEnd('\').ToLowerInvariant() }

$IsRiskyLocation = $false
foreach ($RiskRoot in $RiskyRoots) {
    if ($NormalizedProjectRoot -eq $RiskRoot -or $NormalizedProjectRoot.StartsWith("$RiskRoot\")) {
        $IsRiskyLocation = $true
        break
    }
}
if ($IsRiskyLocation) {
    Write-Host ""
    Write-Host "[重要提醒] 检测到当前目录位于桌面 / 下载 / 临时文件夹：" -ForegroundColor Yellow
    Write-Host "  $ProjectRoot" -ForegroundColor Yellow
    Write-Host "  桌面端运行时会持续依赖此目录下的 .venv 与配置文件，安装完成后请【切勿删除】此文件夹！" -ForegroundColor Yellow
    Write-Host "  强烈建议先将本目录移动到固定位置（例如 D:\Tools\SubFlow-Parakeet），再运行 install.bat。" -ForegroundColor Yellow
    if ((-not $NonInteractive) -and [Environment]::UserInteractive) {
        $ContinueRisky = (Read-Host "仍要在当前目录继续安装吗？输入 y 继续，直接回车退出以先移动目录 [N]").Trim().ToLowerInvariant()
        if ($ContinueRisky -ne "y" -and $ContinueRisky -ne "yes") {
            Write-Host "已取消安装，请移动目录后重新双击 install.bat。" -ForegroundColor Cyan
            exit 0
        }
    }
}

# Interactive profile & mirror selection when run directly (Enter = recommended + default)
$CanPrompt = (-not $NonInteractive) -and [Environment]::UserInteractive
if ([string]::IsNullOrWhiteSpace($Profile)) {
    if ($CanPrompt) {
        Write-Host ""
        Write-Host "请选择安装档位（直接回车选择推荐档位）：" -ForegroundColor Yellow
        Write-Host "  [1] recommended  桌面工作台 + Parakeet ONNX (自动匹配 GPU/CPU) [推荐]"
        Write-Host "  [2] lite         轻量极速模式（桌面 + Parakeet CPU int8，不装 4GB PyTorch）"
        Write-Host "  [3] full         完整全能模式（桌面 + Parakeet + WhisperX/PyTorch + MFA）"
        Write-Host "  [4] headless     纯 CLI / 无头服务器模式（不装桌面后端依赖）"
        $Choice = (Read-Host "输入 1/2/3/4 [默认 1]").Trim()
        switch ($Choice) {
            "2" { $Profile = "lite" }
            "3" { $Profile = "full" }
            "4" { $Profile = "headless" }
            default { $Profile = "recommended" }
        }
    } else {
        $Profile = "recommended"
    }
}

if ([string]::IsNullOrWhiteSpace($Mirror)) {
    if ($CanPrompt) {
        Write-Host ""
        Write-Host "是否启用国内下载镜像（清华 PyPI + hf-mirror）？" -ForegroundColor Yellow
        $MChoice = (Read-Host "输入 y 启用国内镜像，直接回车使用官方源 [N]").Trim().ToLowerInvariant()
        if ($MChoice -eq "y" -or $MChoice -eq "yes" -or $MChoice -eq "cn") {
            $Mirror = "cn"
        } else {
            $Mirror = "default"
        }
    } else {
        $Mirror = "default"
    }
}

if ($Mirror -eq "cn") {
    $env:UV_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
    $env:HF_ENDPOINT = "https://hf-mirror.com"
    Write-Host "  已启用国内镜像: PyPI=Tsinghua, HuggingFace=hf-mirror.com" -ForegroundColor Green
}

Write-Host "  安装档位: $Profile | 下载源: $Mirror" -ForegroundColor Cyan
Write-Host ""

Write-Host ">>> 1/6 准备本地配置文件..." -ForegroundColor Yellow
$CreatedFreshEnv = Update-EnvFromExample
Copy-ConfigIfMissing "providers.example.json" "providers.json"
Copy-ConfigIfMissing "tavily_domains.example.json" "tavily_domains.json"
Copy-ConfigIfMissing "glossary_prompt.example.md" "glossary_prompt.md"
Copy-ConfigIfMissing "translate_prompt.example.md" "translate_prompt.md"
Copy-ConfigIfMissing "proofread_prompt.example.md" "proofread_prompt.md"
Copy-ConfigIfMissing "split_prompt.example.md" "split_prompt.md"
Copy-ConfigIfMissing "template.ass.example" "template.ass"

. "$ScriptDir\.env.ps1"

# ── uv & 外部媒体工具 ────────────────────────────────────────────────────────
Write-Host ">>> 2/6 检查 uv 与媒体工具链 (ffmpeg / yt-dlp)..." -ForegroundColor Yellow
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "  安装 uv..." -ForegroundColor Gray
    irm https://astral.sh/uv/install.ps1 | iex
    $env:Path = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin;$env:Path"
} else {
    Write-Host "  uv: $(uv --version)" -ForegroundColor Gray
}

$HasWinget = [bool](Get-Command winget -ErrorAction SilentlyContinue)
if (-not (Get-Command yt-dlp -ErrorAction SilentlyContinue)) {
    if ($HasWinget) {
        Write-Host "  安装 yt-dlp (winget)..." -ForegroundColor Gray
        winget install yt-dlp.yt-dlp --silent --accept-package-agreements --accept-source-agreements
        Refresh-ProcessPath
    } else {
        Write-Host "  [WARN] 未检测到 yt-dlp 且系统无 winget，请手动安装 yt-dlp" -ForegroundColor Yellow
    }
} else {
    Write-Host "  yt-dlp: $(yt-dlp --version 2>&1 | Select-Object -First 1)" -ForegroundColor Gray
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    if ($HasWinget) {
        Write-Host "  安装 FFmpeg (winget)..." -ForegroundColor Gray
        winget install Gyan.FFmpeg --silent --accept-package-agreements --accept-source-agreements
        Refresh-ProcessPath
    } else {
        Write-Host "  [WARN] 未检测到 ffmpeg 且系统无 winget，请手动安装 FFmpeg" -ForegroundColor Yellow
    }
} else {
    Write-Host "  ffmpeg: $(ffmpeg -version 2>&1 | Select-Object -First 1)" -ForegroundColor Gray
}

if ($InstallMpv -and -not (Get-Command mpv -ErrorAction SilentlyContinue) -and $HasWinget) {
    Write-Host "  安装 mpv 播放器 (winget)..." -ForegroundColor Gray
    winget install shinchiro.mpv --silent --accept-package-agreements --accept-source-agreements
    Refresh-ProcessPath
}

# ── Python venv & 依赖同步 ──────────────────────────────────────────────────
Write-Host ">>> 3/6 创建/同步项目 .venv 与 Python 依赖 ($Profile)..." -ForegroundColor Yellow
Push-Location $ProjectRoot
uv venv .venv --clear --python ">=3.11,<3.14"
$SyncExtras = @("--inexact")
if ($Profile -ne "headless") {
    $SyncExtras += @("--extra", "desktop")
}
if ($Profile -eq "full") {
    $SyncExtras += @("--extra", "asr")
}
& uv sync @SyncExtras
$SyncExitCode = $LASTEXITCODE
Pop-Location
if ($SyncExitCode -ne 0) {
    Write-Host "Error: uv sync failed (exit code $SyncExitCode)." -ForegroundColor Red
    exit $SyncExitCode
}

$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

# ── 硬件自适应探测与本机初始 .env 适配 ───────────────────────────────────────
Write-Host ">>> 4/6 探测本机硬件并选择最佳加速后端..." -ForegroundColor Yellow
$HwRaw = & $PythonExe -m subtitle_translation --project-dir $ProjectRoot doctor --recommend-env --profile $Profile
if ($LASTEXITCODE -ne 0) {
    Write-Host "Error: hardware probe failed." -ForegroundColor Red
    exit $LASTEXITCODE
}
$HwInfo = $HwRaw | ConvertFrom-Json
$DetectedBackend = [string]$HwInfo.hardware.torch_backend
Write-Host "  硬件画像: $($HwInfo.hardware.summary)" -ForegroundColor Cyan
Write-Host "  推荐后端: torch=$DetectedBackend | onnx=$($HwInfo.hardware.onnx_accelerator)" -ForegroundColor Cyan

if ($CreatedFreshEnv) {
    $EnvPath = Join-Path $ProjectRoot ".env"
    foreach ($Prop in $HwInfo.env.PSObject.Properties) {
        Set-EnvKeyInFile -EnvPath $EnvPath -Key $Prop.Name -Value ([string]$Prop.Value)
    }
    Write-Host "  已按本机硬件自动初始化 .env 推荐参数" -ForegroundColor Green
}

# ── PyTorch (仅 full 档位安装 WhisperX/PyTorch) ─────────────────────────────
if ($Profile -eq "full") {
    $ConfiguredTorch = (Get-EnvValue 'TORCH_BACKEND' 'auto').ToLowerInvariant()
    $TorchBackend = if ($ConfiguredTorch -eq 'auto') { $DetectedBackend } else { $ConfiguredTorch }
    Write-Host ">>> 安装适配驱动的 PyTorch 后端: $TorchBackend..." -ForegroundColor Yellow
    switch ($TorchBackend) {
        'cuda128' {
            uv pip install --python $PythonExe "torch==2.8.0+cu128" "torchaudio==2.8.0+cu128" --index-url "https://download.pytorch.org/whl/cu128"
        }
        'cuda124' {
            uv pip install --python $PythonExe "torch==2.6.0+cu124" "torchaudio==2.6.0+cu124" --index-url "https://download.pytorch.org/whl/cu124"
        }
        'cuda121' {
            uv pip install --python $PythonExe "torch==2.5.1+cu121" "torchaudio==2.5.1+cu121" --index-url "https://download.pytorch.org/whl/cu121"
        }
        default {
            uv pip install --python $PythonExe "torch==2.8.0" "torchaudio==2.8.0" --index-url "https://download.pytorch.org/whl/cpu"
        }
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# ── 安装 Parakeet ONNX 隔离语音识别运行时 ────────────────────────────────────
Write-Host ">>> 5/6 安装 Parakeet ONNX 隔离语音识别环境..." -ForegroundColor Yellow
$ParakeetDevice = if ($Profile -eq "lite") { "cpu" } else { $DetectedBackend }
& $PythonExe -m subtitle_translation --project-dir $ProjectRoot setup-asr parakeet --device $ParakeetDevice
if ($LASTEXITCODE -ne 0) {
    Write-Host "  [WARN] Parakeet 自动安装未完成，稍后可重试: subtitle-translation setup-asr parakeet" -ForegroundColor Yellow
}

Write-Host ">>> 注册全局 subtitle-translation 命令..." -ForegroundColor Yellow
$CliShim = Install-CliShim -PythonPath $PythonExe -ProjectPath $ProjectRoot

if ($InstallMfa -or $Profile -eq "full") {
    Write-Host ">>> 安装独立英文 MFA 声学对轴环境..." -ForegroundColor Yellow
    $MfaArguments = @()
    if ($MfaDistribution) { $MfaArguments += @("--distribution", $MfaDistribution) }
    & $PythonExe -m subtitle_translation --project-dir $ProjectRoot setup-mfa @MfaArguments
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  [WARN] MFA 安装失败，不影响 Parakeet 原生词轴使用；可稍后执行 subtitle-translation setup-mfa" -ForegroundColor Yellow
    }
}

# ── 检测原生桌面端并配置桌面快捷方式 ───────────────────────────────────────────
$ActiveDesktopExe = $null
if ($Profile -ne "headless") {
    Write-Host ">>> 6/6 配置桌面工作台入口..." -ForegroundColor Yellow
    $CandidateExes = @(
        $env:SUBFLOW_LAUNCHER_EXE,
        (Join-Path $ProjectRoot "SubFlowParakeet.exe"),
        (Join-Path $ProjectRoot "dist\SubFlowParakeet.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\SubFlow Parakeet\SubFlowParakeet.exe"),
        (Join-Path $env:LOCALAPPDATA "SubFlow Parakeet\SubFlowParakeet.exe"),
        (Join-Path $ProjectRoot "SubFlowParakeet-v4.exe"),
        (Join-Path $ProjectRoot "dist\SubFlowParakeet-v4.exe")
    ) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }

    foreach ($Cand in $CandidateExes) {
        if (Test-Path -LiteralPath $Cand -PathType Leaf) {
            $ActiveDesktopExe = (Resolve-Path -LiteralPath $Cand).Path
            break
        }
    }

    if ($ActiveDesktopExe) {
        if (-not $NoShortcut) {
            $DesktopDir = [Environment]::GetFolderPath("Desktop")
            $ShortcutPath = Join-Path $DesktopDir "烤肉工作台 (Parakeet).lnk"
            $IconPath = Join-Path $ProjectRoot "assets\app.ico"
            $WshShell = New-Object -ComObject WScript.Shell
            $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
            $Shortcut.TargetPath = $ActiveDesktopExe
            $Shortcut.Arguments = "--project-dir `"$ProjectRoot`""
            $Shortcut.WorkingDirectory = $ProjectRoot
            $Shortcut.IconLocation = if (Test-Path -LiteralPath $IconPath) { "$IconPath,0" } else { "$ActiveDesktopExe,0" }
            $Shortcut.Description = "烤肉工作台 · SubFlow Parakeet"
            $Shortcut.Save()
            Write-Host "  已创建桌面快捷方式: $ShortcutPath -> $ActiveDesktopExe" -ForegroundColor Gray
        }
    } else {
        Write-Host "  未检测到预编译的 SubFlowParakeet.exe；可从 GitHub Releases 下载安装包/便携版，或运行 .\scripts\dev_desktop.ps1 启动源码开发版。" -ForegroundColor Gray
    }
}

# ── 收尾体检 (doctor) ────────────────────────────────────────────────────────
Write-Host ""
& $PythonExe -m subtitle_translation --project-dir $ProjectRoot doctor
Write-Host ""
Write-Host "==========================================================" -ForegroundColor Green
Write-Host " 安装完成！启动方式：" -ForegroundColor Green
if ($Profile -ne "headless") {
    if ($ActiveDesktopExe) {
        Write-Host "   桌面端：双击桌面快捷方式或 $ActiveDesktopExe" -ForegroundColor White
    } else {
        Write-Host "   桌面端：下载 Releases 中的最新 SubFlow-Parakeet-*-x64-setup.exe / SubFlowParakeet.exe，或源码运行 .\scripts\dev_desktop.ps1" -ForegroundColor White
    }
}
Write-Host "   命令行：subtitle-translation help / doctor" -ForegroundColor White
Write-Host "   下一步：打开桌面端「设置」或编辑 .env / providers.json 配置翻译引擎" -ForegroundColor Gray
Write-Host "==========================================================" -ForegroundColor Green
