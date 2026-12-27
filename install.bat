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
    echo  当前系统未检测到 PowerShell 7 ^(pwsh^)。
    echo  Windows 自带的旧版 PowerShell 5.x 会导致安装脚本编码与语法报错，请先安装 PowerShell 7：
    echo.
    echo    winget install Microsoft.PowerShell
    echo.
    echo  安装完成后关闭本窗口，重新双击 install.bat 即可。
    echo  （或前往 https://github.com/PowerShell/PowerShell/releases 下载 MSI 安装包）
    echo.
    if "%~1"=="" pause
    exit /b 1
)

pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
set "_rc=%ERRORLEVEL%"
echo.
if not "%_rc%"=="0" (
    echo [安装过程出现错误，退出码: %_rc%]
)
if "%~1"=="" pause
exit /b %_rc%
