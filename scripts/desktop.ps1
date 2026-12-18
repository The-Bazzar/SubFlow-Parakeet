param(
    [switch]$Console,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Arguments
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $PSCommandPath
$ProjectRoot = Split-Path -Parent $ScriptDir
$Launcher = Join-Path $ScriptDir "desktop.pyw"

if ($Console) {
    $PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
        Write-Error "Project Python environment not found: $PythonExe"
        exit 127
    }
    & $PythonExe -m subtitle_translation --project-dir $ProjectRoot gui --desktop @Arguments
    exit $LASTEXITCODE
}

$PythonwExe = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path -LiteralPath $PythonwExe -PathType Leaf)) {
    $PythonwExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
}
if (-not (Test-Path -LiteralPath $PythonwExe -PathType Leaf)) {
    Write-Error "Project Python environment not found under $ProjectRoot\.venv"
    exit 127
}

$ArgList = @("`"$Launcher`"")
if ($Arguments -and $Arguments.Count -gt 0) {
    $ArgList += $Arguments
}
Start-Process -FilePath $PythonwExe -ArgumentList $ArgList -WorkingDirectory $ProjectRoot
