@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where pwsh >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo ==========================================================
    echo  [需要 PowerShell 7 ^(pwsh^)]
    echo ==========================================================
    echo.
    echo  当前系统未检测到 PowerShell 7 ^(pwsh^)。请先安装 PowerShell 7：
    echo.
    echo    winget install Microsoft.PowerShell
    echo.
    echo  安装完成后关闭本窗口，重新双击 update.bat 即可。
    echo.
    if "%~1"=="" pause
    exit /b 1
)

pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\update.ps1" %*
set "_rc=%ERRORLEVEL%"
echo.
if "%~1"=="" pause
exit /b %_rc%
