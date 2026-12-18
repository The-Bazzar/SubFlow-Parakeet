<#
.SYNOPSIS
    Build the lightweight native Windows GUI launcher (dist\SubFlowParakeet.exe) and optionally refresh Desktop shortcut.
.DESCRIPTION
    Compiles scripts\launcher\WorkbenchLauncher.cs using Windows built-in .NET csc.exe with assets\app.ico embedded.
    The resulting ~12 KB native x64 launcher preserves live .venv / Git maintainability (no heavy PyInstaller freezing),
    registers Win11 AppUserModelID ("SubFlow.Parakeet.Workbench"), and supports maintenance CLI flags (--info/--check/--reset-ui/--export-diag).
#>
param(
    [string]$OutputPath = "",
    [switch]$UpdateDesktopShortcut,
    [string]$ShortcutName = "烤肉工作台 (Parakeet).lnk"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $PSCommandPath
$ProjectRoot = (Resolve-Path (Split-Path -Parent $ScriptDir)).Path
$SourceTemplate = Join-Path $ScriptDir "launcher\WorkbenchLauncher.cs"
$WizardSource = Join-Path $ScriptDir "launcher\SetupWizardForm.cs"
$IconPath = Join-Path $ProjectRoot "assets\app.ico"
$PyProjectPath = Join-Path $ProjectRoot "pyproject.toml"

if (-not (Test-Path -LiteralPath $SourceTemplate -PathType Leaf)) {
    throw "Launcher source template not found: $SourceTemplate"
}
if (-not (Test-Path -LiteralPath $WizardSource -PathType Leaf)) {
    throw "Setup wizard source not found: $WizardSource"
}

$Version = "3.0.0"
if (Test-Path -LiteralPath $PyProjectPath -PathType Leaf) {
    $verMatch = Select-String -LiteralPath $PyProjectPath -Pattern '^\s*version\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"' | Select-Object -First 1
    if ($verMatch) {
        $Version = $verMatch.Matches[0].Groups[1].Value
    }
}

$CscCandidates = @(
    "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
    "C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
)
$CscExe = $CscCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $CscExe) {
    throw "Windows .NET csc.exe compiler not found."
}

if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $DistDir = Join-Path $ProjectRoot "dist"
    New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
    $OutputPath = Join-Path $DistDir "SubFlowParakeet.exe"
} else {
    $OutParent = Split-Path -Parent $OutputPath
    if ($OutParent) {
        New-Item -ItemType Directory -Force -Path $OutParent | Out-Null
    }
}

$TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("subflow-launcher-" + [System.Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $TempDir | Out-Null
try {
    $TempSource = Join-Path $TempDir "WorkbenchLauncher.cs"
    $EscapedRoot = $ProjectRoot.Replace('"', '""')
    $SourceText = [System.IO.File]::ReadAllText($SourceTemplate, [System.Text.UTF8Encoding]::new($false))
    $SourceText = $SourceText.Replace("__DEFAULT_PROJECT_ROOT__", $EscapedRoot)
    $SourceText = $SourceText.Replace('AssemblyVersion("3.0.0.0")', "AssemblyVersion(`"$Version.0`")")
    $SourceText = $SourceText.Replace('AssemblyFileVersion("3.0.0.0")', "AssemblyFileVersion(`"$Version.0`")")
    [System.IO.File]::WriteAllText($TempSource, $SourceText, [System.Text.UTF8Encoding]::new($true))

    $CscArgs = @(
        "/nologo",
        "/target:winexe",
        "/platform:x64",
        "/optimize+",
        "/utf8output",
        "/r:System.Windows.Forms.dll",
        "/r:System.Drawing.dll",
        "/out:$OutputPath"
    )
    if (Test-Path -LiteralPath $IconPath -PathType Leaf) {
        $CscArgs += "/win32icon:$IconPath"
    }
    $CscArgs += $TempSource
    $CscArgs += $WizardSource

    & $CscExe @CscArgs
    if ($LASTEXITCODE -ne 0) {
        throw "csc.exe compilation failed with exit code $LASTEXITCODE"
    }
} finally {
    if (Test-Path -LiteralPath $TempDir) {
        Remove-Item -LiteralPath $TempDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

$BuiltFile = Get-Item -LiteralPath $OutputPath
Write-Output ("Built native launcher: {0} ({1} bytes, v{2})" -f $BuiltFile.FullName, $BuiltFile.Length, $Version)

if ($UpdateDesktopShortcut) {
    $DesktopDir = [Environment]::GetFolderPath("Desktop")
    $ShortcutPath = Join-Path $DesktopDir $ShortcutName
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $BuiltFile.FullName
    $Shortcut.Arguments = ""
    $Shortcut.WorkingDirectory = $ProjectRoot
    if (Test-Path -LiteralPath $IconPath -PathType Leaf) {
        $Shortcut.IconLocation = "$IconPath,0"
    } else {
        $Shortcut.IconLocation = "$($BuiltFile.FullName),0"
    }
    $Shortcut.Description = "烤肉工作台 · SubFlow Parakeet v$Version"
    $Shortcut.Save()
    Write-Output "Updated Desktop shortcut: $ShortcutPath -> $($BuiltFile.FullName)"
}
