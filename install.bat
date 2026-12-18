@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where pwsh >nul 2>&1
if %ERRORLEVEL%==0 (
    pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
)
set "_rc=%ERRORLEVEL%"
echo.
if not "%_rc%"=="0" (
    echo [安装过程出现错误，退出码: %_rc%]
)
if "%~1"=="" pause
exit /b %_rc%
